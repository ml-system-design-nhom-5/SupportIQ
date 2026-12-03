"""The shop's catalog, shopping cart, and simulated order routes (ADR-0040)."""

from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import MISSING

from app.accounts import AuthenticatedSession, OperationId
from app.commerce.application import (
    CancelShopOrder,
    CreateShopOrder,
    DeleteShopCartItem,
    GetShopCart,
    GetShopOrder,
    GetShopProduct,
    ListShopOrders,
    ListShopProducts,
    UpsertShopCartItem,
)
from app.commerce.domain import (
    Cart,
    CartItem,
    Money,
    Order,
    OrderId,
    OrderLine,
    OrderPage,
    Product,
    ProductId,
    ProductPage,
    ProductPosition,
    Refund,
    Shipment,
    ShipmentEvent,
)
from app.generated import (
    CreateShopOrderRequest,
    ShipmentTimelineEvent,
    ShopCartItemView,
    ShopCartView,
    ShopOrderLine,
    ShopOrderPage,
    ShopOrderView,
    ShopProductPage,
    ShopProductView,
    ShopRefundView,
    ShopShipmentView,
    UpsertShopCartItemRequest,
)
from app.generated import Cursor as ContractCursor
from app.generated import Money as ContractMoney
from app.generated import OrderStatus as ContractOrderStatus
from app.generated import PaymentStatus as ContractPaymentStatus
from app.generated import RefundStatus as ContractRefundStatus
from app.generated import ShipmentStatus as ContractShipmentStatus
from app.idempotency import StoredResponse, parse_idempotency_key
from app.platform.web import (
    IDEMPOTENCY_KEY_HEADER,
    WebGuards,
    decode_cursor,
    encode_cursor,
    format_timestamp,
    json_response,
    parse_json_body,
    parse_limit,
    provide,
    render_json,
    stored_json_response,
)

LIST_PRODUCTS_OPERATION = OperationId.LIST_SHOP_PRODUCTS.value
LIST_ORDERS_OPERATION = OperationId.LIST_SHOP_ORDERS.value
CURSOR_NAME_FIELD = "name"
CURSOR_PRODUCT_FIELD = "product_id"
CURSOR_POSITION_FIELD = "position"
FIRST_POSITION = 0


@dataclass(frozen=True, slots=True)
class ShopCommerceRoutes:
    """Use cases and security dependencies needed by the shop router."""

    list_products: ListShopProducts
    get_product: GetShopProduct
    get_cart: GetShopCart
    upsert_cart_item: UpsertShopCartItem
    delete_cart_item: DeleteShopCartItem
    list_orders: ListShopOrders
    create_order: CreateShopOrder
    get_order: GetShopOrder
    cancel_order: CancelShopOrder
    guards: WebGuards[AuthenticatedSession]


def _optional_text(value: str | None) -> str | MISSING:
    return MISSING if value is None else value


def _optional_bool(value: bool | None) -> bool | MISSING:
    return MISSING if value is None else value


def to_money(money: Money) -> ContractMoney:
    return ContractMoney(amount_minor=money.amount_minor, currency=money.currency)


def to_product_view(product: Product) -> ShopProductView:
    return ShopProductView(
        product_id=product.product_id,
        name=product.name,
        description=product.description,
        category=product.category,
        image_path=product.image_path,
        price=to_money(product.price),
    )


def _to_cart_item_view(item: CartItem) -> ShopCartItemView:
    return ShopCartItemView(
        product_id=item.product_id,
        name=item.name,
        image_path=item.image_path,
        unit_price=to_money(item.unit_price),
        quantity=item.quantity,
        line_total=to_money(item.line_total),
    )


def to_cart_view(cart: Cart) -> ShopCartView:
    return ShopCartView(
        items=[_to_cart_item_view(item) for item in cart.items],
        item_count=cart.item_count,
        subtotal=to_money(cart.subtotal),
    )


def _to_timeline_events(
    events: tuple[ShipmentEvent, ...],
) -> list[ShipmentTimelineEvent] | MISSING:
    if not events:
        return MISSING
    return [
        ShipmentTimelineEvent(
            occurred_at=format_timestamp(event.occurred_at), status_text=event.status_text
        )
        for event in events
    ]


def to_shipment_view(shipment: Shipment) -> ShopShipmentView:
    """Map a shipment to the contract; absent fields stay omitted."""
    estimate = shipment.estimated_delivery_at
    delivered = shipment.delivered_at
    return ShopShipmentView(
        shipment_status=ContractShipmentStatus(shipment.status.value),
        estimated_delivery_at=MISSING if estimate is None else format_timestamp(estimate),
        delivered_at=MISSING if delivered is None else format_timestamp(delivered),
        carrier=_optional_text(shipment.carrier),
        tracking_code=_optional_text(shipment.tracking_code),
        estimated_delivery_note=_optional_text(shipment.estimated_delivery_note),
        timeline_events=_to_timeline_events(shipment.timeline_events),
    )


