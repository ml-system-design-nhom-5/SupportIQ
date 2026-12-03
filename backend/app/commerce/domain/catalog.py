"""The simulated commerce data: catalog, cart, orders, shipments, and refunds (ADR-0038).

Products are Public. Carts, orders, shipments, and refunds are Confidential, so those classes
suppress generated `repr` strings and never reach logs, traces, or error messages (LOG-29).
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

ProductId = NewType("ProductId", str)
OrderId = NewType("OrderId", str)

# Supported commerce ID and phone formats across seeded `mock_orders.json` records, synthetic
# integration fixtures (`PRD`/`ORD-2xxxx`/`TRK`/`TXN`), and live demo orders (`ORD-DEMO-...`).
ORDER_ID_PATTERN = re.compile(r"ORD-(?:[0-9]{4,5}|DEMO-[A-F0-9]{8})")
TRACKING_CODE_PATTERN = re.compile(r"(?:TRK-[0-9]{10}|(?:GIAO|TIKI|NINJ|VIET)[0-9]{8})")
TRANSACTION_ID_PATTERN = re.compile(r"(?:TXN-[0-9]{8}|TIKI-TXN-[0-9]{7})")
PHONE_PATTERN = re.compile(r"(?:\+84 [0-9]{2} [0-9]{3} [0-9]{4}|0[0-9]{3}\.[0-9]{3}\.[0-9]{3})")

MAX_CART_ITEM_QUANTITY = 99
MAX_CART_DISTINCT_ITEMS = 50
DEFAULT_CURRENCY = "VND"
DEMO_SHIPPING_FEE_MINOR = 22_000
DEMO_CARRIER = "GHN Express"
DEMO_CANCEL_NOTE = "Can cancel directly on the Demo Shop"
DEMO_ESTIMATED_DELIVERY_NOTE = "Estimated dispatch within 1-2 business days"


class OrderStatus(StrEnum):
    """The status of an order, as the contract's `OrderStatus` defines it."""

    PLACED = "placed"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    RETURNED = "returned"
    PAYMENT_FAILED = "payment_failed"


class ShipmentStatus(StrEnum):
    """The status of a shipment, as the contract's `ShipmentStatus` defines it."""

    NOT_SHIPPED = "not_shipped"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"
    DELAYED = "delayed"
    LOST = "lost"


class RefundStatus(StrEnum):
    """The status of a refund, as the contract's `RefundStatus` defines it."""

    REQUESTED = "requested"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    PAID = "paid"
    PROCESSING = "processing"


class PaymentStatus(StrEnum):
    """The simulated payment state of an order, as the contract's `PaymentStatus` defines it."""

    CAPTURED = "captured"
    PENDING_COD = "pending_cod"
    REFUND_PROCESSING = "refund_processing"
    FAILED_RECONCILING = "failed_reconciling"


@dataclass(frozen=True, slots=True)
class Money:
    """An amount in minor units with its currency (CON-16)."""

    amount_minor: int
    currency: str


@dataclass(frozen=True, slots=True)
class Product:
    """A product of the catalog. Public."""

    product_id: ProductId
    name: str
    description: str
    category: str
    price: Money
    image_path: str = "/images/products/placeholder.svg"


@dataclass(frozen=True, slots=True)
class ProductPosition:
    """The cursor position of a product in catalog order, using Public values only."""

    name: str
    product_id: ProductId


@dataclass(frozen=True, slots=True)
class ProductPage:
    """One page of the catalog."""

    items: tuple[Product, ...]
    next_position: ProductPosition | None


@dataclass(frozen=True, slots=True, repr=False)
class CartItem:
    """One line of the customer's persistent shopping cart."""

    product_id: ProductId
    name: str
    image_path: str
    unit_price: Money
    quantity: int
    line_total: Money


@dataclass(frozen=True, slots=True, repr=False)
class Cart:
    """The customer's shopping cart persisted in PostgreSQL."""

    items: tuple[CartItem, ...]
    item_count: int
    subtotal: Money


@dataclass(frozen=True, slots=True, repr=False)
class OrderLine:
    """One line of an order."""

    product_id: ProductId
    product_name: str
    quantity: int
    image_path: str | None = None
    unit_price: Money | None = None
    category: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ShipmentEvent:
    """One historical carrier tracking update of a shipment."""

    occurred_at: datetime
    status_text: str


@dataclass(frozen=True, slots=True, repr=False)
class Shipment:
    """The shipment of an order."""

    status: ShipmentStatus
    estimated_delivery_at: datetime | None = None
    delivered_at: datetime | None = None
    carrier: str | None = None
    tracking_code: str | None = None
    estimated_delivery_note: str | None = None
    timeline_events: tuple[ShipmentEvent, ...] = ()


@dataclass(frozen=True, slots=True, repr=False)
class Refund:
    """The refund of an order."""

    status: RefundStatus
    amount: Money
    requested_at: datetime
    destination: str | None = None
    expected_refund_time_note: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class Order:
    """One of a customer's simulated orders, as the shop shows it."""

    order_id: OrderId
    status: OrderStatus
    placed_at: datetime
    order_total: Money
    shipping_cost: Money
    lines: tuple[OrderLine, ...]
    shipment: Shipment
    refund: Refund | None
    payment_method: str | None = None
    payment_status: PaymentStatus | None = None
    payment_transaction_id: str | None = None
    payment_reconciliation_note: str | None = None
    can_cancel: bool = False
    cancel_note: str | None = None
    is_eligible_for_return: bool | None = None
    return_deadline_note: str | None = None
    is_warranty_active: bool | None = None
    warranty_expiry_date: date | None = None


@dataclass(frozen=True, slots=True, repr=False)
class OrderPage:
    """One page of a customer's orders."""

    items: tuple[Order, ...]
    next_position: int | None


@dataclass(frozen=True, slots=True, repr=False)
class NewDemoOrder:
    """Normalized values to persist a new simulated demo order placed from the cart."""

    order_id: OrderId
    shipment_id: UUID
    placed_at: datetime
    order_total: Money
    shipping_cost: Money
    payment_method: str
    payment_status: PaymentStatus
    cart_items: tuple[CartItem, ...]
