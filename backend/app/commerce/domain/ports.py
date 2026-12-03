"""The commerce ports: read-only `CommerceGateway` and customer-scoped `ShopCommerceStore`."""

from datetime import datetime
from typing import Protocol

from app.accounts import CustomerId
from app.commerce.domain.catalog import (
    Cart,
    NewDemoOrder,
    Order,
    OrderId,
    Product,
    ProductId,
    ProductPosition,
)


class CommerceGateway(Protocol):
    """Read the simulated commerce data; no method writes, and none exists to write."""

    async def load_products(self, after: ProductPosition | None, limit: int) -> tuple[Product, ...]:
        """Load active products by name, then product ID, by code point."""
        ...

    async def load_product(self, product_id: ProductId) -> Product | None:
        """Load one active product, or None when it is unknown or inactive."""
        ...

    async def load_orders(
        self, customer_id: CustomerId, *, position: int, limit: int
    ) -> tuple[Order, ...]:
        """Load the orders of one customer, newest first, then by order ID."""
        ...

    async def load_order(self, customer_id: CustomerId, order_id: OrderId) -> Order | None:
        """Load one order of one customer, or None when unknown or another customer's."""
        ...

    async def is_order_of_customer(self, customer_id: CustomerId, order_id: OrderId) -> bool:
        """Tell whether an order exists and belongs to a customer."""
        ...


class ShopCommerceStore(Protocol):
    """Read/write persistence for the customer-facing shopping cart and demo order actions."""

    async def load_cart(self, customer_id: CustomerId) -> Cart:
        """Load every item of the customer's cart ordered by insertion time ascending."""
        ...

    async def load_active_product(self, product_id: ProductId) -> Product | None:
        """Load one active catalog product, or None when unknown or inactive."""
        ...

    async def upsert_cart_item(
        self, customer_id: CustomerId, product_id: ProductId, quantity: int, *, now: datetime
    ) -> Cart:
        """Insert or update the quantity of one product in the customer's cart."""
        ...

    async def delete_cart_item(self, customer_id: CustomerId, product_id: ProductId) -> bool:
        """Delete one product from the customer's cart; return False when absent."""
        ...

    async def insert_demo_order(self, customer_id: CustomerId, order: NewDemoOrder) -> Order:
        """Persist a simulated order, its lines, and its initial shipment."""
        ...

    async def clear_cart(self, customer_id: CustomerId) -> None:
        """Empty every item in the customer's cart after order creation."""
        ...

    async def load_order(self, customer_id: CustomerId, order_id: OrderId) -> Order | None:
        """Load one order owned by the customer, locking its row when present."""
        ...

    async def mark_order_cancelled(self, customer_id: CustomerId, order_id: OrderId) -> Order:
        """Transition an eligible `processing` order to `cancelled` and clear `can_cancel`."""
        ...
