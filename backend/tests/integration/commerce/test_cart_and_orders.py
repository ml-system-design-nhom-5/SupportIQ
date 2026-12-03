"""Integration tests of the PostgreSQL shopping cart, demo checkout, and order cancellation."""

from http import HTTPStatus
from uuid import UUID

import pytest

from tests.integration.application import RunningBackend, session_headers
from tests.integration.builders import AccountSpec, DatabaseBuilder, LineSpec, OrderSpec

pytestmark = pytest.mark.anyio

CART = "/v1/shop/cart"
ORDERS = "/v1/shop/orders"
KEY_1 = "00000000-0000-4000-8000-000000000201"
KEY_2 = "00000000-0000-4000-8000-000000000202"
KEY_3 = "00000000-0000-4000-8000-000000000203"
ADDED_QUANTITY = 2
EXPECTED_TUMBLER_ORDER_TOTAL_MINOR = 662_000
EXPECTED_SHIPPING_COST_MINOR = 22_000


@pytest.fixture
async def customer(builder: DatabaseBuilder) -> tuple[UUID, dict[str, str]]:
    account_id, customer_id = await builder.customer_account()
    token = await builder.session(account_id, "customer")
    return customer_id, session_headers(token)


async def test_cart_crud_persists_in_postgres_and_enforces_validation(
    backend: RunningBackend, builder: DatabaseBuilder, customer: tuple[UUID, dict[str, str]]
) -> None:
    _, headers = customer
    product_id = await builder.product(name="Silk Sheet", price_minor=690_000)

    initial = await backend.client.get(CART, headers=headers)
    assert initial.status_code == HTTPStatus.OK
    assert initial.json() == {
        "items": [],
        "item_count": 0,
        "subtotal": {"amount_minor": 0, "currency": "VND"},
    }

    added = await backend.client.put(
        f"{CART}/items/{product_id}", json={"quantity": ADDED_QUANTITY}, headers=headers
    )
    assert added.status_code == HTTPStatus.OK
    assert added.json()["item_count"] == ADDED_QUANTITY
    assert added.json()["subtotal"] == {"amount_minor": 1_380_000, "currency": "USD"}

    reloaded = await backend.client.get(CART, headers=headers)
    assert reloaded.json() == added.json()

    invalid_qty = await backend.client.put(
        f"{CART}/items/{product_id}", json={"quantity": 100}, headers=headers
    )
    assert invalid_qty.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

    missing = await backend.client.put(
        f"{CART}/items/missing%00id", json={"quantity": 1}, headers=headers
    )
    assert missing.status_code == HTTPStatus.NOT_FOUND

    deleted = await backend.client.delete(f"{CART}/items/{product_id}", headers=headers)
    assert deleted.status_code == HTTPStatus.OK
    assert deleted.json()["item_count"] == 0

    deleted_again = await backend.client.delete(f"{CART}/items/{product_id}", headers=headers)
    assert deleted_again.status_code == HTTPStatus.NOT_FOUND


