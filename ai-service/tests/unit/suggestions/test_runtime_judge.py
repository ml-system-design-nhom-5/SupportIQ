"""Unit tests for runtime LLM-as-a-Judge integration in `ReleasePipeline`."""

import pytest

from app.drafting import (
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeStatus,
    TokenUsage,
    WrittenDraft,
)
from app.platform.domain.events import EventName
from app.suggestions.application.release_pipeline import JUDGE_FLAGGED
from app.suggestions.domain import DraftReady, NoDraft, NoDraftStatus, ReasonCode
from app.suggestions.domain.trace import FinalDecision, StageId, StageStatus
from tests.unit.intent.fakes import distribution
from tests.unit.platform.fakes import RecordingEventRecorder
from tests.unit.release.fakes import EXAMPLE_RELEASE
from tests.unit.suggestions.judge_fakes import (
    REFUND_INTENT,
    TOTAL_FAILED_JUDGE_INPUT_TOKENS,
    TOTAL_REGEN_INPUT_TOKENS,
    TRACK_ORDER,
    TWO_CALLS,
    ScriptedJudge,
    ScriptedWriter,
    judged_pipeline,
    suggestion_input,
    verdict,
    written_reply,
)


@pytest.mark.anyio
async def test_pass_returns_draft_and_invokes_judge() -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.PASS)])
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(judge.requests) == 1


@pytest.mark.anyio
async def test_flag_returns_draft_with_judge_flagged_warning_and_staff_note() -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.FLAG, issues=("Verify carrier cutoff.",))])
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert any(w.reason_code == JUDGE_FLAGGED for w in outcome.details.analysis.warnings)
    assert outcome.details.staff_note is not None
    assert "Verify carrier cutoff." in outcome.details.staff_note


@pytest.mark.anyio
async def test_fail_regenerates_once_and_returns_passing_regen() -> None:
    writer = ScriptedWriter(
        [written_reply("Orders ship in 2 days [S1]."), written_reply("Orders ship in 2 days [S1].")]
    )
    judge = ScriptedJudge(
        [
            verdict(JudgeStatus.FAIL, grounding=0.4, issues=("Unsupported claim",)),
            verdict(JudgeStatus.PASS),
        ]
    )
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == TWO_CALLS
    assert writer.requests[1].regeneration_feedback is not None
    assert "factual_grounding" in writer.requests[1].regeneration_feedback.failed_criteria
    assert len(judge.requests) == TWO_CALLS
    assert outcome.details.llm_usage is not None
    assert outcome.details.llm_usage.input_token_count == TOTAL_REGEN_INPUT_TOKENS


@pytest.mark.anyio
async def test_fail_after_regeneration_rejects_without_second_retry() -> None:
    writer = ScriptedWriter([written_reply(), written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.FAIL), verdict(JudgeStatus.FAIL)])
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.LLM_UNAVAILABLE
    assert outcome.details.reason_codes == (ReasonCode("judge_rejected"),)
    assert len(writer.requests) == TWO_CALLS
    assert len(judge.requests) == TWO_CALLS


@pytest.mark.anyio
async def test_insufficient_source_evidence_abstains_without_regeneration() -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge(
        [
            verdict(
                JudgeStatus.INSUFFICIENT,
                insufficiency_type=InsufficiencyType.MISSING_SOURCE_EVIDENCE,
                issues=("No policy for international shipping",),
            )
        ]
    )
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.ABSTAINED
    assert outcome.details.staff_note is not None
    assert len(writer.requests) == 1


@pytest.mark.anyio
async def test_insufficient_missing_customer_info_clarification_returns_draft() -> None:
    writer = ScriptedWriter(
        [
            WrittenDraft(
                text="Could you share your order ID?",
                cited_source_ids=(),
                is_clarification=True,
                usage=TokenUsage(20, 10),
            )
        ]
    )
    judge = ScriptedJudge(
        [
            verdict(
                JudgeStatus.INSUFFICIENT,
                insufficiency_type=InsufficiencyType.MISSING_CUSTOMER_INFO,
            )
        ]
    )
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (JudgeFailure.UNAVAILABLE, "llm_unavailable"),
        (JudgeFailure.INVALID_OUTPUT, "llm_invalid_output"),
    ],
)
async def test_judge_technical_failures_fail_closed(
    failure: JudgeFailure, expected_code: str
) -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([JudgeCallError(failure, TokenUsage(5, 2))])
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.LLM_UNAVAILABLE
    assert ReasonCode(expected_code) in outcome.details.reason_codes
    assert outcome.details.llm_usage is not None
    assert outcome.details.llm_usage.input_token_count == TOTAL_FAILED_JUDGE_INPUT_TOKENS


@pytest.mark.anyio
async def test_critical_policy_violation_cannot_be_overridden_by_high_scores() -> None:
    writer = ScriptedWriter([written_reply(), written_reply()])
    # Judge reports PASS with 1.0 on other criteria, but policy_compliance=0.4 < 0.7 -> forced FAIL.
    judge = ScriptedJudge(
        [
            verdict(JudgeStatus.PASS, grounding=1.0, policy=0.4),
            verdict(JudgeStatus.PASS),
        ]
    )
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == TWO_CALLS


@pytest.mark.anyio
async def test_a_grounding_failure_skips_judge() -> None:
    # Cites unknown source S9 -> fails check_grounding deterministically.
    writer = ScriptedWriter(
        [
            WrittenDraft(
                text="Orders ship in 2 days [S9].",
                cited_source_ids=("S9",),
                is_clarification=False,
                usage=TokenUsage(10, 5),
            )
        ]
    )
    judge = ScriptedJudge([])
    outcome = await judged_pipeline(writer, judge).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert len(judge.requests) == 0


@pytest.mark.anyio
async def test_requires_authority_preserved_from_routing_not_judge() -> None:
    writer = ScriptedWriter([written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.PASS)])
    dist = distribution((TRACK_ORDER, 0.7), (REFUND_INTENT, 0.25))
    outcome = await judged_pipeline(writer, judge, dist=dist).draft(
        suggestion_input("I want a refund for my order."), EXAMPLE_RELEASE
    )

    assert isinstance(outcome, DraftReady)
    assert ReasonCode("requires_authority") in outcome.details.reason_codes
    assert judge.requests[0].requires_authority is True


@pytest.mark.anyio
async def test_a_judge_rejection_is_reported_as_such_and_not_as_a_grounding_failure() -> None:
    events = RecordingEventRecorder()
    writer = ScriptedWriter([written_reply(), written_reply()])
    judge = ScriptedJudge([verdict(JudgeStatus.FAIL), verdict(JudgeStatus.FAIL)])
    outcome = await judged_pipeline(writer, judge, events=events).draft(
        suggestion_input(), EXAMPLE_RELEASE
    )

    assert isinstance(outcome, NoDraft)
    names = [event.name for event in events.events]
    assert EventName.DRAFT_JUDGE_REJECTED in names
    assert EventName.GROUNDING_CHECK_FAILED not in names
    trace = outcome.details.pipeline_trace
    assert trace is not None
    stages = {stage.stage_id: stage for stage in trace.stages}
    assert stages[StageId.GROUNDING_VALIDATION].status is StageStatus.SUCCESS
    assert stages[StageId.LLM_JUDGE].status is StageStatus.SUCCESS
    evaluation = outcome.details.evaluation
    assert evaluation is not None
    assert evaluation.final_decision is FinalDecision.JUDGE_REJECTED
