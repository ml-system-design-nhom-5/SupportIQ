"""Write the commerce seed v2 from the shared order file (ADR-0040, DATA-04, DATA-06).

Usage, from `backend/`:

    uv run python -m seed.make_seed_v2

The script reads `data/knowledge/mock_orders.json`, which nothing edits, and
`seed-v2-additions.json`, and writes `synthetic-dev-only-v2.json` next to itself. It applies only
the conversion rules of ADR-0040, checks the result with the seed models of backend and the rules
of `seed_v2_rules`, and writes the same bytes on every run. It stops before it writes anything
when the SHA-256 of the shared file differs from the pinned value or when a check fails.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Annotated, Literal, assert_never

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.accounts.adapters.seed import SeedAccount
from app.commerce import OrderStatus, RefundStatus, ShipmentStatus
from app.commerce.adapters.seed import SeedOrder
from app.composition_root.seed_commands import SeedDocument
from seed.seed_v2_rules import (
    SCENARIO_DAY,
    SHOP_TIME,
    SeedRule,
    SeedRuleError,
    SourceChecksumError,
    SourceFormatError,
    validate_seed,
)

SEED_FOLDER = Path(__file__).resolve().parent
SOURCE_FILE = SEED_FOLDER.parents[1] / "data" / "knowledge" / "mock_orders.json"
# The value that the four manifests under data/benchmarks/ pin (ADR-0040, Context).
SOURCE_SHA256 = "dbecda05a6a05260bcc2b06e6373a0b22c7aba431c6a603a3a82d16aced643cb"
ADDITIONS_FILE = SEED_FOLDER / "seed-v2-additions.json"
OUTPUT_FILE = SEED_FOLDER / "synthetic-dev-only-v2.json"

CURRENCY = "VND"
DEMO_CUSTOMER = "demo-customer"
DEMO_CUSTOMER_NUMBER = 1
CUSTOMER_ID_PREFIX = "10000000"
SHIPMENT_ID_PREFIX = "30000000"
REFUND_ID_PREFIX = "40000000"
FIRST_PRODUCT_NUMBER = 1001
# KB v2.1, The rules of the change, rule 2, in the order that it applies them.
BRAND_REPLACEMENTS = (("Tiki Trading", "Demo Shop"), ("Tiki", "Demo Shop"))
STREETS = ("Example Street", "Sample Road", "Placeholder Lane", "Demo Avenue")
DISTRICTS = (
    "Ba Dinh, Hanoi",
    "Cau Giay, Hanoi",
    "Hoan Kiem, Hanoi",
    "District 1, Ho Chi Minh City",
    "District 3, Ho Chi Minh City",
    "Binh Thanh, Ho Chi Minh City",
    "Hai Chau, Da Nang",
    "Son Tra, Da Nang",
)
HOUSE_NUMBER_COUNT = 150

# The times of ADR-0040, Conversion rules, statement 7, in shop time.
TODAY_ESTIMATE_TEXT = "Today, before 18:00"
TODAY_ESTIMATE = datetime.combine(SCENARIO_DAY, time(18), SHOP_TIME)
TWO_BUSINESS_DAYS_ESTIMATE = datetime(2026, 10, 23, 17, tzinfo=SHOP_TIME)
RETURNED_FIRST_DELIVERY_DAY = date(2026, 10, 5)
RETURNED_DELIVERY_DAY_COUNT = 5
PLACING_TO_DELIVERY = timedelta(days=3)
DELIVERY_TO_RETURN_REQUEST = timedelta(days=5)
PLACING_TO_CANCELLATION_REFUND_REQUEST = timedelta(hours=2)
# Every event falls between 08:00 and 11:59 of its day. The steps spread the minutes over the
# orders and over the events of one order.
MORNING_START = time(8)
MORNING_MINUTES = 240
ORDER_MINUTE_STEP = 37
EVENT_MINUTE_STEP = 53

type JsonValue = str | int | bool | list[JsonValue] | dict[str, JsonValue] | None
type JsonObject = dict[str, JsonValue]


class SourceStatus(StrEnum):
    """The order statuses of the shared file."""

    PROCESSING = "Processing"
    SHIPPING = "Shipping"
    IN_TRANSIT = "In_Transit"
    DELIVERY_DELAYED = "Delivery_Delayed"
    DELIVERED = "Delivered"
    RETURNED = "Returned"
    CANCELLED = "Cancelled"
    PAYMENT_FAILED = "Payment_Failed"


class Event(IntEnum):
    """The events of an order; each takes its own minute of the morning."""

    PLACED = 0
    DELIVERED = 1
    REFUND_REQUESTED = 2
    REFUND_UPDATED = 3


# Placed on one of the last N days, the scenario day included, by the order number.
PLACING_DAY_COUNT = {SourceStatus.PROCESSING: 2, SourceStatus.PAYMENT_FAILED: 3}
PLACING_DAY_ON_ITS_WAY = {
    SourceStatus.DELIVERY_DELAYED: date(2026, 10, 17),
    SourceStatus.SHIPPING: date(2026, 10, 18),
    SourceStatus.IN_TRANSIT: date(2026, 10, 19),
}
# ADR-0040, Conversion rules, statement 6: the order, shipment, and refund status of each status.
STATUS_MAPPING: Mapping[
    SourceStatus, tuple[OrderStatus, ShipmentStatus | None, RefundStatus | None]
] = {
    SourceStatus.PROCESSING: (OrderStatus.PROCESSING, ShipmentStatus.NOT_SHIPPED, None),
    SourceStatus.SHIPPING: (OrderStatus.SHIPPED, ShipmentStatus.IN_TRANSIT, None),
    SourceStatus.IN_TRANSIT: (OrderStatus.SHIPPED, ShipmentStatus.IN_TRANSIT, None),
    SourceStatus.DELIVERY_DELAYED: (OrderStatus.SHIPPED, ShipmentStatus.DELAYED, None),
    SourceStatus.DELIVERED: (OrderStatus.DELIVERED, ShipmentStatus.DELIVERED, None),
    SourceStatus.RETURNED: (OrderStatus.DELIVERED, ShipmentStatus.DELIVERED, RefundStatus.APPROVED),
    SourceStatus.CANCELLED: (OrderStatus.CANCELLED, None, RefundStatus.APPROVED),
    SourceStatus.PAYMENT_FAILED: (OrderStatus.PLACED, None, None),
}


class SourceItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    name: Annotated[str, Field(min_length=1)]
    price: Annotated[int, Field(ge=0)]
    quantity: Annotated[int, Field(ge=1)]


class SourceOrder(BaseModel):
    """The fields of a shared order that the conversion reads; the others are not kept."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    order_id: Annotated[str, Field(pattern=r"^ORD-[0-9]{4}$")]
    customer_id: Annotated[str, Field(pattern=r"^(demo-customer|cust-[0-9]{4})$")]
    customer_name: Annotated[str, Field(pattern=r"^[A-Za-z]+( [A-Za-z]+)+$")]
    phone: Annotated[str, Field(pattern=r"^0[0-9]{3}\.[0-9]{3}\.[0-9]{3}$")]
    order_status: SourceStatus
    total_amount: Annotated[int, Field(ge=0)]
    tracking_code: Annotated[str | None, Field(pattern=r"^[A-Z]{4}[0-9]{8}$")] = None
    transaction_id: Annotated[str | None, Field(pattern=r"^TIKI-TXN-[0-9]{7}$")] = None
    estimated_delivery: str | None = None
    delivery_date: date | None = None
    refund_amount: Annotated[int | None, Field(ge=0)] = None
    refund_status: Literal["Processing"] | None = None
    items: Annotated[tuple[SourceItem, ...], Field(min_length=1)]

    @property
    def number(self) -> int:
        """Return the number of the order: `1001` for `ORD-1001`."""
        return int(self.order_id.removeprefix("ORD-"))


