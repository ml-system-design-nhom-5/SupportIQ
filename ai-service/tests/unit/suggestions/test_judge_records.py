"""The trace and the evaluation of a judged call: no draft text, one event per failure (ESC-05).

A rejected draft is never shown, so its record keeps only its length (ESC-05). A judge call that
fails is logged once, where it is handled (LOG-17, ERR-05), and its trace stage keeps the
reason code.
"""

import json

import pytest

from app.drafting import JudgeCallError, JudgeFailure, JudgeStatus, TokenUsage
from app.platform.domain.events import EventName
from app.suggestions.api.responses import draft_outcome_body
from app.suggestions.domain import NoDraft, ReasonCode
from app.suggestions.domain.trace import (
    AttemptOutcome,
    FinalDecision,
    StageId,
    StageStatus,
)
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

FIRST_DRAFT = "Parcels leave the warehouse in 2 days [S1]."
SECOND_DRAFT = "Your parcel leaves our warehouse in 2 days [S1]."
# A clock that moves 1 s per reading leaves less than the 4 s that a regeneration needs, but
# the judge still answers within the budget.
SLOW_CLOCK_STEP = 1.0


@pytest.mark.anyio
async def test_a_rejected_regeneration_keeps_the_lengths_of_its_drafts_and_never_their_text() -> (
    None
):
    writer = ScriptedWriter([written_reply(FIRST_DRAFT), written_reply(SECOND_DRAFT)])
    judge = ScriptedJudge(
        [
            verdict(JudgeStatus.FAIL, policy=0.4, issues=("Promises a refund.",)),
            verdict(JudgeStatus.FAIL, policy=0.5),
        ]
    )

    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    evaluation = outcome.details.evaluation
    assert evaluation is not None
    assert evaluation.final_decision is FinalDecision.JUDGE_REJECTED
    (attempt,) = evaluation.regeneration_attempts
    assert attempt.original_draft_char_count == len(FIRST_DRAFT)
    assert attempt.regenerated_draft_char_count == len(SECOND_DRAFT)
    assert attempt.judge_feedback.failed_criteria == ("policy_compliance",)
    assert attempt.final_outcome is AttemptOutcome.FAIL
    body = draft_outcome_body(outcome).model_dump_json()
    assert "Parcels leave" not in body
    assert "Your parcel leaves" not in body


@pytest.mark.anyio
async def test_the_contract_body_uses_lower_case_verdicts_and_leaves_absent_values_out() -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.PASS)])

    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    body = json.loads(draft_outcome_body(outcome).model_dump_json(exclude_unset=True))
    evaluation = body["evaluation"]
    assert evaluation["verdict"] == "pass"
    assert evaluation["final_decision"] == "draft_ready"
    assert "regeneration_attempts" not in evaluation
    assert "issues" not in evaluation
    stages = {stage["stage_id"]: stage for stage in body["pipeline_trace"]["stages"]}
    assert stages["llm_judge"]["status"] == "success"
    assert stages["regeneration"] == {
        "stage_id": "regeneration",
        "name": "Regeneration",
        "status": "not_executed",
        "duration_ms": 0,
        "skip_reason": "no_regeneration_needed",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("failure", [JudgeFailure.UNAVAILABLE, JudgeFailure.INVALID_OUTPUT])
async def test_a_failed_judge_call_is_logged_once_and_its_stage_keeps_the_code(
    failure: JudgeFailure,
) -> None:
    events = RecordingEventRecorder()
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([JudgeCallError(failure, TokenUsage(5, 2))])

    outcome = await judged_pipeline(writer, judge, events=events).draft(
        suggestion_input(), EXAMPLE_RELEASE
    )

    assert isinstance(outcome, NoDraft)
    warnings = [
        event.name
        for event in events.events
        if event.name
        in {
            EventName.DRAFT_JUDGE_FAILED,
            EventName.LLM_CALL_FAILED,
            EventName.GROUNDING_CHECK_FAILED,
        }
    ]
    assert warnings == [EventName.DRAFT_JUDGE_FAILED]
    trace = outcome.details.pipeline_trace
    assert trace is not None
    stage = next(stage for stage in trace.stages if stage.stage_id is StageId.LLM_JUDGE)
    assert stage.status is StageStatus.FAILED
    assert stage.failure_reason_code == ReasonCode(failure.value)
    assert outcome.details.evaluation is None


@pytest.mark.anyio
async def test_a_failing_draft_is_rejected_without_regeneration_when_too_little_time_remains() -> (
    None
):
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.FAIL, grounding=0.3)])
    pipeline = judged_pipeline(writer, judge, clock=SteppingClock(SLOW_CLOCK_STEP))

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert ReasonCode("judge_rejected") in outcome.details.reason_codes
    assert len(writer.requests) == 1
    evaluation = outcome.details.evaluation
    assert evaluation is not None
    assert evaluation.regeneration_attempts == ()
