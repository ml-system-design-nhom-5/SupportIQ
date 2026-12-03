"""Commerce seed models, `mock_orders.json` normalizer, and owner-only SQL inserts (DATA-03)."""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta, timezone
from types import MappingProxyType
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.commerce.adapters.tables import (
    CustomerRow,
    OrderLineRow,
    OrderRow,
    ProductRow,
    ProductSourceAliasRow,
    RefundRow,
    ShipmentEventRow,
    ShipmentRow,
)
from app.commerce.domain import (
    DEFAULT_CURRENCY,
    ORDER_ID_PATTERN,
    PHONE_PATTERN,
    TRACKING_CODE_PATTERN,
    TRANSACTION_ID_PATTERN,
    OrderStatus,
    PaymentStatus,
    RefundStatus,
    ShipmentStatus,
)

type SeedRow = dict[str, str | int | bool | date | datetime | UUID | None]

_VN_TIMEZONE = timezone(timedelta(hours=7))
_BASE_FALLBACK_TIME = datetime(2026, 10, 15, 2, 0, tzinfo=UTC)
_CUSTOMER_1_ID = UUID("10000000-0000-4000-8000-000000000001")
_CUSTOMER_2_ID = UUID("10000000-0000-4000-8000-000000000002")
_CUSTOMER_3_ID = UUID("10000000-0000-4000-8000-000000000003")
_CUSTOMER_2_ORDERS = frozenset({"ORD-1002", "ORD-1003", "ORD-1004", "ORD-1005", "ORD-1006"})
_CUSTOMER_3_ORDERS = frozenset({"ORD-1007", "ORD-1008", "ORD-1009", "ORD-1010", "ORD-1011"})
_ORDER_STATUS_MAP = MappingProxyType(
    {
        "Processing": OrderStatus.PROCESSING,
        "In_Transit": OrderStatus.SHIPPED,
        "Shipping": OrderStatus.SHIPPED,
        "Delivery_Delayed": OrderStatus.SHIPPED,
        "Delivered": OrderStatus.DELIVERED,
        "Cancelled": OrderStatus.CANCELLED,
        "Returned": OrderStatus.RETURNED,
        "Payment_Failed": OrderStatus.PAYMENT_FAILED,
    }
)
_PAYMENT_STATUS_MAP = MappingProxyType(
    {
        "Captured": PaymentStatus.CAPTURED,
        "Pending_COD": PaymentStatus.PENDING_COD,
        "Refund_Processing": PaymentStatus.REFUND_PROCESSING,
        "Failed_Reconciling": PaymentStatus.FAILED_RECONCILING,
    }
)
_SHIPMENT_STATUS_MAP = MappingProxyType(
    {
        "Processing": ShipmentStatus.NOT_SHIPPED,
        "In_Transit": ShipmentStatus.IN_TRANSIT,
        "Shipping": ShipmentStatus.IN_TRANSIT,
        "Delivery_Delayed": ShipmentStatus.DELAYED,
        "Delivered": ShipmentStatus.DELIVERED,
    }
)


class SeedFormatError(ValueError):
    """A value of the seed file does not follow its documented format."""

    def __init__(self, pattern: str) -> None:
        super().__init__(f"The value does not match {pattern}")


class UnknownSeedProductError(ValueError):
    """An order line in `mock_orders.json` does not match any canonical catalog product."""

    def __init__(self, order_id: str) -> None:
        super().__init__(f"Unknown product or price mismatch for {order_id}")


class ConflictingProductAliasError(ValueError):
    """A `PROD-*` alias maps to two different canonical catalog products."""

    def __init__(self, source_product_id: str) -> None:
        super().__init__(f"Conflicting product alias {source_product_id}")


class NegativeShippingCostError(ValueError):
    """Order total is lower than the sum of line item prices."""

    def __init__(self, order_id: str) -> None:
        super().__init__(f"Negative shipping cost for {order_id}")


class MissingDeliveryDateError(ValueError):
    """A `Delivered` order in `mock_orders.json` is missing `delivery_date`."""

    def __init__(self, order_id: str) -> None:
        super().__init__(f"Delivered order {order_id} is missing delivery_date")


def _matching(pattern: re.Pattern[str]) -> AfterValidator:
    def require_match(value: str) -> str:
        if pattern.fullmatch(value) is None:
            raise SeedFormatError(pattern.pattern)
        return value

    return AfterValidator(require_match)


class _SeedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=False)


