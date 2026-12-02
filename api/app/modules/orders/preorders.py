"""Đặt trước (bán liên tục): món giữ sẵn đang hết, không có đợt mở → khách vẫn đặt, trả trước, chờ hàng về.

- Dòng đặt trước có `fulfillment_source = PREORDER`. Đơn đã xác nhận (đã trả / COD chị tạo) → «chờ hàng về» với ngày
  giao dự kiến = ngày trả + N ngày (`products.preorder_lead_days`, trống thì cài đặt `orders.preorder_default_lead_days`).
- Phần đặt trước chưa có hàng («đang chờ») được trừ khỏi tồn bán ngay, nên hàng nhập về không bị khách mới mua mất.
- Hàng về (catalog phát `inventory.restocked`), đơn huỷ trả tồn, hoặc đơn đặt trước vừa trả mà kho đang có: dành tồn
  cho đơn đặt trước **cũ nhất trước** (FIFO theo lúc xác nhận, nguyên dòng; dòng cũ nhất chưa đủ thì dừng, không nhảy cóc).
  Dòng được dành hàng đổi sang `STOCK` (từ đó tính như món giữ sẵn: catalog ghi `reserved`, rời kho thì trừ `on_hand`)
  rồi phát `order.preorder_allocated` để catalog tính lại phần đang giữ. Đơn đủ hàng → chờ giao + báo khách.
- Trần mỗi dòng `PREORDER_MAX_QTY` cái (đặt trước là hứa giao: tránh một khách giữ cả lô sắp về)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import control
from app.core import events
from app.core.timeutil import to_local
from app.modules.catalog.models import Product
from app.modules.orders.models import PRE_SHIP_STATUSES, FulfillmentSource, Order, OrderItem, OrderStatus

PREORDER_MAX_QTY = 10
ALLOCATABLE = (OrderStatus.CONFIRMED, OrderStatus.AWAITING_STOCK)

Key = tuple[uuid.UUID, uuid.UUID | None]


async def default_lead_days(db: AsyncSession) -> int:
    v = await control.get_setting(db, "orders.preorder_default_lead_days")
    try:
        return max(1, int(v)) if v is not None else 14
    except (TypeError, ValueError):
        return 14


async def lead_days(db: AsyncSession, product: Product) -> int:
    return product.preorder_lead_days or await default_lead_days(db)


def has_preorder(order: Order) -> bool:
    return any(i.fulfillment_source == FulfillmentSource.PREORDER for i in order.items)


def eta_of(order: Order) -> date | None:
    """Ngày giao dự kiến của đơn đặt trước: đã trả thì chốt ở `raw.preorder_eta`, chưa trả thì ước từ lúc đặt."""
    raw = order.raw or {}
    if raw.get("preorder_eta"):
        try:
            return date.fromisoformat(raw["preorder_eta"])
        except ValueError:
            return None
    days = raw.get("preorder_lead_days")
    if not days or not order.placed_at:
        return None
    return to_local(order.placed_at).date() + timedelta(days=int(days))


def fix_eta(order: Order, at: datetime) -> date | None:
    days = (order.raw or {}).get("preorder_lead_days")
    if not days:
        return None
    eta = to_local(at).date() + timedelta(days=int(days))
    order.raw = {**order.raw, "preorder_eta": eta.isoformat()}
    return eta


async def waiting_qty(
    db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None, exclude: uuid.UUID | None = None
) -> int:
    """Số cái khách đã đặt trước mà chưa được dành hàng (đơn còn sống, chưa rời kho; trả hay chưa đều tính)."""
    q = (
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.product_id == product_id,
            OrderItem.variant_id.is_(None) if variant_id is None else OrderItem.variant_id == variant_id,
            OrderItem.fulfillment_source == FulfillmentSource.PREORDER,
            Order.status.in_(PRE_SHIP_STATUSES),
        )
    )
    if exclude:
        q = q.where(Order.id != exclude)
    return int((await db.execute(q)).scalar_one())


async def waiting_for_product(db: AsyncSession, product_id: uuid.UUID) -> int:
    """Như `waiting_qty` nhưng cộng mọi phân loại của món."""
    q = (
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.product_id == product_id,
            OrderItem.fulfillment_source == FulfillmentSource.PREORDER,
            Order.status.in_(PRE_SHIP_STATUSES),
        )
    )
    return int((await db.execute(q)).scalar_one())


def keys_of(order: Order, source: FulfillmentSource = FulfillmentSource.PREORDER) -> set[Key]:
    return {(i.product_id, i.variant_id) for i in order.items if i.product_id and i.fulfillment_source == source}


async def allocate(db: AsyncSession, keys: set[Key]) -> list[Order]:
    """Dành tồn đang rảnh cho dòng đặt trước cũ nhất trước. Trả các đơn vừa đủ hàng. Gọi lặp không dành hai lần
    (dòng đã dành không còn là PREORDER)."""
    from app.modules.orders import notify, refs, service

    touched: dict[uuid.UUID, Order] = {}
    for product_id, variant_id in sorted(keys, key=str):
        inv = await refs.inventory_for(db, product_id, variant_id, lock=True)
        if inv is None:
            continue
        free = inv.on_hand - inv.reserved - await service.pending_stock_qty(db, product_id, variant_id)
        if free <= 0:
            continue
        rows = (
            await db.execute(
                select(OrderItem, Order)
                .join(Order, Order.id == OrderItem.order_id)
                .where(
                    OrderItem.product_id == product_id,
                    OrderItem.variant_id.is_(None) if variant_id is None else OrderItem.variant_id == variant_id,
                    OrderItem.fulfillment_source == FulfillmentSource.PREORDER,
                    Order.status.in_(ALLOCATABLE),
                )
                .order_by(Order.confirmed_at.asc().nulls_last(), Order.placed_at, OrderItem.position)
            )
        ).all()
        for line, order in rows:
            if line.quantity > free:
                break  # FIFO: đơn cũ nhất chưa đủ thì chờ tiếp, không nhường cho đơn sau
            line.fulfillment_source = FulfillmentSource.STOCK
            free -= line.quantity
            touched[order.id] = order
    await db.flush()
    ready: list[Order] = []
    for order in touched.values():
        await db.refresh(order, ["items"])
        service.add_event(db, order, "preorder_allocated", "Đã dành hàng cho đơn đặt trước", visible=False)
        await db.flush()
        await events.emit("order.preorder_allocated", {"order_id": str(order.id)}, db=db)
        if has_preorder(order) or order.status != OrderStatus.AWAITING_STOCK:
            continue
        if order.drop_id and not await service.drop_ready(db, order):
            continue
        service.set_status(db, order, OrderStatus.READY_TO_SHIP, "Hàng đặt trước đã về, mình đang chuẩn bị gói hàng")
        await db.flush()
        await notify.notify_order(db, order, "preorder_ready")
        ready.append(order)
    return ready
