"""The deferred judgment of a draft over HTTP against PostgreSQL (ADR-0043).

A pending judgment is no pending part: staff may send or propose the draft after they
acknowledge its warning `judgment-pending`, and the reply is then recorded as sent before the
verdict. A verdict other than `pass` adds a warning of its own, which an acknowledgement of the
pending warning never covers. A reply sent before a `fail` verdict needs review.
"""

from datetime import timedelta
from http import HTTPStatus
from uuid import UUID

import pytest
from sqlalchemy import text

from tests.integration.application import RunningBackend
from tests.integration.builders import DatabaseBuilder
from tests.integration.tickets.console_requests import (
    PROPOSALS,
    REPLIES,
    WARNING_ID,
    act_on_ticket,
    draft_ready,
    insert_suggestion,
    open_ticket,
    sign_in_as_support,
    ticket_path,
)
from tests.integration.tickets.proposal_requests import on_the_draft
from tests.unit.platform.fakes import FAKE_CLOCK_START

pytestmark = pytest.mark.anyio

QUEUED_AT = FAKE_CLOCK_START - timedelta(minutes=1)
VERDICT_AT = FAKE_CLOCK_START + timedelta(minutes=1)
INSERT_PENDING = text(
    "INSERT INTO draft_judgments (suggestion_id, status, reason_codes, job_state,"
    " attempt_number, created_at, updated_at)"
    " VALUES (:suggestion_id, 'pending', '[]', 'queued', 0, :at, :at)"
)
END_WITH = text(
    "UPDATE draft_judgments SET status = :status, reason_codes = CAST(:codes AS jsonb),"
    " job_state = 'done', completed_at = :at, updated_at = :at"
    " WHERE suggestion_id = :suggestion_id"
)
SENT_BEFORE_VERDICT_AT = (
    "SELECT sent_before_verdict_at FROM draft_judgments WHERE suggestion_id = :suggestion_id"
)


async def _deferred_ticket(builder: DatabaseBuilder) -> tuple[str, str]:
    ticket = await open_ticket(builder)
    suggestion_id = await insert_suggestion(builder, ticket.ticket_id, draft_ready())
    await builder.execute(
        INSERT_PENDING.bindparams(suggestion_id=UUID(suggestion_id), at=QUEUED_AT)
    )
    return ticket.ticket_id, suggestion_id


async def _end(builder: DatabaseBuilder, suggestion_id: str, status: str, codes: str) -> None:
    await builder.execute(
        END_WITH.bindparams(
            suggestion_id=UUID(suggestion_id), status=status, codes=codes, at=VERDICT_AT
        )
    )


def _acknowledging(suggestion_id: str, *warning_ids: str) -> dict[str, object]:
    return on_the_draft(suggestion_id) | {"acknowledged_warning_ids": [WARNING_ID, *warning_ids]}


async def test_the_workspace_shows_the_pending_judgment_with_its_warning(
    backend: RunningBackend, builder: DatabaseBuilder
) -> None:
    staff = await sign_in_as_support(builder)
    ticket_id, _suggestion_id = await _deferred_ticket(builder)

    response = await backend.client.get(ticket_path(ticket_id), headers=staff.headers)

    assert response.status_code == HTTPStatus.OK
    assert response.json()["suggestion"]["draft"]["judgment"] == {
        "status": "pending",
        "warning": {"warning_id": "judgment-pending", "reason_code": "judge_pending"},
    }
    assert "send_reply" in response.json()["allowed_actions"]


@pytest.mark.parametrize("operation", [REPLIES, PROPOSALS])
async def test_sending_before_the_verdict_needs_the_pending_warning_acknowledged(
    backend: RunningBackend, builder: DatabaseBuilder, operation: str
) -> None:
    staff = await sign_in_as_support(builder)
    ticket_id, suggestion_id = await _deferred_ticket(builder)
    path = ticket_path(ticket_id, operation)

    refused = await act_on_ticket(backend.client, staff, path, on_the_draft(suggestion_id))
    sent = await act_on_ticket(
        backend.client,
        staff,
        path,
        _acknowledging(suggestion_id, "judgment-pending"),
        key="00000000-0000-4000-8000-0000000000b2",
    )

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert refused.json()["type"] == "urn:supportiq:problem:invalid-request"
    assert sent.status_code == HTTPStatus.CREATED
    assert sent.json()["draft_judgment"] == {
        "status": "pending",
        "is_sent_before_verdict": True,
        "is_review_needed": False,
    }
    assert await builder.scalar(SENT_BEFORE_VERDICT_AT, suggestion_id=UUID(suggestion_id))


async def test_a_fail_verdict_needs_its_own_warning_acknowledged(
    backend: RunningBackend, builder: DatabaseBuilder
) -> None:
    staff = await sign_in_as_support(builder)
    ticket_id, suggestion_id = await _deferred_ticket(builder)
    await _end(builder, suggestion_id, "fail", '["judge_rejected"]')
    path = ticket_path(ticket_id, REPLIES)

    stale = await act_on_ticket(
        backend.client, staff, path, _acknowledging(suggestion_id, "judgment-pending")
    )
    sent = await act_on_ticket(
        backend.client,
        staff,
        path,
        _acknowledging(suggestion_id, "judgment-fail"),
        key="00000000-0000-4000-8000-0000000000b3",
    )

    assert stale.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert sent.status_code == HTTPStatus.CREATED
    assert sent.json()["draft_judgment"] == {
        "status": "fail",
        "is_sent_before_verdict": False,
        "is_review_needed": False,
    }


async def test_a_reply_sent_before_a_fail_verdict_needs_review(
    backend: RunningBackend, builder: DatabaseBuilder
) -> None:
    staff = await sign_in_as_support(builder)
    ticket_id, suggestion_id = await _deferred_ticket(builder)
    sent = await act_on_ticket(
        backend.client,
        staff,
        ticket_path(ticket_id, REPLIES),
        _acknowledging(suggestion_id, "judgment-pending"),
    )
    assert sent.status_code == HTTPStatus.CREATED
    await _end(builder, suggestion_id, "fail", '["judge_rejected"]')

    workspace = await backend.client.get(ticket_path(ticket_id), headers=staff.headers)

    assert workspace.status_code == HTTPStatus.OK
    assert workspace.json()["reply"]["draft_judgment"] == {
        "status": "fail",
        "is_sent_before_verdict": True,
        "is_review_needed": True,
    }