async def test_create_order_from_cart_is_atomic_idempotent_and_audited(
    backend: RunningBackend, builder: DatabaseBuilder, customer: tuple[UUID, dict[str, str]]
) -> None:
    customer_id, headers = customer
    product_id = await builder.product(name="Tumbler", price_minor=320_000)

    empty_attempt = await backend.client.post(
        ORDERS,
        headers={**headers, "Idempotency-Key": KEY_1},
        json={"payment_method": "COD (Cash on Delivery)"},
    )
    assert empty_attempt.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert empty_attempt.json()["type"] == "urn:supportiq:problem:invalid-request"

    await backend.client.put(f"{CART}/items/{product_id}", json={"quantity": 2}, headers=headers)

    created = await backend.client.post(
        ORDERS,
        headers={**headers, "Idempotency-Key": KEY_1},
        json={"payment_method": "COD (Cash on Delivery)"},
    )
    replay = await backend.client.post(
        ORDERS,
        headers={**headers, "Idempotency-Key": KEY_1},
        json={"payment_method": "COD (Cash on Delivery)"},
    )
    conflict = await backend.client.post(
        ORDERS,
        headers={**headers, "Idempotency-Key": KEY_1},
        json={"payment_method": "MoMo E-Wallet"},
    )

    assert created.status_code == HTTPStatus.CREATED
    assert replay.status_code == HTTPStatus.CREATED
    assert replay.json() == created.json()
    assert conflict.status_code == HTTPStatus.CONFLICT
    assert conflict.json()["type"] == "urn:supportiq:problem:idempotency-key-reused"

    body = created.json()
    assert body["order_id"].startswith("ORD-DEMO-")
    assert body["order_status"] == "processing"
    assert body["can_cancel"] is True
    assert body["payment_status"] == "pending_cod"
    assert body["order_total"]["amount_minor"] == EXPECTED_TUMBLER_ORDER_TOTAL_MINOR
    assert body["shipping_cost"]["amount_minor"] == EXPECTED_SHIPPING_COST_MINOR

    cart_after = await backend.client.get(CART, headers=headers)
    assert cart_after.json()["item_count"] == 0

    order_count = await builder.scalar(
        "SELECT count(*) FROM orders WHERE customer_id = :customer_id",
        customer_id=customer_id,
    )
    audit_count = await builder.scalar(
        "SELECT count(*) FROM audit_log_entries WHERE event_type = 'order.placed'"
    )
    assert order_count == 1
    assert audit_count == 1


async def test_cancel_order_respects_ownership_status_and_idempotency(
    backend: RunningBackend, builder: DatabaseBuilder, customer: tuple[UUID, dict[str, str]]
) -> None:
    customer_id, headers = customer
    other_customer = await builder.customer(display_name="Other Shopper")
    product_id = await builder.product(name="Lamp", price_minor=100_000)
    other_order = await builder.order(
        other_customer,
        OrderSpec(lines=(LineSpec(product_id),), order_status="processing", can_cancel=True),
    )
    shipped_order = await builder.order_of_one_product(customer_id)
    del shipped_order

    await backend.client.put(f"{CART}/items/{product_id}", json={"quantity": 1}, headers=headers)
    placed = await backend.client.post(
        ORDERS,
        headers={**headers, "Idempotency-Key": KEY_1},
        json={"payment_method": "MoMo E-Wallet"},
    )
    own_order_id = placed.json()["order_id"]

    foreign = await backend.client.post(
        f"{ORDERS}/{other_order}/cancellations",
        headers={**headers, "Idempotency-Key": KEY_2},
    )
    assert foreign.status_code == HTTPStatus.NOT_FOUND

    cancelled = await backend.client.post(
        f"{ORDERS}/{own_order_id}/cancellations",
        headers={**headers, "Idempotency-Key": KEY_2},
    )
    assert cancelled.status_code == HTTPStatus.CREATED
    assert cancelled.json()["order_status"] == "cancelled"
    assert cancelled.json()["can_cancel"] is False

    second_attempt = await backend.client.post(
        f"{ORDERS}/{own_order_id}/cancellations",
        headers={**headers, "Idempotency-Key": KEY_3},
    )
    assert second_attempt.status_code == HTTPStatus.CONFLICT
    assert second_attempt.json()["type"] == "urn:supportiq:problem:order-not-cancellable"

    audit_count = await builder.scalar(
        "SELECT count(*) FROM audit_log_entries WHERE event_type = 'order.cancelled'"
    )
    assert audit_count == 1


async def test_staff_role_cannot_access_cart_or_checkout(
    backend: RunningBackend, builder: DatabaseBuilder
) -> None:
    staff_id = await builder.account(AccountSpec("staff"))
    staff_token = await builder.session(staff_id, "staff")
    product_id = await builder.product(name="Desk Fan")

    res = await backend.client.put(
        f"{CART}/items/{product_id}",
        json={"quantity": 1},
        headers=session_headers(staff_token),
    )
    assert res.status_code == HTTPStatus.FORBIDDEN
