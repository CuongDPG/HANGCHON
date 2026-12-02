"""Nhập bù hàng giữ sẵn (g8, bán liên tục): chị tự soạn đơn nhập bù từ màn Nhập hàng / nút «Đặt thêm» ở tab Tồn,
và AI gom các đơn khách đặt trước đã trả tiền thành đơn nhập bù nháp theo nhà cung cấp.

Đọc bảng catalog / orders / sourcing (chỉ đọc). Đơn nhập bù đi đúng đường đơn lô: soạn → `supply.place_order` (luôn
chờ chị) → gửi → lô về → catalog nhập tồn (`inbound.arrived`)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import control
from app.core.enums import Actor
from app.core.errors import Conflict, NotFound
from app.core.timeutil import now_utc
from app.modules.catalog.models import InventoryItem, Product, ProductStatus, ProductVariant
from app.modules.control.models import AuditLog
from app.modules.orders.models import PRE_SHIP_STATUSES, RELEASED_STATUSES, FulfillmentSource, Order, OrderItem
from app.modules.sourcing.models import Candidate
from app.modules.supply import service
from app.modules.supply.models import POKind, POStatus, PurchaseOrder, PurchaseOrderLine, Supplier

# Nguồn giao «đặt trước» do lát cắt website thêm vào `FulfillmentSource` (PREORDER = "preorder"). So theo chuỗi để
# chạy được cả trước khi gộp (cột là VARCHAR).
PREORDER = "preorder"
ACTION_PREORDER = "supply.preorder_restock"
# Vết «đã gom đơn đặt trước X vào đơn nhập Y» ghi ở nhật ký thao tác (audit_log, entity = đơn nhập): vừa là lịch sử
# của đơn nhập, vừa là khoá chống gom trùng khi sự kiện tới lặp (không cần thêm cột).
GATHERED = "supply.preorder_gathered"
DEFAULT_THRESHOLD = 3
OPEN_PO = (POStatus.DRAFT, POStatus.PENDING_APPROVAL)


def _same(col: Any, v: uuid.UUID | None) -> Any:
    return col.is_(None) if v is None else col == v


async def _threshold(db: AsyncSession, inv: InventoryItem | None) -> int:
    if inv is not None and inv.low_stock_threshold is not None:
        return inv.low_stock_threshold
    return int(await control.get_setting(db, "orders.low_stock_default_threshold") or DEFAULT_THRESHOLD)


async def available(db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None) -> int | None:
    """Còn bán được = trong kho − đã giữ (đơn đã trả) − đơn chưa trả đang giữ tạm. Cùng cách tính với orders."""
    inv = await db.scalar(
        select(InventoryItem).where(InventoryItem.product_id == product_id, _same(InventoryItem.variant_id, variant_id))
    )
    if inv is None:
        return None
    held = await db.scalar(
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.product_id == product_id, _same(OrderItem.variant_id, variant_id),
            OrderItem.fulfillment_source == FulfillmentSource.STOCK, Order.status.in_(PRE_SHIP_STATUSES),
            Order.paid_at.is_(None),
        )
    )  # fmt: skip
    return inv.on_hand - inv.reserved - int(held or 0)


async def sold_recently(db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None, days: int = 30) -> int:
    q = await db.scalar(
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.product_id == product_id, _same(OrderItem.variant_id, variant_id),
            Order.paid_at >= now_utc() - timedelta(days=days), Order.status.not_in(RELEASED_STATUSES),
        )
    )  # fmt: skip
    return int(q or 0)


async def restock_options(db: AsyncSession) -> list[dict[str, Any]]:
    """Món chọn được khi soạn đơn nhập bù: mọi món chưa lưu trữ / ngừng bán, mỗi phân loại một dòng; món sắp hết lên đầu."""
    products = list(
        (
            await db.execute(
                select(Product)
                .where(Product.status.not_in((ProductStatus.ARCHIVED, ProductStatus.STOPPED)))
                .order_by(Product.name)
                .limit(300)
            )
        ).scalars()
    )
    invs = {
        (i.product_id, i.variant_id): i
        for i in (
            await db.execute(select(InventoryItem).where(InventoryItem.product_id.in_([p.id for p in products])))
        ).scalars()
    } if products else {}  # fmt: skip
    out: list[dict[str, Any]] = []
    for p in products:
        variants = [v for v in p.variants if v.is_active]
        keys = [(v.id, f"{p.name} · {v.name}") for v in variants] or [(None, p.name)]
        for vid, name in keys:
            inv = invs.get((p.id, vid))
            avail = await available(db, p.id, vid) if inv is not None else None
            low = avail is not None and avail <= await _threshold(db, inv)
            out.append({"product_id": p.id, "variant_id": vid, "name": name, "available": avail, "low": low})
    out.sort(key=lambda o: (not o["low"], o["available"] is None, o["name"]))
    return out


async def _source(db: AsyncSession, p: Product, variant: ProductVariant | None) -> dict[str, Any]:
    """Nhà cung cấp, giá, mô tả cho món: đơn nhập trước (đặt lô / nhập bù) → hồ sơ ứng viên → bảng giá vốn."""
    row = (
        await db.execute(
            select(PurchaseOrderLine, PurchaseOrder)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
            .where(
                PurchaseOrderLine.product_id == p.id,
                PurchaseOrder.kind.in_((POKind.BATCH, POKind.RESTOCK)),
                PurchaseOrder.status != POStatus.CANCELLED,
            )
            .order_by(
                (PurchaseOrderLine.variant_id == (variant.id if variant else None)).desc().nulls_last(),
                PurchaseOrder.created_at.desc(),
            )
            .limit(1)
        )
    ).first()
    cand = await db.get(Candidate, p.candidate_id) if p.candidate_id else None
    out: dict[str, Any] = {
        "supplier_id": None, "supplier_basis": None, "currency": "CNY", "unit_price_amount": Decimal(0),
        "description": p.name, "source_url": None, "last_po_code": None,
    }  # fmt: skip
    if cand is not None:
        out.update(
            supplier_id=cand.supplier_id, supplier_basis="Theo hồ sơ món" if cand.supplier_id else None,
            currency=cand.price_currency or "CNY", unit_price_amount=cand.price_amount or Decimal(0),
            description=cand.title_original or cand.title_vi or p.name, source_url=cand.source_url,
        )  # fmt: skip
    if out["supplier_id"] is None:
        sheet = await service.current_sheet(db, candidate_id=p.candidate_id) if p.candidate_id else None
        sheet = sheet or await service.current_sheet(db, product_id=p.id)
        if sheet is not None:
            out.update(
                supplier_id=sheet.supplier_id, currency=sheet.currency, unit_price_amount=sheet.unit_price_amount
            )
            out["supplier_basis"] = "Theo bảng giá vốn" if sheet.supplier_id else None
    if row is not None:
        ln, po = row
        out.update(
            supplier_id=po.supplier_id or out["supplier_id"], currency=po.currency,
            unit_price_amount=ln.unit_price_amount, description=ln.description, source_url=ln.source_url or out["source_url"],
            last_po_code=po.code, supplier_basis=f"Theo đơn nhập {po.code}" if po.supplier_id else out["supplier_basis"],
        )  # fmt: skip
    if variant is not None and variant.name not in out["description"]:
        out["description"] = f"{out['description']} · {variant.name}"
    out["variant_spec"] = dict(variant.options or {}) if variant is not None else {}
    return out


async def _product_variant(
    db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None
) -> tuple[Product, ProductVariant | None]:
    p = await db.get(Product, product_id)
    if p is None:
        raise NotFound("Không tìm thấy món.")
    v = None
    if variant_id is not None:
        v = await db.get(ProductVariant, variant_id)
        if v is None or v.product_id != p.id:
            raise NotFound("Không tìm thấy phân loại của món.")
    return p, v


async def suggestion(db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None) -> dict[str, Any]:
    """Điền sẵn form «Đặt thêm». Số lượng gợi ý: đủ bán khoảng một tháng theo số bán 30 ngày qua (ít nhất gấp đôi
    ngưỡng báo sắp hết), trừ phần còn bán được; không dưới số lượng tối thiểu của nhà cung cấp nếu biết."""
    p, v = await _product_variant(db, product_id, variant_id)
    src = await _source(db, p, v)
    inv = await db.scalar(
        select(InventoryItem).where(InventoryItem.product_id == p.id, _same(InventoryItem.variant_id, variant_id))
    )
    avail = await available(db, p.id, variant_id) if inv is not None else None
    sold = await sold_recently(db, p.id, variant_id)
    thr = await _threshold(db, inv)
    target = max(sold, 2 * thr, 1)
    qty = max(target - max(avail or 0, 0), 1)
    basis = f"Bán {sold} cái trong 30 ngày qua · còn bán được {avail if avail is not None else 0} · báo khi còn ≤ {thr}"
    sheet = await service.current_sheet(db, candidate_id=p.candidate_id) if p.candidate_id else None
    if sheet is not None and sheet.moq and qty < sheet.moq:
        qty = sheet.moq
        basis += f" · nhà cung cấp bán tối thiểu {sheet.moq}"
    sup = await db.get(Supplier, src["supplier_id"]) if src["supplier_id"] else None
    return {
        "product_id": p.id, "variant_id": variant_id, "name": f"{p.name} · {v.name}" if v else p.name,
        "description": src["description"], "source_url": src["source_url"], "supplier_id": src["supplier_id"],
        "supplier_name": sup.name if sup else None, "supplier_basis": src["supplier_basis"], "currency": src["currency"],
        "unit_price_amount": src["unit_price_amount"], "suggested_qty": qty, "qty_basis": basis, "available": avail,
        "sold_30d": sold, "last_po_code": src["last_po_code"],
    }  # fmt: skip


# ---- đặt trước → đơn nhập bù nháp ----------------------------------------------------------------------------------


def _gathered_q() -> Any:
    return select(AuditLog.entity_id, AuditLog.data["order_id"].astext).where(
        AuditLog.action == GATHERED, AuditLog.entity_type == "purchase_orders"
    )


async def preorder_order_ids(db: AsyncSession, po_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    """Đơn khách đặt trước đã gom vào từng đơn nhập (theo thứ tự gom)."""
    if not po_ids:
        return {}
    rows = await db.execute(
        _gathered_q().where(AuditLog.entity_id.in_([str(i) for i in po_ids])).order_by(AuditLog.created_at)
    )
    out: dict[uuid.UUID, list[str]] = {}
    for po_id, order_id in rows.all():
        out.setdefault(uuid.UUID(po_id), []).append(order_id)
    return out


async def _already_gathered(db: AsyncSession, order_id: uuid.UUID) -> bool:
    """Đơn đặt trước này đã nằm trong một đơn nhập chưa huỷ."""
    return bool(
        await db.scalar(
            _gathered_q()
            .with_only_columns(AuditLog.id)
            .join(PurchaseOrder, cast(PurchaseOrder.id, String) == AuditLog.entity_id)
            .where(AuditLog.data["order_id"].astext == str(order_id), PurchaseOrder.status != POStatus.CANCELLED)
            .limit(1)
        )
    )


async def _gathering_po(db: AsyncSession, supplier_id: uuid.UUID | None, currency: str) -> PurchaseOrder | None:
    """Đơn nhập bù đang gom đặt trước của nhà cung cấp này (chưa được chị duyệt)."""
    gathered = _gathered_q().with_only_columns(AuditLog.entity_id)
    return (
        await db.execute(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.kind == POKind.RESTOCK, PurchaseOrder.status.in_(OPEN_PO),
                _same(PurchaseOrder.supplier_id, supplier_id), PurchaseOrder.currency == currency,
                cast(PurchaseOrder.id, String).in_(gathered),
            )
            .order_by(PurchaseOrder.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()  # fmt: skip


async def gather_preorder(db: AsyncSession, order_id: uuid.UUID) -> list[PurchaseOrder]:
    """Nghe `order.preorder_paid`: cộng các dòng đặt trước của đơn vào đơn nhập bù nháp theo nhà cung cấp (gom các đơn
    đặt trước chưa có đơn nhập), rồi đề xuất `supply.preorder_restock` để chị duyệt. Lặp lại không gom trùng."""
    # đọc cột, không nạp Order (quan hệ items nạp kèm sẽ vấp giá trị nguồn giao mới trước khi gộp lát cắt website)
    order = (await db.execute(select(Order.paid_at, Order.status).where(Order.id == order_id))).first()
    if order is None or order.paid_at is None or order.status in RELEASED_STATUSES:
        return []
    if await _already_gathered(db, order_id):
        return []
    rows = (
        await db.execute(
            select(OrderItem.product_id, OrderItem.variant_id, OrderItem.quantity).where(
                OrderItem.order_id == order_id, OrderItem.product_id.is_not(None),
                cast(OrderItem.fulfillment_source, String) == PREORDER,
            ).order_by(OrderItem.position)
        )
    ).all()  # fmt: skip
    if not rows:
        return []
    groups: dict[tuple[uuid.UUID | None, str], list[tuple[Product, ProductVariant | None, int, dict[str, Any]]]] = {}
    for product_id, variant_id, qty in rows:
        p, v = await _product_variant(db, product_id, variant_id)
        src = await _source(db, p, v)
        groups.setdefault((src["supplier_id"], src["currency"]), []).append((p, v, int(qty), src))
    touched: list[PurchaseOrder] = []
    for (supplier_id, currency), items in groups.items():
        po = await _gathering_po(db, supplier_id, currency)
        if po is None:
            po = await service.create_po(
                db,
                {
                    "kind": POKind.RESTOCK, "supplier_id": supplier_id, "currency": currency,
                    "notes": "Nhập bù cho hàng khách đặt trước (đã trả tiền).",
                    "lines": [
                        {"product_id": p.id, "variant_id": v.id if v else None, "description": src["description"],
                         "source_url": src["source_url"], "variant_spec": src["variant_spec"], "quantity": q,
                         "unit_price_amount": src["unit_price_amount"]}
                        for p, v, q, src in items
                    ],
                },
                ai_generated=True,
            )  # fmt: skip
        else:
            for p, v, q, src in items:
                vid = v.id if v else None
                ln = next((x for x in po.lines if (x.product_id, x.variant_id) == (p.id, vid)), None)
                if ln is None:
                    po.lines.append(
                        PurchaseOrderLine(
                            position=len(po.lines), product_id=p.id, variant_id=vid, description=src["description"],
                            source_url=src["source_url"], variant_spec=src["variant_spec"], quantity=q,
                            unit_price_amount=src["unit_price_amount"], line_total_amount=src["unit_price_amount"] * q,
                            unit_cost_vnd=await service.line_unit_cost(db, p.id, None),
                        )
                    )  # fmt: skip
                else:
                    ln.quantity += q
                    ln.line_total_amount = ln.unit_price_amount * ln.quantity
            service.recompute_totals(po)
            await db.flush()
            await service.compose_po_message(db, po)
        await control.audit(
            db, GATHERED, actor=Actor.AI, entity_type="purchase_orders", entity_id=po.id,
            summary=f"Gom đơn đặt trước vào đơn nhập {po.code}", data={"order_id": str(order_id)},
        )  # fmt: skip
        await propose_preorder(db, po)
        touched.append(po)
    return touched


async def propose_preorder(db: AsyncSession, po: PurchaseOrder) -> None:
    if po.status == POStatus.PENDING_APPROVAL:  # đã nằm trong hàng chờ «đặt hàng» của chị → làm mới việc đó
        await service.submit_po(db, po)
        return
    sup = await db.get(Supplier, po.supplier_id) if po.supplier_id else None
    n = len((await preorder_order_ids(db, [po.id])).get(po.id, []))
    qty = sum(ln.quantity for ln in po.lines)
    await control.propose(
        ACTION_PREORDER,
        f"Nhập bù cho hàng đặt trước {po.code}" + (f" · {sup.name}" if sup else " · chưa rõ nhà cung cấp"),
        {"purchase_order_id": str(po.id)},
        {**await service.po_preview(db, po), "preorder_orders": n},
        db=db,
        summary=f"{n} đơn đặt trước đã trả tiền, cần nhập {qty} cái, khoảng {service.format_vnd(po.total_vnd, suffix='đ')}.",
        rationale="Khách đã trả tiền đặt trước; đơn nhập gom theo nhà cung cấp để chị duyệt một lần.",
        ref_type="purchase_orders",
        ref_id=po.id,
        dedupe_key=f"preorder-po:{po.id}",
        priority=5,
    )


async def apply_preorder(db: AsyncSession, payload: dict[str, Any], mode: str) -> PurchaseOrder:
    """Chị duyệt → đơn nhập bù được duyệt luôn (như duyệt đặt lô). AI tự làm (mức «tự làm») → chỉ gom và đưa vào hàng
    chờ «đặt hàng» (`supply.place_order` luôn chờ chị): đặt hàng với nhà cung cấp không bao giờ tự chạy."""
    po = await service.get_po(db, uuid.UUID(payload["purchase_order_id"]))
    if po.status not in OPEN_PO:
        raise Conflict("Đơn này đã được xử lý.")
    if mode == "auto":
        return await service.submit_po(db, po)
    po = await service.apply_place_order(db, {"purchase_order_id": str(po.id)})
    await control.cancel_pending(db, action="supply.place_order", ref_type="purchase_orders", ref_id=po.id)
    return po
