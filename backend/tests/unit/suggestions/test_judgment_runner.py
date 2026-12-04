"""The judgment job: the deferred judgment of a ready draft (ADR-0045, statement 3).

The job sends the stored, pseudonymized request and draft to `createDraftJudgment`, stores the
verdict once, repeats a call that `ai-service` could not answer within the job's attempts, and
ends the judgment `unavailable` at once on a refused request or an answer outside the contract.
A judgment whose suggestion is no longer current is cancelled.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest

from app.platform import BackendError, EventName
from app.suggestions import (
    AiReasonCode,
    AiServiceContractError,
    AiServiceRequestRefusedError,
    AiServiceUnavailableError,
    ClaimedJob,
    DraftJudgment,
    DraftJudgmentRunner,
    JobKind,
    JobState,
    JudgeVerdict,
    JudgmentRunnerPorts,
    JudgmentStatus,
    ReceivedJudgment,
    SuggestionId,
    SuggestionRequest,
    TicketForSuggestion,
)
from tests.unit.audit.fakes import FakeAuditLog
from tests.unit.platform.fakes import (
    FAKE_CLOCK_START,
    FakeClock,
    FakeTransactionRunner,
    RecordingEventRecorder,
    RecordingMetricRecorder,
    RecordingStepTracer,
)
from tests.unit.suggestions.builders import (
    SUGGESTION_ID,
    TICKET_ID,
    build_draft_ready,
    build_ready_suggestion,
)
from tests.unit.suggestions.fakes import (
    FakeAiService,
    FakeJob,
    FakeSuggestionData,
    FakeTicketLinks,
    RecordingProgressNotifier,
)
from tests.unit.suggestions.job_runner_fakes import QUEUE_SETTINGS, build_job_stores

pytestmark = pytest.mark.anyio

REQUEST = SuggestionRequest(
    message="Where is my refund for [ORDER_ID_1]?",
    order_context=None,
    as_of=datetime(2026, 11, 5, 8, 12, 30, tzinfo=UTC),
    intent_override=None,
)
OTHER_SUGGESTION_ID = SuggestionId("00000000-0000-4000-8000-000000000002")
NOTE = "Judge flagged this draft for staff review before sending. Issues: [NAME_1] is unsure."


@dataclass(slots=True)
class _Harness:
    runner: DraftJudgmentRunner
    data: FakeSuggestionData
    links: FakeTicketLinks
    ai_service: FakeAiService
    events: RecordingEventRecorder
    progress: RecordingProgressNotifier


def _harness(
    result: ReceivedJudgment | BackendError,
    *,
    attempt_number: int = 1,
    current: SuggestionId = SUGGESTION_ID,
    has_request: bool = True,
) -> tuple[_Harness, ClaimedJob]:
    data = FakeSuggestionData()
    data.add(build_ready_suggestion(), state=JobState.DONE)
    suggestion = data.suggestions[SUGGESTION_ID]
    data.suggestions[SUGGESTION_ID] = replace(
        suggestion,
        draft=build_draft_ready(reason_codes=(AiReasonCode.REQUIRES_AUTHORITY,)),
        judgment=DraftJudgment(
            status=JudgmentStatus.PENDING,
            staff_note=None,
            created_at=FAKE_CLOCK_START,
            completed_at=None,
            sent_before_verdict_at=None,
        ),
    )
    data.judgment_jobs[SUGGESTION_ID] = FakeJob(TICKET_ID, JobState.RUNNING, attempt_number)
    if has_request:
        data.requests[SUGGESTION_ID] = REQUEST
    links = FakeTicketLinks(tickets={TICKET_ID: TicketForSuggestion(current, True, True, "open")})
    ai_service = FakeAiService(judgment_result=result)
    events = RecordingEventRecorder()
    progress = RecordingProgressNotifier()
    clock = FakeClock()
    clock.advance(4_000)
    metrics = RecordingMetricRecorder()
    runner = DraftJudgmentRunner(
        FakeTransactionRunner(build_job_stores(data, links, FakeAuditLog())),
        JudgmentRunnerPorts(
            ai_service=ai_service,
            clock=clock,
            events=events,
            ai_service_metrics=metrics,
            steps=RecordingStepTracer(),
            progress=progress,
        ),
        QUEUE_SETTINGS,
    )
    job = ClaimedJob(SUGGESTION_ID, TICKET_ID, attempt_number, kind=JobKind.JUDGMENT)
    return _Harness(runner, data, links, ai_service, events, progress), job


def _verdict(
    verdict: JudgeVerdict, *codes: AiReasonCode, note: str | None = None
) -> ReceivedJudgment:
    return ReceivedJudgment(
        verdict=verdict,
        reason_codes=codes,
        staff_note=note,
        llm_usage=None,
        evaluation_body='{"verdict": "as received"}',
    )


def _judgment(harness: _Harness) -> DraftJudgment:
    judgment = harness.data.suggestions[SUGGESTION_ID].judgment
    assert judgment is not None
    return judgment


def _event_names(harness: _Harness) -> list[EventName]:
    return [event.name for event in harness.events.events]


@pytest.mark.parametrize(
    ("received", "status"),
    [
        (_verdict(JudgeVerdict.PASS), JudgmentStatus.PASS),
        (_verdict(JudgeVerdict.FLAG, AiReasonCode.JUDGE_FLAGGED, note=NOTE), JudgmentStatus.FLAG),
        (_verdict(JudgeVerdict.FAIL, AiReasonCode.JUDGE_REJECTED, note=NOTE), JudgmentStatus.FAIL),
        (
            _verdict(JudgeVerdict.INSUFFICIENT, AiReasonCode.MISSING_INFORMATION),
            JudgmentStatus.INSUFFICIENT,
        ),
    ],
    ids=["pass", "flag", "fail", "insufficient"],
)
async def test_a_verdict_is_stored_once_with_its_note(
    received: ReceivedJudgment, status: JudgmentStatus
) -> None:
    harness, job = _harness(received)

    await harness.runner.run(job)

    judgment = _judgment(harness)
    assert (judgment.status, judgment.staff_note) == (status, received.staff_note)
    assert judgment.completed_at is not None
    assert harness.data.judgment_jobs[SUGGESTION_ID].state is JobState.DONE
    assert EventName.JUDGMENT_COMPLETED in _event_names(harness)
    assert harness.progress.ticket_ids == [TICKET_ID]


async def test_the_request_is_built_from_the_stored_request_and_draft() -> None:
    harness, job = _harness(_verdict(JudgeVerdict.PASS))

    await harness.runner.run(job)

    (sent,) = harness.ai_service.judgment_requests
    assert sent.message == REQUEST.message
    assert sent.as_of == REQUEST.as_of
    assert sent.is_authority_required
    assert not sent.is_clarification
    assert sent.draft == build_draft_ready().draft


async def test_an_unavailable_ai_service_leaves_the_judgment_to_a_later_attempt() -> None:
    harness, job = _harness(AiServiceUnavailableError(), attempt_number=1)

    await harness.runner.run(job)

    assert _judgment(harness).is_pending
    assert harness.data.judgment_completions == []


async def test_an_unavailable_ai_service_on_the_last_attempt_ends_the_judgment() -> None:
    harness, job = _harness(AiServiceUnavailableError(), attempt_number=QUEUE_SETTINGS.max_attempts)

    await harness.runner.run(job)

    assert _judgment(harness).status is JudgmentStatus.UNAVAILABLE
    unavailable = [
        event for event in harness.events.events if event.name is EventName.JUDGMENT_UNAVAILABLE
    ]
    assert unavailable[0].attributes["judgment_end_cause"] == "ai_service_unavailable"


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (AiServiceRequestRefusedError(), "request_refused"),
        (AiServiceContractError(), "contract_violated"),
    ],
    ids=["refused", "outside-the-contract"],
)
async def test_a_refused_request_or_an_answer_outside_the_contract_ends_it_at_once(
    error: BackendError, cause: str
) -> None:
    harness, job = _harness(error, attempt_number=1)

    await harness.runner.run(job)

    assert _judgment(harness).status is JudgmentStatus.UNAVAILABLE
    (unavailable,) = [
        event for event in harness.events.events if event.name is EventName.JUDGMENT_UNAVAILABLE
    ]
    assert unavailable.attributes["judgment_end_cause"] == cause


async def test_a_judgment_whose_suggestion_is_no_longer_current_is_cancelled() -> None:
    harness, job = _harness(_verdict(JudgeVerdict.PASS), current=OTHER_SUGGESTION_ID)

    await harness.runner.run(job)

    assert _judgment(harness).status is JudgmentStatus.CANCELLED
    assert harness.ai_service.judgment_requests == []


async def test_a_job_past_its_attempts_ends_the_judgment_without_a_call() -> None:
    harness, job = _harness(
        _verdict(JudgeVerdict.PASS), attempt_number=QUEUE_SETTINGS.max_attempts + 1
    )

    await harness.runner.run(job)

    assert _judgment(harness).status is JudgmentStatus.UNAVAILABLE
    assert harness.ai_service.judgment_requests == []


async def test_a_missing_stored_request_ends_the_judgment_without_a_call() -> None:
    harness, job = _harness(_verdict(JudgeVerdict.PASS), has_request=False)

    await harness.runner.run(job)

    assert _judgment(harness).status is JudgmentStatus.UNAVAILABLE
    assert harness.ai_service.judgment_requests == []


async def test_no_event_holds_the_note_or_the_message() -> None:
    harness, job = _harness(_verdict(JudgeVerdict.FAIL, AiReasonCode.JUDGE_REJECTED, note=NOTE))

    await harness.runner.run(job)

    for event in harness.events.events:
        for value in event.attributes.values():
            assert NOTE not in str(value)
            assert REQUEST.message not in str(value)
