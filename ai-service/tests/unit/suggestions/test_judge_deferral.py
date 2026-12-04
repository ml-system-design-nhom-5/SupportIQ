"""The deferral of the runtime judge inside `createDraft` (ADR-0045).

With the deferral on, a first draft whose judge cannot start within the budget, or fails
technically, is returned with a pending judgment instead of no draft. A regenerated draft is
never deferred, and with the deferral off the judge fails closed as before.
"""

import pytest

from app.drafting import JudgeCallError, JudgeFailure, JudgeStatus, TokenUsage
from app.platform import EventName
from app.suggestions.api.responses import draft_outcome_body
from app.suggestions.domain import DraftReady, NoDraft, NoDraftStatus, ReasonCode
from app.suggestions.domain.trace import StageId, StageStatus
from tests.unit.platform.fakes import RecordingEventRecorder
from tests.unit.release.fakes import EXAMPLE_RELEASE
from tests.unit.suggestions.judge_fakes import (
    ScriptedJudge,
    ScriptedWriter,
    SteppingClock,
    judged_pipeline,
    suggestion_input,
    verdict,
    written_reply,
)

pytestmark = pytest.mark.anyio

# A clock that moves 3 s per reading leaves less than the 2.5 s of one judge attempt once the
# draft is written and checked, within the budget of 10 s.
SLOW_CLOCK_STEP = 3.0
FAILURES = [
    JudgeFailure.UNAVAILABLE,
    JudgeFailure.INVALID_OUTPUT,
    JudgeFailure.BUDGET_EXCEEDED,
]


@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failed_judge_of_the_first_draft_returns_it_with_a_pending_judgment(
    failure: JudgeFailure,
) -> None:
    judge = ScriptedJudge([JudgeCallError(failure, TokenUsage(5, 2))])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]), judge, is_judge_deferral_enabled=True
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert outcome.is_judgment_pending
    assert outcome.details.evaluation is None
    assert outcome.details.reason_codes == ()


@pytest.mark.parametrize("failure", FAILURES)
async def test_a_deferred_judge_failure_is_recorded_once_with_its_reason(
    failure: JudgeFailure,
) -> None:
    events = RecordingEventRecorder()
    judge = ScriptedJudge([JudgeCallError(failure)])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]), judge, events=events, is_judge_deferral_enabled=True
    )

    await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    (deferred,) = events.of(EventName.DRAFT_JUDGE_DEFERRED)
    assert deferred.attributes["reason"] == failure.value
    assert EventName.DRAFT_JUDGE_FAILED not in events.names()
    assert len(events.of(EventName.DRAFT_GENERATED)) == 1


async def test_a_judge_that_cannot_start_within_the_budget_is_deferred_without_a_call() -> None:
    events = RecordingEventRecorder()
    judge = ScriptedJudge([])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]),
        judge,
        clock=SteppingClock(SLOW_CLOCK_STEP),
        events=events,
        is_judge_deferral_enabled=True,
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert outcome.is_judgment_pending
    assert judge.requests == []
    (deferred,) = events.of(EventName.DRAFT_JUDGE_DEFERRED)
    assert deferred.attributes == {"reason": "budget_left", "judge_ms": 0}


async def test_a_failed_judge_with_the_deferral_off_discards_the_draft() -> None:
    events = RecordingEventRecorder()
    judge = ScriptedJudge([JudgeCallError(JudgeFailure.UNAVAILABLE)])
    pipeline = judged_pipeline(ScriptedWriter([written_reply()]), judge, events=events)

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.LLM_UNAVAILABLE
    assert EventName.DRAFT_JUDGE_DEFERRED not in events.names()


async def test_a_failed_judge_of_a_regenerated_draft_is_never_deferred() -> None:
    judge = ScriptedJudge([verdict(JudgeStatus.FAIL), JudgeCallError(JudgeFailure.UNAVAILABLE)])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply(), written_reply()]), judge, is_judge_deferral_enabled=True
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.details.reason_codes == (ReasonCode("llm_unavailable"),)


async def test_a_judged_draft_with_the_deferral_on_has_no_pending_judgment() -> None:
    judge = ScriptedJudge([verdict(JudgeStatus.PASS)])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]), judge, is_judge_deferral_enabled=True
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert not outcome.is_judgment_pending
    assert outcome.details.evaluation is not None


async def test_the_trace_of_a_deferred_judgment_shows_the_failed_judge_and_the_pending_status() -> (
    None
):
    judge = ScriptedJudge([JudgeCallError(JudgeFailure.UNAVAILABLE)])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]), judge, is_judge_deferral_enabled=True
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    trace = outcome.details.pipeline_trace
    assert trace is not None
    stages = {stage.stage_id: stage for stage in trace.stages}
    judge_stage = stages[StageId.LLM_JUDGE]
    assert judge_stage.status is StageStatus.FAILED
    assert judge_stage.failure_reason_code == ReasonCode("llm_unavailable")
    assert judge_stage.outputs == {"judgment_status": "pending"}
    final = stages[StageId.FINAL_DECISION].outputs
    assert (final["outcome_status"], final["judgment_status"]) == ("draft_ready", "pending")


async def test_a_draft_with_a_pending_judgment_has_the_status_pending_in_its_body() -> None:
    judge = ScriptedJudge([JudgeCallError(JudgeFailure.UNAVAILABLE)])
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]), judge, is_judge_deferral_enabled=True
    )
    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    body = draft_outcome_body(outcome).model_dump(mode="json")

    assert body["judgment_status"] == "pending"
    assert "evaluation" not in body


async def test_a_judged_draft_has_no_judgment_status_in_its_body() -> None:
    judge = ScriptedJudge([verdict(JudgeStatus.PASS)])
    outcome = await judged_pipeline(ScriptedWriter([written_reply()]), judge).draft(
        suggestion_input(), EXAMPLE_RELEASE
    )

    body = draft_outcome_body(outcome).model_dump(mode="json")

    assert "judgment_status" not in body
