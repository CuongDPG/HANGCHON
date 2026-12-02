"""Giỏ lẫn nguồn giao tách thành nhiều đơn nhưng khách chuyển khoản MỘT lần: cùng nội dung, cùng QR, số tiền = tổng
cả giỏ; khớp tiền chia cho từng đơn (mỗi đơn một dòng payments), thiếu/thừa → việc chờ chị, bỏ khớp gỡ cả giỏ,
quá hạn huỷ cùng nhau, chỉ một tin báo khách."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.core.timeutil import now_utc
from app.modules.catalog.models import Product, SaleMode
from app.modules.control.models import AIActivity, ApprovalItem
from app.modules.finance.models import LedgerEntry, LedgerKind
from app.modules.orders import payments
from app.modules.orders.models import Notification, Order, OrderEvent, Payment
from tests.orders.conftest import make_drop, make_inventory, make_product, names, place, send_transfer


async def _cart(*, deposit_pct: int | None = None) -> list[dict[str, Any]]:
    kept = await make_product(name="Khăn lau", mode=SaleMode.IN_STOCK, price=90_000)
    await make_inventory(kept, 5)
    dropped = await make_product(name="Hộp cơm", price=300_000)
    d = await make_drop([(dropped, 250_000, 10)], deposit_pct=deposit_pct)
    pre = await make_product(name="Bình nước", mode=SaleMode.IN_STOCK, price=400_000)
    async with SessionLocal() as s:
        row = await s.get(Product, pre.id)
        assert row is not None
        row.preorder_enabled, row.preorder_lead_days = True, 10
        await s.commit()
    return [
        {"product_id": str(kept.id), "quantity": 1},
        {"product_id": str(dropped.id), "drop_id": str(d.id), "quantity": 1},
        {"product_id": str(pre.id), "quantity": 1, "preorder": True},
    ]


async def _view(client: httpx.AsyncClient, code: str, token: str) -> dict[str, Any]:
    r = await client.get(f"/api/store/orders/{code}", params={"t": token})
    assert r.status_code == 200, r.text
    return r.json()


async def _views(client: httpx.AsyncClient, o: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["kind"]: await _view(client, x["code"], x["token"]) for x in o["split_orders"]}


async def _reviews() -> list[ApprovalItem]:
    async with SessionLocal() as s:
        return list(
            (await s.execute(select(ApprovalItem).where(ApprovalItem.action == "orders.review_payment"))).scalars()
        )


async def test_every_group_order_shows_one_payment(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    q = (await client.post("/api/store/orders/quote", json={"items": await _cart()})).json()
    assert q["split_count"] == 3 and "chuyển khoản một lần cho cả giỏ" in q["delivery_hint"]
    assert "riêng" not in q["delivery_hint"]
    o = await place(client, await _cart())
    refs = o["split_orders"]
    assert [x["kind"] for x in refs] == ["stock", "drop", "preorder"]
    total = sum(x["amount_due_vnd"] for x in refs)
    views = await _views(client, o)
    for v in views.values():
        pay = v["payment"]
        assert pay["amount_due_vnd"] == total and pay["group_codes"] == [x["code"] for x in refs]
        assert pay["transfer_content"] == o["payment"]["transfer_content"]  # nội dung = mã đơn đầu giỏ
        assert str(total) in pay["qr_payload"] and pay["qr_payload"] == o["payment"]["qr_payload"]
    assert len({v["payment"]["due_at"] for v in views.values()}) == 1  # cùng một hạn
    # QR của đơn bất kỳ trong giỏ mã hoá tổng cả giỏ
    import qrcode

    seen: list[str] = []
    real = qrcode.make
    monkeypatch.setattr(qrcode, "make", lambda data, **kw: seen.append(data) or real(data, **kw))
    drop = views["drop"]
    r = await client.get(f"/api/store/orders/{drop['code']}/qr.svg", params={"t": drop["token"]})
    assert r.status_code == 200 and seen == [o["payment"]["qr_payload"]]
    # một tin báo khách cho cả giỏ, không phải ba tin đòi tiền
    async with SessionLocal() as s:
        notes = list((await s.execute(select(Notification).where(Notification.event == "order_received"))).scalars())
    assert len(notes) == 1 and all(x["code"] in notes[0].body for x in refs)
    assert "một lần" in notes[0].body and f"{total:,}".replace(",", ".") in notes[0].body


async def test_exact_group_amount_pays_all_orders(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient, emitted: list
) -> None:
    o = await place(client, await _cart(deposit_pct=30))
    refs = {x["kind"]: x for x in o["split_orders"]}
    drop_due = refs["drop"]["amount_due_vnd"]
    assert drop_due < refs["drop"]["total_vnd"]  # đơn mua chung chỉ cần cọc
    total = o["payment"]["amount_due_vnd"]
    r = await send_transfer(client, total, o["payment"]["transfer_content"], external_id="TXG1")
    assert r.json()["received"] == 1
    views = await _views(client, o)
    assert views["stock"]["status"] == "ready_to_ship"
    assert views["drop"]["status"] == "awaiting_stock" and views["drop"]["cod_amount_vnd"] > 0  # còn lại thu khi giao
    assert views["preorder"]["status"] == "awaiting_stock"
    assert views["stock"]["payment"]["group_codes"] == []  # giỏ đã trả xong: hết hộp chuyển khoản
    assert names(emitted).count("order.paid") == 3
    async with SessionLocal() as s:
        ids = dict((await s.execute(select(Order.code, Order.id))).all())
        pays = list((await s.execute(select(Payment).order_by(Payment.created_at))).scalars())
        # mỗi đơn một dòng, tổng đúng bằng khoản chuyển (không đếm trùng)
        assert len(pays) == 3 and sum(p.amount_vnd for p in pays) == total
        assert {p.status for p in pays} == {"matched"}
        root = next(p for p in pays if p.external_id == "TXG1")
        assert {p.external_id for p in pays if p is not root} == {
            f"TXG1#{refs[k]['code']}" for k in ("drop", "preorder")
        }
        assert all(p.raw.get("split_of") == str(root.id) for p in pays if p is not root)
        by_order = {p.order_id: p.amount_vnd for p in pays}
        assert by_order[ids[refs["drop"]["code"]]] == drop_due
        revenue = await s.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_vnd), 0)).where(LedgerEntry.kind == LedgerKind.REVENUE)
        )
        assert revenue == sum(x["total_vnd"] for x in refs.values())  # doanh thu theo đơn, mỗi đơn một lần
        group_evs = await s.scalar(select(func.count()).where(OrderEvent.kind == "group_payment"))
        assert group_evs == 3
        confirmed = list(
            (await s.execute(select(Notification).where(Notification.event == "payment_confirmed"))).scalars()
        )
    assert ("order.preorder_paid", {"order_id": str(ids[refs["preorder"]["code"]])}) in emitted
    assert len(confirmed) == 1 and refs["preorder"]["code"] in confirmed[0].body  # một tin cho cả giỏ
    assert await _reviews() == []
    # chị thấy trên đơn: trả chung một lần chuyển khoản
    oid = ids[refs["drop"]["code"]]
    detail = (await owner_client.get(f"/api/desk/orders/{oid}")).json()
    assert any(e["kind"] == "group_payment" for e in detail["events"])


async def test_single_order_amount_pays_only_that_order(client: httpx.AsyncClient) -> None:
    o = await place(client, await _cart())
    refs = {x["kind"]: x for x in o["split_orders"]}
    await send_transfer(client, refs["drop"]["amount_due_vnd"], o["payment"]["transfer_content"])
    views = await _views(client, o)
    assert views["drop"]["status"] == "awaiting_stock"
    assert views["stock"]["status"] == "pending_payment" and views["preorder"]["status"] == "pending_payment"
    rest = refs["stock"]["amount_due_vnd"] + refs["preorder"]["amount_due_vnd"]
    for v in views.values():  # cả đơn đã trả cũng hiện phần còn lại của giỏ
        assert v["payment"]["amount_due_vnd"] == rest
        assert v["payment"]["group_codes"] == [refs["stock"]["code"], refs["preorder"]["code"]]
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count(Payment.id))) == 1
    assert await _reviews() == []
    # chuyển nốt phần còn lại (vẫn nội dung đơn đầu giỏ): trả cả hai đơn còn lại
    await send_transfer(client, rest, o["payment"]["transfer_content"])
    views = await _views(client, o)
    assert views["stock"]["status"] == "ready_to_ship" and views["preorder"]["status"] == "awaiting_stock"


async def test_underpaid_group_goes_to_review(client: httpx.AsyncClient) -> None:
    o = await place(client, await _cart())
    refs = {x["kind"]: x for x in o["split_orders"]}
    total = o["payment"]["amount_due_vnd"]
    await send_transfer(client, total - 10_000, o["payment"]["transfer_content"])
    views = await _views(client, o)
    # đủ cho các đơn đầu giỏ; đơn cuối nhận phần còn lại và chờ chị xem
    assert views["stock"]["status"] == "ready_to_ship" and views["drop"]["status"] == "awaiting_stock"
    assert views["preorder"]["status"] == "pending_payment" and views["preorder"]["payment"]["amount_due_vnd"] == 10_000
    items = await _reviews()
    assert len(items) == 1 and items[0].payload["kind"] == "underpaid"
    assert items[0].payload["order_code"] == refs["preorder"]["code"]
    assert "cả giỏ cần" in (items[0].summary or "") and f"{total:,}".replace(",", ".") in (items[0].summary or "")
    async with SessionLocal() as s:
        assert await s.scalar(select(func.sum(Payment.amount_vnd))) == total - 10_000


async def test_overpaid_group_review_on_payment_order(client: httpx.AsyncClient) -> None:
    o = await place(client, await _cart())
    refs = {x["kind"]: x for x in o["split_orders"]}
    await send_transfer(client, o["payment"]["amount_due_vnd"] + 20_000, o["payment"]["transfer_content"])
    views = await _views(client, o)
    assert {v["payment_state"] for v in views.values()} == {"paid"}
    items = await _reviews()
    assert len(items) == 1 and items[0].payload["kind"] == "overpaid"
    assert items[0].payload["order_code"] == refs["stock"]["code"]  # phần thừa vào đơn đầu giỏ


async def test_undo_group_match_reverts_every_order(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient, emitted: list
) -> None:
    o = await place(client, await _cart())
    total = o["payment"]["amount_due_vnd"]
    await send_transfer(client, total, o["payment"]["transfer_content"], external_id="TXG2")
    async with SessionLocal() as s:
        act = (await s.execute(select(AIActivity).where(AIActivity.action == "orders.match_payment"))).scalar_one()
    assert act.undoable and all(x["code"] in act.summary for x in o["split_orders"])
    r = await owner_client.post(f"/api/desk/control/activity/{act.id}/undo")
    assert r.status_code == 200, r.text
    views = await _views(client, o)
    assert {v["status"] for v in views.values()} == {"pending_payment"}
    assert {v["paid_vnd"] for v in views.values()} == {0}
    assert views["drop"]["payment"]["amount_due_vnd"] == total
    assert names(emitted).count("order.unpaid") == 3
    async with SessionLocal() as s:
        pay = (await s.execute(select(Payment))).scalar_one()  # các dòng tách đã gộp về một
        assert pay.amount_vnd == total and pay.order_id is None and pay.status == "needs_review"
        assert pay.external_id == "TXG2" and "group_transfer" not in pay.raw
        revenue = await s.scalar(select(func.count()).where(LedgerEntry.kind == LedgerKind.REVENUE))
        assert revenue == 0
    pending = [i for i in await _reviews() if i.status == "pending"]
    assert len(pending) == 1 and pending[0].payload["kind"] == "unmatched"
    # chị khớp tay lại: vẫn chia cho cả giỏ
    r = await owner_client.post(f"/api/desk/orders/payments/{pay.id}/match", json={"order_code": o["code"]})
    assert r.status_code == 200, r.text
    views = await _views(client, o)
    assert {v["payment_state"] for v in views.values()} == {"paid"}


async def test_group_expires_together(client: httpx.AsyncClient) -> None:
    o = await place(client, await _cart())
    async with SessionLocal() as s:
        for row in (await s.execute(select(Order))).scalars():
            row.placed_at = now_utc() - timedelta(hours=7)
        await s.commit()
    async with SessionLocal() as s:
        assert (await payments.expire_unpaid(s))["reminded"] == 1  # một tin nhắc cho cả giỏ
        await s.commit()
    async with SessionLocal() as s:
        note = (await s.execute(select(Notification).where(Notification.event == "payment_reminder"))).scalar_one()
        assert all(x["code"] in note.body for x in o["split_orders"])
        rows = list((await s.execute(select(Order))).scalars())
        rows[0].payment_due_at = now_utc() - timedelta(minutes=1)  # một đơn đã tới hạn, các đơn khác chưa
        await s.commit()
    async with SessionLocal() as s:
        assert (await payments.expire_unpaid(s))["cancelled"] == 0  # cả giỏ chưa hết hạn: không huỷ lẻ
        for row in (await s.execute(select(Order))).scalars():
            row.payment_due_at = now_utc() - timedelta(minutes=1)
        await s.commit()
    async with SessionLocal() as s:
        assert (await payments.expire_unpaid(s))["cancelled"] == 3
        await s.commit()
