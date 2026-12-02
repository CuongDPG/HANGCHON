"""«Báo mình khi có hàng» ở trang sản phẩm (bán liên tục): món hết hàng, không đặt trước, không đợt mở → khách để lại
SĐT/Zalo. Món có lại (tồn khách thấy > 0, hoặc mở đợt có món) → việc «nhắn khách» qua control (mặc định chờ chị
duyệt, như «Nhắc mình» của đợt); mỗi người nhận đúng một tin."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import control
from app.core.config import settings
from app.core.enums import Channel
from app.core.errors import BadRequest
from app.core.timeutil import now_utc
from app.integrations import notify as notify_api
from app.integrations.notify import OutboundNotification
from app.modules.catalog.models import (
    Drop,
    DropItem,
    DropStatus,
    Product,
    ProductStatus,
    RestockReminder,
    SaleMode,
)
from app.modules.catalog.textutil import hash_key, normalize_contact

ACTION = "catalog.send_restock_reminders"


async def add_reminder(db: AsyncSession, product: Product, contact: str) -> bool:
    norm = normalize_contact(contact)
    if len(norm) < 6:
        raise BadRequest("Bạn để lại số điện thoại hoặc Zalo giúp mình.")
    stmt = (
        pg_insert(RestockReminder)
        .values(
            id=uuid.uuid4(), product_id=product.id, contact=norm, contact_key=hash_key("restock-remind", norm),
            channel="zalo",
        )
        .on_conflict_do_nothing(constraint="uq_restock_reminders_contact")
        .returning(RestockReminder.id)
    )  # fmt: skip
    return (await db.execute(stmt)).scalar_one_or_none() is not None


async def _pending(db: AsyncSession, product_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).where(RestockReminder.product_id == product_id, RestockReminder.notified_at.is_(None))
        )
        or 0
    )


async def _in_open_drop(db: AsyncSession, product_id: uuid.UUID) -> bool:
    return bool(
        await db.scalar(
            select(func.count())
            .select_from(DropItem)
            .join(Drop, Drop.id == DropItem.drop_id)
            .where(DropItem.product_id == product_id, Drop.status == DropStatus.OPEN)
        )
    )


def message(p: Product) -> str:
    return (
        f"Hàng Chọn: «{p.name}» đã có lại. Bạn xem và đặt ở đây nhé: "
        f"{settings.web_base_url.rstrip('/')}/san-pham/{p.slug}"
    )


async def check(db: AsyncSession, product_ids: set[uuid.UUID]) -> int:
    """Món có người chờ mà nay đặt được (còn hàng hoặc đang mở đợt) → đề xuất nhắn họ. Trả số việc đã tạo/cập nhật."""
    from app.modules.catalog.inventory import available_stock

    n = 0
    for pid in sorted(product_ids, key=str):
        waiting = await _pending(db, pid)
        if not waiting:
            continue
        p = await db.get(Product, pid)
        if p is None or p.status != ProductStatus.PUBLISHED:
            continue
        stock = sum((await available_stock(db, [pid])).values()) if p.sale_mode != SaleMode.DROP else 0
        if stock <= 0 and not await _in_open_drop(db, pid):
            continue
        await control.propose(
            ACTION, f"Báo {waiting} khách đang chờ: «{p.name}» đã có lại", {"product_id": str(pid)},
            {"count": waiting, "text": message(p), "stock": stock},
            db=db, ref_type="products", ref_id=pid, dedupe_key=f"restock-remind:{pid}", ai_generated=False,
        )  # fmt: skip
        n += 1
    return n


async def send(db: AsyncSession, product: Product) -> int:
    rows = list(
        (
            await db.execute(
                select(RestockReminder).where(
                    RestockReminder.product_id == product.id, RestockReminder.notified_at.is_(None)
                )
            )
        ).scalars()
    )
    sent = 0
    text = message(product)
    for r in rows:
        res = await notify_api.send(
            OutboundNotification(
                channel=Channel.ZALO_OA, to=r.contact, text=text, kind="restock_reminder",
                data={"phone": r.contact, "noi_dung": text, "san_pham": product.name},
            )
        )  # fmt: skip
        if res.status != "failed":
            r.notified_at = now_utc()
            sent += 1
    await db.flush()
    return sent
