"""The mapping from the trace records of the domain to `JudgeEvaluation` and `PipelineTrace`.

Verdicts become `lower_snake_case` values (CON-18), and an optional value that the domain leaves
as None or empty stays absent, never `null` (CON-08). A rejected draft has only its length here
(ESC-05). The findings of the judge are kept within the limits of the contract: at most five,
each at most 160 characters, because masking may lengthen one.
"""

from collections.abc import Callable, Mapping

from pydantic import MISSING

from app import generated as contract
from app.drafting import JudgeScores, JudgeStatus
from app.platform.web import format_timestamp
from app.suggestions.domain.trace import (
    JudgeEvaluation,
    PipelineTrace,
    RegenerationAttempt,
    SubsequentEvaluation,
    TraceStage,
    TraceValue,
)

_MAX_FINDINGS = 5
_MAX_FINDING_CHARS = 160


def judge_evaluation_body(evaluation: JudgeEvaluation) -> contract.JudgeEvaluation:
    """Return the contract body of a judge evaluation.

    Args:
        evaluation: The evaluation of the domain.

    Returns:
        The contract model.
    """
    insufficiency = evaluation.insufficiency_type
    return contract.JudgeEvaluation(
        provider=evaluation.provider,
        model=evaluation.model,
        verdict=verdict_body(evaluation.verdict),
        initial_verdict=verdict_body(evaluation.initial_verdict),
        has_critical_gate_override=evaluation.has_critical_gate_override,
        scores=_scores(evaluation.scores),
        has_critical_policy_violation=evaluation.has_critical_policy_violation,
        can_pass_critical_gates=evaluation.can_pass_critical_gates,
        insufficiency_type=(
            MISSING if insufficiency is None else contract.InsufficiencyType(insufficiency.value)
        ),
        issues=_findings(evaluation.issues, contract.Issue2),
        unsupported_claims=_findings(evaluation.unsupported_claims, contract.UnsupportedClaim2),
        regeneration_count=evaluation.regeneration_count,
        execution_duration_ms=evaluation.execution_duration_ms,
        evaluated_at=format_timestamp(evaluation.evaluated_at),
        final_decision=contract.FinalDecision(evaluation.final_decision.value),
        regeneration_attempts=(
            [_attempt(attempt) for attempt in evaluation.regeneration_attempts]
            if evaluation.regeneration_attempts
            else MISSING
        ),
    )


def pipeline_trace_body(trace: PipelineTrace) -> contract.PipelineTrace:
    """Return the contract body of a pipeline trace.

    Args:
        trace: The trace of the domain.

    Returns:
        The contract model.
    """
    durations = trace.stage_durations
    return contract.PipelineTrace(
        total_duration_ms=trace.total_duration_ms,
        stages=[_stage(stage) for stage in trace.stages],
        stage_durations=contract.StageDurations(
            classification_ms=durations.classification_ms,
            retrieval_ms=durations.retrieval_ms,
            writer_ms=durations.writer_ms,
            grounding_validation_ms=durations.grounding_validation_ms,
            judge_ms=durations.judge_ms,
            regeneration_ms=durations.regeneration_ms,
            total_ms=durations.total_ms,
        ),
    )


def verdict_body(status: JudgeStatus) -> contract.JudgeVerdict:
    """Return the contract value of a verdict, in `lower_snake_case` (CON-18).

    Args:
        status: The verdict of the domain.

    Returns:
        The contract value.
    """
    return contract.JudgeVerdict(status.value.lower())


def _scores(scores: JudgeScores) -> contract.JudgeScores:
    return contract.JudgeScores(
        factual_grounding=scores.factual_grounding,
        intent_alignment=scores.intent_alignment,
        completeness=scores.completeness,
        consistency=scores.consistency,
        policy_compliance=scores.policy_compliance,
    )


def _findings[T](items: tuple[str, ...], model: Callable[[str], T]) -> list[T] | MISSING:
    kept = [item[:_MAX_FINDING_CHARS] for item in items[:_MAX_FINDINGS] if item]
    return [model(item) for item in kept] if kept else MISSING


def _attempt(attempt: RegenerationAttempt) -> contract.RegenerationAttempt:
    feedback = attempt.judge_feedback
    regenerated = attempt.regenerated_draft_char_count
    subsequent = attempt.subsequent_evaluation
    return contract.RegenerationAttempt(
        attempt_number=attempt.attempt_number,
        original_draft_char_count=attempt.original_draft_char_count,
        regenerated_draft_char_count=MISSING if regenerated is None else regenerated,
        judge_feedback=contract.JudgeFeedback(
            failed_criteria=[contract.JudgeCriterion(name) for name in feedback.failed_criteria],
            issues=_findings(feedback.issues, contract.Issue),
            unsupported_claims=_findings(feedback.unsupported_claims, contract.UnsupportedClaim),
        ),
        subsequent_evaluation=MISSING if subsequent is None else _subsequent(subsequent),
        final_outcome=contract.FinalOutcome(attempt.final_outcome.value),
    )


def _subsequent(evaluation: SubsequentEvaluation) -> contract.SubsequentEvaluation:
    return contract.SubsequentEvaluation(
        verdict=verdict_body(evaluation.verdict),
        has_critical_policy_violation=evaluation.has_critical_policy_violation,
        can_pass_critical_gates=evaluation.can_pass_critical_gates,
        issues=_findings(evaluation.issues, contract.Issue1),
        unsupported_claims=_findings(evaluation.unsupported_claims, contract.UnsupportedClaim),
        execution_duration_ms=evaluation.execution_duration_ms,
    )


def _stage(stage: TraceStage) -> contract.TraceStage:
    code = stage.failure_reason_code
    return contract.TraceStage(
        stage_id=contract.StageId(stage.stage_id.value),
        name=stage.name,
        status=contract.TraceStageStatus(stage.status.value),
        duration_ms=stage.duration_ms,
        inputs=_values(stage.inputs),
        outputs=_values(stage.outputs),
        failure_reason_code=MISSING if code is None else contract.AiReasonCode(code),
        skip_reason=(
            MISSING if stage.skip_reason is None else contract.SkipReason(stage.skip_reason.value)
        ),
    )


def _values(values: Mapping[str, TraceValue]) -> dict[str, contract.TraceValue] | MISSING:
    if not values:
        return MISSING
    return {key: _value(value) for key, value in values.items()}


def _value(value: TraceValue) -> contract.TraceValue:
    if isinstance(value, tuple):
        return contract.TraceValue(
            contract.TraceValue3([contract.TraceValue3Item(item) for item in value])
        )
    if isinstance(value, str):
        return contract.TraceValue(contract.TraceValue2(value))
    return contract.TraceValue(value)
