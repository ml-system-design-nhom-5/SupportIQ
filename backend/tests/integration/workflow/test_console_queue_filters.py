"""Adapter tests of the search and the filters of `PostgresConsoleTicketStore` (TEST-01).

They run against PostgreSQL 17 with `unaccent`. The search matches the ticket ID or the order ID
exactly, or the customer's name in part, ignoring case and accents; `%`, `_`, and the backslash
match themselves. The intent filter matches the intent of the ready analysis of the current
suggestion, from the model or from staff; the escalation filter matches one staff reason code of
the escalation. Conditions combine with AND (inbox search and filters design).
"""

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.accounts import AccountId
from app.platform.adapters.database import create_session_factory
from app.suggestions import IntentLabel
from app.tickets import (
    ConsoleTicketFilter,
    ConsoleTicketPosition,
    Escalation,
    EscalationId,
    EscalationRequest,
    StaffReasonCode,
    TicketId,
    TicketStatus,
)
from app.tickets.adapters.console_store import PostgresConsoleTicketStore
from app.tickets.adapters.escalation_store import PostgresEscalationStore
from tests.integration.builders import AccountSpec, DatabaseBuilder, TicketSpec
from tests.integration.database import WorkerDatabase, create_owner_engine
from tests.integration.tickets.console_requests import (
    ready_analysis,
    stored_part,
    stored_suggestion,
)
from tests.integration.workflow.workflow_rows import set_ticket_status
from tests.unit.platform.fakes import FAKE_CLOCK_START

pytestmark = pytest.mark.anyio

PAGE_LIMIT = 20
MESSAGE = "Where is my parcel? It was due on Monday."


@pytest.fixture
async def owner_engine(worker_database: WorkerDatabase) -> AsyncIterator[AsyncEngine]:
    engine = create_owner_engine(worker_database)
    yield engine
    await engine.dispose()


async def insert_ticket(
    builder: DatabaseBuilder, display_name: str, *, minutes: int = 0, has_order: bool = True
) -> tuple[TicketId, str | None]:
    """Insert an open ticket of a new customer, created `minutes` after the clock start.

    A ticket without an order is an imported one, because every shop ticket has an order.
    """
    _account_id, customer_id = await builder.customer_account(display_name=display_name)
    order_id = await builder.order_of_one_product(customer_id) if has_order else None
    spec = TicketSpec(
        message=MESSAGE,
        created_at=FAKE_CLOCK_START + timedelta(minutes=minutes),
        source="shop" if has_order else "import",
    )
    return TicketId(await builder.ticket(customer_id, order_id, spec)), order_id


async def with_intent(
    builder: DatabaseBuilder, ticket_id: TicketId, label: str, *, source: str = "model"
) -> None:
    """Give the ticket a current suggestion whose ready analysis has the intent."""
    analysis = ready_analysis()
    analysis["intent"] = (
        {"source": "staff", "label": label}
        if source == "staff"
        else {"source": "model", "label": label, "probability": 0.91, "confidence_band": "high"}
    )
    await builder.suggestion(ticket_id, stored_suggestion(analysis=stored_part("ready", analysis)))


async def escalate(
    app_engine: AsyncEngine,
    owner_engine: AsyncEngine,
    builder: DatabaseBuilder,
    ticket_id: TicketId,
    *reasons: StaffReasonCode,
) -> None:
    staff_id = await builder.account(AccountSpec("staff"))
    escalation = Escalation(
        escalation_id=EscalationId(builder.next_uuid()),
        ticket_id=ticket_id,
        request=EscalationRequest(reasons, None, None),
        escalated_by=AccountId(str(staff_id)),
        escalated_at=FAKE_CLOCK_START + timedelta(hours=1),
    )
    async with create_session_factory(app_engine)() as session:
        await PostgresEscalationStore(session).insert_escalation(escalation)
        await session.commit()
    await set_ticket_status(owner_engine, ticket_id, TicketStatus.ESCALATED.value)


async def list_queue(
    engine: AsyncEngine,
    ticket_filter: ConsoleTicketFilter,
    *,
    status: TicketStatus = TicketStatus.OPEN,
    after: ConsoleTicketPosition | None = None,
    limit: int = PAGE_LIMIT,
) -> tuple[TicketId, ...]:
    async with create_session_factory(engine)() as session:
        tickets = await PostgresConsoleTicketStore(session).load_console_tickets(
            status, ticket_filter, after=after, limit=limit
        )
    return tuple(ticket.ticket_id for ticket in tickets)


def search(text: str) -> ConsoleTicketFilter:
    return ConsoleTicketFilter(search=text)