def to_refund_view(refund: Refund) -> ShopRefundView:
    return ShopRefundView(
        refund_status=ContractRefundStatus(refund.status.value),
        refund_amount=to_money(refund.amount),
        refund_requested_at=format_timestamp(refund.requested_at),
        destination=_optional_text(refund.destination),
        expected_refund_time_note=_optional_text(refund.expected_refund_time_note),
    )


def _to_order_line(line: OrderLine) -> ShopOrderLine:
    return ShopOrderLine(
        product_id=line.product_id,
        product_name=line.product_name,
        quantity=line.quantity,
        image_path=_optional_text(line.image_path),
        unit_price=MISSING if line.unit_price is None else to_money(line.unit_price),
    )


def to_order_view(order: Order) -> ShopOrderView:
    """Map an order to `ShopOrderView` without shipping address or non-failed transaction ID."""
    return ShopOrderView(
        order_id=order.order_id,
        order_status=ContractOrderStatus(order.status.value),
        placed_at=format_timestamp(order.placed_at),
        order_total=to_money(order.order_total),
        shipping_cost=to_money(order.shipping_cost),
        lines=[_to_order_line(line) for line in order.lines],
        shipment=to_shipment_view(order.shipment),
        refund=MISSING if order.refund is None else to_refund_view(order.refund),
        payment_method=_optional_text(order.payment_method),
        payment_status=(
            MISSING
            if order.payment_status is None
            else ContractPaymentStatus(order.payment_status.value)
        ),
        payment_transaction_id=_optional_text(order.payment_transaction_id),
        payment_reconciliation_note=_optional_text(order.payment_reconciliation_note),
        can_cancel=order.can_cancel,
        cancel_note=_optional_text(order.cancel_note),
        is_eligible_for_return=_optional_bool(order.is_eligible_for_return),
        return_deadline_note=_optional_text(order.return_deadline_note),
        is_warranty_active=_optional_bool(order.is_warranty_active),
        warranty_expiry_date=(
            MISSING
            if order.warranty_expiry_date is None
            else order.warranty_expiry_date.isoformat()
        ),
    )


def render_order_response(order: Order, status_code: int) -> StoredResponse:
    """Render and store an idempotent order creation or cancellation response."""
    return StoredResponse(status_code, render_json(to_order_view(order)))


def to_product_page(page: ProductPage) -> ShopProductPage:
    """Map a page of products to the contract."""
    position = page.next_position
    next_cursor: ContractCursor | MISSING = MISSING
    if position is not None:
        next_cursor = ContractCursor(
            encode_cursor(
                LIST_PRODUCTS_OPERATION,
                {CURSOR_NAME_FIELD: position.name, CURSOR_PRODUCT_FIELD: position.product_id},
            )
        )
    return ShopProductPage(
        items=[to_product_view(product) for product in page.items], next_cursor=next_cursor
    )


def to_order_page(page: OrderPage) -> ShopOrderPage:
    """Map a page of orders to the contract."""
    next_cursor: ContractCursor | MISSING = MISSING
    if page.next_position is not None:
        next_cursor = ContractCursor(
            encode_cursor(LIST_ORDERS_OPERATION, {CURSOR_POSITION_FIELD: page.next_position})
        )
    return ShopOrderPage(
        items=[to_order_view(order) for order in page.items], next_cursor=next_cursor
    )


def parse_product_cursor(raw: str | None) -> ProductPosition | None:
    """Read the cursor of `listShopProducts`."""
    fields = decode_cursor(
        raw, LIST_PRODUCTS_OPERATION, frozenset({CURSOR_NAME_FIELD, CURSOR_PRODUCT_FIELD})
    )
    if fields is None:
        return None
    return ProductPosition(
        fields.text(CURSOR_NAME_FIELD), ProductId(fields.text(CURSOR_PRODUCT_FIELD))
    )


def parse_order_cursor(raw: str | None) -> int:
    """Read the cursor of `listShopOrders`."""
    fields = decode_cursor(raw, LIST_ORDERS_OPERATION, frozenset({CURSOR_POSITION_FIELD}))
    return FIRST_POSITION if fields is None else fields.natural_number(CURSOR_POSITION_FIELD)


def build_shop_commerce_router(routes: ShopCommerceRoutes) -> APIRouter:
    """Build the router for catalog browsing, customer cart CRUD, demo checkout, and orders."""
    router = APIRouter()
    _add_catalog_routes(router, routes)
    _add_cart_routes(router, routes)
    _add_order_routes(router, routes)
    return router


