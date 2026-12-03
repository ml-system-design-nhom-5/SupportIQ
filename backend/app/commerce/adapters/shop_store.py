"""PostgreSQL persistence for shopping cart items and simulated demo orders (ADR-0038)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import collate, delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts import CustomerId
from app.commerce.adapters.order_rows import load_order_details
from app.commerce.adapters.tables import (
    CartItemRow,
    OrderLineRow,
    OrderRow,
    ProductRow,
    ShipmentRow,
)
from app.commerce.domain import (
    DEFAULT_CURRENCY,
    DEMO_CANCEL_NOTE,
    DEMO_CARRIER,
    DEMO_ESTIMATED_DELIVERY_NOTE,
    Cart,
    CartItem,
    Money,
    NewDemoOrder,
    Order,
    OrderId,
    OrderLine,
    OrderStatus,
    Product,
    ProductId,
    Shipment,
    ShipmentStatus,
)
from app.platform import UnexpectedFailureError, is_storable_text
from app.platform.persistence import BYTE_ORDER_COLLATION


class PostgresShopCommerceStore:
    """Implement `ShopCommerceStore` scoped strictly to the authenticated caller's customer ID."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load_cart(self, customer_id: CustomerId) -> Cart:
        """Load every active item in the customer's cart ordered by insertion time."""
        rows = (
            await self._session.execute(
                select(CartItemRow, ProductRow)
                .join(ProductRow, ProductRow.product_id == CartItemRow.product_id)
                .where(
                    CartItemRow.customer_id == UUID(customer_id),
                    ProductRow.is_active.is_(True),
                )
                .order_by(
                    CartItemRow.added_at, collate(CartItemRow.product_id, BYTE_ORDER_COLLATION)
                )
            )
        ).all()
        items = tuple(
            CartItem(
                product_id=ProductId(product.product_id),
                name=product.name,
                image_path=product.image_path,
                unit_price=Money(product.price_amount_minor, product.price_currency),
                quantity=cart_row.quantity,
                line_total=Money(
                    product.price_amount_minor * cart_row.quantity, product.price_currency
                ),
            )
            for cart_row, product in rows
        )
        currency = items[0].unit_price.currency if items else DEFAULT_CURRENCY
        subtotal_minor = sum(item.line_total.amount_minor for item in items)
        return Cart(
            items=items,
            item_count=sum(item.quantity for item in items),
            subtotal=Money(subtotal_minor, currency),
        )

    async def load_active_product(self, product_id: ProductId) -> Product | None:
        """Load one active product by ID, returning None if missing, inactive, or unstorable."""
        if not is_storable_text(product_id):
            return None
        row = await self._session.scalar(
            select(ProductRow).where(
                ProductRow.product_id == product_id, ProductRow.is_active.is_(True)
            )
        )
        if row is None:
            return None
        return Product(
            product_id=ProductId(row.product_id),
            name=row.name,
            description=row.description,
            category=row.category,
            price=Money(row.price_amount_minor, row.price_currency),
            image_path=row.image_path,
        )

    async def upsert_cart_item(
        self, customer_id: CustomerId, product_id: ProductId, quantity: int, *, now: datetime
    ) -> Cart:
        """Upsert one product line cleanly while preserving original insertion timestamp."""
        stmt = pg_insert(CartItemRow).values(
            customer_id=UUID(customer_id),
            product_id=product_id,
            quantity=quantity,
            added_at=now,
            updated_at=now,
        )
        await self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CartItemRow.customer_id, CartItemRow.product_id],
                set_={"quantity": quantity, "updated_at": now},
            )
        )
        return await self.load_cart(customer_id)

    async def delete_cart_item(self, customer_id: CustomerId, product_id: ProductId) -> bool:
        """Delete one product line from the caller's cart; return False if absent."""
        if not is_storable_text(product_id):
            return False
        removed = await self._session.scalar(
            delete(CartItemRow)
            .where(
                CartItemRow.customer_id == UUID(customer_id), CartItemRow.product_id == product_id
            )
            .returning(CartItemRow.product_id)
        )
        return removed is not None

    async def insert_demo_order(self, customer_id: CustomerId, order: NewDemoOrder) -> Order:
        """Persist a new `shop_demo` processing order, its lines, and its shipment."""
        await self._session.execute(
            insert(OrderRow).values(
                order_id=order.order_id,
                customer_id=UUID(customer_id),
                order_status=OrderStatus.PROCESSING.value,
                placed_at=order.placed_at,
                order_total_amount_minor=order.order_total.amount_minor,
                order_total_currency=order.order_total.currency,
                shipping_cost_amount_minor=order.shipping_cost.amount_minor,
                shipping_cost_currency=order.shipping_cost.currency,
                shipping_address=None,
                transaction_id=None,
                payment_method=order.payment_method,
                payment_status=order.payment_status.value,
                payment_reconciliation_note=None,
                can_cancel=True,
                cancel_note=DEMO_CANCEL_NOTE,
                is_eligible_for_return=None,
                return_deadline_note=None,
                is_warranty_active=None,
                warranty_expiry_date=None,
                source_customer_code=None,
                recipient_name=None,
                recipient_phone=None,
                source_kind="shop_demo",
            )
        )
        await self._session.execute(
            insert(OrderLineRow),
            [
                {
                    "order_id": order.order_id,
                    "line_number": line_number,
                    "product_id": item.product_id,
                    "quantity": item.quantity,
                    "source_product_id": None,
                    "unit_price_minor": item.unit_price.amount_minor,
                }
                for line_number, item in enumerate(order.cart_items, start=1)
            ],
        )
        await self._session.execute(
            insert(ShipmentRow).values(
                shipment_id=order.shipment_id,
                order_id=order.order_id,
                shipment_status=ShipmentStatus.NOT_SHIPPED.value,
                tracking_code=None,
                estimated_delivery_at=None,
                delivered_at=None,
                carrier=DEMO_CARRIER,
                estimated_delivery_note=DEMO_ESTIMATED_DELIVERY_NOTE,
            )
        )
        return Order(
            order_id=order.order_id,
            status=OrderStatus.PROCESSING,
            placed_at=order.placed_at,
            order_total=order.order_total,
            shipping_cost=order.shipping_cost,
            lines=tuple(
                OrderLine(
                    product_id=item.product_id,
                    product_name=item.name,
                    quantity=item.quantity,
                    image_path=item.image_path,
                    unit_price=item.unit_price,
                )
                for item in order.cart_items
            ),
            shipment=Shipment(
                status=ShipmentStatus.NOT_SHIPPED,
                carrier=DEMO_CARRIER,
                estimated_delivery_note=DEMO_ESTIMATED_DELIVERY_NOTE,
            ),
            refund=None,
            payment_method=order.payment_method,
            payment_status=order.payment_status,
            can_cancel=True,
            cancel_note=DEMO_CANCEL_NOTE,
        )

    async def clear_cart(self, customer_id: CustomerId) -> None:
        """Delete every cart row of the caller."""
        await self._session.execute(
            delete(CartItemRow).where(CartItemRow.customer_id == UUID(customer_id))
        )

    async def load_order(self, customer_id: CustomerId, order_id: OrderId) -> Order | None:
        """Load one order owned by the customer with a row lock for safe state transition."""
        if not is_storable_text(order_id):
            return None
        row = await self._session.scalar(
            select(OrderRow)
            .where(OrderRow.order_id == order_id, OrderRow.customer_id == UUID(customer_id))
            .with_for_update()
        )
        if row is None:
            return None
        (order,) = await load_order_details(self._session, [row])
        return order

    async def mark_order_cancelled(self, customer_id: CustomerId, order_id: OrderId) -> Order:
        """Transition an eligible `processing` order to `cancelled` and clear `can_cancel`."""
        await self._session.execute(
            update(OrderRow)
            .where(OrderRow.order_id == order_id, OrderRow.customer_id == UUID(customer_id))
            .values(order_status=OrderStatus.CANCELLED.value, can_cancel=False)
        )
        row = await self._session.scalar(
            select(OrderRow).where(
                OrderRow.order_id == order_id, OrderRow.customer_id == UUID(customer_id)
            )
        )
        if row is None:
            raise UnexpectedFailureError
        (order,) = await load_order_details(self._session, [row])
        return order
