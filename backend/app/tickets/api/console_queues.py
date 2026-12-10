"""The query parameters and the page of `listConsoleTickets`, the console's queues.

A cursor holds the queue, the time that orders the queue, and the last ticket ID (CON-14), so
a cursor of one queue is refused by another. It also holds the `intent` and
`escalation_reason` filters, so a cursor sent with other filters is refused. It never holds
the search `q`, which is Confidential (inbox search and filters design).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from fastapi import Query
from pydantic import MISSING

from app.accounts import OperationId
from app.generated import Cursor
from app.generated import TicketSummaryPage as ContractTicketSummaryPage
from app.platform import (
    InvalidCursorError,
    InvalidParameterError,
    InvalidRequestError,
    is_storable_text,
)
from app.platform.web import decode_cursor, encode_cursor, format_timestamp
from app.suggestions import IntentLabel
from app.tickets.api.console_views import to_ticket_summary
from app.tickets.domain import (
    ConsoleTicketFilter,
    ConsoleTicketPosition,
    StaffReasonCode,
    TicketId,
    TicketStatus,
    TicketSummaryPage,
)

LIST_OPERATION = OperationId.LIST_CONSOLE_TICKETS.value
CURSOR_STATUS_FIELD = "status"
CURSOR_MOMENT_FIELD = "moment"
CURSOR_TICKET_FIELD = "ticket_id"
SEARCH_PARAMETER = "q"
INTENT_PARAMETER = "intent"
ESCALATION_REASON_PARAMETER = "escalation_reason"
# The cursor fields of the filters have the names of their parameters, and only a filtered
# page's cursor holds them.
CURSOR_FILTER_FIELDS = frozenset({INTENT_PARAMETER, ESCALATION_REASON_PARAMETER})
_CURSOR_VALUE_SEPARATOR = ","
# The `ConsoleTicketSearch` parameter of the contract: 1 to 100 code points once trimmed.
SEARCH_MAX_LENGTH = 100
# The `maxItems` of `ConsoleTicketIntentFilter` and `ConsoleTicketEscalationReasonFilter`.
INTENT_FILTER_MAX_VALUES = 12
ESCALATION_REASON_FILTER_MAX_VALUES = 8


class InvalidStatusFilterError(InvalidRequestError):
    """The `status` parameter of `listConsoleTickets` is missing or unknown (422)."""

    def __init__(self) -> None:
        """Build the error with the detail of its contract example."""
        super().__init__(
            "The parameter status must be open, awaiting_approval, escalated, or closed."
        )


def parse_status_filter(raw: str | None) -> TicketStatus:
    """Read the required `status` parameter of `listConsoleTickets`.

    Args:
        raw: The parameter as sent, or None when absent.

    Raises:
        InvalidStatusFilterError: The parameter is missing or unknown.
    """
    try:
        return TicketStatus(raw)
    except ValueError as error:
        raise InvalidStatusFilterError from error


@dataclass(frozen=True, slots=True, repr=False)
class TicketFilterParameters:
    """The search and filter parameters of `listConsoleTickets`, as sent and not yet checked.

    Attributes:
        q: The search, or None when absent. Confidential.
        intent: Every `intent` parameter, in order, or None when absent.
        escalation_reason: Every `escalation_reason` parameter, or None when absent.
    """

    q: str | None
    intent: Sequence[str] | None
    escalation_reason: Sequence[str] | None


def read_ticket_filter_parameters(
    q: Annotated[str | None, Query()] = None,
    intent: Annotated[list[str] | None, Query()] = None,
    escalation_reason: Annotated[list[str] | None, Query()] = None,
) -> TicketFilterParameters:
    """Collect the parameters without checking them, so the role is checked first (SEC-16).

    Returns:
        The parameters as sent.
    """
    return TicketFilterParameters(q, intent, escalation_reason)


def parse_ticket_filter(parameters: TicketFilterParameters) -> ConsoleTicketFilter:
    """Read the search and the filters of `listConsoleTickets`.

    Args:
        parameters: The parameters as sent.

    Returns:
        The filter; absent parameters keep every ticket.

    Raises:
        InvalidParameterError: `q` is empty, too long, or not storable once trimmed, or a
            filter holds an unknown or repeated value or too many values. The error names the
            parameter, never its value.
    """
    return ConsoleTicketFilter(
        search=_parse_search(parameters.q),
        intents=_parse_values(
            INTENT_PARAMETER, parameters.intent, IntentLabel, INTENT_FILTER_MAX_VALUES
        ),
        escalation_reasons=_parse_values(
            ESCALATION_REASON_PARAMETER,
            parameters.escalation_reason,
            StaffReasonCode,
            ESCALATION_REASON_FILTER_MAX_VALUES,
        ),
    )


def parse_console_cursor(
    raw: str | None, status: TicketStatus, ticket_filter: ConsoleTicketFilter
) -> ConsoleTicketPosition | None:
    """Read the cursor of `listConsoleTickets`: the last ticket of the previous page.

    Args:
        raw: The `cursor` query parameter, or None when absent.
        status: The queue of this request; a cursor of another queue is refused.
        ticket_filter: The filters of this request; a cursor of other filters is refused.
            The search is not compared: it is never in a cursor.

    Returns:
        The position, or None for the first page.

    Raises:
        InvalidCursorError: The cursor is malformed, from another operation, another queue,
            or other filters.
    """
    fields = decode_cursor(
        raw,
        LIST_OPERATION,
        frozenset({CURSOR_STATUS_FIELD, CURSOR_MOMENT_FIELD, CURSOR_TICKET_FIELD}),
        CURSOR_FILTER_FIELDS,
    )
    if fields is None:
        return None
    if fields.text(CURSOR_STATUS_FIELD) != status.value:
        raise InvalidCursorError
    expected = _cursor_filter_fields(ticket_filter)
    for name in CURSOR_FILTER_FIELDS:
        if fields.optional_text(name) != expected.get(name):
            raise InvalidCursorError
    return ConsoleTicketPosition(
        status, fields.timestamp(CURSOR_MOMENT_FIELD), TicketId(fields.text(CURSOR_TICKET_FIELD))
    )


def to_summary_page(
    page: TicketSummaryPage, ticket_filter: ConsoleTicketFilter
) -> ContractTicketSummaryPage:
    """Map a page of a queue to the contract.

    Args:
        page: The page.
        ticket_filter: The filters of the request, which the next cursor holds; never the
            search.

    Returns:
        The contract model; `next_cursor` is absent on the last page.
    """
    position = page.next_position
    next_cursor: Cursor | MISSING = MISSING
    if position is not None:
        next_cursor = Cursor(
            encode_cursor(
                LIST_OPERATION,
                {
                    CURSOR_STATUS_FIELD: position.status.value,
                    CURSOR_MOMENT_FIELD: format_timestamp(position.moment),
                    CURSOR_TICKET_FIELD: position.ticket_id,
                    **_cursor_filter_fields(ticket_filter),
                },
            )
        )
    return ContractTicketSummaryPage(
        items=[to_ticket_summary(summary) for summary in page.items], next_cursor=next_cursor
    )


def _parse_search(raw: str | None) -> str | None:
    if raw is None:
        return None
    search = raw.strip()
    if not 1 <= len(search) <= SEARCH_MAX_LENGTH or not is_storable_text(search):
        raise InvalidParameterError(SEARCH_PARAMETER)
    return search


def _parse_values[Value: StrEnum](
    name: str, raw: Sequence[str] | None, kind: type[Value], max_values: int
) -> frozenset[Value]:
    if raw is None:
        return frozenset()
    try:
        values = frozenset(kind(value) for value in raw)
    except ValueError as error:
        raise InvalidParameterError(name) from error
    if len(values) != len(raw) or len(values) > max_values:
        raise InvalidParameterError(name)
    return values


def _cursor_filter_fields(ticket_filter: ConsoleTicketFilter) -> dict[str, str]:
    """Write the filters of a request as cursor fields: sorted values, absent when empty."""
    fields: dict[str, str] = {}
    for name, values in (
        (INTENT_PARAMETER, ticket_filter.intents),
        (ESCALATION_REASON_PARAMETER, ticket_filter.escalation_reasons),
    ):
        if values:
            fields[name] = _CURSOR_VALUE_SEPARATOR.join(sorted(values))
    return fields
