"""Rating the reply of a shop ticket over HTTP against PostgreSQL (ADR-0038, SEC-17, ERR-15).

A customer rates the reply of their own ticket once, with 1 to 5 stars, after staff sent it. The
rating, its audit entry, and the stored response commit together, and nothing can change it.
"""

from http import HTTPStatus
from uuid import UUID, uuid4

import httpx
import pytest

from tests.integration.application import RunningBackend, session_headers
from tests.integration.builders import AccountSpec, DatabaseBuilder
from tests.integration.reports.report_rows import load_report
from tests.integration.tickets.shop_requests import (
    KEY,
    OTHER_KEY,
    TICKETS,
    send_reply,
    sign_in_as_new_customer,
)

pytestmark = pytest.mark.anyio

STARS = 4
FIRST_STARS = 5


async def rate(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    ticket_id: str,
    *,
    stars: object = STARS,
    key: str = KEY,
) -> httpx.Response:
    return await client.post(
        f"{TICKETS}/{ticket_id}/rating",
        json={"stars": stars},
        headers={**headers, "Idempotency-Key": key},
    )


async def replied_ticket(
    backend: RunningBackend, builder: DatabaseBuilder, customer_id: UUID, order_id: str
) -> str:
    ticket_id = await builder.ticket(customer_id, order_id)
    sent = await send_reply(backend.client, builder, ticket_id)
    assert sent.status_code == HTTPStatus.CREATED
    return ticket_id


async def test_customer_rates_the_reply_once_and_reads_the_rating_back(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)

    response = await rate(backend.client, headers, ticket_id)
    read = await backend.client.get(f"{TICKETS}/{ticket_id}", headers=headers)

    assert response.status_code == HTTPStatus.CREATED
    assert response.json()["rating"]["stars"] == STARS
    assert read.json() == response.json()
    assert await builder.scalar("SELECT count(*) FROM reply_ratings") == 1
    assert await builder.scalar(
        "SELECT data->>'stars' FROM audit_log_entries WHERE event_type = 'reply.rated'"
    ) == str(STARS)


async def test_a_repeat_with_the_same_key_returns_the_first_response(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)

    first = await rate(backend.client, headers, ticket_id)
    repeat = await rate(backend.client, headers, ticket_id)

    assert repeat.status_code == HTTPStatus.CREATED
    assert repeat.json() == first.json()
    assert await builder.scalar("SELECT count(*) FROM reply_ratings") == 1


async def test_a_second_rating_is_refused_and_the_first_stays(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)
    await rate(backend.client, headers, ticket_id, stars=FIRST_STARS)

    second = await rate(backend.client, headers, ticket_id, stars=1, key=OTHER_KEY)

    assert second.status_code == HTTPStatus.CONFLICT
    assert second.json()["type"] == "urn:supportiq:problem:invalid-ticket-state"
    assert await builder.scalar("SELECT stars FROM reply_ratings") == FIRST_STARS


async def test_a_ticket_without_a_reply_cannot_be_rated(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
) -> None:
    ticket_id = await builder.ticket(customer_id, order_id)

    response = await rate(backend.client, headers, ticket_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["type"] == "urn:supportiq:problem:invalid-ticket-state"
    assert await builder.scalar("SELECT count(*) FROM reply_ratings") == 0


async def test_another_customers_ticket_is_not_found(
    backend: RunningBackend, builder: DatabaseBuilder, customer_id: UUID, order_id: str
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)
    _, other_headers = await sign_in_as_new_customer(builder)

    response = await rate(backend.client, other_headers, ticket_id)

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert await builder.scalar("SELECT count(*) FROM reply_ratings") == 0


async def test_staff_cannot_rate_a_reply(
    backend: RunningBackend, builder: DatabaseBuilder, customer_id: UUID, order_id: str
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)
    staff = await builder.account(AccountSpec("staff"))

    response = await rate(
        backend.client, session_headers(await builder.session(staff, "staff")), ticket_id
    )

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("stars", [0, 6, 4.5, "4"])
async def test_stars_outside_one_to_five_are_refused(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
    stars: object,
) -> None:
    ticket_id = await replied_ticket(backend, builder, customer_id, order_id)

    response = await rate(backend.client, headers, ticket_id, stars=stars)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert await builder.scalar("SELECT count(*) FROM reply_ratings") == 0


async def test_the_report_counts_the_ratings_of_the_period_without_naming_a_ticket(
    backend: RunningBackend,
    builder: DatabaseBuilder,
    headers: dict[str, str],
    customer_id: UUID,
    order_id: str,
) -> None:
    for stars in (5, 4):
        ticket_id = await replied_ticket(backend, builder, customer_id, order_id)
        await rate(backend.client, headers, ticket_id, stars=stars, key=str(uuid4()))
    manager = await builder.account(AccountSpec("manager"))

    report = await load_report(backend, session_headers(await builder.session(manager, "manager")))

    assert report["reply_ratings"] == {
        "rating_count": 2,
        "average_stars": 4.5,
        "by_stars": [
            {"stars": 5, "rating_count": 1},
            {"stars": 4, "rating_count": 1},
            {"stars": 3, "rating_count": 0},
            {"stars": 2, "rating_count": 0},
            {"stars": 1, "rating_count": 0},
        ],
    }
