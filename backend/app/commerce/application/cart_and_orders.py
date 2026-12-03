"""The shop's cart, simulated checkout, and cancellation use cases (ADR-0038)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from uuid import UUID

from app.accounts import Authorizer, CustomerPrincipal, OperationId, Principal
from app.audit import ActorAccountId, AuditEntry, AuditEntryId, AuditEventType, AuditLog
from app.commerce.domain import (
    DEFAULT_CURRENCY,
    DEMO_SHIPPING_FEE_MINOR,
    MAX_CART_DISTINCT_ITEMS,
    Cart,
    CartEmptyError,
    CartItemNotFoundError,
    CartLimitExceededError,
    Money,
    NewDemoOrder,
    Order,
    OrderId,
    OrderNotCancellableError,
    OrderNotFoundError,
    OrderStatus,
    PaymentStatus,
    ProductId,
    ProductNotFoundError,
    ShopCommerceStore,
)
from app.idempotency import (
    IdempotencyGuard,
    IdempotencyKey,
    IdempotencyStore,
    RepeatedRequest,
    RequesterId,
    StoredResponse,
    build_idempotent_request,
)
from app.platform import (
    Clock,
    EventName,
    EventRecorder,
    IdGenerator,
    TraceContext,
    TransactionRunner,
)


@dataclass(frozen=True, slots=True)
class ShopCartPorts:
    """Ports required by cart mutation use cases."""

    authorizer: Authorizer
    clock: Clock
    events: EventRecorder


@dataclass(frozen=True, slots=True)
class ShopOrderWriteStores:
    """Stores participating in an atomic simulated order placement or cancellation."""

    commerce: ShopCommerceStore
    idempotency: IdempotencyStore
    audit: AuditLog


@dataclass(frozen=True, slots=True)
class ShopOrderWritePorts:
    """Ports required by idempotent order placement and cancellation."""

    guard: IdempotencyGuard
    authorizer: Authorizer
    clock: Clock
    ids: IdGenerator
    traces: TraceContext
    events: EventRecorder
    render_order_response: Callable[[Order, int], StoredResponse]


class GetShopCart:
    """Load the signed-in customer's persistent shopping cart (`getShopCart`)."""

    def __init__(
        self, transactions: TransactionRunner[ShopCommerceStore], authorizer: Authorizer
    ) -> None:
        self._transactions = transactions
        self._authorizer = authorizer

    def authorize(self, principal: Principal) -> CustomerPrincipal:
        """Allow only a customer (SEC-16)."""
        return self._authorizer.require_customer(principal, OperationId.GET_SHOP_CART)

    async def execute(self, customer: CustomerPrincipal) -> Cart:
        """Return the customer's cart items and subtotal."""
        async with self._transactions.begin() as transaction:
            return await transaction.stores.load_cart(customer.customer_id)


class UpsertShopCartItem:
    """Insert or update the quantity of a catalog product in the cart (`upsertShopCartItem`)."""

    def __init__(
        self, transactions: TransactionRunner[ShopCommerceStore], ports: ShopCartPorts
    ) -> None:
        self._transactions = transactions
        self._ports = ports

    def authorize(self, principal: Principal) -> CustomerPrincipal:
        """Allow only a customer before parsing the request body."""
        return self._ports.authorizer.require_customer(principal, OperationId.UPSERT_SHOP_CART_ITEM)

    async def execute(
        self, customer: CustomerPrincipal, product_id: ProductId, quantity: int
    ) -> Cart:
        """Upsert one product line in the caller's cart and return the updated cart."""
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            product = await stores.load_active_product(product_id)
            if product is None:
                raise ProductNotFoundError
            current = await stores.load_cart(customer.customer_id)
            in_cart = any(item.product_id == product_id for item in current.items)
            if not in_cart and len(current.items) >= MAX_CART_DISTINCT_ITEMS:
                raise CartLimitExceededError(MAX_CART_DISTINCT_ITEMS)
            updated = await stores.upsert_cart_item(
                customer.customer_id, product_id, quantity, now=self._ports.clock.now()
            )
            await transaction.commit()
        self._ports.events.record(EventName.SHOP_CART_UPDATED, item_count=updated.item_count)
        return updated


class DeleteShopCartItem:
    """Remove one product from the caller's persistent cart (`deleteShopCartItem`)."""

    def __init__(
        self, transactions: TransactionRunner[ShopCommerceStore], ports: ShopCartPorts
    ) -> None:
        self._transactions = transactions
        self._ports = ports

    def authorize(self, principal: Principal) -> CustomerPrincipal:
        """Allow only a customer before parsing path parameters."""
        return self._ports.authorizer.require_customer(principal, OperationId.DELETE_SHOP_CART_ITEM)

    async def execute(self, customer: CustomerPrincipal, product_id: ProductId) -> Cart:
        """Delete one cart line and return the updated cart, or raise 404 when absent."""
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            if not await stores.delete_cart_item(customer.customer_id, product_id):
                raise CartItemNotFoundError
            updated = await stores.load_cart(customer.customer_id)
            await transaction.commit()
        self._ports.events.record(EventName.SHOP_CART_UPDATED, item_count=updated.item_count)
        return updated


