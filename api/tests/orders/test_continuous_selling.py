"""Bán liên tục: đặt trước (PREORDER), dành hàng FIFO khi nhập về, tồn khách thấy, tách giỏ lẫn nguồn giao,
«Báo mình khi có hàng», món «Theo đợt» có tồn tự chuyển «Cả hai», cài đặt đặt trước ở desk."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import func, select

from app.core import events
from app.core.db import SessionLocal
from app.core.timeutil import local_today
from app.integrations import get_driver
from app.modules.catalog.models import (
    InventoryItem,
    Product,
    RestockReminder,
    SaleMode,
)
from app.modules.control.models import ApprovalItem, ApprovalStatus, AuditLog
from app.modules.orders.models import FulfillmentSource, Notification, Order, OrderItem, OrderStatus
from app.modules.supply.models import InboundShipment, POKind, POStatus, PurchaseOrder, PurchaseOrderLine
from tests.orders.conftest import (
    PHONE,
    cart,
    checkout_body,
    make_drop,
    make_inventory,
    make_product,
    names,
    place,
    send_transfer,
)


async def preorder_product(*, lead: int | None = None, mode: SaleMode = SaleMode.IN_STOCK, **kw: Any) -> Product:
    p = await make_product(mode=mode, **kw)
    async with SessionLocal() as s:
        row = await s.get(Product, p.id)
        assert row is not None
        row.preorder_enabled, row.preorder_lead_days = True, lead
        await s.commit()
    return p


def pre(p: Product, qty: int) -> list[dict[str, Any]]:
    return [{"product_id": str(p.id), "quantity": qty, "preorder": True}]


async def pay(client: httpx.AsyncClient, o: dict[str, Any]) -> dict[str, Any]:
    r = await send_transfer(client, o["payment"]["amount_due_vnd"], o["payment"]["transfer_content"])
    assert r.status_code == 200, r.text
    return await view(client, o)


async def view(client: httpx.AsyncClient, o: dict[str, Any]) -> dict[str, Any]:
    r = await client.get(f"/api/store/orders/{o['code']}", params={"t": o["token"]})
    assert r.status_code == 200, r.text
    return r.json()


async def order_id(code: str) -> uuid.UUID:
    async with SessionLocal() as s:
        return (await s.execute(select(Order.id).where(Order.code == code))).scalar_one()


async def card(client: httpx.AsyncClient, p: Product) -> dict[str, Any]:
    r = await client.get(f"/api/store/catalog/products/{p.slug}")
    assert r.status_code == 200, r.text
    return r.json()


# ---- đặt trước --------------------------------------------------------------------------------------------------


async def test_preorder_checkout_paid_waits_with_eta(client: httpx.AsyncClient, emitted: list) -> None:
    p = await preorder_product(lead=10)
    q = (await client.post("/api/store/orders/quote", json={"items": pre(p, 2)})).json()
    assert q["ok"], q
    line = q["lines"][0]
    assert line["fulfillment_source"] == "preorder" and line["preorder_lead_days"] == 10
    assert "10 ngày" in q["delivery_hint"]
    cod = (await client.post("/api/store/orders/quote", json={"items": pre(p, 2), "payment_method": "cod"})).json()
    assert not cod["ok"] and any("chuyển khoản" in x for x in cod["problems"])
    r = await client.post("/api/store/orders", json=checkout_body(pre(p, 2), payment_method="cod"))
    assert r.status_code == 400 and r.json()["code"] == "preorder_prepay"

    o = await place(client, pre(p, 2))
    assert o["status"] == "pending_payment" and any(s["key"] == "preorder" for s in o["timeline"])
    paid = await pay(client, o)
    assert paid["status"] == "awaiting_stock"
    assert paid["preorder_eta"] == (local_today() + timedelta(days=10)).isoformat()
    assert paid["headline"].startswith("Chờ hàng đặt trước về")
    oid = await order_id(o["code"])
    assert ("order.preorder_paid", {"order_id": str(oid)}) in emitted
    assert names(emitted).count("order.preorder_paid") == 1
    # phần đặt trước đang chờ: khách khác không mua «có sẵn» được, thẻ vẫn mời đặt trước
    c = await card(client, p)
    assert c["availability"] == "preorder" and c["stock"] == 0 and c["preorder_lead_days"] == 10


async def test_preorder_rules(client: httpx.AsyncClient) -> None:
    off = await make_product(mode=SaleMode.IN_STOCK)
    stocked = await preorder_product()
    await make_inventory(stocked, 5)
    drop_only = await make_product(mode=SaleMode.DROP)
    both = await preorder_product(mode=SaleMode.BOTH)
    await make_drop([(both, 300_000, 10)])
    big = await preorder_product()
    items = pre(off, 1) + pre(stocked, 1) + pre(drop_only, 1) + pre(both, 1) + pre(big, 11)
    q = (await client.post("/api/store/orders/quote", json={"items": items})).json()
    assert [ln["problem"] for ln in q["lines"]] == [
        "Món này chưa nhận đặt trước.",
        "Món này đang có sẵn, bạn chọn giao ngay nhé.",
        "Món này chỉ bán theo đợt.",
        "Món này đang mở đợt, bạn đặt theo đợt nhé.",
        "Đặt trước tối đa 10 cái mỗi đơn.",
    ]


async def test_restock_allocates_oldest_preorder_first(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient
) -> None:
    p = await preorder_product()
    a = await pay(client, await place(client, pre(p, 2)))
    b = await pay(client, await place(client, pre(p, 1), phone="0900000102"))
    assert a["preorder_eta"] == (local_today() + timedelta(days=14)).isoformat()  # cài đặt chung mặc định
    # nhập 1 cái: đơn cũ nhất cần 2 → chờ tiếp, không nhảy cóc sang đơn sau
    r = await owner_client.post("/api/desk/orders/inventory", json={"product_id": str(p.id), "on_hand": 1})
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["preorder_waiting"] == 3 and row["available"] == -2
    assert (await view(client, a))["status"] == "awaiting_stock" and (await view(client, b))[
        "status"
    ] == "awaiting_stock"
    url = f"/api/desk/orders/inventory/{row['inventory_item_id']}/adjust"
    r = await owner_client.post(url, json={"mode": "delta", "quantity": 1, "kind": "received", "reason": "Nhập bù"})
    assert r.status_code == 200 and r.json()["preorder_waiting"] == 1, r.text
    va, vb = await view(client, a), await view(client, b)
    assert va["status"] == "ready_to_ship" and vb["status"] == "awaiting_stock"
    assert next(s for s in va["timeline"] if s["key"] == "preorder")["status"] == "done"
    await owner_client.post(url, json={"mode": "delta", "quantity": 1, "kind": "received", "reason": "Nhập bù"})
    assert (await view(client, b))["status"] == "ready_to_ship"
    async with SessionLocal() as s:
        inv = (await s.execute(select(InventoryItem).where(InventoryItem.product_id == p.id))).scalar_one()
        assert inv.on_hand == 3 and inv.reserved == 3  # dòng đã dành hàng tính như món giữ sẵn của đơn đã trả
        srcs = set(
            (await s.execute(select(OrderItem.fulfillment_source).where(OrderItem.product_id == p.id))).scalars()
        )
        assert srcs == {FulfillmentSource.STOCK}
        n = await s.scalar(select(func.count(Notification.id)).where(Notification.dedupe_key.like("%:preorder_ready")))
        assert n == 2
    assert (await card(client, p))["stock"] == 0


async def test_restock_inbound_lot_allocates_preorders(client: httpx.AsyncClient) -> None:
    from app.modules.supply.models import InboundStatus
    from app.modules.supply.service import add_milestone

    p = await preorder_product()
    o = await pay(client, await place(client, pre(p, 3)))
    async with SessionLocal() as s:
        po = PurchaseOrder(code=f"LO-{uuid.uuid4().hex[:6]}", kind=POKind.RESTOCK, status=POStatus.SENT)
        po.lines = [PurchaseOrderLine(product_id=p.id, description="Bình", quantity=5, unit_price_amount=30,
                                      line_total_amount=150, unit_cost_vnd=120_000)]  # fmt: skip
        s.add(po)
        await s.flush()
        lot = InboundShipment(purchase_order_id=po.id, milestones=[])
        s.add(lot)
        await s.flush()
        await add_milestone(s, lot, InboundStatus.DELIVERED)
        await events.emit("inbound.arrived", {"inbound_shipment_id": str(lot.id)}, db=s)  # gửi lại: không dành hai lần
        await s.commit()
    assert (await view(client, o))["status"] == "ready_to_ship"
    c = await card(client, p)
    assert c["stock"] == 2 and c["availability"] == "in_stock"


async def test_cancelled_stock_order_frees_stock_for_preorder(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient
) -> None:
    p = await preorder_product()
    await make_inventory(p, 1)
    hold = await place(client, cart((p, 1, None)))  # chưa trả, giữ tạm cái cuối
    o = await pay(client, await place(client, pre(p, 1), phone="0900000102"))
    assert o["status"] == "awaiting_stock"
    r = await owner_client.post(
        f"/api/desk/orders/{await order_id(hold['code'])}/cancel", json={"reason": "Khách đổi ý"}
    )
    assert r.status_code == 200, r.text
    assert (await view(client, o))["status"] == "ready_to_ship"


# ---- tồn khách thấy, nhãn kệ -------------------------------------------------------------------------------------


async def test_visible_stock_and_shelf_labels(client: httpx.AsyncClient) -> None:
    kept = await make_product(name="Khăn lau", mode=SaleMode.IN_STOCK)
    await make_inventory(kept, 3)
    await place(client, cart((kept, 1, None)))  # đơn chưa trả giữ tạm 1
    drop_only = await make_product(name="Hộp cơm", mode=SaleMode.DROP)
    await make_inventory(drop_only, 5)  # tồn của món chỉ bán theo đợt không bày bán
    await preorder_product(name="Bình nước")
    await make_product(name="Kẹp túi", mode=SaleMode.IN_STOCK)
    in_drop = await make_product(name="Giá phơi", mode=SaleMode.DROP)
    await make_drop([(in_drop, 200_000, 5)])
    shelf = (await client.get("/api/store/catalog/shelf")).json()
    by = {c["name"]: c for c in shelf["items"]}
    assert by["Khăn lau"]["stock"] == 2 and by["Khăn lau"]["availability"] == "in_stock"
    assert (
        by["Hộp cơm"]["stock"] == 0 and by["Hộp cơm"]["availability"] == "sold_out" and not by["Hộp cơm"]["available"]
    )
    assert by["Bình nước"]["availability"] == "preorder" and by["Bình nước"]["preorder_lead_days"] == 14
    assert by["Kẹp túi"]["availability"] == "sold_out"
    assert by["Giá phơi"]["availability"] == "drop" and by["Giá phơi"]["available"]
    assert shelf["in_stock_count"] == 1
    only = (await client.get("/api/store/catalog/shelf", params={"co_san": "true"})).json()
    assert [c["name"] for c in only["items"]] == ["Khăn lau"] and only["in_stock"]
    detail = await card(client, kept)
    assert detail["stock"] == 2 and detail["variants"] == []
    r = await client.post("/api/store/orders/quote", json={"items": cart((kept, 3, None))})
    assert r.json()["lines"][0]["problem"] == "Chỉ còn 2 cái."


# ---- giỏ lẫn ---------------------------------------------------------------------------------------------------


async def test_mixed_cart_splits_into_orders(client: httpx.AsyncClient) -> None:
    kept = await make_product(name="Khăn lau", mode=SaleMode.IN_STOCK, price=90_000)
    await make_inventory(kept, 5)
    dropped = await make_product(name="Hộp cơm", price=300_000)
    d = await make_drop([(dropped, 250_000, 10)])
    items = cart((kept, 1, None), (dropped, 1, d))
    q = (await client.post("/api/store/orders/quote", json={"items": items})).json()
    assert q["ok"] and q["split_count"] == 2 and "tách thành 2 đơn" in q["delivery_hint"]
    o = await place(client, items, client_ref="ref-mixed-1")
    kinds = {x["kind"]: x for x in o["split_orders"]}
    assert set(kinds) == {"stock", "drop"} and o["code"] == kinds["stock"]["code"]
    assert [i["name"] for i in o["items"]] == ["Khăn lau"]
    again = await place(client, items, client_ref="ref-mixed-1")  # bấm đặt hai lần
    assert again["code"] == o["code"]
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count(Order.id)).where(Order.recipient_phone == PHONE)) == 2
    # một lần chuyển khoản cho cả giỏ (xem test_group_payment.py)
    stock_paid = await pay(client, o)
    assert stock_paid["status"] == "ready_to_ship"  # món có sẵn không chờ đợt
    drop_order = await view(client, kinds["drop"])
    assert drop_order["status"] == "awaiting_stock" and drop_order["drop"]["code"] == d.code


# ---- «Báo mình khi có hàng» --------------------------------------------------------------------------------------


async def test_restock_reminder_flow(client: httpx.AsyncClient, owner_client: httpx.AsyncClient) -> None:
    p = await make_product(name="Kẹp túi", mode=SaleMode.IN_STOCK)
    url = f"/api/store/catalog/products/{p.slug}/remind"
    r = await client.post(url, json={"contact": "0900 000 201"})
    assert r.status_code == 201 and r.json()["added"]
    assert not (await client.post(url, json={"contact": "0900000201"})).json()["added"]
    assert (await client.post(url, json={"contact": "abc"})).status_code == 422
    r = await owner_client.post("/api/desk/orders/inventory", json={"product_id": str(p.id), "on_hand": 4})
    assert r.status_code == 201
    async with SessionLocal() as s:
        item = (
            await s.execute(select(ApprovalItem).where(ApprovalItem.action == "catalog.send_restock_reminders"))
        ).scalar_one()
    assert item.status == ApprovalStatus.PENDING  # khách nhìn thấy → chờ chị duyệt
    r = await owner_client.post(f"/api/desk/control/approvals/{item.id}/approve", json={})
    assert r.status_code == 200, r.text
    sent = [m for m in get_driver("notify").outbox if m.kind == "restock_reminder"]
    assert len(sent) == 1 and sent[0].to == "0900000201" and p.slug in sent[0].text
    async with SessionLocal() as s:
        rem = (await s.execute(select(RestockReminder))).scalar_one()
        assert rem.notified_at is not None


async def test_restock_reminder_on_drop_open(client: httpx.AsyncClient) -> None:
    from app.modules.catalog import drops as drop_svc
    from app.modules.catalog.models import Drop, DropStatus

    p = await make_product(name="Giá phơi", mode=SaleMode.DROP)
    await client.post(f"/api/store/catalog/products/{p.slug}/remind", json={"contact": "0900000202"})
    d = await make_drop([(p, 200_000, 5)], status=DropStatus.DRAFT)
    async with SessionLocal() as s:
        await drop_svc._open_now(s, await s.get(Drop, d.id))
        await s.commit()
        n = await s.scalar(
            select(func.count(ApprovalItem.id)).where(ApprovalItem.action == "catalog.send_restock_reminders")
        )
    assert n == 1


# ---- desk ------------------------------------------------------------------------------------------------------


async def test_stock_for_drop_only_product_switches_to_both(owner_client: httpx.AsyncClient) -> None:
    p = await make_product(name="Hộp cơm", mode=SaleMode.DROP)
    r = await owner_client.post("/api/desk/orders/inventory", json={"product_id": str(p.id), "on_hand": 4})
    assert r.status_code == 201
    assert "Cả hai" in (r.json()["notice"] or "")
    prod = (await owner_client.get(f"/api/desk/catalog/products/{p.id}")).json()
    assert prod["sale_mode"] == "both" and prod["stock_on_hand"] == 4 and prod["stock_available"] == 4
    async with SessionLocal() as s:
        assert await s.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "catalog.sale_mode_auto")) == 1
    # món đã «Cả hai»: điều chỉnh tiếp không báo nữa
    r = await owner_client.post(
        f"/api/desk/orders/inventory/{r.json()['inventory_item_id']}/adjust",
        json={"mode": "delta", "quantity": 1, "kind": "received", "reason": "Nhập thêm"},
    )
    assert r.json()["notice"] is None


async def test_desk_preorder_settings_and_permissions(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient, helper_client: httpx.AsyncClient
) -> None:
    p = await make_product(mode=SaleMode.IN_STOCK)
    url = f"/api/desk/catalog/products/{p.id}"
    assert (await client.patch(url, json={"preorder_enabled": True})).status_code == 401
    assert (await owner_client.patch(url, json={"preorder_lead_days": 0})).status_code == 422
    r = await owner_client.patch(url, json={"preorder_enabled": True, "preorder_lead_days": 7})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["preorder_enabled"] and body["preorder_lead_days"] == 7 and body["preorder_default_lead_days"] == 14
    r = await helper_client.patch(url, json={"preorder_lead_days": None})  # về số ngày chung
    assert r.status_code == 200 and r.json()["preorder_lead_days"] is None
    c = await card(client, p)
    assert c["availability"] == "preorder" and c["preorder_lead_days"] == 14
    o = await place(client, pre(p, 1))
    prod = (await owner_client.get(url)).json()
    assert prod["preorder_waiting"] == 1 and o["status"] == "pending_payment"
    # đơn chị tạo ở desk cũng đặt trước được (API đặt đơn dùng chung resolve_lines)
    r = await owner_client.post(
        "/api/desk/orders",
        json={"items": [{"product_id": str(p.id), "quantity": 1, "preorder": True}], "name": "Khách quen",
              "phone": "0900000103", "payment_method": "cod", "address_line": "1 Ngõ Mẫu", "province": "Hà Nội"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["status"] == OrderStatus.AWAITING_STOCK.value
