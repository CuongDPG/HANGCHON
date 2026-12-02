"""g6 + bán liên tục: AI rút đơn từ chat biết số còn bán được và món nào nhận đặt trước; không soạn món đã hết mà không
đặt trước được, ghi rõ để chị báo khách."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.catalog.models import Product, SaleMode
from app.modules.control.models import ApprovalItem
from app.modules.orders import drafts
from app.modules.orders.models import Order
from tests.orders.conftest import make_drop, make_inventory, make_product
from tests.orders.test_drafts_returns_marketplace import _emit_message, _message


async def test_catalog_for_ai_carries_availability() -> None:
    in_stock = await make_product(name="Kệ úp bát", mode=SaleMode.IN_STOCK)
    await make_inventory(in_stock, 3)
    no_row = await make_product(name="Giá phơi", mode=SaleMode.IN_STOCK)
    in_drop = await make_product(name="Khăn tắm")
    unlimited = await make_product(name="Hộp gia vị")
    await make_drop([(in_drop, 200_000, 10), (unlimited, 90_000, None)])
    async with SessionLocal() as s:
        cat = {c.name: c for c in await drafts.catalog_for_ai(s)}
    assert cat["Kệ úp bát"].available == 3 and not cat["Kệ úp bát"].preorder
    assert cat["Giá phơi"].available == 0 and cat["Khăn tắm"].available == 10
    assert cat["Hộp gia vị"].available is None and cat["Hộp gia vị"].drop_code
    assert no_row.id and str(no_row.id) == cat["Giá phơi"].product_id


async def test_sold_out_item_is_not_drafted_and_owner_is_told() -> None:
    p = await make_product(name="Kệ úp bát inox", mode=SaleMode.IN_STOCK)
    await make_inventory(p, 0)
    thread, m = await _message("chốt cho mình 2 cái kệ úp bát inox")
    await _emit_message(thread, m)
    async with SessionLocal() as s:
        draft = (await s.execute(select(Order))).scalar_one()
        assert draft.items == [] and draft.raw["ai_unavailable"] == ["Kệ úp bát inox"]
        item = (await s.execute(select(ApprovalItem))).scalar_one()
        assert item.preview["missing"][0] == "«Kệ úp bát inox» đã hết, chưa nhận đặt trước — báo khách"
        assert "đã hết" in (item.summary or "") and "đã hết" in (draft.internal_note or "")


async def test_sold_out_preorder_item_is_drafted(monkeypatch: pytest.MonkeyPatch) -> None:
    # cột của lát cắt website (preorder_enabled, preorder_lead_days): giả lập bằng thuộc tính lớp
    monkeypatch.setattr(Product, "preorder_enabled", True, raising=False)
    monkeypatch.setattr(Product, "preorder_lead_days", 12, raising=False)
    p = await make_product(name="Nồi chiên mini", mode=SaleMode.DROP)
    async with SessionLocal() as s:
        entry = next(c for c in await drafts.catalog_for_ai(s) if c.product_id == str(p.id))
    assert entry.available == 0 and entry.preorder and entry.preorder_lead_days == 12
    thread, m = await _message("lấy cho mình 1 cái nồi chiên mini")
    await _emit_message(thread, m)
    async with SessionLocal() as s:
        draft = (await s.execute(select(Order))).scalar_one()
        assert [(i.product_id, i.quantity) for i in draft.items] == [(p.id, 1)]
        assert draft.raw["ai_unavailable"] == []
        assert draft.items[0].fulfillment_source.value == drafts._PREORDER.value
