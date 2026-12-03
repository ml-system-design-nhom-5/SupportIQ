"""Tests of the metrics that the console's actions record after their commit (LOG-24).

A sent reply records the handling time as the report counts it (NFR-11), a committed staff
decision counts once, with its intent when it has one, and once per staff reason code, and a
failed read of ai-service on a first view counts once. A rolled-back action records nothing
(telemetry export and dashboards design, Errors and guardrails).
"""

from datetime import datetime, timedelta

import pytest

from app.platform import DatabaseUnavailableError, MetricName
from app.suggestions import AiServiceUnavailableError
from app.tickets import (
    EscalationRequest,
    HandlingMode,
    NoAiDraftReply,
    RejectedAiDraftReply,
    StaffReasonCode,
    compute_handling_time,
)
from tests.unit.platform.fakes import FAKE_CLOCK_START, RecordedMetric
from tests.unit.suggestions.builders import (
    PREDICTED_INTENT,
    SUGGESTION_ID,
    build_ready_suggestion,
)
from tests.unit.suggestions.fakes import FakeAiService
from tests.unit.tickets.console_fakes import (
    KEY,
    STAFF,
    TICKET_ID,
    ConsoleHarness,
    build_console_harness,
    build_console_ticket,
    build_escalate,
    build_send,
    build_view,
    with_suggestion,
)

pytestmark = pytest.mark.anyio

# The console's fake clock reads `FAKE_CLOCK_START`, so a reply is sent at that time.
HANDLED_FOR = timedelta(seconds=90)
BODY = "We are checking your order now."
REPLY = NoAiDraftReply(BODY, None)
REJECTION = RejectedAiDraftReply(
    BODY, SUGGESTION_ID, (StaffReasonCode.WRONG_INTENT, StaffReasonCode.KB_GAP), None
)
ESCALATION = EscalationRequest((StaffReasonCode.CASE_EXCEPTION,), None, SUGGESTION_ID)
ESCALATION_WITHOUT_SUGGESTION = EscalationRequest((StaffReasonCode.CASE_EXCEPTION,), None, None)


def manual_harness(*, commit_failure: DatabaseUnavailableError | None = None) -> ConsoleHarness:
    ticket = build_console_ticket(
        handling_mode=HandlingMode.MANUAL, handling_started_at=FAKE_CLOCK_START - HANDLED_FOR
    )
    return build_console_harness(ticket, commit_failure=commit_failure)


def assisted_harness(*, commit_failure: DatabaseUnavailableError | None = None) -> ConsoleHarness:
    harness = build_console_harness(build_console_ticket(), commit_failure=commit_failure)
    return with_suggestion(harness, build_ready_suggestion())


def readings_of(harness: ConsoleHarness, name: MetricName) -> tuple[RecordedMetric, ...]:
    return harness.metrics.of(name)


@pytest.mark.parametrize(
    ("first_view_at", "expected"),
    [
        (FAKE_CLOCK_START - HANDLED_FOR, HANDLED_FOR),
        (FAKE_CLOCK_START, timedelta(0)),
        (FAKE_CLOCK_START + timedelta(milliseconds=1), None),
        (None, None),
    ],
    ids=["viewed-before", "viewed-at-the-reply", "viewed-after", "never-viewed"],
)
def test_the_handling_time_counts_only_a_first_view_no_later_than_the_reply(
    first_view_at: datetime | None, expected: timedelta | None
) -> None:
    ticket = build_console_ticket(handling_started_at=first_view_at)

    assert compute_handling_time(ticket, FAKE_CLOCK_START) == expected


async def test_a_sent_reply_records_the_handling_time_of_its_mode() -> None:
    harness = manual_harness()

    await build_send(harness).execute(STAFF, TICKET_ID, REPLY, KEY)

    (reading,) = readings_of(harness, MetricName.TICKET_HANDLING_DURATION)
    assert reading.value == HANDLED_FOR // timedelta(milliseconds=1)
    assert reading.attributes == {"mode": "manual"}


