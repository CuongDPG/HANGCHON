"""orders nghe sự kiện của module khác (ARCHITECTURE mục 10). Mọi người nghe chạy lặp lại không sinh trùng."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import events
from app.modules.orders import customers, drafts, drops


@events.on("drop.closed")
async def _drop_closed(db: AsyncSession, payload: dict[str, Any]) -> None:
    """g3: hết đợt → chốt danh sách đơn của đợt (bên supply tự đọc order_items để cộng số lượng)."""
    await drops.on_drop_closed(db, uuid.UUID(str(payload["drop_id"])))


@events.on("inbound.arrived")
async def _inbound_arrived(db: AsyncSession, payload: dict[str, Any]) -> None:
    """g3/g8: lô hàng về → đơn của đợt chuyển sang chờ giao (khi mọi lô của đợt đã về)."""
    await drops.on_inbound_arrived(db, uuid.UUID(str(payload["inbound_shipment_id"])))


@events.on("message.received")
async def _message_received(db: AsyncSession, payload: dict[str, Any]) -> None:
    """h4: người lạ nhắn → có hồ sơ khách ngay; g6: AI nhận ra ý định mua → đơn nháp chờ chị chốt."""
    await customers.ensure_from_message(db, uuid.UUID(str(payload["thread_id"])), uuid.UUID(str(payload["message_id"])))
    await drafts.on_message(db, uuid.UUID(str(payload["thread_id"])), uuid.UUID(str(payload["message_id"])))


@events.on("customer.contact_submitted")
async def _contact_submitted(db: AsyncSession, payload: dict[str, Any]) -> None:
    """h4: khách tự để lại liên hệ (sổ người dùng thử «Mời thử cùng») → khớp hoặc tạo hồ sơ khách."""
    await customers.ensure_from_contact(db, payload)


@events.on("product.sale_stop_requested")
async def _sale_stop(db: AsyncSession, payload: dict[str, Any]) -> None:
    """g9: chị ngừng bán một món → ngừng bán trên TikTok Shop / Shopee (sàn chưa có lệnh thì đặt tồn về 0)."""
    from app.modules.orders import delist

    await delist.on_stop(db, payload)


@events.on("product.sale_resume_requested")
async def _sale_resume(db: AsyncSession, payload: dict[str, Any]) -> None:
    """g9: chị mở bán lại → mở bán lại trên sàn và đẩy lại tồn."""
    from app.modules.orders import delist

    await delist.on_resume(db, payload)


@events.on("inventory.restocked")
async def _restocked(db: AsyncSession, payload: dict[str, Any]) -> None:
    """Bán liên tục: món giữ sẵn có thêm hàng → dành cho đơn đặt trước cũ nhất trước (FIFO), đơn đủ hàng → chờ giao."""
    from app.modules.orders import preorders

    variant = uuid.UUID(str(payload["variant_id"])) if payload.get("variant_id") else None
    await preorders.allocate(db, {(uuid.UUID(str(payload["product_id"])), variant)})
