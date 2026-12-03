"""Unit tests of cart operations, simulated order placement, and cancellation use cases."""

import json
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from uuid import UUID

import pytest

from app.accounts import (
    AccountId,
    Authorizer,
    CustomerId,
    CustomerPrincipal,
    ForbiddenRoleError,
    InternalPrincipal,
    InternalRole,
)
from app.audit import AuditEventType
from app.commerce import (
    CancelShopOrder,
    Cart,
    CartEmptyError,
    CartItem,
    CartItemNotFoundError,
    CartLimitExceededError,
    CreateShopOrder,
    DeleteShopCartItem,
    GetShopCart,
    Money,
    NewDemoOrder,
    Order,
    OrderId,
    OrderLine,
    OrderNotCancellableError,
    OrderNotFoundError,
    OrderStatus,
    PaymentStatus,
    Product,
    ProductId,
    ProductNotFoundError,
    Shipment,
    ShipmentStatus,
    ShopCartPorts,
    ShopOrderWritePorts,
    ShopOrderWriteStores,
    UpsertShopCartItem,
)
from app.commerce.domain import (
    DEFAULT_CURRENCY,
    DEMO_CANCEL_NOTE,
    DEMO_CARRIER,
    DEMO_ESTIMATED_DELIVERY_NOTE,
    MAX_CART_DISTINCT_ITEMS,
)
from app.idempotency import IdempotencyGuard, IdempotencyKey, StoredResponse
from app.platform import EventName
from tests.unit.audit.fakes import FakeAuditLog
from tests.unit.idempotency.fakes import FakeIdempotencyStore
from tests.unit.platform.fakes import (
    FAKE_CLOCK_START,
    FakeClock,
    FakeTransactionRunner,
    FixedTraceContext,
    RecordingEventRecorder,
    SequentialIdGenerator,
)

CUSTOMER_ACCOUNT = AccountId("20000000-0000-4000-8000-000000000001")
CUSTOMER_ID = CustomerId("10000000-0000-4000-8000-000000000001")
CUSTOMER = CustomerPrincipal(CUSTOMER_ACCOUNT, CUSTOMER_ID)
STAFF = InternalPrincipal(AccountId("20000000-0000-4000-8000-000000000011"), InternalRole.STAFF)
PRODUCT_A = ProductId("prod-silk-bed-sheet")
PRODUCT_B = ProductId("prod-vacuum-tumbler")
KEY_1 = IdempotencyKey(UUID("00000000-0000-4000-8000-000000000101"))
KEY_2 = IdempotencyKey(UUID("00000000-0000-4000-8000-000000000102"))
KEY_3 = IdempotencyKey(UUID("00000000-0000-4000-8000-000000000103"))
KEY_4 = IdempotencyKey(UUID("00000000-0000-4000-8000-000000000104"))


