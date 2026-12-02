"""Unit tests for the GetSuggestionDeveloperDetails console use case."""

import asyncio

import pytest

from app.accounts import ForbiddenRoleError, Principal
from app.tickets import TicketId, TicketNotFoundError
from app.tickets.application import GetSuggestionDeveloperDetails
from tests.unit.suggestions.builders import SUGGESTION_ID, build_ready_suggestion
from tests.unit.tickets.console_fakes import (
    ADMIN,
    CUSTOMER,
    SIGNED_IN_STAFF,
    TICKET_ID,
    build_console_harness,
    build_console_ticket,
    with_suggestion,
)


def test_staff_can_read_developer_details() -> None:
    harness = build_console_harness(build_console_ticket())
    with_suggestion(harness, build_ready_suggestion())
    use_case = GetSuggestionDeveloperDetails(harness.transactions, harness.ports)

    principal = use_case.authorize(SIGNED_IN_STAFF)
    details = asyncio.run(use_case.execute(principal, TICKET_ID, SUGGESTION_ID))
    assert details.ticket_id == str(TICKET_ID)
    assert details.suggestion_id == SUGGESTION_ID
    assert not details.has_defect


@pytest.mark.parametrize("caller", [CUSTOMER, ADMIN])
def test_non_support_roles_cannot_read_developer_details(caller: Principal) -> None:
    harness = build_console_harness(build_console_ticket())
    use_case = GetSuggestionDeveloperDetails(harness.transactions, harness.ports)
    with pytest.raises(ForbiddenRoleError):
        use_case.authorize(caller)


def test_missing_suggestion_raises_not_found() -> None:
    harness = build_console_harness(build_console_ticket())
    use_case = GetSuggestionDeveloperDetails(harness.transactions, harness.ports)
    principal = use_case.authorize(SIGNED_IN_STAFF)

    with pytest.raises(TicketNotFoundError):
        asyncio.run(use_case.execute(principal, TicketId("TCK-9999"), SUGGESTION_ID))