class CreateShopOrder:
    """Place a simulated demo order from the caller's cart (`createShopOrder`)."""

    def __init__(
        self, transactions: TransactionRunner[ShopOrderWriteStores], ports: ShopOrderWritePorts
    ) -> None:
        self._transactions = transactions
        self._ports = ports

    def authorize(self, principal: Principal) -> CustomerPrincipal:
        """Allow only a customer before reading headers or body."""
        return self._ports.authorizer.require_customer(principal, OperationId.CREATE_SHOP_ORDER)

    async def execute(
        self, customer: CustomerPrincipal, payment_method: str, key: IdempotencyKey
    ) -> StoredResponse:
        """Atomically create a `processing` simulated order, clear the cart, and audit it."""
        request = build_idempotent_request(
            RequesterId(customer.account_id),
            OperationId.CREATE_SHOP_ORDER,
            key,
            {"payment_method": payment_method},
        )
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            claim = await self._ports.guard.claim(stores.idempotency, request)
            if isinstance(claim, RepeatedRequest):
                return claim.response
            cart = await stores.commerce.load_cart(customer.customer_id)
            if not cart.items:
                raise CartEmptyError
            order_id = OrderId(f"ORD-DEMO-{self._ports.ids.generate().hex[:8].upper()}")
            order = await stores.commerce.insert_demo_order(
                customer.customer_id,
                _build_new_order(
                    order_id,
                    cart,
                    payment_method,
                    self._ports.clock.now(),
                    shipment_id=self._ports.ids.generate(),
                ),
            )
            await stores.commerce.clear_cart(customer.customer_id)
            await stores.audit.append(self._placed_audit_entry(customer, cart, order))
            response = self._ports.render_order_response(order, HTTPStatus.CREATED.value)
            await stores.idempotency.save_response(request, response)
            await transaction.commit()
        self._ports.events.record(EventName.ORDER_PLACED, item_count=cart.item_count)
        return response

    def _placed_audit_entry(
        self, customer: CustomerPrincipal, cart: Cart, order: Order
    ) -> AuditEntry:
        return AuditEntry(
            entry_id=AuditEntryId(self._ports.ids.generate()),
            occurred_at=order.placed_at,
            event_type=AuditEventType.ORDER_PLACED,
            actor_account_id=ActorAccountId(str(customer.account_id)),
            ticket_id=None,
            trace_id=self._ports.traces.current_trace_id(),
            data={
                "item_count": cart.item_count,
                "total_minor": order.order_total.amount_minor,
                "currency": order.order_total.currency,
            },
        )


class CancelShopOrder:
    """Cancel an eligible `processing` simulated order owned by the caller (`cancelShopOrder`)."""

    def __init__(
        self, transactions: TransactionRunner[ShopOrderWriteStores], ports: ShopOrderWritePorts
    ) -> None:
        self._transactions = transactions
        self._ports = ports

    def authorize(self, principal: Principal) -> CustomerPrincipal:
        """Allow only a customer before reading headers or path parameters."""
        return self._ports.authorizer.require_customer(principal, OperationId.CANCEL_SHOP_ORDER)

    async def execute(
        self, customer: CustomerPrincipal, order_id: OrderId, key: IdempotencyKey
    ) -> StoredResponse:
        """Cancel the caller's eligible order or return 404/409."""
        request = build_idempotent_request(
            RequesterId(customer.account_id),
            OperationId.CANCEL_SHOP_ORDER,
            key,
            {"order_id": order_id},
        )
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            claim = await self._ports.guard.claim(stores.idempotency, request)
            if isinstance(claim, RepeatedRequest):
                return claim.response
            order = await stores.commerce.load_order(customer.customer_id, order_id)
            if order is None:
                raise OrderNotFoundError
            if order.status is not OrderStatus.PROCESSING or not order.can_cancel:
                raise OrderNotCancellableError
            cancelled = await stores.commerce.mark_order_cancelled(customer.customer_id, order_id)
            await stores.audit.append(self._cancelled_audit_entry(customer, order.status))
            response = self._ports.render_order_response(cancelled, HTTPStatus.CREATED.value)
            await stores.idempotency.save_response(request, response)
            await transaction.commit()
        self._ports.events.record(EventName.ORDER_CANCELLED)
        return response

    def _cancelled_audit_entry(
        self, customer: CustomerPrincipal, previous_status: OrderStatus
    ) -> AuditEntry:
        return AuditEntry(
            entry_id=AuditEntryId(self._ports.ids.generate()),
            occurred_at=self._ports.clock.now(),
            event_type=AuditEventType.ORDER_CANCELLED,
            actor_account_id=ActorAccountId(str(customer.account_id)),
            ticket_id=None,
            trace_id=self._ports.traces.current_trace_id(),
            data={"previous_status": previous_status.value},
        )


def _build_new_order(
    order_id: OrderId,
    cart: Cart,
    payment_method: str,
    placed_at: datetime,
    *,
    shipment_id: UUID,
) -> NewDemoOrder:
    payment_status = (
        PaymentStatus.PENDING_COD if payment_method.startswith("COD") else PaymentStatus.CAPTURED
    )
    return NewDemoOrder(
        order_id=order_id,
        shipment_id=shipment_id,
        placed_at=placed_at,
        order_total=Money(
            cart.subtotal.amount_minor + DEMO_SHIPPING_FEE_MINOR,
            cart.subtotal.currency or DEFAULT_CURRENCY,
        ),
        shipping_cost=Money(DEMO_SHIPPING_FEE_MINOR, cart.subtotal.currency or DEFAULT_CURRENCY),
        payment_method=payment_method,
        payment_status=payment_status,
        cart_items=cart.items,
    )