async def test_a_reply_to_a_ticket_never_viewed_records_no_handling_time() -> None:
    harness = build_console_harness(build_console_ticket(handling_mode=HandlingMode.MANUAL))

    await build_send(harness).execute(STAFF, TICKET_ID, REPLY, KEY)

    assert readings_of(harness, MetricName.TICKET_HANDLING_DURATION) == ()


async def test_a_reply_whose_commit_fails_records_no_metric() -> None:
    harness = manual_harness(commit_failure=DatabaseUnavailableError())

    with pytest.raises(DatabaseUnavailableError):
        await build_send(harness).execute(STAFF, TICKET_ID, REPLY, KEY)

    assert harness.metrics.readings == []


async def test_a_rejected_draft_counts_each_staff_reason_code_of_its_decision() -> None:
    harness = assisted_harness()

    await build_send(harness).execute(STAFF, TICKET_ID, REJECTION, KEY)

    readings = readings_of(harness, MetricName.STAFF_REASON_CODES)
    assert [reading.attributes for reading in readings] == [
        {"decision": "reject", "reason_code": "wrong_intent"},
        {"decision": "reject", "reason_code": "kb_gap"},
    ]


async def test_a_rejection_whose_commit_fails_records_no_metric() -> None:
    harness = assisted_harness(commit_failure=DatabaseUnavailableError())

    with pytest.raises(DatabaseUnavailableError):
        await build_send(harness).execute(STAFF, TICKET_ID, REJECTION, KEY)

    assert harness.metrics.readings == []


async def test_an_escalation_counts_each_staff_reason_code_of_its_decision() -> None:
    harness = assisted_harness()

    await build_escalate(harness).execute(STAFF, TICKET_ID, ESCALATION, KEY)

    (reading,) = readings_of(harness, MetricName.STAFF_REASON_CODES)
    assert reading.attributes == {"decision": "escalate", "reason_code": "case_exception"}


async def test_an_escalation_whose_commit_fails_records_no_metric() -> None:
    harness = assisted_harness(commit_failure=DatabaseUnavailableError())

    with pytest.raises(DatabaseUnavailableError):
        await build_escalate(harness).execute(STAFF, TICKET_ID, ESCALATION, KEY)

    assert harness.metrics.readings == []


async def test_a_first_view_whose_kb_check_fails_counts_one_failed_call() -> None:
    harness = with_suggestion(
        build_console_harness(
            build_console_ticket(), ai_service=FakeAiService(versions=AiServiceUnavailableError())
        ),
        build_ready_suggestion(),
    )

    await build_view(harness).execute(STAFF, TICKET_ID, KEY)

    assert harness.metrics.names() == (MetricName.AI_SERVICE_UNAVAILABLE,)


async def test_a_decision_about_a_known_intent_is_counted_with_its_intent() -> None:
    harness = assisted_harness()

    await build_send(harness).execute(STAFF, TICKET_ID, REJECTION, KEY)

    (reading,) = readings_of(harness, MetricName.STAFF_DECISIONS)
    assert reading.attributes == {"decision": "reject", "intent": PREDICTED_INTENT.value}


async def test_an_escalation_without_an_intent_is_counted_without_the_intent() -> None:
    harness = build_console_harness(build_console_ticket(handling_mode=HandlingMode.MANUAL))

    await build_escalate(harness).execute(STAFF, TICKET_ID, ESCALATION_WITHOUT_SUGGESTION, KEY)

    (reading,) = readings_of(harness, MetricName.STAFF_DECISIONS)
    assert reading.attributes == {"decision": "escalate"}


async def test_a_decision_whose_commit_fails_is_not_counted() -> None:
    harness = assisted_harness(commit_failure=DatabaseUnavailableError())

    with pytest.raises(DatabaseUnavailableError):
        await build_escalate(harness).execute(STAFF, TICKET_ID, ESCALATION, KEY)

    assert readings_of(harness, MetricName.STAFF_DECISIONS) == ()
