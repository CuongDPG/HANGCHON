"""Suất trong đợt và tồn kho nhỏ (e3, g8) — catalog là bên duy nhất ghi `drop_items.slots_reserved` và `inventory_items`.

Một cách tính duy nhất, chung với orders (`app.modules.orders.models`):
  · đơn **đã trả** (`paid_at` có giá trị, đơn còn sống) → catalog ghi vào `slots_reserved` / `reserved`;
  · đơn **chưa trả** còn sống → orders tự cộng như «đang giữ tạm» khi kiểm còn suất/còn hàng.
Hai tập không giao nhau nên không có đơn nào bị đếm hai lần. Món giữ sẵn rời kho khi đơn được giao cho hãng
(`order.shipped`): `on_hand` giảm một lần cho mỗi đơn (ghi `inventory_movements`).
Dòng **đặt trước** (`PREORDER`) chưa có hàng không nằm trong `reserved`, nhưng tồn khách thấy trừ cả phần đó
(`available_stock`); tồn tăng (nhập hàng, chị điều chỉnh) → phát `inventory.restocked` để orders dành hàng cho đơn
đặt trước cũ nhất, rồi mới báo khách đã bấm «Báo mình khi có hàng».
Mọi hàm tính lại từ đơn hoặc kiểm vết đã ghi → chạy lặp lại không sai."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import control
from app.core import events
from app.modules.catalog import drops as drop_svc
from app.modules.catalog.models import (
    Drop,
    DropItem,
    DropStatus,
    InventoryItem,
    InventoryMovement,
    MovementReason,
    Product,
    SaleMode,
)
from app.modules.orders.models import PRE_SHIP_STATUSES, FulfillmentSource, Order, OrderItem


async def _inventory(db: AsyncSession, product_id: uuid.UUID, variant_id: uuid.UUID | None) -> InventoryItem | None:
    q = select(InventoryItem).where(
        InventoryItem.product_id == product_id,
        InventoryItem.variant_id.is_(None) if variant_id is None else InventoryItem.variant_id == variant_id,
    )
    return (await db.execute(q)).scalar_one_or_none()


Key = tuple[uuid.UUID, uuid.UUID | None]


async def available_stock(db: AsyncSession, product_ids: list[uuid.UUID]) -> dict[Key, int]:
    """Tồn khách thấy, theo (món, phân loại): `on_hand − reserved − giữ tạm của đơn chưa trả − đặt trước đang chờ`.
    Cùng cách tính với orders khi kiểm còn hàng (`service.resolve_lines`)."""
    if not product_ids:
        return {}
    held = (
        select(
            OrderItem.product_id, OrderItem.variant_id, func.sum(OrderItem.quantity).label("qty")
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.product_id.in_(product_ids),
            Order.status.in_(PRE_SHIP_STATUSES),
            (
                (OrderItem.fulfillment_source == FulfillmentSource.STOCK) & Order.paid_at.is_(None)
            ) | (OrderItem.fulfillment_source == FulfillmentSource.PREORDER),
        )
        .group_by(OrderItem.product_id, OrderItem.variant_id)
    )  # fmt: skip
    holds = {(r[0], r[1]): int(r[2] or 0) for r in (await db.execute(held)).all()}
    out: dict[Key, int] = {}
    for inv in (await db.execute(select(InventoryItem).where(InventoryItem.product_id.in_(product_ids)))).scalars():
        key = (inv.product_id, inv.variant_id)
        out[key] = max(0, inv.on_hand - inv.reserved - holds.get(key, 0))
    return out


async def restocked(db: AsyncSession, keys: set[Key]) -> None:
    """Tồn vừa tăng: món chỉ bán theo đợt mà có hàng sẵn → chuyển «Cả hai» (để bán được phần có sẵn); báo orders dành
    hàng cho đơn đặt trước (`inventory.restocked`); còn dư cho khách thì mời báo người đã bấm «Báo mình khi có hàng»."""
    from app.modules.catalog import restock

    for product_id, variant_id in sorted(keys, key=str):
        await switch_to_both(db, product_id)
        await events.emit(
            "inventory.restocked",
            {"product_id": str(product_id), "variant_id": str(variant_id) if variant_id else None},
            db=db,
        )
    await restock.check(db, {k[0] for k in keys})


async def switch_to_both(db: AsyncSession, product_id: uuid.UUID) -> bool:
    p = await db.get(Product, product_id)
    if p is None or p.sale_mode != SaleMode.DROP:
        return False
    p.sale_mode = SaleMode.BOTH
    await control.audit(
        db, "catalog.sale_mode_auto", entity_type="products", entity_id=p.id,
        summary=f"{p.name}: có hàng giữ sẵn → tự chuyển từ «Theo đợt» sang «Cả hai»",
        data={"from": SaleMode.DROP.value, "to": SaleMode.BOTH.value},
    )  # fmt: skip
    await db.flush()
    return True


async def recount_reserved(db: AsyncSession, keys: set[tuple[uuid.UUID, uuid.UUID | None]]) -> None:
    """`reserved` = món giữ sẵn của các đơn đã trả mà chưa rời kho."""
    for product_id, variant_id in keys:
        inv = await _inventory(db, product_id, variant_id)
        if inv is None:
            continue
        qty = await db.scalar(
            select(func.coalesce(func.sum(OrderItem.quantity), 0))
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                OrderItem.product_id == product_id,
                OrderItem.variant_id.is_(None) if variant_id is None else OrderItem.variant_id == variant_id,
                OrderItem.fulfillment_source == FulfillmentSource.STOCK,
                Order.paid_at.is_not(None),
                Order.status.in_(PRE_SHIP_STATUSES),
            )
        )
        inv.reserved = int(qty or 0)
    await db.flush()


async def _order_lines(db: AsyncSession, order_id: uuid.UUID) -> list[OrderItem]:
    return list((await db.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars())


def _stock_keys(lines: list[OrderItem]) -> set[tuple[uuid.UUID, uuid.UUID | None]]:
    return {
        (i.product_id, i.variant_id) for i in lines if i.product_id and i.fulfillment_source == FulfillmentSource.STOCK
    }


async def sync_order(db: AsyncSession, order_id: uuid.UUID, *, close_sold_out: bool = False) -> None:
    """Đơn đổi trạng thái tiền/sống chết → tính lại suất của đợt và phần tồn đang giữ của các món trong đơn."""
    lines = await _order_lines(db, order_id)
    drop_item_ids = [i.drop_item_id for i in lines if i.drop_item_id]
    if drop_item_ids:
        await drop_svc.recount_slots(db, drop_item_ids)
        if close_sold_out:
            drop_ids = set((await db.execute(select(DropItem.drop_id).where(DropItem.id.in_(drop_item_ids)))).scalars())
            for did in drop_ids:
                d = await db.get(Drop, did)
                if d is not None and d.status == DropStatus.OPEN:
                    await db.refresh(d, ["items"])
                    if drop_svc.sold_out(d):
                        await drop_svc.close_drop(db, d, reason="hết suất")
    await recount_reserved(db, _stock_keys(lines))


async def ship_order(db: AsyncSession, order_id: uuid.UUID) -> int:
    """Đơn rời kho: trừ `on_hand` các món giữ sẵn (một lần cho mỗi đơn), rồi tính lại phần đang giữ."""
    lines = await _order_lines(db, order_id)
    keys = _stock_keys(lines)
    moved = 0
    for product_id, variant_id in keys:
        inv = await _inventory(db, product_id, variant_id)
        if inv is None:
            continue
        done = await db.scalar(
            select(InventoryMovement.id).where(
                InventoryMovement.inventory_item_id == inv.id,
                InventoryMovement.reason == MovementReason.ORDER_SHIPPED,
                InventoryMovement.ref_type == "orders",
                InventoryMovement.ref_id == order_id,
            )
        )
        if done:
            continue
        qty = sum(
            i.quantity for i in lines if i.fulfillment_source == FulfillmentSource.STOCK and
            (i.product_id, i.variant_id) == (product_id, variant_id)
        )  # fmt: skip
        inv.on_hand = max(0, inv.on_hand - qty)
        db.add(
            InventoryMovement(
                inventory_item_id=inv.id, delta_on_hand=-qty, reason=MovementReason.ORDER_SHIPPED,
                ref_type="orders", ref_id=order_id, note="Giao cho hãng vận chuyển",
            )
        )  # fmt: skip
        moved += qty
    await db.flush()
    await recount_reserved(db, keys)
    return moved


async def receive_inbound(db: AsyncSession, inbound_id: uuid.UUID) -> int:
    """Lô hàng về: lô bổ sung hàng giữ sẵn → nhập tồn; lô của đợt → khi mọi lô của đợt đã về, đợt chuyển sang giao."""
    from app.modules.supply.models import InboundShipment, InboundStatus, POKind, PurchaseOrder  # chỉ đọc

    lot = await db.get(InboundShipment, inbound_id)
    if lot is None or lot.purchase_order_id is None:
        return 0
    po = await db.get(PurchaseOrder, lot.purchase_order_id)
    if po is None:
        return 0
    added = 0
    grown: set[Key] = set()
    if po.kind == POKind.RESTOCK:
        for ln in po.lines:
            if ln.product_id is None:
                continue
            done = await db.scalar(
                select(InventoryMovement.id).join(InventoryItem, InventoryItem.id == InventoryMovement.inventory_item_id)
                .where(
                    InventoryItem.product_id == ln.product_id,
                    InventoryMovement.reason == MovementReason.PURCHASE_RECEIVED,
                    InventoryMovement.ref_type == "purchase_order_lines",
                    InventoryMovement.ref_id == ln.id,
                )
            )  # fmt: skip
            if done:
                continue
            qty = (ln.received_qty - ln.defect_qty) if ln.received_qty else ln.quantity
            if qty <= 0:
                continue
            inv = await _inventory(db, ln.product_id, ln.variant_id)
            if inv is None:
                inv = InventoryItem(product_id=ln.product_id, variant_id=ln.variant_id, on_hand=0, reserved=0)
                db.add(inv)
                await db.flush()
            inv.on_hand += qty
            if ln.unit_cost_vnd:
                inv.unit_cost_vnd = ln.unit_cost_vnd
            db.add(
                InventoryMovement(
                    inventory_item_id=inv.id, delta_on_hand=qty, reason=MovementReason.PURCHASE_RECEIVED,
                    ref_type="purchase_order_lines", ref_id=ln.id, note=f"Nhập từ đơn {po.code}",
                )
            )  # fmt: skip
            added += qty
            grown.add((ln.product_id, ln.variant_id))
        await db.flush()
        if grown:
            await restocked(db, grown)
    if po.drop_id:
        drop = await db.get(Drop, po.drop_id)
        if drop is not None and drop.status in (DropStatus.CLOSED, DropStatus.SOURCING, DropStatus.ARRIVING):
            lots = list(
                (
                    await db.execute(
                        select(InboundShipment.status)
                        .join(PurchaseOrder, PurchaseOrder.id == InboundShipment.purchase_order_id)
                        .where(PurchaseOrder.drop_id == drop.id)
                    )
                ).scalars()
            )
            if lots and all(s == InboundStatus.DELIVERED for s in lots):
                drop.status = DropStatus.FULFILLING
                drop.actual_arrival_date = (lot.received_at or lot.updated_at).date()
                await db.flush()
    return added


async def apply_request(db: AsyncSession, payload: dict) -> InventoryItem | None:
    """Nghe `inventory.adjust_requested` (g8, chị nhập/điều chỉnh tồn ở màn vận hành của orders).

    `set_on_hand` = đặt đúng số (tồn đầu kỳ, đếm lại, điều chỉnh) → một dòng `inventory_movements` có lý do và người làm;
    `low_stock_threshold` có trong payload = đặt ngưỡng theo món (None = dùng ngưỡng chung).
    Idempotent theo `request_id` (vết ghi `ref_type="inventory_requests"`)."""
    from app.core.timeutil import now_utc

    request_id = uuid.UUID(str(payload["request_id"]))
    product_id = uuid.UUID(str(payload["product_id"]))
    variant_id = uuid.UUID(str(payload["variant_id"])) if payload.get("variant_id") else None
    if await db.scalar(
        select(InventoryMovement.id).where(
            InventoryMovement.ref_type == "inventory_requests", InventoryMovement.ref_id == request_id
        )
    ):
        return None
    q = select(InventoryItem).where(
        InventoryItem.product_id == product_id,
        InventoryItem.variant_id.is_(None) if variant_id is None else InventoryItem.variant_id == variant_id,
    )
    inv = (await db.execute(q.with_for_update())).scalar_one_or_none()
    if inv is None:
        inv = InventoryItem(product_id=product_id, variant_id=variant_id, on_hand=0, reserved=0)
        db.add(inv)
        await db.flush()
    if "low_stock_threshold" in payload:
        t = payload["low_stock_threshold"]
        inv.low_stock_threshold = int(t) if t is not None else None
    target = payload.get("set_on_hand")
    delta = 0
    if target is not None:
        delta = max(0, int(target)) - inv.on_hand
        inv.on_hand += delta
        if payload.get("kind") in ("opening", "count"):  # đếm thật (tồn đầu kỳ / đếm lại)
            inv.last_counted_at = now_utc()
        db.add(
            InventoryMovement(
                inventory_item_id=inv.id, delta_on_hand=delta,
                reason=MovementReason.DAMAGED if payload.get("kind") == "damaged" else MovementReason.ADJUSTMENT,
                ref_type="inventory_requests", ref_id=request_id, note=(payload.get("note") or None),
                created_by_id=uuid.UUID(str(payload["user_id"])) if payload.get("user_id") else None,
            )
        )  # fmt: skip
    await db.flush()
    if delta > 0:
        await restocked(db, {(product_id, variant_id)})
    return inv