class SeedMoney(_SeedModel):
    amount_minor: Annotated[int, Field(ge=0)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class SeedCustomer(_SeedModel):
    """A simulated customer."""

    customer_id: UUID
    external_customer_code: Annotated[str, Field(min_length=1)] | None = None
    display_name: Annotated[str, Field(min_length=1)]
    email: Annotated[str, Field(min_length=1)]
    phone: Annotated[str, _matching(PHONE_PATTERN)]


class SeedProduct(_SeedModel):
    """One canonical product entry from `demo-accounts-v2.json`."""

    product_id: Annotated[str, Field(min_length=1)]
    slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]
    name: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]
    category: Annotated[str, Field(min_length=1)]
    image_path: Annotated[str, Field(pattern=r"^/images/products/[a-z0-9-]+\.(?:svg|webp|png)$")]
    price: SeedMoney


class CatalogSeedSection(_SeedModel):
    """The customers and canonical products stored in `demo-accounts-v2.json`."""

    customers: tuple[SeedCustomer, ...]
    products: tuple[SeedProduct, ...]


class MockOrderItem(_SeedModel):
    """One raw line item inside `mock_orders.json`."""

    product_id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    price: Annotated[int, Field(ge=0)]
    quantity: Annotated[int, Field(ge=1)]


class MockShippingStep(_SeedModel):
    """One raw carrier timeline entry inside `mock_orders.json`."""

    time: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}$")]
    status: Annotated[str, Field(min_length=1)]


class MockOrderRecord(_SeedModel):
    """Strict validation model for each object inside `data/knowledge/mock_orders.json`."""

    order_id: Annotated[str, _matching(ORDER_ID_PATTERN)]
    customer_id: Annotated[str, Field(min_length=1)]
    customer_name: Annotated[str, Field(min_length=1)]
    phone: Annotated[str, _matching(PHONE_PATTERN)]
    order_status: Literal[
        "Processing",
        "In_Transit",
        "Shipping",
        "Delivery_Delayed",
        "Delivered",
        "Cancelled",
        "Returned",
        "Payment_Failed",
    ]
    payment_method: Annotated[str, Field(min_length=1)]
    payment_status: Literal["Captured", "Pending_COD", "Refund_Processing", "Failed_Reconciling"]
    total_amount: Annotated[int, Field(ge=0)]
    items: Annotated[tuple[MockOrderItem, ...], Field(min_length=1)]
    carrier: Annotated[str, Field(min_length=1)] | None = None
    tracking_code: Annotated[str, _matching(TRACKING_CODE_PATTERN)] | None = None
    estimated_delivery: Annotated[str, Field(min_length=1)] | None = None
    can_cancel: bool | None = None
    cancel_note: Annotated[str, Field(min_length=1)] | None = None
    shipping_timeline: tuple[MockShippingStep, ...] | None = None
    refund_amount: Annotated[int, Field(ge=0)] | None = None
    refund_destination: Annotated[str, Field(min_length=1)] | None = None
    refund_status: Literal["Processing"] | None = None
    expected_refund_time: Annotated[str, Field(min_length=1)] | None = None
    transaction_id: Annotated[str, _matching(TRANSACTION_ID_PATTERN)] | None = None
    reconciliation_status: Annotated[str, Field(min_length=1)] | None = None
    delivery_date: date | None = None
    eligible_for_return: bool | None = None
    return_deadline: Annotated[str, Field(min_length=1)] | None = None
    warranty_active: bool | None = None
    warranty_expiry: date | None = None


class SeedOrderLine(_SeedModel):
    product_id: Annotated[str, Field(min_length=1)]
    source_product_id: Annotated[str, Field(min_length=1)] | None = None
    unit_price_minor: Annotated[int, Field(ge=0)]
    quantity: Annotated[int, Field(ge=1)]


class SeedShipmentEvent(_SeedModel):
    sequence_no: Annotated[int, Field(ge=1)]
    occurred_at: AwareDatetime
    status_text: Annotated[str, Field(min_length=1)]


class SeedShipment(_SeedModel):
    shipment_id: UUID
    shipment_status: ShipmentStatus
    carrier: Annotated[str, Field(min_length=1)] | None = None
    tracking_code: Annotated[str, _matching(TRACKING_CODE_PATTERN)] | None = None
    estimated_delivery_at: AwareDatetime | None = None
    delivered_at: AwareDatetime | None = None
    estimated_delivery_note: Annotated[str, Field(min_length=1)] | None = None
    events: tuple[SeedShipmentEvent, ...] = ()


class SeedRefund(_SeedModel):
    refund_id: UUID
    refund_status: RefundStatus
    refund_amount: SeedMoney
    destination: Annotated[str, Field(min_length=1)] | None = None
    expected_refund_time_note: Annotated[str, Field(min_length=1)] | None = None
    refund_requested_at: AwareDatetime
    updated_at: AwareDatetime


