"""Nhập bù hàng giữ sẵn (g8, bán liên tục): đơn nhập bù soạn từ desk, form «Đặt thêm» điền sẵn, và đơn đặt trước đã trả
tiền tự gom vào đơn nhập bù nháp theo nhà cung cấp (nghe `order.preorder_paid`)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
from sqlalchemy import select, text

from app.core import events
from app.core.db import SessionLocal
from app.core.timeutil import now_utc
from app.modules.catalog.models import InventoryItem, Product, ProductStatus, ProductVariant, SaleMode
from app.modules.control.models import ApprovalItem, ApprovalStatus
from app.modules.orders.models import Order, OrderItem, OrderStatus
from app.modules.sourcing.models import CandidateStage
from app.modules.supply import restock
from app.modules.supply.models import PurchaseOrder
from tests.selection.helpers import make_candidate

S = "/api/desk/supply"


async def _supplier(c: httpx.AsyncClient, name: str = "Xưởng ví dụ") -> dict:
    r = await c.post(f"{S}/suppliers", json={"name": name, "kind": "factory", "country": "CN", "language": "zh"})
    assert r.status_code == 201, r.text
    return r.json()


async def _product(supplier_id: str | None = None, *, name: str = "Hộp cơm giữ nhiệt", on_hand: int | None = 1,
                   variants: tuple[str, ...] = ()) -> Product:  # fmt: skip
    cand = await make_candidate(
        name, supplier_id=uuid.UUID(supplier_id) if supplier_id else None, stage=CandidateStage.SELECTED,
        price_amount=Decimal("25"),
    )  # fmt: skip
    async with SessionLocal() as s:
        p = Product(candidate_id=cand.id, slug=f"sp-{uuid.uuid4().hex[:8]}", name=name, price_vnd=250_000,
                    status=ProductStatus.PUBLISHED, sale_mode=SaleMode.IN_STOCK, landed_cost_vnd=120_000)  # fmt: skip
        s.add(p)
        await s.flush()
        for i, v in enumerate(variants):
            s.add(ProductVariant(product_id=p.id, name=v, position=i, options={"Màu": v}))
        if on_hand is not None:
            s.add(InventoryItem(product_id=p.id, on_hand=on_hand, low_stock_threshold=2))
        await s.commit()
        await s.refresh(p, ["variants"])
        return p


async def _approve(c: httpx.AsyncClient, item_id: str) -> None:
    r = await c.post(f"/api/desk/control/approvals/{item_id}/approve", json={})
    assert r.status_code == 200, r.text


async def _items(action: str) -> list[ApprovalItem]:
    async with SessionLocal() as s:
        return list((await s.execute(select(ApprovalItem).where(ApprovalItem.action == action))).scalars())


# ---- đơn nhập bù soạn từ desk ----------------------------------------------------------------------------------------


async def test_restock_order_from_desk_goes_through_approval_and_adds_stock(owner_client: httpx.AsyncClient) -> None:
    sup = await _supplier(owner_client)
    p = await _product(sup["id"], on_hand=1)

    opts = (await owner_client.get(f"{S}/restock/options")).json()
    row = next(o for o in opts if o["product_id"] == str(p.id))
    assert row["available"] == 1 and row["low"] is True and opts[0]["low"] is True  # món sắp hết lên đầu

    sug = (await owner_client.get(f"{S}/restock/suggestion", params={"product_id": str(p.id)})).json()
    assert sug["supplier_id"] == sup["id"] and sug["supplier_basis"] == "Theo hồ sơ món"
    assert Decimal(sug["unit_price_amount"]) == 25 and sug["currency"] == "CNY"
    assert sug["suggested_qty"] == 3  # đủ gấp đôi ngưỡng (4) trừ phần còn bán được (1)
    assert sug["description"] == "X型晾衣架" and sug["last_po_code"] is None

    body = {"kind": "restock", "supplier_id": sup["id"], "currency": "CNY",
            "lines": [{"product_id": str(p.id), "description": sug["description"], "quantity": 10,
                       "unit_price_amount": "25"}]}  # fmt: skip
    r = await owner_client.post(f"{S}/purchase-orders", json=body)
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["kind"] == "restock" and po["status"] == "pending_approval" and po["code"].startswith("BS-")
    assert po["lines"][0]["unit_cost_vnd"] == 120_000  # giá vốn chụp của món (chưa có bảng giá vốn)
    item = next(i for i in await _items("supply.place_order") if str(i.ref_id) == po["id"])
    assert item.title.startswith("Duyệt nhập bù") and item.status == ApprovalStatus.PENDING

    await _approve(owner_client, str(item.id))
    sent = (await owner_client.post(f"{S}/purchase-orders/{po['id']}/status", json={"to": "sent"})).json()
    ship_id = sent["inbound"][0]["id"]
    r = await owner_client.post(f"{S}/inbound/{ship_id}/milestones", json={"status": "delivered"})
    assert r.status_code == 200
    async with SessionLocal() as s:
        inv = await s.scalar(select(InventoryItem).where(InventoryItem.product_id == p.id))
        assert inv.on_hand == 11 and inv.unit_cost_vnd == 120_000

    # lần sau: NCC và giá gợi ý theo đơn nhập vừa rồi
    again = (await owner_client.get(f"{S}/restock/suggestion", params={"product_id": str(p.id)})).json()
    assert again["last_po_code"] == po["code"] and again["supplier_basis"] == f"Theo đơn nhập {po['code']}"
    assert again["suggested_qty"] == 1  # còn 11 ≥ mục tiêu → tối thiểu 1


async def test_restock_order_with_variant_and_validation(
    owner_client: httpx.AsyncClient, helper_client, client
) -> None:
    sup = await _supplier(owner_client)
    p = await _product(sup["id"], variants=("Xám", "Kem"), on_hand=None)
    other = await _product(sup["id"], name="Khay đá", variants=("Nhỏ",), on_hand=None)
    opts = [o for o in (await owner_client.get(f"{S}/restock/options")).json() if o["product_id"] == str(p.id)]
    assert sorted(o["name"] for o in opts) == ["Hộp cơm giữ nhiệt · Kem", "Hộp cơm giữ nhiệt · Xám"]
    assert all(o["available"] is None and not o["low"] for o in opts)
    grey = next(v for v in p.variants if v.name == "Xám")
    sug = (
        await helper_client.get(f"{S}/restock/suggestion", params={"product_id": str(p.id), "variant_id": str(grey.id)})
    ).json()
    assert sug["name"] == "Hộp cơm giữ nhiệt · Xám" and sug["description"].endswith("· Xám")

    line = {"product_id": str(p.id), "variant_id": str(grey.id), "description": "x", "quantity": 2,
            "unit_price_amount": "25"}  # fmt: skip
    ok = await helper_client.post(f"{S}/purchase-orders", json={"kind": "restock", "lines": [line]})
    assert ok.status_code == 201 and ok.json()["lines"][0]["variant_id"] == str(grey.id)

    no_product = {**line, "product_id": None, "variant_id": None}
    r = await owner_client.post(f"{S}/purchase-orders", json={"kind": "restock", "lines": [no_product]})
    assert r.status_code == 400 and r.json()["code"] == "restock_no_product"
    wrong = {**line, "variant_id": str(other.variants[0].id)}
    r = await owner_client.post(f"{S}/purchase-orders", json={"kind": "restock", "lines": [wrong]})
    assert r.status_code == 400 and r.json()["code"] == "restock_bad_variant"
    r = await owner_client.get(f"{S}/restock/suggestion", params={"product_id": str(uuid.uuid4())})
    assert r.status_code == 404
    assert (await client.get(f"{S}/restock/options")).status_code == 401
    assert (await client.post(f"{S}/purchase-orders", json={"kind": "restock", "lines": [line]})).status_code == 401


# ---- đặt trước → đơn nhập bù nháp ----------------------------------------------------------------------------------


async def _preorder(p: Product, qty: int, *, paid: bool = True, extra_stock: Product | None = None) -> uuid.UUID:
    """Đơn có dòng đặt trước (lát cắt website thêm `FulfillmentSource.PREORDER`; ở đây ghi thẳng chuỗi «preorder»)."""
    async with SessionLocal() as s:
        o = Order(code=f"HC-P{uuid.uuid4().hex[:5]}", status=OrderStatus.CONFIRMED, recipient_name="Khách ví dụ",
                  recipient_phone="0900000000", placed_at=now_utc(), paid_at=now_utc() if paid else None)  # fmt: skip
        s.add(o)
        await s.flush()
        it = OrderItem(order_id=o.id, product_id=p.id, name=p.name, quantity=qty, unit_price_vnd=250_000,
                       line_total_vnd=250_000 * qty)  # fmt: skip
        s.add(it)
        if extra_stock is not None:
            s.add(OrderItem(order_id=o.id, product_id=extra_stock.id, name=extra_stock.name, quantity=1, position=1))
        await s.flush()
        await s.execute(text("UPDATE order_items SET fulfillment_source = 'preorder' WHERE id = :id"), {"id": it.id})
        await s.commit()
        return o.id


async def _emit(order_id: uuid.UUID) -> None:
    async with SessionLocal() as s:
        await events.emit("order.preorder_paid", {"order_id": str(order_id)}, db=s)
        await s.commit()


async def _gathered(po: PurchaseOrder) -> list[str]:
    async with SessionLocal() as s:
        return (await restock.preorder_order_ids(s, [po.id])).get(po.id, [])


async def _restock_pos() -> list[PurchaseOrder]:
    async with SessionLocal() as s:
        return list((await s.execute(select(PurchaseOrder).order_by(PurchaseOrder.created_at))).scalars())


async def test_preorder_paid_gathers_into_one_draft_per_supplier_ask(owner_client: httpx.AsyncClient) -> None:
    a = await _supplier(owner_client, "Xưởng A (ví dụ)")
    b = await _supplier(owner_client, "Shop B (ví dụ)")
    p1 = await _product(a["id"], name="Hộp cơm")
    p2 = await _product(b["id"], name="Khăn bếp")
    stock_only = await _product(a["id"], name="Giá phơi")

    o1 = await _preorder(p1, 2, extra_stock=stock_only)
    for _ in range(2):  # sự kiện tới lặp → không gom trùng
        await _emit(o1)
    pos = await _restock_pos()
    assert len(pos) == 1
    po = pos[0]
    assert po.kind.value == "restock" and po.status.value == "draft" and po.supplier_id == uuid.UUID(a["id"])
    assert [(ln.product_id, ln.quantity) for ln in po.lines] == [(p1.id, 2)]  # dòng giữ sẵn không bị gom
    assert await _gathered(po) == [str(o1)] and po.ai_generated and po.message_draft
    items = await _items("supply.preorder_restock")
    assert len(items) == 1 and items[0].status == ApprovalStatus.PENDING
    assert not await _items("supply.place_order")  # chưa vào hàng chờ đặt hàng: chị duyệt một lần ở việc gom

    o2 = await _preorder(p1, 3)
    o3 = await _preorder(p2, 1)
    await _emit(o2)
    await _emit(o3)
    pos = await _restock_pos()
    assert len(pos) == 2
    by = {str(x.supplier_id): x for x in pos}
    assert [ln.quantity for ln in by[a["id"]].lines] == [5] and await _gathered(by[a["id"]]) == [str(o1), str(o2)]
    assert [ln.quantity for ln in by[b["id"]].lines] == [1]
    items = await _items("supply.preorder_restock")
    assert len(items) == 2  # cùng đơn nhập → cập nhật việc đang chờ, không thêm việc mới
    item_a = next(i for i in items if i.ref_id == by[a["id"]].id)
    assert "2 đơn đặt trước" in (item_a.summary or "")

    await _approve(owner_client, str(item_a.id))
    got = (await owner_client.get(f"{S}/purchase-orders/{by[a['id']].id}")).json()
    assert got["status"] == "approved" and got["source_order_ids"] == [str(o1), str(o2)]

    o4 = await _preorder(p1, 1)  # đơn nhập cũ đã duyệt → đơn nhập mới
    await _emit(o4)
    assert len(await _restock_pos()) == 3


async def test_preorder_auto_only_submits_to_locked_order_queue(owner_client: httpx.AsyncClient) -> None:
    r = await owner_client.patch("/api/desk/control/autonomy/supply.preorder_restock", json={"level": "auto"})
    assert r.status_code == 200, r.text
    a = await _supplier(owner_client)
    p = await _product(a["id"])
    await _emit(await _preorder(p, 2))
    (po,) = await _restock_pos()
    assert po.status.value == "pending_approval"  # đặt hàng vẫn chờ chị (supply.place_order khoá «luôn hỏi»)
    assert not await _items("supply.preorder_restock")
    (locked,) = await _items("supply.place_order")
    assert locked.ref_id == po.id and locked.status == ApprovalStatus.PENDING
    await _emit(await _preorder(p, 1))  # đơn đang chờ duyệt đặt hàng vẫn gom tiếp
    (po,) = await _restock_pos()
    assert po.lines[0].quantity == 3 and len(await _items("supply.place_order")) == 1


async def test_preorder_returned_unpaid_and_cancelled(owner_client: httpx.AsyncClient, helper_client) -> None:
    a = await _supplier(owner_client)
    p = await _product(a["id"])
    await _emit(await _preorder(p, 1, paid=False))  # chưa trả tiền → không gom
    await _emit(uuid.uuid4())  # đơn không tồn tại → bỏ qua
    assert not await _restock_pos()

    await _emit(await _preorder(p, 2))
    (item,) = await _items("supply.preorder_restock")
    r = await helper_client.post(f"/api/desk/control/approvals/{item.id}/approve", json={})
    assert r.status_code == 403  # chỉ chị duyệt
    r = await owner_client.post(f"/api/desk/control/approvals/{item.id}/return", json={"note": "Đợi thêm vài đơn"})
    assert r.status_code == 200
    (po,) = await _restock_pos()
    assert po.status.value == "draft" and "Đợi thêm vài đơn" in (po.notes or "")

    r = await owner_client.post(f"{S}/purchase-orders/{po.id}/status", json={"to": "cancelled"})
    assert r.status_code == 200
    await _emit(await _preorder(p, 1))  # đơn nhập cũ đã huỷ → mở đơn nhập mới
    pos = await _restock_pos()
    assert [x.status.value for x in pos] == ["cancelled", "draft"]


async def test_submitting_preorder_draft_supersedes_gather_item(owner_client: httpx.AsyncClient) -> None:
    a = await _supplier(owner_client)
    p = await _product(a["id"])
    await _emit(await _preorder(p, 2))
    (po,) = await _restock_pos()
    r = await owner_client.post(f"{S}/purchase-orders/{po.id}/submit")  # chị bấm «Gửi chị duyệt» ở màn đơn
    assert r.status_code == 200 and r.json()["status"] == "pending_approval"
    (gather,) = await _items("supply.preorder_restock")
    assert gather.status == ApprovalStatus.CANCELLED
    (locked,) = await _items("supply.place_order")
    assert locked.status == ApprovalStatus.PENDING


async def test_website_preorder_paid_drafts_restock_end_to_end(
    client: httpx.AsyncClient, owner_client: httpx.AsyncClient
) -> None:
    """Nối hai đầu: khách đặt trước trên website, chuyển khoản → đơn nhập bù nháp theo NCC chờ chị duyệt."""
    from tests.orders.conftest import place, send_transfer

    a = await _supplier(owner_client)
    p = await _product(a["id"], name="Giá phơi gấp", on_hand=0)
    async with SessionLocal() as s:
        row = await s.get(Product, p.id)
        assert row is not None
        row.preorder_enabled, row.preorder_lead_days = True, 12
        await s.commit()
    o = await place(client, [{"product_id": str(p.id), "quantity": 2, "preorder": True}])
    r = await send_transfer(client, o["payment"]["amount_due_vnd"], o["payment"]["transfer_content"])
    assert r.status_code == 200, r.text
    pos = await _restock_pos()
    assert len(pos) == 1 and pos[0].supplier_id == uuid.UUID(a["id"])
    assert [(ln.product_id, ln.quantity) for ln in pos[0].lines] == [(p.id, 2)]
    assert len(await _items("supply.preorder_restock")) == 1
