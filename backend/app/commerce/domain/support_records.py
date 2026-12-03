"""The commerce records that support reads about one customer (backend ticket workflow design).

Every value here is Confidential except the identifiers that the backend foundation design
marks Internal, so no class has a generated `repr` and no value reaches a log, a trace, or an
error (LOG-29).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from app.accounts import CustomerId
from app.commerce.domain.catalog import Order, OrderId


@dataclass(frozen=True, slots=True, repr=False)
class CustomerContact:
    """The personal values of a customer."""

    display_name: str
    email: str
    phone: str


@dataclass(frozen=True, slots=True, repr=False)
class OrderReferences:
    """The identifying values of an order for pseudonymization known-value matching."""

    order_id: OrderId
    tracking_code: str | None
    transaction_id: str | None
    shipping_address: str | None
    recipient_name: str | None = None
    recipient_phone: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class AddressedOrder:
    """An order with its shipping address display value, as only the console shows it."""

    order: Order
    shipping_address: str


class CustomerRecords(Protocol):
    """Read the records of one customer, and the product names, for support (ADR-0013)."""

    async def load_contact(self, customer_id: CustomerId) -> CustomerContact | None:
        """Load the personal values of a customer."""
        ...

    async def load_order_references(
        self, customer_id: CustomerId, order_id: OrderId
    ) -> OrderReferences | None:
        """Load the identifying values of one of the customer's orders."""
        ...

    async def load_product_names(self) -> tuple[str, ...]:
        """Load the name of every active product of the catalog, which is no personal data."""
        ...

    async def load_display_names(
        self, customer_ids: frozenset[CustomerId]
    ) -> Mapping[CustomerId, str]:
        """Load the display names of several customers in one query."""
        ...

    async def load_addressed_orders(
        self, customer_id: CustomerId, ticket_order_id: OrderId | None, other_order_limit: int
    ) -> tuple[AddressedOrder, ...]:
        """Load a ticket's order and the customer's newest other orders, with their addresses."""
        ...