def _add_catalog_routes(router: APIRouter, routes: ShopCommerceRoutes) -> None:
    current_session = Depends(routes.guards.current_session)
    list_products = Depends(provide(routes.list_products))
    get_product = Depends(provide(routes.get_product))

    @router.get("/v1/shop/products", status_code=HTTPStatus.OK)
    async def handle_list_shop_products(
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[ListShopProducts, list_products],
        limit: Annotated[str | None, Query()] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> Response:
        customer = use_case.authorize(session.principal)
        page = await use_case.execute(customer, parse_product_cursor(cursor), parse_limit(limit))
        return json_response(to_product_page(page))

    @router.get("/v1/shop/products/{product_id}", status_code=HTTPStatus.OK)
    async def handle_get_shop_product(
        product_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[GetShopProduct, get_product],
    ) -> Response:
        product = await use_case.execute(session.principal, ProductId(product_id))
        return json_response(to_product_view(product))


def _add_cart_routes(router: APIRouter, routes: ShopCommerceRoutes) -> None:
    check_origin = Depends(routes.guards.check_origin)
    current_session = Depends(routes.guards.current_session)
    get_cart = Depends(provide(routes.get_cart))
    upsert_item = Depends(provide(routes.upsert_cart_item))
    delete_item = Depends(provide(routes.delete_cart_item))

    @router.get("/v1/shop/cart", status_code=HTTPStatus.OK)
    async def handle_get_shop_cart(
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[GetShopCart, get_cart],
    ) -> Response:
        customer = use_case.authorize(session.principal)
        cart = await use_case.execute(customer)
        return json_response(to_cart_view(cart))

    @router.put(
        "/v1/shop/cart/items/{product_id}", status_code=HTTPStatus.OK, dependencies=[check_origin]
    )
    async def handle_upsert_shop_cart_item(
        product_id: str,
        request: Request,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[UpsertShopCartItem, upsert_item],
    ) -> Response:
        customer = use_case.authorize(session.principal)
        body = await parse_json_body(request, UpsertShopCartItemRequest)
        cart = await use_case.execute(customer, ProductId(product_id), body.quantity)
        return json_response(to_cart_view(cart))

    @router.delete(
        "/v1/shop/cart/items/{product_id}", status_code=HTTPStatus.OK, dependencies=[check_origin]
    )
    async def handle_delete_shop_cart_item(
        product_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[DeleteShopCartItem, delete_item],
    ) -> Response:
        customer = use_case.authorize(session.principal)
        cart = await use_case.execute(customer, ProductId(product_id))
        return json_response(to_cart_view(cart))


def _add_order_routes(router: APIRouter, routes: ShopCommerceRoutes) -> None:
    check_origin = Depends(routes.guards.check_origin)
    current_session = Depends(routes.guards.current_session)
    list_orders = Depends(provide(routes.list_orders))
    create_order = Depends(provide(routes.create_order))
    get_order = Depends(provide(routes.get_order))
    cancel_order = Depends(provide(routes.cancel_order))

    @router.get("/v1/shop/orders", status_code=HTTPStatus.OK)
    async def handle_list_shop_orders(
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[ListShopOrders, list_orders],
        limit: Annotated[str | None, Query()] = None,
        cursor: Annotated[str | None, Query()] = None,
    ) -> Response:
        customer = use_case.authorize(session.principal)
        page = await use_case.execute(customer, parse_order_cursor(cursor), parse_limit(limit))
        return json_response(to_order_page(page))

    @router.post("/v1/shop/orders", status_code=HTTPStatus.CREATED, dependencies=[check_origin])
    async def handle_create_shop_order(
        request: Request,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[CreateShopOrder, create_order],
    ) -> Response:
        customer = use_case.authorize(session.principal)
        key = parse_idempotency_key(request.headers.get(IDEMPOTENCY_KEY_HEADER))
        body = await parse_json_body(request, CreateShopOrderRequest)
        stored = await use_case.execute(customer, str(body.payment_method.value), key)
        return stored_json_response(stored.status_code, stored.body)

    @router.get("/v1/shop/orders/{order_id}", status_code=HTTPStatus.OK)
    async def handle_get_shop_order(
        order_id: str,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[GetShopOrder, get_order],
    ) -> Response:
        order = await use_case.execute(session.principal, OrderId(order_id))
        return json_response(to_order_view(order))

    @router.post(
        "/v1/shop/orders/{order_id}/cancellations",
        status_code=HTTPStatus.CREATED,
        dependencies=[check_origin],
    )
    async def handle_cancel_shop_order(
        order_id: str,
        request: Request,
        session: Annotated[AuthenticatedSession, current_session],
        use_case: Annotated[CancelShopOrder, cancel_order],
    ) -> Response:
        customer = use_case.authorize(session.principal)
        key = parse_idempotency_key(request.headers.get(IDEMPOTENCY_KEY_HEADER))
        stored = await use_case.execute(customer, OrderId(order_id), key)
        return stored_json_response(stored.status_code, stored.body)