class SeedOrder(_SeedModel):
    order_id: Annotated[str, _matching(ORDER_ID_PATTERN)]
    customer_id: UUID
    order_status: OrderStatus
    placed_at: AwareDatetime
    order_total: SeedMoney
    shipping_cost: SeedMoney
    shipping_address: Annotated[str, Field(min_length=1)] | None = None
    transaction_id: Annotated[str, _matching(TRANSACTION_ID_PATTERN)] | None = None
    payment_method: Annotated[str, Field(min_length=1)]
    payment_status: PaymentStatus
    payment_reconciliation_note: Annotated[str, Field(min_length=1)] | None = None
    can_cancel: bool = False
    cancel_note: Annotated[str, Field(min_length=1)] | None = None
    is_eligible_for_return: bool | None = None
    return_deadline_note: Annotated[str, Field(min_length=1)] | None = None
    is_warranty_active: bool | None = None
    warranty_expiry_date: date | None = None
    source_customer_code: Annotated[str, Field(min_length=1)]
    recipient_name: Annotated[str, Field(min_length=1)]
    recipient_phone: Annotated[str, _matching(PHONE_PATTERN)]
    source_kind: Literal["seeded_mock", "shop_demo"] = "seeded_mock"
    lines: tuple[SeedOrderLine, ...]
    shipment: SeedShipment | None = None
    refund: SeedRefund | None = None


class SeedProductAlias(_SeedModel):
    source_product_id: Annotated[str, Field(min_length=1)]
    product_id: Annotated[str, Field(min_length=1)]


class CommerceSeed(_SeedModel):
    """Complete normalized commerce dataset ready for relational insertion."""

    customers: tuple[SeedCustomer, ...]
    products: tuple[SeedProduct, ...]
    product_aliases: tuple[SeedProductAlias, ...]
    orders: tuple[SeedOrder, ...]


def build_commerce_seed(
    catalog: CatalogSeedSection, raw_orders: Sequence[MockOrderRecord]
) -> CommerceSeed:
    """Validate and normalize `mock_orders.json` against the 15 canonical catalog products."""
    product_by_key = {
        (product.name, product.price.amount_minor): product for product in catalog.products
    }
    customers_by_id = {customer.customer_id: customer for customer in catalog.customers}
    aliases: dict[str, str] = {}
    orders: list[SeedOrder] = []
    for raw in raw_orders:
        customer_id = _resolve_customer(raw, customers_by_id)
        lines = _build_lines(raw, product_by_key, aliases)
        placed_at = _derive_placed_at(raw)
        orders.append(_build_seed_order(raw, customer_id, placed_at, lines))
    return CommerceSeed(
        customers=tuple(customers_by_id.values()),
        products=catalog.products,
        product_aliases=tuple(
            SeedProductAlias(source_product_id=source_id, product_id=target_id)
            for source_id, target_id in aliases.items()
        ),
        orders=tuple(orders),
    )


def _resolve_customer(raw: MockOrderRecord, customers_by_id: dict[UUID, SeedCustomer]) -> UUID:
    if raw.order_id in _CUSTOMER_2_ORDERS:
        return _CUSTOMER_2_ID
    if raw.order_id in _CUSTOMER_3_ORDERS:
        return _CUSTOMER_3_ID
    if raw.customer_id == "demo-customer":
        return _CUSTOMER_1_ID
    customer_id = uuid5(NAMESPACE_URL, f"supportiq:customer:{raw.customer_id}")
    if customer_id not in customers_by_id:
        customers_by_id[customer_id] = SeedCustomer(
            customer_id=customer_id,
            external_customer_code=raw.customer_id,
            display_name=raw.customer_name,
            email=f"{raw.customer_id}@synthetic.example.test",
            phone=raw.phone,
        )
    return customer_id


def _build_lines(
    raw: MockOrderRecord,
    product_by_key: dict[tuple[str, int], SeedProduct],
    aliases: dict[str, str],
) -> tuple[SeedOrderLine, ...]:
    lines: list[SeedOrderLine] = []
    for item in raw.items:
        canonical = product_by_key.get((item.name, item.price))
        if canonical is None:
            raise UnknownSeedProductError(raw.order_id)
        prior = aliases.get(item.product_id)
        if prior is not None and prior != canonical.product_id:
            raise ConflictingProductAliasError(item.product_id)
        aliases[item.product_id] = canonical.product_id
        lines.append(
            SeedOrderLine(
                product_id=canonical.product_id,
                source_product_id=item.product_id,
                unit_price_minor=item.price,
                quantity=item.quantity,
            )
        )
    return tuple(lines)


