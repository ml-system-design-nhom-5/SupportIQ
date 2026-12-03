"""Order rows with their lines, shipments, timeline events, and refunds using batch queries."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.adapters.tables import (
    OrderLineRow,
    OrderRow,
    ProductRow,
    RefundRow,
    ShipmentEventRow,
    ShipmentRow,
)
from app.commerce.domain import (
    Money,
    Order,
    OrderId,
    OrderLine,
    OrderStatus,
    PaymentStatus,
    ProductId,
    Refund,
    RefundStatus,
    Shipment,
    ShipmentEvent,
    ShipmentStatus,
)
from app.platform.persistence import parse_stored_enum

_NO_SHIPMENT_RECORD = Shipment(ShipmentStatus.NOT_SHIPPED)


async def load_order_details(session: AsyncSession, rows: Sequence[OrderRow]) -> tuple[Order, ...]:
    """Build the orders of some rows with their lines, shipments, timeline events, and refunds."""
    if not rows:
        return ()
    order_ids = [row.order_id for row in rows]
    currency_by_order = {row.order_id: row.order_total_currency for row in rows}
    lines = await _load_lines(session, order_ids, currency_by_order)
    shipment_rows = (
        await session.scalars(select(ShipmentRow).where(ShipmentRow.order_id.in_(order_ids)))
    ).all()
    events_by_shipment = await _load_shipment_events(
        session, [shipment.shipment_id for shipment in shipment_rows]
    )
    refunds = await session.scalars(select(RefundRow).where(RefundRow.order_id.in_(order_ids)))
    shipment_by_order = {
        row.order_id: _to_shipment(row, events_by_shipment.get(row.shipment_id, ()))
        for row in shipment_rows
    }
    refund_by_order = {row.order_id: _to_refund(row) for row in refunds}
    return tuple(
        _to_order(
            row,
            lines.get(row.order_id, ()),
            shipment_by_order.get(row.order_id, _NO_SHIPMENT_RECORD),
            refund_by_order.get(row.order_id),
        )
        for row in rows
    )


async def _load_lines(
    session: AsyncSession,
    order_ids: Sequence[str],
    currency_by_order: dict[str, str],
) -> dict[str, tuple[OrderLine, ...]]:
    rows = await session.execute(
        select(OrderLineRow, ProductRow.name, ProductRow.image_path, ProductRow.category)
        .join(ProductRow, ProductRow.product_id == OrderLineRow.product_id)
        .where(OrderLineRow.order_id.in_(order_ids))
        .order_by(OrderLineRow.order_id, OrderLineRow.line_number)
    )
    lines: dict[str, tuple[OrderLine, ...]] = {}
    for line, product_name, image_path, category in rows:
        unit_price = (
            None
            if line.unit_price_minor is None
            else Money(line.unit_price_minor, currency_by_order[line.order_id])
        )
        order_line = OrderLine(
            ProductId(line.product_id),
            product_name,
            line.quantity,
            image_path=image_path,
            unit_price=unit_price,
            category=category,
        )
        lines[line.order_id] = (*lines.get(line.order_id, ()), order_line)
    return lines


async def _load_shipment_events(
    session: AsyncSession, shipment_ids: Sequence[UUID]
) -> dict[UUID, tuple[ShipmentEvent, ...]]:
    if not shipment_ids:
        return {}
    rows = await session.scalars(
        select(ShipmentEventRow)
        .where(ShipmentEventRow.shipment_id.in_(shipment_ids))
        .order_by(ShipmentEventRow.shipment_id, ShipmentEventRow.sequence_no)
    )
    events: dict[UUID, tuple[ShipmentEvent, ...]] = {}
    for row in rows:
        item = ShipmentEvent(occurred_at=row.occurred_at, status_text=row.status_text)
        events[row.shipment_id] = (*events.get(row.shipment_id, ()), item)
    return events


def _to_shipment(row: ShipmentRow, events: tuple[ShipmentEvent, ...]) -> Shipment:
    return Shipment(
        status=parse_stored_enum(ShipmentStatus, row.shipment_status),
        estimated_delivery_at=row.estimated_delivery_at,
        delivered_at=row.delivered_at,
        carrier=row.carrier,
        tracking_code=row.tracking_code,
        estimated_delivery_note=row.estimated_delivery_note,
        timeline_events=events,
    )


def _to_refund(row: RefundRow) -> Refund:
    return Refund(
        status=parse_stored_enum(RefundStatus, row.refund_status),
        amount=Money(row.refund_amount_minor, row.refund_currency),
        requested_at=row.refund_requested_at,
        destination=row.destination,
        expected_refund_time_note=row.expected_refund_time_note,
    )


def _to_order(
    row: OrderRow,
    lines: tuple[OrderLine, ...],
    shipment: Shipment,
    refund: Refund | None,
) -> Order:
    status = parse_stored_enum(OrderStatus, row.order_status)
    return Order(
        order_id=OrderId(row.order_id),
        status=status,
        placed_at=row.placed_at,
        order_total=Money(row.order_total_amount_minor, row.order_total_currency),
        shipping_cost=Money(row.shipping_cost_amount_minor, row.shipping_cost_currency),
        lines=lines,
        shipment=shipment,
        refund=refund,
        payment_method=row.payment_method,
        payment_status=(
            None
            if row.payment_status is None
            else parse_stored_enum(PaymentStatus, row.payment_status)
        ),
        payment_transaction_id=(
            row.transaction_id if status is OrderStatus.PAYMENT_FAILED else None
        ),
        payment_reconciliation_note=row.payment_reconciliation_note,
        can_cancel=row.can_cancel,
        cancel_note=row.cancel_note,
        is_eligible_for_return=row.is_eligible_for_return,
        return_deadline_note=row.return_deadline_note,
        is_warranty_active=row.is_warranty_active,
        warranty_expiry_date=row.warranty_expiry_date,
    )
