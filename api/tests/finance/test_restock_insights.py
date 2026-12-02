"""Bán liên tục trong báo cáo tuần: giá vốn món giữ sẵn lấy theo tồn (giá nhập lô thật), và AI gợi ý nhập bù món giữ
sẵn bán được mà sắp hết."""

from __future__ import annotations

import uuid

import httpx

from app.core.db import SessionLocal
from app.modules.catalog.models import InventoryItem, Product, SaleMode
from app.modules.orders.models import FulfillmentSource
from tests.finance.factory import make_order, pay


async def test_stock_cost_and_restock_hint(owner_client: httpx.AsyncClient) -> None:
    async with SessionLocal() as db:
        p = Product(slug=f"sp-{uuid.uuid4().hex[:6]}", name="Kệ úp bát", price_vnd=300_000, sale_mode=SaleMode.IN_STOCK)
        db.add(p)
        await db.flush()
        db.add(InventoryItem(product_id=p.id, on_hand=3, unit_cost_vnd=100_000))
        o = await make_order(db, items=[("Kệ úp bát", 2, 300_000, 160_000)], shipping=0, product_id=p.id)
        o.items[0].fulfillment_source = FulfillmentSource.STOCK
        await db.flush()
        await pay(db, o)
        await db.commit()

    rep = (await owner_client.post("/api/desk/finance/reports/generate", json={})).json()
    assert rep["cogs_vnd"] == 200_000  # 2 × 100.000 của tồn, không phải 160.000 chụp lúc đặt giá
    assert any("«Kệ úp bát» bán 2 cái trong tuần, còn 1 cái giữ sẵn" in h for h in rep["highlights"])
    assert any("Đặt thêm" in h for h in rep["highlights"])
