"""Bán liên tục: hồ sơ cho AI viết bài kèm tình trạng hàng (có sẵn / đặt trước / theo đợt / tạm hết) để lời mời đặt
đúng; bài mặc định không còn giả định «giữ suất» cho món không bán theo đợt."""

from __future__ import annotations

from datetime import timedelta

from app.core.db import SessionLocal
from app.core.timeutil import now_utc
from app.modules.catalog.models import Drop, DropItem, DropStatus, InventoryItem, Product, SaleMode
from app.modules.content import facts, fakes
from tests.content.conftest import make_product


async def _facts(p: Product):
    async with SessionLocal() as s:
        prod = await s.get(Product, p.id)
        await s.refresh(prod, ["images"])
        return await facts.product_facts_full(s, prod)


async def _reload(p: Product) -> Product:
    async with SessionLocal() as s:
        row = await s.get(Product, p.id)
        assert row is not None
        return row


async def test_in_stock_preorder_drop_and_sold_out() -> None:
    stocked = await make_product(name="Kệ úp bát", sale_mode=SaleMode.IN_STOCK)
    empty = await make_product(name="Giá phơi", sale_mode=SaleMode.IN_STOCK)
    in_drop = await make_product(name="Khăn tắm", sale_mode=SaleMode.DROP)
    no_drop = await make_product(name="Hộp gia vị", sale_mode=SaleMode.DROP)
    async with SessionLocal() as s:
        s.add(InventoryItem(product_id=stocked.id, on_hand=6, reserved=2))
        s.add(InventoryItem(product_id=empty.id, on_hand=1, reserved=1))
        d = Drop(
            code="DOT-9", slug="dot-9", title="Đợt 9", status=DropStatus.OPEN, closes_at=now_utc() + timedelta(days=2)
        )
        s.add(d)
        await s.flush()
        s.add(DropItem(drop_id=d.id, product_id=in_drop.id, price_vnd=200_000))
        await s.commit()

    pf = await _facts(stocked)
    assert pf.stock_status == "in_stock" and pf.availability == "Có sẵn 4 cái, đặt là gửi ngay"
    fb = fakes._facebook(pf, [], None)
    assert "Hàng có sẵn, đặt là mình gửi ngay." in fb.body
    zalo = fakes._zalo(pf)
    assert "giữ suất" not in zalo.body and "có sẵn" in zalo.body

    pf = await _facts(empty)
    assert pf.stock_status == "sold_out" and "giữ suất" not in fakes._zalo(pf).body
    pf = await _facts(in_drop)
    assert pf.stock_status == "drop" and pf.availability.startswith("Bán theo đợt «Đợt 9», nhận đặt tới")
    assert "giữ suất" in fakes._zalo(pf).body
    assert (await _facts(no_drop)).availability == "Bán theo đợt (chưa mở đợt)"

    async with SessionLocal() as s:
        for x in (empty, stocked):
            row = await s.get(Product, x.id)
            assert row is not None
            row.preorder_enabled, row.preorder_lead_days = True, 10
        await s.commit()
    empty, stocked = await _reload(empty), await _reload(stocked)
    pf = await _facts(empty)
    assert pf.stock_status == "preorder" and pf.availability == "Nhận đặt trước, giao khoảng 10 ngày"
    assert "Nhận đặt trước, giao khoảng 10 ngày, bạn nhắn mình để đặt nhé." in fakes._facebook(pf, [], None).body
    assert (await _facts(stocked)).stock_status == "in_stock"  # còn hàng sẵn thì ưu tiên «có sẵn»
