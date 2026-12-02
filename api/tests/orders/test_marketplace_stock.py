"""g9 bán liên tục: tồn đổi ở bất kỳ kênh nào → mỗi phút đẩy số còn bán được lên sàn đã nối (chỉ khi lệch, lỗi thì
thử lại, bỏ qua món chị đã ngừng bán trên sàn)."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.enums import Channel
from app.integrations.base import IntegrationError
from app.modules.catalog.models import Product, ProductStatus, SaleMode
from app.modules.orders import jobs, marketplace
from app.modules.orders.models import MarketplaceListing
from tests.orders.conftest import cart, make_inventory, make_product, place


def _mock_stock(ext: str) -> int:
    return marketplace.driver_for(Channel.SHOPEE).products[ext][1].stock


async def _listing() -> MarketplaceListing:
    async with SessionLocal() as s:
        return (await s.execute(select(MarketplaceListing))).scalar_one()


async def _push() -> int:
    return await jobs.push_marketplace_stock({"db": SessionLocal})


async def test_stock_change_on_other_channel_is_pushed_once(
    owner_client: httpx.AsyncClient, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await make_product(mode=SaleMode.IN_STOCK)
    await make_inventory(p, 6)
    r = await owner_client.post("/api/desk/orders/marketplaces/shopee/sync-products")
    assert r.status_code == 200 and r.json()["synced"] == 1
    li = await _listing()
    assert li.synced_stock == 6
    assert await _push() == 0  # không lệch → không gọi sàn

    await place(client, cart((p, 2, None)))  # khách đặt trên web (chưa trả, đang giữ tạm 2 cái)
    calls: list[int] = []
    driver = marketplace.driver_for(Channel.SHOPEE)
    original = driver.update_stock

    async def spy(mk: Channel, ext: str, stock: int) -> None:
        calls.append(stock)
        await original(mk, ext, stock)

    monkeypatch.setattr(driver, "update_stock", spy)
    assert await _push() == 1
    assert await _push() == 0  # chạy lặp không gọi lại
    assert calls == [4] and _mock_stock(li.external_id) == 4
    li = await _listing()
    assert li.synced_stock == 4 and li.status.value == "active" and li.error is None


async def test_failed_push_is_retried_and_stopped_or_unlisted_products(
    owner_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await make_product(mode=SaleMode.IN_STOCK)
    inv = await make_inventory(p, 5)
    await owner_client.post("/api/desk/orders/marketplaces/shopee/sync-products")
    li = await _listing()
    driver = marketplace.driver_for(Channel.SHOPEE)
    original = driver.update_stock

    async def broken(mk: Channel, ext: str, stock: int) -> None:
        raise IntegrationError("Sàn bận, thử lại sau")

    async with SessionLocal() as s:
        (await s.get(type(inv), inv.id)).on_hand = 3
        await s.commit()
    monkeypatch.setattr(driver, "update_stock", broken)
    assert await _push() == 0
    li = await _listing()
    assert li.synced_stock == 5 and "Sàn bận" in (li.error or "") and li.data.get("stock_error_at")

    monkeypatch.setattr(driver, "update_stock", original)
    assert await _push() == 1  # phút sau thử lại
    li = await _listing()
    assert li.synced_stock == 3 and li.error is None and "stock_error_at" not in li.data
    assert _mock_stock(li.external_id) == 3

    # chị ngừng bán trên sàn → không đẩy tồn (tránh mở bán ngầm)
    async with SessionLocal() as s:
        row = await s.get(MarketplaceListing, li.id)
        row.data = {**row.data, "stop": {"stop_id": "x", "outcome": "deactivated"}}
        (await s.get(type(inv), inv.id)).on_hand = 1
        await s.commit()
    assert await _push() == 0 and (await _listing()).synced_stock == 3

    # mở bán lại xong, món tạm ẩn trên web → sàn về 0
    async with SessionLocal() as s:
        row = await s.get(MarketplaceListing, li.id)
        row.data = {**row.data, "stop": {"stop_id": "x", "outcome": "deactivated", "restored_at": "2026-12-01"}}
        (await s.get(Product, p.id)).status = ProductStatus.PAUSED
        await s.commit()
    assert await _push() == 1
    li = await _listing()
    assert li.synced_stock == 0 and li.status.value == "inactive" and _mock_stock(li.external_id) == 0
