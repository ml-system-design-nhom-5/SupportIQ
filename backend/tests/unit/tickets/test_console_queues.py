"""Tests of the search, the filters, and the cursor of `listConsoleTickets`.

The inbox search and filters design defines them; the search is Confidential and never in a
cursor.
"""

import base64
from datetime import UTC, datetime

import pytest

from app.generated import Cursor
from app.platform import InvalidCursorError, InvalidParameterError
from app.suggestions import IntentLabel
from app.tickets import (
    ConsoleTicketFilter,
    ConsoleTicketPosition,
    StaffReasonCode,
    TicketId,
    TicketStatus,
)
from app.tickets.api.console_queues import (
    TicketFilterParameters,
    parse_console_cursor,
    parse_ticket_filter,
    to_summary_page,
)
from app.tickets.domain import TicketSummaryPage

SEARCH = "Trần"
POSITION = ConsoleTicketPosition(
    TicketStatus.ESCALATED, datetime(2026, 12, 1, 9, 30, tzinfo=UTC), TicketId("TCK-1047")
)
FILTER = ConsoleTicketFilter(
    search=SEARCH,
    intents=frozenset({IntentLabel.REFUND_STATUS, IntentLabel.TRACK_ORDER}),
    escalation_reasons=frozenset({StaffReasonCode.KB_GAP}),
)


def parse(
    q: str | None = None,
    intent: list[str] | None = None,
    escalation_reason: list[str] | None = None,
) -> ConsoleTicketFilter:
    return parse_ticket_filter(TicketFilterParameters(q, intent, escalation_reason))


def next_cursor(ticket_filter: ConsoleTicketFilter) -> str:
    page = to_summary_page(TicketSummaryPage((), POSITION), ticket_filter)
    assert isinstance(page.next_cursor, Cursor)
    return page.next_cursor.root


def decoded_text(cursor: str) -> str:
    return base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()


def test_absent_parameters_keep_every_ticket() -> None:
    ticket_filter = parse()

    assert ticket_filter == ConsoleTicketFilter()


def test_the_search_is_trimmed() -> None:
    ticket_filter = parse(q="  ORD-20931 \t")

    assert ticket_filter.search == "ORD-20931"


@pytest.mark.parametrize("q", ["", "   ", "x" * 101, "a\x00b"])
def test_an_empty_too_long_or_unstorable_search_is_refused(q: str) -> None:
    with pytest.raises(InvalidParameterError, match="parameter q is not valid"):
        parse(q=q)


def test_a_search_of_100_code_points_is_accepted() -> None:
    ticket_filter = parse(q="ầ" * 100)

    assert ticket_filter.search == "ầ" * 100


def test_filters_read_every_repeated_value() -> None:
    ticket_filter = parse(
        intent=["refund_status", "track_order"], escalation_reason=["kb_gap", "other"]
    )

    assert ticket_filter.intents == {IntentLabel.REFUND_STATUS, IntentLabel.TRACK_ORDER}
    assert ticket_filter.escalation_reasons == {StaffReasonCode.KB_GAP, StaffReasonCode.OTHER}


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("intent", ["refund"]),
        ("intent", [""]),
        ("intent", ["track_order", "track_order"]),
        ("intent", [label.value for label in IntentLabel][:13]),
        ("escalation_reason", ["wrong"]),
        ("escalation_reason", ["kb_gap", "kb_gap"]),
    ],
)
def test_an_unknown_repeated_or_excess_filter_value_is_refused(
    name: str, values: list[str]
) -> None:
    with pytest.raises(InvalidParameterError, match=f"parameter {name} is not valid"):
        parse_ticket_filter(
            TicketFilterParameters(
                None,
                values if name == "intent" else None,
                values if name == "escalation_reason" else None,
            )
        )


def test_the_cursor_round_trip_keeps_the_position_with_the_same_filters() -> None:
    cursor = next_cursor(FILTER)

    position = parse_console_cursor(cursor, TicketStatus.ESCALATED, FILTER)

    assert position == POSITION


def test_the_cursor_never_holds_the_search() -> None:
    cursor = next_cursor(FILTER)

    assert SEARCH not in decoded_text(cursor)
    assert "search" not in decoded_text(cursor)
    assert '"q"' not in decoded_text(cursor)


def test_a_cursor_with_another_search_is_accepted() -> None:
    cursor = next_cursor(FILTER)

    position = parse_console_cursor(
        cursor,
        TicketStatus.ESCALATED,
        ConsoleTicketFilter(
            search="Lan",
            intents=FILTER.intents,
            escalation_reasons=FILTER.escalation_reasons,
        ),
    )

    assert position == POSITION


@pytest.mark.parametrize(
    "other",
    [
        ConsoleTicketFilter(),
        ConsoleTicketFilter(intents=FILTER.intents),
        ConsoleTicketFilter(
            intents=frozenset({IntentLabel.REFUND_STATUS}),
            escalation_reasons=FILTER.escalation_reasons,
        ),
        ConsoleTicketFilter(
            intents=FILTER.intents, escalation_reasons=frozenset({StaffReasonCode.OTHER})
        ),
    ],
)
def test_a_cursor_sent_with_other_filters_is_refused(other: ConsoleTicketFilter) -> None:
    cursor = next_cursor(FILTER)

    with pytest.raises(InvalidCursorError):
        parse_console_cursor(cursor, TicketStatus.ESCALATED, other)


def test_a_cursor_without_filters_is_refused_by_a_filtered_request() -> None:
    cursor = next_cursor(ConsoleTicketFilter())

    with pytest.raises(InvalidCursorError):
        parse_console_cursor(cursor, TicketStatus.ESCALATED, FILTER)
