"""ORM models of the commerce tables, used only inside the commerce adapters (PY-39).

Products and source aliases are read-only for `supportiq_app`; `cart_items` is read/write
scoped to the caller's customer ID; `orders`, `order_lines`, and `shipments` allow simulated
demo inserts plus trigger-guarded `processing -> cancelled` updates (ADR-0040). Order IDs,
tracking codes, transaction IDs, recipients, and everything about an order are Confidential;
products are Public.
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, Date, DateTime, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class CommerceTables(DeclarativeBase): ...


class CustomerRow(CommerceTables):
    """A row of `customers`: a simulated shopper, all Confidential except the ID."""

    __tablename__ = "customers"

    customer_id: Mapped[UUID] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    phone: Mapped[str] = mapped_column(Text)
    external_customer_code: Mapped[str | None] = mapped_column(Text)


class ProductRow(CommerceTables):
    """A row of `products`, Public."""

    __tablename__ = "products"

    product_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    price_amount_minor: Mapped[int] = mapped_column(BigInteger)
    price_currency: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text)
    image_path: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool]


class ProductSourceAliasRow(CommerceTables):
    """Mapping from each seed `PROD-*` alias ID to its canonical `products.product_id`."""

    __tablename__ = "product_source_aliases"

    source_product_id: Mapped[str] = mapped_column(Text, primary_key=True)
    product_id: Mapped[str] = mapped_column(Text)


class CartItemRow(CommerceTables):
    """One product line in a customer's persistent PostgreSQL shopping cart."""

    __tablename__ = "cart_items"

    customer_id: Mapped[UUID] = mapped_column(primary_key=True)
    product_id: Mapped[str] = mapped_column(Text, primary_key=True)
    quantity: Mapped[int]
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OrderRow(CommerceTables):
    """A row of `orders`, seeded from `mock_orders.json` or placed via demo checkout."""

    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(Text, primary_key=True)
    customer_id: Mapped[UUID]
    order_status: Mapped[str] = mapped_column(Text)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    order_total_amount_minor: Mapped[int] = mapped_column(BigInteger)
    order_total_currency: Mapped[str] = mapped_column(Text)
    shipping_cost_amount_minor: Mapped[int] = mapped_column(BigInteger)
    shipping_cost_currency: Mapped[str] = mapped_column(Text)
    shipping_address: Mapped[str | None] = mapped_column(Text)
    transaction_id: Mapped[str | None] = mapped_column(Text)
    payment_method: Mapped[str | None] = mapped_column(Text)
    payment_status: Mapped[str | None] = mapped_column(Text)
    payment_reconciliation_note: Mapped[str | None] = mapped_column(Text)
    can_cancel: Mapped[bool]
    cancel_note: Mapped[str | None] = mapped_column(Text)
    is_eligible_for_return: Mapped[bool | None]
    return_deadline_note: Mapped[str | None] = mapped_column(Text)
    is_warranty_active: Mapped[bool | None]
    warranty_expiry_date: Mapped[date | None] = mapped_column(Date)
    source_customer_code: Mapped[str | None] = mapped_column(Text)
    recipient_name: Mapped[str | None] = mapped_column(Text)
    recipient_phone: Mapped[str | None] = mapped_column(Text)
    source_kind: Mapped[str] = mapped_column(Text)


class OrderLineRow(CommerceTables):
    """A row of `order_lines`: a product appears at most once in an order."""

    __tablename__ = "order_lines"
    __table_args__ = (UniqueConstraint("order_id", "product_id"),)

    order_id: Mapped[str] = mapped_column(Text, primary_key=True)
    line_number: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int]
    source_product_id: Mapped[str | None] = mapped_column(Text)
    unit_price_minor: Mapped[int | None] = mapped_column(BigInteger)


class ShipmentRow(CommerceTables):
    """A row of `shipments`: at most one per order."""

    __tablename__ = "shipments"

    shipment_id: Mapped[UUID] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(Text)
    shipment_status: Mapped[str] = mapped_column(Text)
    tracking_code: Mapped[str | None] = mapped_column(Text)
    estimated_delivery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    carrier: Mapped[str | None] = mapped_column(Text)
    estimated_delivery_note: Mapped[str | None] = mapped_column(Text)


class ShipmentEventRow(CommerceTables):
    """One historical carrier tracking update of a shipment."""

    __tablename__ = "shipment_events"
    __table_args__ = (UniqueConstraint("shipment_id", "sequence_no"),)

    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    shipment_id: Mapped[UUID]
    sequence_no: Mapped[int]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_text: Mapped[str] = mapped_column(Text)


class RefundRow(CommerceTables):
    """A row of `refunds`: at most one per order."""

    __tablename__ = "refunds"

    refund_id: Mapped[UUID] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(Text)
    refund_status: Mapped[str] = mapped_column(Text)
    refund_amount_minor: Mapped[int] = mapped_column(BigInteger)
    refund_currency: Mapped[str] = mapped_column(Text)
    refund_requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    destination: Mapped[str | None] = mapped_column(Text)
    expected_refund_time_note: Mapped[str | None] = mapped_column(Text)