@dataclass(slots=True)
class FakeShopCommerceStore:
    """In-memory fake of `ShopCommerceStore`."""

    products: dict[ProductId, Product] = field(default_factory=dict[ProductId, Product])
    carts: dict[CustomerId, dict[ProductId, CartItem]] = field(
        default_factory=dict[CustomerId, dict[ProductId, CartItem]]
    )
    orders: dict[OrderId, tuple[CustomerId, Order]] = field(
        default_factory=dict[OrderId, tuple[CustomerId, Order]]
    )

    async def load_cart(self, customer_id: CustomerId) -> Cart:
        items = tuple(self.carts.get(customer_id, {}).values())
        currency = items[0].unit_price.currency if items else DEFAULT_CURRENCY
        return Cart(
            items=items,
            item_count=sum(item.quantity for item in items),
            subtotal=Money(sum(item.line_total.amount_minor for item in items), currency),
        )

    async def load_active_product(self, product_id: ProductId) -> Product | None:
        return self.products.get(product_id)

    async def upsert_cart_item(
        self, customer_id: CustomerId, product_id: ProductId, quantity: int, *, now: datetime
    ) -> Cart:
        del now
        product = self.products[product_id]
        cart = self.carts.setdefault(customer_id, {})
        cart[product_id] = CartItem(
            product_id=product.product_id,
            name=product.name,
            image_path=product.image_path,
            unit_price=product.price,
            quantity=quantity,
            line_total=Money(product.price.amount_minor * quantity, product.price.currency),
        )
        return await self.load_cart(customer_id)

    async def delete_cart_item(self, customer_id: CustomerId, product_id: ProductId) -> bool:
        cart = self.carts.get(customer_id, {})
        return cart.pop(product_id, None) is not None

    async def insert_demo_order(self, customer_id: CustomerId, order: NewDemoOrder) -> Order:
        created = Order(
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
        self.orders[order.order_id] = (customer_id, created)
        return created

    async def clear_cart(self, customer_id: CustomerId) -> None:
        self.carts.pop(customer_id, None)

    async def load_order(self, customer_id: CustomerId, order_id: OrderId) -> Order | None:
        record = self.orders.get(order_id)
        if record is None or record[0] != customer_id:
            return None
        return record[1]

    async def mark_order_cancelled(self, customer_id: CustomerId, order_id: OrderId) -> Order:
        owner_id, existing = self.orders[order_id]
        assert owner_id == customer_id
        updated = Order(
            order_id=existing.order_id,
            status=OrderStatus.CANCELLED,
            placed_at=existing.placed_at,
            order_total=existing.order_total,
            shipping_cost=existing.shipping_cost,
            lines=existing.lines,
            shipment=existing.shipment,
            refund=existing.refund,
            payment_method=existing.payment_method,
            payment_status=existing.payment_status,
            can_cancel=False,
            cancel_note=existing.cancel_note,
        )
        self.orders[order_id] = (owner_id, updated)
        return updated


def _render_order(order: Order, status_code: int) -> StoredResponse:
    return StoredResponse(
        status_code,
        json.dumps(
            {
                "order_id": order.order_id,
                "order_status": order.status.value,
                "payment_status": None
                if order.payment_status is None
                else order.payment_status.value,
                "can_cancel": order.can_cancel,
            }
        ),
    )


def _sample_products() -> dict[ProductId, Product]:
    return {
        PRODUCT_A: Product(
            PRODUCT_A,
            "Silk Sheet",
            "Soft sheet",
            "Home & Bedding",
            Money(690_000, DEFAULT_CURRENCY),
            "/images/products/silk-bed-sheet.svg",
        ),
        PRODUCT_B: Product(
            PRODUCT_B,
            "Tumbler",
            "Vacuum tumbler",
            "Kitchen",
            Money(320_000, DEFAULT_CURRENCY),
            "/images/products/vacuum-tumbler.svg",
        ),
    }


def _build_cart_use_cases(
    store: FakeShopCommerceStore,
) -> tuple[
    FakeTransactionRunner[FakeShopCommerceStore],
    RecordingEventRecorder,
    GetShopCart,
    UpsertShopCartItem,
    DeleteShopCartItem,
]:
    events = RecordingEventRecorder()
    authorizer = Authorizer(events)
    runner = FakeTransactionRunner(store)
    ports = ShopCartPorts(authorizer=authorizer, clock=FakeClock(), events=events)
    return (
        runner,
        events,
        GetShopCart(runner, authorizer),
        UpsertShopCartItem(runner, ports),
        DeleteShopCartItem(runner, ports),
    )


def _build_order_use_cases(
    store: FakeShopCommerceStore,
) -> tuple[
    FakeTransactionRunner[ShopOrderWriteStores],
    FakeAuditLog,
    RecordingEventRecorder,
    CreateShopOrder,
    CancelShopOrder,
]:
    events = RecordingEventRecorder()
    authorizer = Authorizer(events)
    clock = FakeClock()
    audit = FakeAuditLog()
    stores = ShopOrderWriteStores(commerce=store, idempotency=FakeIdempotencyStore(), audit=audit)
    runner = FakeTransactionRunner(stores)
    ports = ShopOrderWritePorts(
        guard=IdempotencyGuard(clock, retention_ms=60_000),
        authorizer=authorizer,
        clock=clock,
        ids=SequentialIdGenerator(),
        traces=FixedTraceContext(),
        events=events,
        render_order_response=_render_order,
    )
    return runner, audit, events, CreateShopOrder(runner, ports), CancelShopOrder(runner, ports)


@pytest.mark.anyio
async def test_cart_upsert_delete_and_role_checks() -> None:
    store = FakeShopCommerceStore(products=_sample_products())
    runner, events, get_cart, upsert_item, delete_item = _build_cart_use_cases(store)

    with pytest.raises(ForbiddenRoleError):
        upsert_item.authorize(STAFF)

    empty = await get_cart.execute(get_cart.authorize(CUSTOMER))
    assert empty.item_count == 0

    added = await upsert_item.execute(CUSTOMER, PRODUCT_A, 2)
    assert added.subtotal == Money(1_380_000, DEFAULT_CURRENCY)
    assert runner.commit_count == 1
    assert events.of(EventName.SHOP_CART_UPDATED)[0].attributes == {"item_count": 2}

    after_delete = await delete_item.execute(CUSTOMER, PRODUCT_A)
    assert after_delete.item_count == 0

    with pytest.raises(CartItemNotFoundError):
        await delete_item.execute(CUSTOMER, PRODUCT_A)

    with pytest.raises(ProductNotFoundError):
        await upsert_item.execute(CUSTOMER, ProductId("missing"), 1)


@pytest.mark.anyio
async def test_cart_distinct_limit_enforced_only_for_new_products() -> None:
    store = FakeShopCommerceStore(products=_sample_products())
    _, _, _, upsert_item, _ = _build_cart_use_cases(store)
    store.carts[CUSTOMER_ID] = {
        ProductId(f"p-{idx}"): CartItem(
            ProductId(f"p-{idx}"),
            f"Product {idx}",
            "/images/products/placeholder.svg",
            Money(1000, DEFAULT_CURRENCY),
            1,
            Money(1000, DEFAULT_CURRENCY),
        )
        for idx in range(MAX_CART_DISTINCT_ITEMS)
    }

    with pytest.raises(CartLimitExceededError):
        await upsert_item.execute(CUSTOMER, PRODUCT_A, 1)


@pytest.mark.anyio
async def test_create_order_atomic_idempotent_and_empty_cart_refused() -> None:
    store = FakeShopCommerceStore(products=_sample_products())
    _, events, _, upsert_item, _ = _build_cart_use_cases(store)
    runner, audit, order_events, create_order, _ = _build_order_use_cases(store)
    del events

    with pytest.raises(CartEmptyError):
        await create_order.execute(
            create_order.authorize(CUSTOMER), "COD (Cash on Delivery)", KEY_3
        )
    assert runner.rollback_count == 1

    await upsert_item.execute(CUSTOMER, PRODUCT_A, 2)
    first = await create_order.execute(CUSTOMER, "COD (Cash on Delivery)", KEY_1)
    replay = await create_order.execute(CUSTOMER, "COD (Cash on Delivery)", KEY_1)

    assert first == replay
    assert first.status_code == HTTPStatus.CREATED
    payload = json.loads(first.body)
    assert payload["order_status"] == "processing"
    assert payload["payment_status"] == PaymentStatus.PENDING_COD.value
    assert store.carts.get(CUSTOMER_ID, {}) == {}
    assert len(audit.entries) == 1
    assert audit.entries[0].event_type is AuditEventType.ORDER_PLACED
    assert audit.entries[0].ticket_id is None
    assert order_events.of(EventName.ORDER_PLACED)[0].attributes == {"item_count": 2}
    assert runner.commit_count == 1

    await upsert_item.execute(CUSTOMER, PRODUCT_B, 1)
    second = await create_order.execute(CUSTOMER, "MoMo E-Wallet", KEY_2)
    assert json.loads(second.body)["payment_status"] == PaymentStatus.CAPTURED.value


@pytest.mark.anyio
async def test_cancel_order_handles_not_found_non_cancellable_and_idempotency() -> None:
    store = FakeShopCommerceStore(products=_sample_products())
    _, _, _, upsert_item, _ = _build_cart_use_cases(store)
    _, audit, events, create_order, cancel_order = _build_order_use_cases(store)
    await upsert_item.execute(CUSTOMER, PRODUCT_A, 1)
    placed = json.loads((await create_order.execute(CUSTOMER, "MoMo E-Wallet", KEY_1)).body)
    order_id = OrderId(placed["order_id"])

    with pytest.raises(OrderNotFoundError):
        await cancel_order.execute(CUSTOMER, OrderId("ORD-9999"), KEY_3)

    shipped_id = OrderId("ORD-1001")
    store.orders[shipped_id] = (
        CUSTOMER_ID,
        Order(
            shipped_id,
            OrderStatus.SHIPPED,
            FAKE_CLOCK_START,
            Money(100, DEFAULT_CURRENCY),
            Money(0, DEFAULT_CURRENCY),
            (),
            Shipment(ShipmentStatus.IN_TRANSIT),
            None,
            can_cancel=False,
        ),
    )
    with pytest.raises(OrderNotCancellableError):
        await cancel_order.execute(CUSTOMER, shipped_id, KEY_4)

    first = await cancel_order.execute(CUSTOMER, order_id, KEY_2)
    replay = await cancel_order.execute(CUSTOMER, order_id, KEY_2)

    assert first == replay
    assert json.loads(first.body)["order_status"] == "cancelled"
    assert json.loads(first.body)["can_cancel"] is False
    assert audit.entries[-1].event_type is AuditEventType.ORDER_CANCELLED
    assert events.names().count(EventName.ORDER_CANCELLED) == 1
