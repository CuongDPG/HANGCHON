"""Khớp thanh toán (g2): nhận khoản chuyển tới từ tích hợp `payments` → khớp theo mã đơn trong nội dung + số tiền.
Chuyển thiếu / thừa / sai nội dung / vào đơn đã huỷ → khoản tiền `needs_review` + việc chờ chị.
Đơn chờ quá hạn: nhắc khách rồi tự huỷ (trả suất) theo cài đặt."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import control
from app.core import events
from app.core.enums import Actor
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.timeutil import now_utc
from app.integrations.payments import IncomingTransfer
from app.modules.orders import notify, service
from app.modules.orders.models import (
    MatchMethod,
    Order,
    OrderStatus,
    Payment,
    PaymentDirection,
    PaymentMethod,
    PaymentStatus,
)
from app.modules.orders.notify import vnd
from app.modules.orders.util import find_codes_in_transfer, normalize_order_code

log = logging.getLogger("app.orders.payments")

REVIEW_ACTION = "orders.review_payment"
MATCH_ACTION = "orders.match_payment"
# bỏ khớp chỉ an toàn khi đơn chưa rời kho, chưa hoàn tiền
UNMATCHABLE = (
    OrderStatus.PENDING_PAYMENT,
    OrderStatus.CONFIRMED,
    OrderStatus.AWAITING_STOCK,
    OrderStatus.READY_TO_SHIP,
)


async def ingest_transfers(db: AsyncSession, provider: str, transfers: list[IncomingTransfer]) -> list[Payment]:
    """Lưu từng khoản chuyển tới (không trùng theo mã giao dịch) rồi khớp đơn. Gọi lặp an toàn."""
    out: list[Payment] = []
    for t in transfers:
        if t.amount_vnd <= 0:
            continue
        exists = await db.scalar(
            select(func.count()).where(Payment.provider == provider, Payment.external_id == t.external_id)
        )
        if exists:
            continue
        p = Payment(
            direction=PaymentDirection.IN,
            method=PaymentMethod.BANK_TRANSFER,
            provider=provider,
            external_id=t.external_id,
            amount_vnd=t.amount_vnd,
            content=t.content,
            payer_name=t.payer_name,
            payer_account=t.payer_account,
            received_at=t.received_at,
            raw=t.raw or {},
        )
        try:
            async with db.begin_nested():
                db.add(p)
                await db.flush()
        except IntegrityError:  # webhook và đối soát tới cùng lúc
            continue
        await match_payment(db, p)
        out.append(p)
    return out


async def match_payment(db: AsyncSession, p: Payment) -> None:
    codes = find_codes_in_transfer(p.content)
    orders = [o for o in [await service.get_by_code(db, c, lock=True) for c in codes] if o is not None]
    split = {o.raw.get("split_group") for o in orders}
    if len(orders) > 1 and len(split) == 1 and None not in split:
        orders = orders[:1]  # ghi nhiều mã của cùng một giỏ tách: vẫn là một lần chuyển cho cả giỏ
    if len(orders) == 1:
        o = orders[0]
        # g2 «AI tự làm»: đi qua control để có dòng nhật ký + hoàn tác (bỏ khớp)
        out = await control.propose(
            MATCH_ACTION, f"Khớp {vnd(p.amount_vnd)} vào đơn {o.code}",
            {"payment_id": str(p.id), "order_id": str(o.id)},
            {"amount_vnd": p.amount_vnd, "content": p.content, "payer_name": p.payer_name, "order_code": o.code,
             "recipient": o.recipient_name, "order_total_vnd": o.total_vnd, "order_paid_vnd": o.paid_vnd},
            db=db, rationale=f"Nội dung chuyển khoản «{p.content or ''}» có mã đơn {o.code}.",
            ref_type="payments", ref_id=p.id, dedupe_key=f"match:{p.id}", priority=5, ai_generated=False,
        )  # fmt: skip
        if out.status in ("applied", "pending"):
            return
        # đang tắt / lỗi: để chị khớp tay
        p.status = PaymentStatus.NEEDS_REVIEW
        await db.flush()
        await propose_review(
            db, p, "unmatched", f"Nội dung chuyển khoản có mã đơn {o.code}. Chị xác nhận khớp vào đơn này?",
            decision="match", order=o,
        )  # fmt: skip
        return
    p.status = PaymentStatus.NEEDS_REVIEW
    await db.flush()
    if len(orders) > 1:
        await propose_review(
            db, p, "ambiguous", f"Nội dung chuyển khoản có nhiều mã đơn: {', '.join(o.code for o in orders)}.",
            decision="match", order=orders[0],
        )  # fmt: skip
        return
    # sai nội dung: gợi ý đơn đang chờ đúng số tiền (gần đây), chị xác nhận
    since = now_utc() - timedelta(days=7)
    waiting = list(
        (
            await db.execute(
                select(Order).where(
                    Order.status == OrderStatus.PENDING_PAYMENT,
                    Order.payment_method == PaymentMethod.BANK_TRANSFER,
                    Order.placed_at >= since,
                )
            )
        ).scalars()
    )
    same = [o for o in waiting if service.amount_due(o) == p.amount_vnd]
    carts: dict[str, list[Order]] = {}
    for o in waiting:
        if o.raw.get("split_group"):
            carts.setdefault(str(o.raw["split_group"]), []).append(o)
    same_carts = [
        sorted(os, key=lambda x: (service.SPLIT_ORDER.index(service.order_kind(x)), x.created_at))
        for os in carts.values()
        if len(os) > 1 and sum(service.amount_due(x) for x in os) == p.amount_vnd
    ]
    if len(same) + len(same_carts) == 1 and same_carts:
        os = same_carts[0]
        await propose_review(
            db, p, "unmatched",
            f"Nội dung «{p.content or ''}» không có mã đơn. Đúng tổng tiền cả giỏ gồm các đơn "
            f"{', '.join(x.code for x in os)} ({os[0].recipient_name}) — chị xác nhận đây là tiền của giỏ này?",
            decision="match", order=os[0],
        )  # fmt: skip
    elif len(same) + len(same_carts) == 1:
        o = same[0]
        await propose_review(
            db, p, "unmatched",
            f"Nội dung «{p.content or ''}» không có mã đơn. Đúng số tiền của đơn {o.code} ({o.recipient_name}) — "
            "chị xác nhận đây là tiền của đơn này?",
            decision="match", order=o,
        )  # fmt: skip
    else:
        hint = f" Có {len(same)} đơn cùng số tiền." if same else ""
        await propose_review(
            db, p, "unmatched", f"Nội dung «{p.content or ''}» không có mã đơn nào.{hint} Chị ghi mã đơn để khớp, hoặc bỏ qua.",
            decision="ignore",
        )  # fmt: skip


async def apply_to_order(
    db: AsyncSession,
    order: Order,
    p: Payment,
    *,
    method: MatchMethod,
    confidence: Decimal | None = None,
    actor: Actor = Actor.SYSTEM,
    accept_underpaid: bool = False,
    notify_customer: bool = True,
    notify_extra: dict[str, Any] | None = None,
    group_note: str | None = None,
) -> None:
    """Cộng khoản `p` vào đơn. `group_note`: câu thêm vào việc chờ chị khi khoản này là một phần của lần chuyển gộp
    cả giỏ; `notify_customer`/`notify_extra`: lần chuyển gộp chỉ báo khách một tin (ở đơn đầu)."""
    note = f" {group_note}" if group_note else ""
    p.order_id = order.id
    p.matched_at = now_utc()
    p.match_method = method
    p.match_confidence = confidence
    if order.status == OrderStatus.CANCELLED:
        p.status = PaymentStatus.NEEDS_REVIEW
        await db.flush()
        await propose_review(
            db, p, "cancelled_order",
            f"Khách chuyển {vnd(p.amount_vnd)} cho đơn {order.code} nhưng đơn đã huỷ ({order.cancel_reason or 'không rõ lý do'}). "
            "Mở lại đơn nếu còn suất, hoặc hoàn tiền.",
            decision="reopen", order=order,
        )  # fmt: skip
        return
    if order.status == OrderStatus.DRAFT:
        p.status = PaymentStatus.NEEDS_REVIEW
        await db.flush()
        await propose_review(db, p, "unmatched", f"Đơn {order.code} còn là đơn nháp.", decision="ignore", order=order)
        return
    order.paid_vnd += p.amount_vnd
    service.recompute_payment_state(order)
    service.add_event(
        db, order, "payment_received", f"Đã nhận {vnd(p.amount_vnd)}",
        detail=f"Nội dung: {p.content}" if p.content else None, actor=actor, data={"payment_id": str(p.id)},
    )  # fmt: skip
    await db.flush()
    full = order.paid_vnd >= order.total_vnd
    deposit_ok = bool(order.deposit_required_vnd) and order.paid_vnd >= order.deposit_required_vnd
    if full or deposit_ok or accept_underpaid:
        p.status = PaymentStatus.MATCHED
        if not full and order.payment_method == PaymentMethod.BANK_TRANSFER:
            # cọc đủ / chị nhận thiếu: phần còn lại thu khi giao
            order.cod_amount_vnd = max(0, order.total_vnd - order.paid_vnd) if deposit_ok else 0
        elif full:
            order.cod_amount_vnd = 0
        await service.mark_paid(db, order, p, actor=actor)
        if notify_customer:
            await notify.notify_order(
                db, order, "payment_confirmed", {"so_tien": vnd(p.amount_vnd), **(notify_extra or {})},
                dedupe=str(p.id), drop_arrival=await service.arrival_text(db, order),
            )  # fmt: skip
        if order.paid_vnd > order.total_vnd:
            await propose_review(
                db, p, "overpaid",
                f"Đơn {order.code} tổng {vnd(order.total_vnd)}, khách đã chuyển {vnd(order.paid_vnd)} "
                f"(thừa {vnd(order.paid_vnd - order.total_vnd)}). Chị chọn hoàn phần thừa hay giữ lại trừ đơn sau.{note}",
                decision="keep", order=order, status=PaymentStatus.MATCHED,
            )  # fmt: skip
    else:
        p.status = PaymentStatus.NEEDS_REVIEW
        await db.flush()
        need = service.amount_due(order)
        await propose_review(
            db, p, "underpaid",
            f"Đơn {order.code} còn thiếu {vnd(need)} (khách chuyển {vnd(p.amount_vnd)}).{note} "
            "Chờ khách chuyển thêm, hoặc chị nhận đủ luôn.",
            decision="wait", order=order,
        )  # fmt: skip
    await db.flush()


# ---- giỏ tách nhiều đơn, chuyển khoản một lần --------------------------------------------------------------------


async def apply_transfer(
    db: AsyncSession,
    order: Order,
    p: Payment,
    *,
    method: MatchMethod,
    confidence: Decimal | None = None,
    actor: Actor = Actor.SYSTEM,
) -> list[Order]:
    """Khớp khoản chuyển `p` có mã đơn `order`. Trả các đơn được cộng tiền.

    Đơn thuộc giỏ tách nhiều đơn (khách chuyển một lần cho cả giỏ): đúng số tiền còn phải trả của một đơn → chỉ đơn
    đó (như cũ); ngược lại chia cho các đơn còn chờ chuyển khoản theo thứ tự giỏ — mỗi đơn đủ phần còn phải trả (đơn
    mua chung chỉ cần cọc thì nhận phần cọc), phần thừa vào đơn đầu (→ việc «chuyển thừa»), thiếu thì đơn cuối được
    chia nhận phần còn lại (→ việc «chuyển thiếu»). Mỗi đơn một dòng `payments`: dòng gốc giữ phần của đơn đầu, các
    dòng tách thêm có `external_id = <gốc>#<mã đơn>`, `raw.split_of = <id dòng gốc>` → tổng tiền không đếm trùng,
    bỏ khớp gộp lại thành một dòng (xem `unmatch`)."""
    group = await service.group_orders(db, order, lock=True) if order.raw.get("split_group") else [order]
    owing = service.owing_orders(group)
    target: Order | None = None
    if len(group) == 1 or not owing or (order in owing and service.amount_due(order) == p.amount_vnd):
        target = order
    else:
        target = next((o for o in owing if service.amount_due(o) == p.amount_vnd), None)
    if target is not None:
        before = target.paid_vnd
        await apply_to_order(db, target, p, method=method, confidence=confidence, actor=actor)
        return [target] if target.paid_vnd > before else []

    total = p.amount_vnd
    group_due = sum(service.amount_due(o) for o in owing)
    codes = ", ".join(o.code for o in owing)
    note = f"Khách chuyển {vnd(total)} một lần cho cả giỏ gồm các đơn {codes} (cả giỏ cần {vnd(group_due)})."
    shares: list[tuple[Order, int]] = []
    left = total
    for o in owing:
        if left <= 0:
            break
        share = min(left, service.amount_due(o))
        shares.append((o, share))
        left -= share
    if left > 0:  # thừa: vào đơn đầu giỏ
        shares[0] = (shares[0][0], shares[0][1] + left)
    if len(shares) == 1:
        await apply_to_order(
            db, shares[0][0], p, method=method, confidence=confidence, actor=actor, group_note=note if len(owing) > 1 else None
        )  # fmt: skip
        return [shares[0][0]]

    p.amount_vnd = shares[0][1]
    p.raw = {**(p.raw or {}), "group_transfer": {"amount_vnd": total, "codes": [o.code for o, _ in shares]}}
    rows = [p]
    for o, share in shares[1:]:
        sib = Payment(
            direction=p.direction, method=p.method, provider=p.provider,
            external_id=f"{p.external_id or p.id}#{o.code}"[:120], amount_vnd=share, content=p.content,
            payer_name=p.payer_name, payer_account=p.payer_account, received_at=p.received_at,
            raw={"split_of": str(p.id)},
        )  # fmt: skip
        db.add(sib)
        rows.append(sib)
    await db.flush()
    paid_codes = ", ".join(o.code for o, _ in shares)
    for i, ((o, share), row) in enumerate(zip(shares, rows, strict=True)):
        service.add_event(
            db, o, "group_payment", "Trả chung một lần chuyển khoản cho cả giỏ",
            detail=f"Khoản {vnd(total)} trả cho các đơn {paid_codes}; phần của đơn này {vnd(share)}.",
            actor=actor, data={"payment_id": str(row.id), "group_payment_id": str(p.id)},
        )  # fmt: skip
        await apply_to_order(
            db, o, row, method=method, confidence=confidence, actor=actor, group_note=note,
            notify_customer=i == 0, notify_extra={"so_tien": vnd(total), "ma_don": paid_codes},
        )  # fmt: skip
    return [o for o, _ in shares]


async def group_placed(db: AsyncSession, orders: list[Order]) -> None:
    """Giỏ tách nhiều đơn vừa đặt, chuyển khoản: cùng một hạn chuyển khoản, MỘT tin báo khách (đơn đầu giỏ) với tổng
    tiền và nội dung chuyển khoản cho cả giỏ — thay cho mỗi đơn một tin đòi tiền riêng."""
    owing = service.owing_orders(orders)
    dues = [o.payment_due_at for o in owing if o.payment_due_at]
    for o in owing:
        o.payment_due_at = min(dues) if dues else o.payment_due_at
    need = sum(service.amount_due(o) for o in owing)
    await db.flush()
    await notify.notify_order(
        db, orders[0], "order_received", notify.group_values(orders, need, orders[0].transfer_content)
    )


async def propose_review(
    db: AsyncSession,
    p: Payment,
    kind: str,
    summary: str,
    *,
    decision: str,
    order: Order | None = None,
    status: PaymentStatus | None = None,
) -> None:
    if status is not None:
        p.status = status
    titles = {
        "unmatched": "Khoản tiền chưa khớp đơn",
        "ambiguous": "Khoản tiền có nhiều mã đơn",
        "underpaid": "Khách chuyển thiếu",
        "overpaid": "Khách chuyển thừa",
        "cancelled_order": "Tiền vào đơn đã huỷ",
        "overdue_partial": "Đơn quá hạn nhưng đã chuyển một phần",
    }
    await control.propose(
        REVIEW_ACTION,
        f"{titles.get(kind, 'Khoản tiền cần xem')}: {vnd(p.amount_vnd)}" + (f" · {order.code}" if order else ""),
        {"payment_id": str(p.id), "kind": kind, "decision": decision, "order_code": order.code if order else None},
        {
            "amount_vnd": p.amount_vnd,
            "content": p.content,
            "payer_name": p.payer_name,
            "received_at": p.received_at.isoformat(),
            "order_code": order.code if order else None,
            "order_total_vnd": order.total_vnd if order else None,
            "order_paid_vnd": order.paid_vnd if order else None,
            "decisions": DECISIONS[kind],
        },
        db=db,
        summary=summary,
        ref_type="payments",
        ref_id=p.id,
        dedupe_key=f"payment:{p.id}",
        priority=5,
        ai_generated=False,
    )


DECISIONS: dict[str, dict[str, str]] = {
    "unmatched": {"match": "Khớp vào đơn (ghi mã đơn)", "ignore": "Không phải tiền đơn hàng"},
    "ambiguous": {"match": "Khớp vào đơn (ghi mã đơn)", "ignore": "Không phải tiền đơn hàng"},
    "underpaid": {"wait": "Chờ khách chuyển thêm", "accept": "Nhận đủ luôn, xác nhận đơn"},
    "overpaid": {"keep": "Giữ lại, ghi chú cho đơn sau", "refund": "Hoàn phần thừa cho khách"},
    "cancelled_order": {"reopen": "Mở lại đơn (nếu còn suất)", "refund": "Hoàn tiền cho khách"},
    "overdue_partial": {"wait": "Gia hạn thêm, chờ khách", "accept": "Nhận đủ luôn, xác nhận đơn"},
}


async def resolve_review(db: AsyncSession, payload: dict[str, Any], *, user: Any = None) -> str:
    """Thực thi quyết định của chị cho một khoản tiền (handler của orders.review_payment). Trả câu tóm tắt."""
    p = await db.get(Payment, uuid.UUID(payload["payment_id"]))
    if p is None:
        raise NotFound("Không thấy khoản tiền.")
    decision = payload.get("decision")
    kind = payload.get("kind")
    order = None
    if payload.get("order_code"):
        order = await service.get_by_code(db, normalize_order_code(payload["order_code"]), lock=True)
    actor = Actor.OWNER if user else Actor.AI
    if decision == "ignore":
        p.status = PaymentStatus.IGNORED
        p.note = "Chị xác nhận không phải tiền đơn hàng"
        return f"Bỏ qua khoản {vnd(p.amount_vnd)}"
    if decision == "match":
        if order is None:
            raise BadRequest("Chị ghi mã đơn cần khớp (vd HC-48213).")
        if p.order_id and p.order_id != order.id:
            raise Conflict("Khoản tiền này đã khớp đơn khác.")
        total = p.amount_vnd
        got = await apply_transfer(db, order, p, method=MatchMethod.MANUAL, confidence=Decimal("1"), actor=actor)
        return f"Khớp {vnd(total)} vào đơn {', '.join(o.code for o in got) or order.code}"
    if order is None:
        order = await db.get(Order, p.order_id) if p.order_id else None
    if order is None:
        raise BadRequest("Khoản tiền chưa gắn đơn nào.")
    if decision == "wait":
        p.status = PaymentStatus.MATCHED
        if kind == "overdue_partial" and order.payment_due_at:
            # giỏ tách nhiều đơn: gia hạn cả các đơn còn chờ của giỏ để cả giỏ hết hạn cùng lúc
            for o in {order, *service.owing_orders(await service.group_orders(db, order))}:
                o.payment_due_at = now_utc() + timedelta(hours=24)
        return f"Chờ khách chuyển thêm cho đơn {order.code}"
    if decision == "accept":
        p.status = PaymentStatus.MATCHED
        order.raw = {**order.raw, "accepted_underpaid_by_owner": True}
        await service.mark_paid(db, order, p, actor=actor)
        return f"Nhận đủ, xác nhận đơn {order.code}"
    if decision == "keep":
        p.status = PaymentStatus.MATCHED
        order.internal_note = (
            (order.internal_note or "") + f"\nKhách chuyển thừa {vnd(order.paid_vnd - order.total_vnd)}."
        ).strip()
        return f"Giữ phần thừa của đơn {order.code}"
    if decision == "refund":
        from app.modules.orders import returns as ret_svc

        amount = order.paid_vnd - order.total_vnd if kind == "overpaid" else p.amount_vnd
        p.status = PaymentStatus.MATCHED
        await ret_svc.open_return(
            db, order, kind="refund_only", reason="other", description=f"Hoàn tiền {DECISIONS[kind]['refund'].lower()}",
            quantity=1, actor=actor, user=user, refund_amount=amount,
        )  # fmt: skip
        return f"Mở yêu cầu hoàn {vnd(amount)} cho đơn {order.code}"
    if decision == "reopen":
        if order.status != OrderStatus.CANCELLED:
            raise Conflict("Đơn không ở trạng thái huỷ.")
        lines = await service.lines_of(db, order)
        resolved = await service.resolve_lines(
            db, lines, service.ResolveOptions(store=False, lock=True, exclude_order_id=order.id)
        )
        problems = [f"{r.name}: {r.problem}" for r in resolved if r.problem]
        if problems:
            raise Conflict("Không mở lại được: " + " ".join(problems) + " Chị chọn hoàn tiền.", code="unavailable")
        order.cancelled_at = None
        order.cancel_reason = None
        service.set_status(db, order, OrderStatus.PENDING_PAYMENT, "Đơn được mở lại", actor=actor)
        await apply_to_order(
            db, order, p, method=p.match_method or MatchMethod.MANUAL, actor=actor, accept_underpaid=True
        )
        return f"Mở lại đơn {order.code}"
    raise BadRequest(f"Không hiểu quyết định «{decision}».")


async def auto_match(db: AsyncSession, payload: dict[str, Any]) -> control.HandlerResult:
    """Handler của orders.match_payment: khớp khoản tiền vào đơn có mã trong nội dung chuyển khoản."""
    p = await db.get(Payment, uuid.UUID(payload["payment_id"]), with_for_update=True)
    if p is None:
        raise NotFound("Không thấy khoản tiền.")
    if p.order_id is not None:
        raise Conflict("Khoản tiền này đã khớp đơn rồi.")
    order = await service.get_order(db, uuid.UUID(payload["order_id"]), lock=True)
    total = p.amount_vnd
    # đơn huỷ / nháp: tiền không cộng vào đơn, đã chuyển chị xem; giỏ tách: có thể chia cho nhiều đơn
    got = await apply_transfer(db, order, p, method=MatchMethod.AUTO_CODE, confidence=Decimal("0.99"))
    target = got[0] if got else order
    if not got:
        note = "đơn đã huỷ hoặc còn nháp, chuyển chị xem"
    elif len(got) > 1:
        short = [o for o in got if o.paid_at is None]
        note = "chuyển một lần cho cả giỏ, " + (
            f"đơn {', '.join(o.code for o in short)} còn thiếu, chờ chị xem" if short else "các đơn đã xác nhận"
        )
    elif p.status == PaymentStatus.MATCHED:
        note = "đơn đã xác nhận" if target.paid_at else "đã ghi nhận"
    else:
        note = f"còn thiếu {vnd(service.amount_due(target))}, chờ chị xem"
    return control.HandlerResult(
        result={"payment_id": str(p.id), "order_id": str(target.id), "status": p.status.value},
        undo={"payment_id": str(p.id), "order_id": str(target.id)} if got else None,
        summary=f"Khớp {vnd(total)} vào đơn {', '.join(o.code for o in got) or order.code} · {note}",
        ref_type="orders", ref_id=target.id,
    )  # fmt: skip


async def unmatch(db: AsyncSession, payment_id: uuid.UUID, order_id: uuid.UUID, *, user: Any = None) -> str:
    """Hoàn tác khớp tự động: gỡ khoản tiền khỏi đơn, đơn về chờ chuyển khoản (nếu không còn đủ tiền),
    khoản tiền về «cần xem» để chị khớp đúng đơn. Chỉ khi đơn chưa rời kho, chưa có vận đơn, chưa hoàn tiền.
    Lần chuyển gộp cả giỏ (đã tách thành nhiều dòng, xem `apply_transfer`): gỡ khỏi mọi đơn của lần chuyển rồi gộp
    các dòng tách về dòng gốc — được hết hoặc không gì cả."""
    from app.modules.orders.models import Return, Shipment

    p = await db.get(Payment, payment_id, with_for_update=True)
    if p is None:
        raise NotFound("Không thấy khoản tiền.")
    if (p.raw or {}).get("split_of"):  # dòng tách: hoàn tác theo dòng gốc
        root = await db.get(Payment, uuid.UUID(p.raw["split_of"]), with_for_update=True)
        if root is None:
            raise NotFound("Không thấy khoản tiền gốc.")
        p, order_id = root, root.order_id or order_id
    siblings = list(
        (
            await db.execute(
                select(Payment).where(Payment.raw["split_of"].astext == str(p.id)).order_by(Payment.created_at)
            )
        ).scalars()
    )
    order = await service.get_order(db, order_id, lock=True)
    if p.order_id != order.id:
        raise Conflict("Khoản tiền không còn gắn với đơn này.", code="not_matched")
    pairs: list[tuple[Payment, Order]] = [(p, order)]
    for sib in siblings:
        if sib.order_id is None:
            raise Conflict("Một phần của lần chuyển gộp không còn gắn đơn.", code="not_matched")
        pairs.append((sib, await service.get_order(db, sib.order_id, lock=True)))
    for _, o in pairs:  # kiểm tra hết trước khi đổi gì
        if o.status not in UNMATCHABLE:
            raise Conflict(
                f"Đơn {o.code} đang «{service.STATUS_LABELS[o.status]}», không bỏ khớp được nữa.",
                code="not_unmatchable",
            )
        if await db.scalar(
            select(func.count()).where(Shipment.order_id == o.id, Shipment.status.in_(service.ACTIVE_SHIPMENT))
        ):
            raise Conflict(f"Đơn {o.code} đã có vận đơn, chị huỷ vận đơn trước rồi bỏ khớp.", code="has_shipment")
        if o.refunded_vnd > 0 or await db.scalar(select(func.count()).where(Return.order_id == o.id)):
            raise Conflict(f"Đơn {o.code} đã có yêu cầu hoàn tiền / đổi trả, chị xử lý ở đó.", code="has_return")

    for row, o in pairs:
        await _unapply(db, o, row, user=user)
    total = sum(row.amount_vnd for row, _ in pairs)
    for sib in siblings:  # gộp các dòng tách về dòng gốc: một khoản chuyển = một dòng
        await control.cancel_pending(db, action=REVIEW_ACTION, dedupe_key=f"payment:{sib.id}")
        await db.delete(sib)
    p.amount_vnd = total
    p.raw = {k: v for k, v in (p.raw or {}).items() if k != "group_transfer"}
    p.order_id = None
    p.matched_at = None
    p.match_method = None
    p.match_confidence = None
    p.status = PaymentStatus.NEEDS_REVIEW
    p.note = "Chị bỏ khớp tự động, cần khớp lại đúng đơn"
    await db.flush()
    codes = ", ".join(o.code for _, o in pairs)
    await control.cancel_pending(db, action=REVIEW_ACTION, dedupe_key=f"payment:{p.id}")
    await propose_review(
        db, p, "unmatched", f"Chị đã bỏ khớp {vnd(total)} khỏi đơn {codes}. Ghi mã đơn đúng để khớp lại.",
        decision="match",
    )  # fmt: skip
    return f"Bỏ khớp {vnd(total)} khỏi đơn {codes}"


async def _unapply(db: AsyncSession, order: Order, p: Payment, *, user: Any = None) -> None:
    """Gỡ khoản `p` khỏi đơn: trừ tiền đã trả, đơn không còn đủ tiền thì về chờ chuyển khoản, phát `order.unpaid`."""
    from app.modules.orders.models import Customer

    order.paid_vnd = max(0, order.paid_vnd - p.amount_vnd)
    service.recompute_payment_state(order)
    still_ok = order.paid_vnd >= order.total_vnd or (
        bool(order.deposit_required_vnd) and order.paid_vnd >= order.deposit_required_vnd
    )
    unpaid = order.paid_at is not None and not still_ok
    if unpaid:
        order.paid_at = None
        order.confirmed_at = None
        if order.payment_method == PaymentMethod.BANK_TRANSFER:
            order.cod_amount_vnd = 0
        hours = int(await control.get_setting(db, "orders.payment_window_hours") or 24)
        if order.payment_due_at is None or order.payment_due_at < now_utc():
            order.payment_due_at = now_utc() + timedelta(hours=hours)
        service.set_status(
            db, order, OrderStatus.PENDING_PAYMENT, "Chưa nhận được tiền, đơn chờ chuyển khoản",
            actor=Actor.OWNER if user else Actor.SYSTEM,
        )  # fmt: skip
        if order.customer_id:
            c = await db.get(Customer, order.customer_id)
            if c is not None:
                c.total_spent_vnd = max(0, c.total_spent_vnd - order.total_vnd)
    service.add_event(
        db, order, "payment_unmatched", f"Bỏ khớp khoản {vnd(p.amount_vnd)}", visible=False,
        actor=Actor.OWNER if user else Actor.SYSTEM, data={"payment_id": str(p.id)},
    )  # fmt: skip
    await db.flush()
    if unpaid:
        # bên nghe (catalog tính lại phần tồn giữ cho đơn đã trả, finance ghi giảm doanh thu) — phát dù chưa ai nghe
        await events.emit(
            "order.unpaid", {"order_id": str(order.id), "payment_id": str(p.id), "amount_vnd": p.amount_vnd}, db=db
        )


async def record_manual(
    db: AsyncSession, order: Order, amount_vnd: int, method: PaymentMethod, *, note: str | None = None, user: Any = None
) -> Payment:
    if order.status in (OrderStatus.CANCELLED, OrderStatus.DRAFT):
        raise Conflict("Đơn đã huỷ hoặc còn là nháp, không ghi nhận tiền được.")
    p = Payment(
        direction=PaymentDirection.IN, method=method, provider="manual", amount_vnd=amount_vnd,
        received_at=now_utc(), note=note,
    )  # fmt: skip
    db.add(p)
    await db.flush()
    await apply_to_order(
        db, order, p, method=MatchMethod.MANUAL, confidence=Decimal("1"), actor=Actor.OWNER if user else Actor.SYSTEM
    )
    return p


async def record_cod(db: AsyncSession, order: Order) -> Payment | None:
    """Hãng giao đã thu tiền khi giao (COD): ghi khoản đối soát và coi đơn đã trả."""
    if order.cod_amount_vnd <= 0:
        return None
    ext = f"cod:{order.id}"
    if await db.scalar(select(func.count()).where(Payment.provider == "cod", Payment.external_id == ext)):
        return None
    p = Payment(
        direction=PaymentDirection.IN, method=PaymentMethod.COD, provider="cod", external_id=ext,
        status=PaymentStatus.MATCHED, amount_vnd=order.cod_amount_vnd, received_at=now_utc(), order_id=order.id,
        matched_at=now_utc(), match_method=MatchMethod.COD_SETTLEMENT, match_confidence=Decimal("1"),
    )  # fmt: skip
    db.add(p)
    order.paid_vnd += p.amount_vnd
    service.recompute_payment_state(order)
    service.add_event(db, order, "payment_received", f"Đã thu {vnd(p.amount_vnd)} khi giao", visible=False)
    await db.flush()
    await service.mark_paid(db, order, p)
    return p


async def expire_unpaid(db: AsyncSession) -> dict[str, int]:
    """Đơn chuyển khoản quá giờ chưa trả: nhắc một lần, quá hạn thì huỷ (trả suất) hoặc hỏi chị nếu đã trả một phần."""
    reminder_h = float(await control.get_setting(db, "orders.payment_reminder_hours") or 6)
    auto_cancel = await control.get_setting(db, "orders.auto_cancel_unpaid")
    now = now_utc()
    stats = {"reminded": 0, "cancelled": 0, "review": 0}
    rows = list(
        (
            await db.execute(
                select(Order).where(
                    Order.status == OrderStatus.PENDING_PAYMENT, Order.payment_method == PaymentMethod.BANK_TRANSFER
                )
            )
        ).scalars()
    )
    # giỏ tách nhiều đơn trả một lần: các đơn còn chờ của giỏ xử lý cùng nhau (một hạn, một tin nhắc, cùng huỷ)
    batches: dict[str, list[Order]] = {}
    for o in rows:
        batches.setdefault(str(o.raw.get("split_group") or o.id), []).append(o)
    for members in batches.values():
        members.sort(key=lambda x: (service.SPLIT_ORDER.index(service.order_kind(x)), x.created_at))
        dues = [o.payment_due_at for o in members if o.payment_due_at]
        due = max(dues) if dues else None
        if due and now >= due:
            partial = [o for o in members if o.paid_vnd > 0]
            for o in partial:
                last = (
                    await db.execute(
                        select(Payment).where(Payment.order_id == o.id).order_by(Payment.received_at.desc()).limit(1)
                    )
                ).scalar_one()
                others = (
                    f" Cùng giỏ còn chờ: {', '.join(x.code for x in members if x is not o)}."
                    if len(members) > 1
                    else ""
                )
                await propose_review(
                    db, last, "overdue_partial",
                    f"Đơn {o.code} quá hạn, khách mới chuyển {vnd(o.paid_vnd)}/{vnd(o.total_vnd)}.{others}",
                    decision="wait", order=o, status=last.status,
                )  # fmt: skip
                stats["review"] += 1
            if not partial and auto_cancel is not False:  # giỏ đã trả một phần: chờ chị quyết, không huỷ lẻ
                for o in members:
                    await service.cancel_order(db, o, "Quá hạn chuyển khoản, suất đã được trả lại", actor=Actor.SYSTEM)
                    stats["cancelled"] += 1
        elif all(o.paid_vnd == 0 for o in members) and now >= min(o.placed_at for o in members) + timedelta(
            hours=reminder_h
        ):
            first = members[0]
            if not await notify.already_sent(db, first, "payment_reminder"):
                extra = None
                if first.raw.get("split_group"):
                    payer = (await service.group_orders(db, first))[0]
                    need = sum(service.amount_due(o) for o in members)
                    extra = notify.group_values(members, need, payer.transfer_content)
                await notify.notify_order(db, first, "payment_reminder", extra)
                stats["reminded"] += 1
    await db.flush()
    return stats