async def test_search_matches_the_ticket_id_exactly(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    ticket_id, _ = await insert_ticket(builder, "Lan Tran")
    await insert_ticket(builder, "Minh Pham", minutes=1)

    assert await list_queue(app_engine, search(ticket_id)) == (ticket_id,)
    assert await list_queue(app_engine, search(ticket_id[:-1])) == ()


async def test_search_matches_the_order_id_exactly(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    ticket_id, order_id = await insert_ticket(builder, "Lan Tran")
    await insert_ticket(builder, "Minh Pham", minutes=1)
    assert order_id is not None

    assert await list_queue(app_engine, search(order_id)) == (ticket_id,)
    assert await list_queue(app_engine, search(order_id[:-1])) == ()


@pytest.mark.parametrize("text", ["tran", "TRAN", "Trần", "thi lan", "Đào", "dao", "ĐÀO"])
async def test_search_matches_part_of_the_name_ignoring_case_and_accents(
    app_engine: AsyncEngine, builder: DatabaseBuilder, text: str
) -> None:
    ticket_id, _ = await insert_ticket(builder, "Trần Thị Lan Đào")
    await insert_ticket(builder, "Minh Pham", minutes=1)

    assert await list_queue(app_engine, search(text)) == (ticket_id,)


@pytest.mark.parametrize(("text", "name"), [("100%", "Shop 100% Lan"), ("a_b", "a_b Lan")])
async def test_search_wildcards_match_themselves(
    app_engine: AsyncEngine, builder: DatabaseBuilder, text: str, name: str
) -> None:
    ticket_id, _ = await insert_ticket(builder, name)
    await insert_ticket(builder, "Shop 1000 Lan axb", minutes=1)

    assert await list_queue(app_engine, search(text)) == (ticket_id,)


async def test_search_with_a_backslash_matches_it_literally(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    ticket_id, _ = await insert_ticket(builder, "Lan \\ Tran")
    await insert_ticket(builder, "Lan Tran", minutes=1)

    assert await list_queue(app_engine, search("\\")) == (ticket_id,)


async def test_a_ticket_without_an_order_is_found_by_name(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    ticket_id, _ = await insert_ticket(builder, "Lan Tran", has_order=False)

    assert await list_queue(app_engine, search("lan")) == (ticket_id,)


async def test_intent_filter_matches_the_model_or_the_staff_intent_of_a_ready_analysis(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    by_model, _ = await insert_ticket(builder, "Lan Tran")
    by_staff, _ = await insert_ticket(builder, "Minh Pham", minutes=1)
    other_intent, _ = await insert_ticket(builder, "Hoa Le", minutes=2)
    pending, _ = await insert_ticket(builder, "Nam Vo", minutes=3)
    await with_intent(builder, by_model, "refund_status")
    await with_intent(builder, by_staff, "refund_status", source="staff")
    await with_intent(builder, other_intent, "track_order")
    await builder.suggestion(pending)

    listed = await list_queue(
        app_engine, ConsoleTicketFilter(intents=frozenset({IntentLabel.REFUND_STATUS}))
    )

    assert listed == (by_model, by_staff)


async def test_intent_filter_keeps_any_of_several_intents(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    refund, _ = await insert_ticket(builder, "Lan Tran")
    track, _ = await insert_ticket(builder, "Minh Pham", minutes=1)
    other, _ = await insert_ticket(builder, "Hoa Le", minutes=2)
    await with_intent(builder, refund, "refund_status")
    await with_intent(builder, track, "track_order")
    await with_intent(builder, other, "cancel_order")

    listed = await list_queue(
        app_engine,
        ConsoleTicketFilter(
            intents=frozenset({IntentLabel.REFUND_STATUS, IntentLabel.TRACK_ORDER})
        ),
    )

    assert listed == (refund, track)


async def test_escalation_filter_matches_one_of_the_staff_reason_codes(
    app_engine: AsyncEngine, owner_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    kb_gap, _ = await insert_ticket(builder, "Lan Tran")
    both, _ = await insert_ticket(builder, "Minh Pham", minutes=1)
    other, _ = await insert_ticket(builder, "Hoa Le", minutes=2)
    await escalate(app_engine, owner_engine, builder, kb_gap, StaffReasonCode.KB_GAP)
    await escalate(
        app_engine,
        owner_engine,
        builder,
        both,
        StaffReasonCode.CASE_EXCEPTION,
        StaffReasonCode.KB_GAP,
    )
    await escalate(app_engine, owner_engine, builder, other, StaffReasonCode.TONE_OR_CLARITY)

    listed = await list_queue(
        app_engine,
        ConsoleTicketFilter(escalation_reasons=frozenset({StaffReasonCode.KB_GAP})),
        status=TicketStatus.ESCALATED,
    )

    assert listed == (kb_gap, both)


async def test_conditions_combine_with_and(
    app_engine: AsyncEngine, owner_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    matching, _ = await insert_ticket(builder, "Lan Tran")
    wrong_reason, _ = await insert_ticket(builder, "Lan Tran", minutes=1)
    wrong_name, _ = await insert_ticket(builder, "Minh Pham", minutes=2)
    for ticket_id in (matching, wrong_reason, wrong_name):
        await with_intent(builder, ticket_id, "refund_status")
    await escalate(app_engine, owner_engine, builder, matching, StaffReasonCode.KB_GAP)
    await escalate(app_engine, owner_engine, builder, wrong_reason, StaffReasonCode.TONE_OR_CLARITY)
    await escalate(app_engine, owner_engine, builder, wrong_name, StaffReasonCode.KB_GAP)

    listed = await list_queue(
        app_engine,
        ConsoleTicketFilter(
            search="lan",
            intents=frozenset({IntentLabel.REFUND_STATUS}),
            escalation_reasons=frozenset({StaffReasonCode.KB_GAP}),
        ),
        status=TicketStatus.ESCALATED,
    )

    assert listed == (matching,)


async def test_a_filtered_queue_continues_after_the_position(
    app_engine: AsyncEngine, builder: DatabaseBuilder
) -> None:
    first, _ = await insert_ticket(builder, "Lan Tran")
    await insert_ticket(builder, "Minh Pham", minutes=1)
    second, _ = await insert_ticket(builder, "Lan Nguyen", minutes=2)
    lan = search("lan")

    page = await list_queue(app_engine, lan, limit=1)
    rest = await list_queue(
        app_engine,
        lan,
        after=ConsoleTicketPosition(TicketStatus.OPEN, FAKE_CLOCK_START, first),
    )

    assert page == (first,)
    assert rest == (second,)
