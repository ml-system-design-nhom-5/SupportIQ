"""Tests of `CreateSuggestion` and of the suggestion rules it uses (contracts v1 design)."""

from uuid import UUID

import pytest

from app.accounts import SupportPrincipal, SupportRole
from app.audit import AuditEventType
from app.idempotency import IdempotencyKey
from app.platform import DatabaseUnavailableError, MetricName
from app.suggestions import (
    AiReasonCode,
    IntentLabel,
    InvalidTicketStateError,
    NoDraftStatus,
    NoIntentKnownError,
    NothingToRetryError,
    Suggestion,
    SuggestionPendingError,
    SuggestionTrigger,
    TicketForSuggestion,
    choose_view_trigger,
    plan_requested_suggestion,
)
from tests.unit.suggestions.builders import (
    KB_VERSION,
    OTHER_KB_VERSION,
    PREDICTED_INTENT,
    STAFF_ACCOUNT_ID,
    SUGGESTION_ID,
    TICKET_ID,
    build_failed_suggestion,
    build_no_draft,
    build_ready_suggestion,
    build_suggestion,
    with_override,
)
from tests.unit.suggestions.create_suggestion_fakes import (
    CreateSuggestionHarness,
    build_create_suggestion_harness,
)

KEY = IdempotencyKey(UUID("00000000-0000-4000-8000-000000000321"))
SUPPORT = SupportPrincipal(STAFF_ACCOUNT_ID, SupportRole.STAFF)
CHOSEN_INTENT = IntentLabel.REQUEST_REFUND
# How long the cancelled suggestion ran before the correction superseded it.
CANCELLED_AFTER_MS = 7_000


def build_harness(
    current: Suggestion | None, *, is_open: bool = True, is_assisted: bool = True
) -> CreateSuggestionHarness:
    ticket = TicketForSuggestion(
        None if current is None else current.suggestion_id,
        is_open,
        is_assisted,
        "open" if is_open else "closed",
    )
    stored = () if current is None else (current,)
    return build_create_suggestion_harness({TICKET_ID: ticket}, *stored)


def new_suggestion(harness: CreateSuggestionHarness) -> Suggestion:
    (notification,) = harness.queue.notifications
    return harness.suggestions.data.suggestions[notification[1]]


@pytest.mark.anyio
async def test_a_correction_supersedes_the_current_suggestion_and_audits_the_intents() -> None:
    harness = build_harness(build_ready_suggestion())

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    created = new_suggestion(harness)
    (entry,) = harness.audit.entries
    assert created.trigger is SuggestionTrigger.INTENT_OVERRIDE
    assert created.intent_override is CHOSEN_INTENT
    assert entry.event_type is AuditEventType.INTENT_OVERRIDDEN
    assert entry.data["previous_intent"] == PREDICTED_INTENT.value
    assert entry.data["chosen_intent"] == CHOSEN_INTENT.value


@pytest.mark.anyio
async def test_a_new_suggestion_wakes_the_streams_of_its_ticket_after_the_commit() -> None:
    harness = build_harness(build_ready_suggestion())

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    assert harness.progress.ticket_ids == [TICKET_ID]


@pytest.mark.anyio
async def test_a_correction_while_the_draft_generates_cancels_the_pending_draft() -> None:
    harness = build_harness(build_suggestion(analysis=build_ready_suggestion().analysis))

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    assert not harness.suggestions.data.suggestions[SUGGESTION_ID].has_pending_part


@pytest.mark.anyio
async def test_a_retry_repeats_the_intent_that_staff_chose() -> None:
    failed = with_override(
        build_failed_suggestion(AiReasonCode.AI_SERVICE_UNAVAILABLE), CHOSEN_INTENT
    )
    harness = build_harness(failed)

    await harness.create.execute(SUPPORT, TICKET_ID, None, KEY)

    created = new_suggestion(harness)
    assert created.trigger is SuggestionTrigger.RETRY
    assert created.intent_override is CHOSEN_INTENT
    assert harness.audit.entries == []


@pytest.mark.anyio
async def test_a_ticket_in_manual_mode_never_gets_a_suggestion() -> None:
    harness = build_harness(None, is_assisted=False)

    with pytest.raises(InvalidTicketStateError) as caught:
        await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    assert "manual mode" in caught.value.detail
    assert harness.suggestions.data.suggestions == {}