class ProductDetails(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Annotated[str, Field(min_length=1)]
    category: Annotated[str, Field(min_length=1)]
    description: Annotated[str, Field(min_length=1)]


class Additions(BaseModel):
    """What the shared file lacks (ADR-0040, Source and files, statement 2).

    The accounts and the six added orders are written in the form of the seed, with the IDs,
    addresses, and amounts that the conversion rules give them; the checks confirm them.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: Literal["synthetic-dev-only"]
    version: Literal["v2"]
    products: tuple[ProductDetails, ...]
    accounts: tuple[SeedAccount, ...]
    orders: tuple[SeedOrder, ...]


@dataclass(frozen=True, slots=True)
class Timeline:
    """The times of an order (ADR-0040, Conversion rules, statement 7)."""

    placed_at: datetime
    estimated_delivery_at: datetime | None = None
    delivered_at: datetime | None = None
    refund_requested_at: datetime | None = None
    refund_updated_at: datetime | None = None


def write_seed(
    output: Path, *, source: Path = SOURCE_FILE, additions_file: Path = ADDITIONS_FILE
) -> None:
    """Write the seed v2, or nothing when the source differs or a check fails.

    Raises:
        SourceChecksumError: The shared file is not the pinned file.
        SourceFormatError: An input file lacks a field or a format that the conversion reads.
        SeedRuleError: The seed would break a rule of ADR-0040.
    """
    source_bytes = source.read_bytes()
    if hashlib.sha256(source_bytes).hexdigest() != SOURCE_SHA256:
        raise SourceChecksumError
    document = build_seed(_parse_source(source_bytes), _parse_additions(additions_file))
    validate_seed(_to_seed_document(document))
    output.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", newline="\n")


def build_seed(orders: Sequence[SourceOrder], additions: Additions) -> JsonObject:
    """Build the seed document from the shared orders and the additions.

    Raises:
        SeedRuleError: A shared order lacks a field that its status needs, or a product has two
            prices or no details.
    """
    price_by_product_name = _price_by_product_name(orders)
    detail_by_name = {detail.name: detail for detail in additions.products}
    if set(detail_by_name) != set(price_by_product_name):
        raise SeedRuleError(SeedRule.PRODUCT_DETAILS)
    product_id_by_name = {
        name: f"PRD-{number}"
        for number, name in enumerate(price_by_product_name, start=FIRST_PRODUCT_NUMBER)
    }
    customers: list[JsonValue] = [
        _customer(order) for order in _first_order_of_each_customer(orders)
    ]
    products: list[JsonValue] = [
        {
            "product_id": product_id_by_name[name],
            "name": name,
            "description": detail_by_name[name].description,
            "category": detail_by_name[name].category,
            "price": _money(price),
        }
        for name, price in price_by_product_name.items()
    ]
    converted: list[JsonValue] = [_convert_order(order, product_id_by_name) for order in orders]
    added: list[JsonValue] = [order.model_dump(mode="json") for order in additions.orders]
    accounts: list[JsonValue] = [account.model_dump(mode="json") for account in additions.accounts]
    return {
        "label": "synthetic-dev-only",
        "version": "v2",
        "accounts": accounts,
        "commerce": {"customers": customers, "products": products, "orders": converted + added},
    }


def convert_phone(phone: str) -> str:
    """Convert `0938.242.854` into `+84 93 824 2854`."""
    digits = phone.replace(".", "").removeprefix("0")
    return f"+84 {digits[:2]} {digits[2:5]} {digits[5:]}"


def convert_tracking_code(tracking_code: str | None, order_number: int) -> str:
    """Convert `GIAO89254563` into `TRK-0089254563`, or give `TRK-1` and the order number."""
    if tracking_code is None:
        return f"TRK-1{order_number:09d}"
    return f"TRK-00{tracking_code[4:]}"


def convert_transaction_id(transaction_id: str | None, order_number: int) -> str:
    """Convert `TIKI-TXN-7296605` into `TXN-07296605`, or give `TXN-` and the order number."""
    if transaction_id is None:
        return f"TXN-{order_number:08d}"
    return f"TXN-0{transaction_id.removeprefix('TIKI-TXN-')}"


def rename_brand(name: str) -> str:
    """Replace the brand in a product name as KB v2.1, rule 2, does."""
    for old, new in BRAND_REPLACEMENTS:
        name = name.replace(old, new)
    return name


def build_timeline(order: SourceOrder) -> Timeline:
    """Give the times of a shared order (ADR-0040, Conversion rules, statement 7).

    Raises:
        SeedRuleError: A delivered order has no delivery date.
    """
    number, status = order.number, order.order_status
    match status:
        case SourceStatus.PROCESSING | SourceStatus.PAYMENT_FAILED:
            days_before = timedelta(days=number % PLACING_DAY_COUNT[status])
            return Timeline(_morning(SCENARIO_DAY - days_before, number))
        case SourceStatus.SHIPPING | SourceStatus.IN_TRANSIT | SourceStatus.DELIVERY_DELAYED:
            is_today = status == SourceStatus.SHIPPING and TODAY_ESTIMATE_TEXT in (
                order.estimated_delivery or ""
            )
            estimate = TODAY_ESTIMATE if is_today else TWO_BUSINESS_DAYS_ESTIMATE
            return Timeline(_morning(PLACING_DAY_ON_ITS_WAY[status], number), estimate)
        case SourceStatus.DELIVERED:
            if order.delivery_date is None:
                raise SeedRuleError(SeedRule.DELIVERY_DATE)
            return _delivered(order.delivery_date, number)
        case SourceStatus.RETURNED:
            day_offset = timedelta(days=number % RETURNED_DELIVERY_DAY_COUNT)
            delivery_day = RETURNED_FIRST_DELIVERY_DAY + day_offset
            request_day = delivery_day + DELIVERY_TO_RETURN_REQUEST
            delivered = _delivered(delivery_day, number)
            return Timeline(
                delivered.placed_at,
                delivered_at=delivered.delivered_at,
                refund_requested_at=_morning(request_day, number, Event.REFUND_REQUESTED),
                refund_updated_at=_morning(SCENARIO_DAY, number, Event.REFUND_UPDATED),
            )
        case SourceStatus.CANCELLED:
            placed_at = _morning(SCENARIO_DAY - timedelta(days=1), number)
            return Timeline(
                placed_at,
                refund_requested_at=placed_at + PLACING_TO_CANCELLATION_REFUND_REQUEST,
                refund_updated_at=_morning(SCENARIO_DAY, number, Event.REFUND_UPDATED),
            )
        case _:
            assert_never(status)


def _delivered(delivery_day: date, number: int) -> Timeline:
    return Timeline(
        _morning(delivery_day - PLACING_TO_DELIVERY, number),
        delivered_at=_morning(delivery_day, number, Event.DELIVERED),
    )


def _morning(day: date, number: int, event: Event = Event.PLACED) -> datetime:
    minutes = (number * ORDER_MINUTE_STEP + event * EVENT_MINUTE_STEP) % MORNING_MINUTES
    return datetime.combine(day, MORNING_START, SHOP_TIME) + timedelta(minutes=minutes)


def _parse_source(source_bytes: bytes) -> tuple[SourceOrder, ...]:
    try:
        return tuple(SourceOrder.model_validate(order) for order in json.loads(source_bytes))
    except (ValueError, TypeError, ValidationError) as error:
        raise SourceFormatError(SOURCE_FILE.name) from error


def _parse_additions(additions_file: Path) -> Additions:
    try:
        return Additions.model_validate_json(additions_file.read_bytes())
    except ValidationError as error:
        raise SourceFormatError(ADDITIONS_FILE.name) from error


def _to_seed_document(document: JsonObject) -> SeedDocument:
    try:
        return SeedDocument.model_validate(document)
    except ValidationError as error:
        raise SeedRuleError(SeedRule.MODELS) from error


def _price_by_product_name(orders: Iterable[SourceOrder]) -> dict[str, int]:
    """Return the price of each product, in the order of its first appearance in the file."""
    price_by_name: dict[str, int] = {}
    for item in (item for order in orders for item in order.items):
        if price_by_name.setdefault(rename_brand(item.name), item.price) != item.price:
            raise SeedRuleError(SeedRule.ONE_PRICE)
    return price_by_name


def _first_order_of_each_customer(orders: Iterable[SourceOrder]) -> tuple[SourceOrder, ...]:
    first_by_customer: dict[str, SourceOrder] = {}
    for order in orders:
        first_by_customer.setdefault(order.customer_id, order)
    return tuple(first_by_customer.values())


def _customer_number(source_customer_id: str) -> int:
    if source_customer_id == DEMO_CUSTOMER:
        return DEMO_CUSTOMER_NUMBER
    return int(source_customer_id.removeprefix("cust-"))


def _uuid(prefix: str, number: int) -> str:
    return f"{prefix}-0000-4000-8000-{number:012d}"


def _customer(first_order: SourceOrder) -> JsonObject:
    """Build a customer from its first order (ADR-0040, Conversion rules, statement 3)."""
    number = _customer_number(first_order.customer_id)
    family_name, *_, given_name = first_order.customer_name.split()
    return {
        "customer_id": _uuid(CUSTOMER_ID_PREFIX, number),
        "display_name": first_order.customer_name,
        "email": f"{given_name}.{family_name}.{number}@example.test".lower(),
        "phone": convert_phone(first_order.phone),
    }


def _shipping_address(source_customer_id: str) -> str:
    number = _customer_number(source_customer_id)
    street = STREETS[number % len(STREETS)]
    return f"{number % HOUSE_NUMBER_COUNT + 1} {street}, {DISTRICTS[number % len(DISTRICTS)]}"


def _convert_order(order: SourceOrder, product_id_by_name: Mapping[str, str]) -> JsonObject:
    order_status, shipment_status, refund_status = STATUS_MAPPING[order.order_status]
    timeline = build_timeline(order)
    lines_total = sum(item.price * item.quantity for item in order.items)
    return {
        "order_id": f"ORD-0{order.number}",
        "customer_id": _uuid(CUSTOMER_ID_PREFIX, _customer_number(order.customer_id)),
        "order_status": order_status.value,
        "placed_at": _utc(timeline.placed_at),
        "order_total": _money(order.total_amount),
        "shipping_cost": _money(order.total_amount - lines_total),
        "shipping_address": _shipping_address(order.customer_id),
        "transaction_id": convert_transaction_id(order.transaction_id, order.number),
        "lines": [
            {"product_id": product_id_by_name[rename_brand(item.name)], "quantity": item.quantity}
            for item in order.items
        ],
        "shipment": _shipment(order, shipment_status, timeline),
        "refund": _refund(order, refund_status, timeline),
    }


def _shipment(
    order: SourceOrder, shipment_status: ShipmentStatus | None, timeline: Timeline
) -> JsonObject | None:
    if shipment_status is None:
        return None
    return {
        "shipment_id": _uuid(SHIPMENT_ID_PREFIX, order.number),
        "shipment_status": shipment_status.value,
        "tracking_code": convert_tracking_code(order.tracking_code, order.number),
        "estimated_delivery_at": _utc_or_none(timeline.estimated_delivery_at),
        "delivered_at": _utc_or_none(timeline.delivered_at),
    }


def _refund(
    order: SourceOrder, refund_status: RefundStatus | None, timeline: Timeline
) -> JsonObject | None:
    if refund_status is None:
        return None
    requested_at, updated_at = timeline.refund_requested_at, timeline.refund_updated_at
    if order.refund_amount is None or order.refund_status is None:
        raise SeedRuleError(SeedRule.REFUND_FIELDS)
    if requested_at is None or updated_at is None:
        raise SeedRuleError(SeedRule.REFUND_TIMES)
    return {
        "refund_id": _uuid(REFUND_ID_PREFIX, order.number),
        "refund_status": refund_status.value,
        "refund_amount": _money(order.refund_amount),
        "refund_requested_at": _utc(requested_at),
        "updated_at": _utc(updated_at),
    }


def _money(amount: int) -> JsonObject:
    return {"amount_minor": amount, "currency": CURRENCY}


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_or_none(moment: datetime | None) -> str | None:
    return None if moment is None else _utc(moment)


if __name__ == "__main__":
    write_seed(OUTPUT_FILE)