def _parse_vn_timestamp(raw_time: str) -> datetime:
    parsed = datetime.strptime(raw_time, "%Y-%m-%d %H:%M")  # noqa: DTZ007
    return parsed.replace(tzinfo=_VN_TIMEZONE).astimezone(UTC)


def _derive_placed_at(raw: MockOrderRecord) -> datetime:
    if raw.shipping_timeline:
        return min(_parse_vn_timestamp(step.time) for step in raw.shipping_timeline) - timedelta(
            days=1
        )
    if raw.delivery_date is not None:
        return datetime.combine(raw.delivery_date, time(3, 0), tzinfo=UTC) - timedelta(days=4)
    sequence = int(raw.order_id.removeprefix("ORD-")) - 1000
    return _BASE_FALLBACK_TIME + timedelta(hours=sequence)


def _build_seed_order(
    raw: MockOrderRecord,
    customer_id: UUID,
    placed_at: datetime,
    lines: tuple[SeedOrderLine, ...],
) -> SeedOrder:
    subtotal = sum(item.price * item.quantity for item in raw.items)
    shipping_cost_minor = raw.total_amount - subtotal
    if shipping_cost_minor < 0:
        raise NegativeShippingCostError(raw.order_id)
    return SeedOrder(
        order_id=raw.order_id,
        customer_id=customer_id,
        order_status=_ORDER_STATUS_MAP[raw.order_status],
        placed_at=placed_at,
        order_total=SeedMoney(amount_minor=raw.total_amount, currency=DEFAULT_CURRENCY),
        shipping_cost=SeedMoney(amount_minor=shipping_cost_minor, currency=DEFAULT_CURRENCY),
        shipping_address=None,
        transaction_id=raw.transaction_id,
        payment_method=raw.payment_method,
        payment_status=_PAYMENT_STATUS_MAP[raw.payment_status],
        payment_reconciliation_note=raw.reconciliation_status,
        can_cancel=bool(raw.can_cancel) if raw.can_cancel is not None else False,
        cancel_note=raw.cancel_note,
        is_eligible_for_return=raw.eligible_for_return,
        return_deadline_note=raw.return_deadline,
        is_warranty_active=raw.warranty_active,
        warranty_expiry_date=raw.warranty_expiry,
        source_customer_code=raw.customer_id,
        recipient_name=raw.customer_name,
        recipient_phone=raw.phone,
        lines=lines,
        shipment=_build_seed_shipment(raw),
        refund=_build_seed_refund(raw, placed_at),
    )


def _build_seed_shipment(raw: MockOrderRecord) -> SeedShipment | None:
    shipment_status = _SHIPMENT_STATUS_MAP.get(raw.order_status)
    if shipment_status is None:
        return None
    delivered_at = (
        datetime.combine(raw.delivery_date, time(10, 0), tzinfo=UTC)
        if shipment_status is ShipmentStatus.DELIVERED and raw.delivery_date is not None
        else None
    )
    if shipment_status is ShipmentStatus.DELIVERED and delivered_at is None:
        raise MissingDeliveryDateError(raw.order_id)
    events = tuple(
        SeedShipmentEvent(
            sequence_no=index,
            occurred_at=_parse_vn_timestamp(step.time),
            status_text=step.status,
        )
        for index, step in enumerate(raw.shipping_timeline or (), start=1)
    )
    return SeedShipment(
        shipment_id=uuid5(NAMESPACE_URL, f"supportiq:shipment:{raw.order_id}"),
        shipment_status=shipment_status,
        carrier=raw.carrier,
        tracking_code=raw.tracking_code,
        estimated_delivery_at=None,
        delivered_at=delivered_at,
        estimated_delivery_note=raw.estimated_delivery,
        events=events,
    )


def _build_seed_refund(raw: MockOrderRecord, placed_at: datetime) -> SeedRefund | None:
    if raw.refund_status is None:
        return None
    amount = raw.refund_amount if raw.refund_amount is not None else raw.total_amount
    return SeedRefund(
        refund_id=uuid5(NAMESPACE_URL, f"supportiq:refund:{raw.order_id}"),
        refund_status=RefundStatus.PROCESSING,
        refund_amount=SeedMoney(amount_minor=amount, currency=DEFAULT_CURRENCY),
        destination=raw.refund_destination,
        expected_refund_time_note=raw.expected_refund_time,
        refund_requested_at=placed_at + timedelta(hours=2),
        updated_at=placed_at + timedelta(hours=3),
    )


async def insert_customers(connection: AsyncConnection, seed: CommerceSeed) -> None:
    """Insert seeded customers before accounts and orders."""
    await connection.execute(
        insert(CustomerRow), [customer.model_dump() for customer in seed.customers]
    )