@pytest.mark.anyio
async def test_a_ticket_that_is_not_open_gets_no_suggestion() -> None:
    harness = build_harness(build_ready_suggestion(), is_open=False)

    with pytest.raises(InvalidTicketStateError):
        await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)


def test_a_correction_while_no_intent_is_known_and_a_part_is_pending_is_a_conflict() -> None:
    with pytest.raises(SuggestionPendingError):
        plan_requested_suggestion(build_suggestion(), CHOSEN_INTENT)


def test_a_correction_while_no_intent_is_known_and_nothing_is_pending_is_invalid() -> None:
    with pytest.raises(NoIntentKnownError):
        plan_requested_suggestion(
            build_failed_suggestion(AiReasonCode.AI_SERVICE_UNAVAILABLE), CHOSEN_INTENT
        )


@pytest.mark.parametrize(
    "current",
    [
        None,
        build_ready_suggestion(),
        build_suggestion(),
        build_failed_suggestion(AiReasonCode.PSEUDONYMIZATION_FAILED),
    ],
)
def test_a_retry_without_a_failure_to_fix_is_invalid(current: Suggestion | None) -> None:
    with pytest.raises(NothingToRetryError):
        plan_requested_suggestion(current, None)


def test_a_draft_that_the_llm_could_not_write_can_be_retried() -> None:
    suggestion = build_ready_suggestion(build_no_draft(NoDraftStatus.LLM_UNAVAILABLE))

    plan = plan_requested_suggestion(suggestion, None)

    assert plan == (SuggestionTrigger.RETRY, None)


@pytest.mark.parametrize(
    ("loaded_kb_version", "is_first_view", "expected"),
    [
        (OTHER_KB_VERSION, True, SuggestionTrigger.KB_VERSION_CHANGED),
        (KB_VERSION, True, None),
        (OTHER_KB_VERSION, False, None),
        (None, True, None),
    ],
)
def test_a_view_reruns_a_suggestion_only_on_the_first_view_after_a_kb_change(
    loaded_kb_version: str | None,
    *,
    is_first_view: bool,
    expected: SuggestionTrigger | None,
) -> None:
    trigger = choose_view_trigger(
        build_ready_suggestion(),
        is_first_view=is_first_view,
        loaded_kb_version=loaded_kb_version,
    )

    assert trigger is expected


def test_a_pending_suggestion_blocks_every_view_trigger() -> None:
    trigger = choose_view_trigger(
        build_suggestion(), is_first_view=True, loaded_kb_version=OTHER_KB_VERSION
    )

    assert trigger is None


def build_harness_with_pending_draft(
    *, commit_failure: DatabaseUnavailableError | None = None
) -> CreateSuggestionHarness:
    pending_draft = build_suggestion(analysis=build_ready_suggestion().analysis)
    ticket = TicketForSuggestion(SUGGESTION_ID, True, True, "open")
    return build_create_suggestion_harness(
        {TICKET_ID: ticket}, pending_draft, commit_failure=commit_failure
    )


@pytest.mark.anyio
async def test_a_cancelled_draft_counts_one_cancelled_outcome_without_reason_codes() -> None:
    harness = build_harness_with_pending_draft()

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    (outcome,) = harness.metrics.of(MetricName.SUGGESTION_OUTCOMES)
    assert outcome.attributes == {"draft_status": "cancelled"}
    assert harness.metrics.of(MetricName.SUGGESTION_REASON_CODES) == ()


@pytest.mark.anyio
async def test_a_cancelled_draft_records_its_duration_with_its_own_trigger() -> None:
    harness = build_harness_with_pending_draft()
    harness.clock.advance(CANCELLED_AFTER_MS)

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    (duration,) = harness.metrics.of(MetricName.SUGGESTION_DURATION)
    assert duration.value == CANCELLED_AFTER_MS
    assert duration.attributes == {"trigger": "ticket_created", "draft_status": "cancelled"}


@pytest.mark.anyio
async def test_a_suggestion_that_cancels_nothing_records_no_metric() -> None:
    harness = build_harness(build_ready_suggestion())

    await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    assert harness.metrics.readings == []


@pytest.mark.anyio
async def test_a_cancellation_whose_commit_fails_records_no_metric() -> None:
    harness = build_harness_with_pending_draft(commit_failure=DatabaseUnavailableError())

    with pytest.raises(DatabaseUnavailableError):
        await harness.create.execute(SUPPORT, TICKET_ID, CHOSEN_INTENT, KEY)

    assert harness.metrics.readings == []
