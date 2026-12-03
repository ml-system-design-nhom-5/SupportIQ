"""The wiring of commerce: its stores, use cases, and router (ARCH-21)."""

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.adapters.audit_log import PostgresAuditLog
from app.commerce import (
    CancelShopOrder,
    CreateShopOrder,
    DeleteShopCartItem,
    GetShopCart,
    GetShopOrder,
    GetShopProduct,
    ListShopOrders,
    ListShopProducts,
    ShopCartPorts,
    ShopOrderWritePorts,
    ShopOrderWriteStores,
    UpsertShopCartItem,
)
from app.commerce.adapters.commerce_gateway import PostgresCommerceGateway
from app.commerce.adapters.shop_store import PostgresShopCommerceStore
from app.commerce.api.shop import (
    ShopCommerceRoutes,
    build_shop_commerce_router,
    render_order_response,
)
from app.composition_root.accounts_wiring import AccountsWiring
from app.composition_root.shared_ports import SharedPorts
from app.idempotency.adapters.idempotency_store import PostgresIdempotencyStore
from app.platform.adapters.database import SqlAlchemyTransactionRunner


def build_shop_order_write_stores(session: AsyncSession) -> ShopOrderWriteStores:
    """Build the stores shared by simulated order creation and cancellation."""
    return ShopOrderWriteStores(
        commerce=PostgresShopCommerceStore(session),
        idempotency=PostgresIdempotencyStore(session),
        audit=PostgresAuditLog(session),
    )


def wire_commerce(
    session_factory: async_sessionmaker[AsyncSession],
    shared: SharedPorts,
    accounts: AccountsWiring,
) -> APIRouter:
    """Create the commerce use cases and router."""
    read_transactions = SqlAlchemyTransactionRunner(session_factory, PostgresCommerceGateway)
    cart_transactions = SqlAlchemyTransactionRunner(session_factory, PostgresShopCommerceStore)
    order_write_transactions = SqlAlchemyTransactionRunner(
        session_factory, build_shop_order_write_stores
    )
    cart_ports = ShopCartPorts(
        authorizer=accounts.authorizer, clock=shared.clock, events=shared.events
    )
    order_write_ports = ShopOrderWritePorts(
        guard=shared.guard,
        authorizer=accounts.authorizer,
        clock=shared.clock,
        ids=shared.ids,
        traces=shared.traces,
        events=shared.events,
        render_order_response=render_order_response,
    )
    return build_shop_commerce_router(
        ShopCommerceRoutes(
            list_products=ListShopProducts(read_transactions, accounts.authorizer),
            get_product=GetShopProduct(read_transactions, accounts.authorizer),
            get_cart=GetShopCart(cart_transactions, accounts.authorizer),
            upsert_cart_item=UpsertShopCartItem(cart_transactions, cart_ports),
            delete_cart_item=DeleteShopCartItem(cart_transactions, cart_ports),
            list_orders=ListShopOrders(read_transactions, accounts.authorizer),
            create_order=CreateShopOrder(order_write_transactions, order_write_ports),
            get_order=GetShopOrder(read_transactions, accounts.authorizer),
            cancel_order=CancelShopOrder(order_write_transactions, order_write_ports),
            guards=accounts.guards,
        )
    )