async def insert_catalog_and_orders(connection: AsyncConnection, seed: CommerceSeed) -> None:
    """Insert products, aliases, orders, lines, shipments, timeline events, and refunds."""
    await connection.execute(insert(ProductRow), [_to_product_row(row) for row in seed.products])
    await connection.execute(
        insert(ProductSourceAliasRow),
        [alias.model_dump() for alias in seed.product_aliases],
    )
    await connection.execute(insert(OrderRow), [_to_order_row(order) for order in seed.orders])
    await connection.execute(insert(OrderLineRow), _to_line_rows(seed))
    shipment_rows = _to_shipment_rows(seed)
    if shipment_rows:
        await connection.execute(insert(ShipmentRow), shipment_rows)
    event_rows = _to_shipment_event_rows(seed)
    if event_rows:
        await connection.execute(insert(ShipmentEventRow), event_rows)
    refund_rows = _to_refund_rows(seed)
    if refund_rows:
        await connection.execute(insert(RefundRow), refund_rows)


def _to_product_row(product: SeedProduct) -> SeedRow:
    return {
        "product_id": product.product_id,
        "slug": product.slug,
        "name": product.name,
        "description": product.description,
        "category": product.category,
        "image_path": product.image_path,
        "price_amount_minor": product.price.amount_minor,
        "price_currency": product.price.currency,
        "is_active": True,
    }


def _to_order_row(order: SeedOrder) -> SeedRow:
    return {
        "order_id": order.order_id,
        "customer_id": order.customer_id,
        "order_status": order.order_status.value,
        "placed_at": order.placed_at,
        "order_total_amount_minor": order.order_total.amount_minor,
        "order_total_currency": order.order_total.currency,
        "shipping_cost_amount_minor": order.shipping_cost.amount_minor,
        "shipping_cost_currency": order.shipping_cost.currency,
        "shipping_address": order.shipping_address,
        "transaction_id": order.transaction_id,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status.value,
        "payment_reconciliation_note": order.payment_reconciliation_note,
        "can_cancel": order.can_cancel,
        "cancel_note": order.cancel_note,
        "is_eligible_for_return": order.is_eligible_for_return,
        "return_deadline_note": order.return_deadline_note,
        "is_warranty_active": order.is_warranty_active,
        "warranty_expiry_date": order.warranty_expiry_date,
        "source_customer_code": order.source_customer_code,
        "recipient_name": order.recipient_name,
        "recipient_phone": order.recipient_phone,
        "source_kind": order.source_kind,
    }


def _to_line_rows(seed: CommerceSeed) -> list[SeedRow]:
    return [
        {
            "order_id": order.order_id,
            "line_number": line_number,
            "product_id": line.product_id,
            "quantity": line.quantity,
            "source_product_id": line.source_product_id,
            "unit_price_minor": line.unit_price_minor,
        }
        for order in seed.orders
        for line_number, line in enumerate(order.lines, start=1)
    ]


def _to_shipment_rows(seed: CommerceSeed) -> list[SeedRow]:
    return [
        {
            "shipment_id": order.shipment.shipment_id,
            "order_id": order.order_id,
            "shipment_status": order.shipment.shipment_status.value,
            "tracking_code": order.shipment.tracking_code,
            "estimated_delivery_at": order.shipment.estimated_delivery_at,
            "delivered_at": order.shipment.delivered_at,
            "carrier": order.shipment.carrier,
            "estimated_delivery_note": order.shipment.estimated_delivery_note,
        }
        for order in seed.orders
        if order.shipment is not None
    ]


def _to_shipment_event_rows(seed: CommerceSeed) -> list[SeedRow]:
    return [
        {
            "shipment_id": order.shipment.shipment_id,
            "sequence_no": event.sequence_no,
            "occurred_at": event.occurred_at,
            "status_text": event.status_text,
        }
        for order in seed.orders
        if order.shipment is not None
        for event in order.shipment.events
    ]


def _to_refund_rows(seed: CommerceSeed) -> list[SeedRow]:
    return [
        {
            "refund_id": order.refund.refund_id,
            "order_id": order.order_id,
            "refund_status": order.refund.refund_status.value,
            "refund_amount_minor": order.refund.refund_amount.amount_minor,
            "refund_currency": order.refund.refund_amount.currency,
            "refund_requested_at": order.refund.refund_requested_at,
            "updated_at": order.refund.updated_at,
            "destination": order.refund.destination,
            "expected_refund_time_note": order.refund.expected_refund_time_note,
        }
        for order in seed.orders
        if order.refund is not None
    ]
