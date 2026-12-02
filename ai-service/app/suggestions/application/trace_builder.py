"""Trace and judge-evaluation payload builders for `ReleasePipeline`."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.drafting import (
    DraftJudge,
    JudgeStatus,
    JudgeVerdict,
    RegenerationFeedback,
    WrittenDraft,
)
from app.suggestions.domain import Analysis, Draft, ReasonCode
from app.suggestions.domain.masking import MaskedText


@dataclass(frozen=True, slots=True)
class StageTimings:
    """Elapsed durations in milliseconds for each pipeline stage."""

    norm_ms: int = 0
    distilbert_ms: int = 0
    intent_ms: int = 0
    retrieval_ms: int = 0
    writer_ms: int = 0
    grounding_ms: int = 0
    judge_ms: int = 0
    gates_ms: int = 0
    regen_ms: int = 0


@dataclass(frozen=True, slots=True)
class RegenAttemptRecord:
    """Execution record for one judge-triggered regeneration attempt."""

    attempt_number: int
    original_draft: str
    judge_feedback: RegenerationFeedback
    regenerated_draft: str | None = None
    subsequent_evaluation: JudgeVerdict | None = None
    subsequent_judge_ms: int = 0
    subsequent_can_pass: bool = False
    final_outcome: str = ""


@dataclass(frozen=True, slots=True)
class DraftingState:
    """State carried across the drafting step of one request."""

    analysis: Analysis
    masked: MaskedText
    started: float
    llm_started: float
    timings: StageTimings = field(default_factory=StageTimings)


@dataclass(frozen=True, slots=True)
class JudgeResult:
    """Outcome of one judge evaluation, including gate overrides and regen history."""

    verdict: JudgeVerdict
    initial_verdict: JudgeStatus
    judge_started: float
    judge_ended: float
    gates_ms: int
    regen_count: int
    regen_attempts: tuple[RegenAttemptRecord, ...] = ()


@dataclass(frozen=True, slots=True)
class TraceContext:
    """Inputs needed to assemble a unified `PipelineTrace` payload."""

    analysis: Analysis
    drafting: DraftingState | None = None
    reply: WrittenDraft | None = None
    draft: Draft | None = None
    judge_res: JudgeResult | None = None
    judge: DraftJudge | None = None
    timings: StageTimings | None = None


def build_judge_evaluation(
    judge_res: JudgeResult,
    judge_ms: int,
    judge: DraftJudge,
    *,
    final_decision: str,
    judge_critical_score_min: float,
) -> dict[str, object]:
    """Build the contract `JudgeEvaluation` payload dictionary."""
    verdict = judge_res.verdict
    can_pass = (
        not verdict.critical_policy_violation
        and verdict.scores.factual_grounding >= judge_critical_score_min
        and verdict.scores.policy_compliance >= judge_critical_score_min
    )
    attempts = [_attempt_payload(attempt) for attempt in judge_res.regen_attempts]
    payload: dict[str, object] = {
        "provider": "google",
        "model": judge.model_name,
        "verdict": verdict.status.value,
        "scores": {
            "factual_grounding": verdict.scores.factual_grounding,
            "intent_alignment": verdict.scores.intent_alignment,
            "completeness": verdict.scores.completeness,
            "consistency": verdict.scores.consistency,
            "policy_compliance": verdict.scores.policy_compliance,
        },
        "has_critical_policy_violation": verdict.critical_policy_violation,
        "can_pass_critical_gates": can_pass,
        "regeneration_count": judge_res.regen_count,
        "execution_duration_ms": judge_ms,
        "execution_status": "EXECUTED",
        "evaluated_at": datetime.now(UTC).isoformat(),
        "initial_verdict": judge_res.initial_verdict.value,
        "has_critical_gate_override": (judge_res.initial_verdict is not verdict.status),
        "final_decision": final_decision,
    }
    if verdict.insufficiency_type is not None:
        payload["insufficiency_type"] = verdict.insufficiency_type.value
    if verdict.issues:
        payload["issues"] = list(verdict.issues)
    if verdict.unsupported_claims:
        payload["unsupported_claims"] = list(verdict.unsupported_claims)
    if attempts:
        payload["regeneration_attempts"] = attempts
    return payload


def build_pipeline_trace(
    ctx: TraceContext,
    outcome_status: str,
    reason_codes: tuple[ReasonCode, ...],
    total_ms: int,
    *,
    judge_critical_score_min: float,
) -> dict[str, object]:
    """Build the unified `PipelineTrace` payload dictionary for one request."""
    t = ctx.timings or (ctx.drafting.timings if ctx.drafting is not None else StageTimings())
    stages: list[dict[str, object]] = [
        *_trace_analysis_stages(ctx.analysis, t),
        *_trace_draft_stages(ctx, t, reason_codes),
        *_trace_judge_stages(ctx, t, judge_critical_score_min),
        {
            "stage_id": "final_decision",
            "name": "Final decision",
            "status": "SUCCESS",
            "duration_ms": 0,
            "outputs": {
                "outcome_status": outcome_status,
                "reason_codes": [str(c) for c in reason_codes],
            },
        },
    ]
    return {
        "total_duration_ms": total_ms,
        "stages": stages,
        "stage_durations": {
            "classification_ms": t.distilbert_ms + t.intent_ms,
            "retrieval_ms": t.retrieval_ms,
            "writer_ms": t.writer_ms,
            "grounding_validation_ms": t.grounding_ms,
            "judge_ms": t.judge_ms,
            "regeneration_ms": t.regen_ms,
            "total_ms": total_ms,
        },
    }


def _attempt_payload(attempt: RegenAttemptRecord) -> dict[str, object]:
    sub_eval: dict[str, object] | None = None
    if attempt.subsequent_evaluation is not None:
        sub_eval = {
            "verdict": attempt.subsequent_evaluation.status.value,
            "has_critical_policy_violation": (
                attempt.subsequent_evaluation.critical_policy_violation
            ),
            "can_pass_critical_gates": attempt.subsequent_can_pass,
            "issues": list(attempt.subsequent_evaluation.issues),
            "unsupported_claims": list(attempt.subsequent_evaluation.unsupported_claims),
            "execution_duration_ms": attempt.subsequent_judge_ms,
        }
    return {
        "attempt_number": attempt.attempt_number,
        "original_draft": attempt.original_draft,
        "judge_feedback": {
            "failed_criteria": list(attempt.judge_feedback.failed_criteria),
            "issues": list(attempt.judge_feedback.issues),
            "unsupported_claims": list(attempt.judge_feedback.unsupported_claims),
        },
        "regenerated_draft": attempt.regenerated_draft,
        "subsequent_evaluation": sub_eval,
        "final_outcome": attempt.final_outcome,
    }


def _trace_analysis_stages(
    analysis: Analysis,
    t: StageTimings,
) -> list[dict[str, object]]:
    return [
        {
            "stage_id": "text_normalization",
            "name": "Text normalization",
            "status": "SUCCESS",
            "duration_ms": t.norm_ms,
            "inputs": {"rule": "normalize_placeholders"},
            "outputs": {"normalized": True},
        },
        {
            "stage_id": "distilbert_inference",
            "name": "DistilBERT inference",
            "status": "SUCCESS",
            "duration_ms": t.distilbert_ms,
            "inputs": {
                "model_version": analysis.versions.model_version,
            },
            "outputs": {"top_intent": analysis.intent.label},
        },
        {
            "stage_id": "intent_classification",
            "name": "Intent classification",
            "status": "SUCCESS",
            "duration_ms": t.intent_ms,
            "inputs": {"intent": analysis.intent.label},
            "outputs": {
                "intent": analysis.intent.label,
                "is_in_scope": analysis.is_in_scope,
                "recommendation": analysis.routing.recommendation.value,
            },
        },
        {
            "stage_id": "knowledge_retrieval",
            "name": "Knowledge retrieval",
            "status": "SUCCESS",
            "duration_ms": t.retrieval_ms,
            "inputs": {"top_k": len(analysis.documents)},
            "outputs": {"document_count": len(analysis.documents)},
        },
    ]


def _trace_draft_stages(
    ctx: TraceContext, t: StageTimings, reason_codes: tuple[ReasonCode, ...]
) -> list[dict[str, object]]:
    stages: list[dict[str, object]] = []
    if ctx.reply is not None:
        stages.append(
            {
                "stage_id": "draft_generation",
                "name": "Gemini writer",
                "status": "SUCCESS",
                "duration_ms": t.writer_ms,
                "inputs": {"intent": ctx.analysis.intent.label},
                "outputs": {"is_clarification": ctx.reply.is_clarification},
            }
        )
    elif ctx.drafting is not None:
        stages.append(
            {
                "stage_id": "draft_generation",
                "name": "Gemini writer",
                "status": "FAILED",
                "duration_ms": t.writer_ms,
                "reason": "Draft generation failed or refused",
            }
        )
    else:
        stages.append(
            {
                "stage_id": "draft_generation",
                "name": "Gemini writer",
                "status": "NOT_EXECUTED",
                "duration_ms": 0,
                "reason": (f"Routing recommendation: {ctx.analysis.routing.recommendation.value}"),
            }
        )

    if ctx.draft is not None:
        stages.append(
            {
                "stage_id": "grounding_validation",
                "name": "Grounding validation",
                "status": "SUCCESS",
                "duration_ms": t.grounding_ms,
                "inputs": {"citation_count": len(ctx.draft.citations)},
                "outputs": {"grounded": True},
            }
        )
    elif ctx.reply is not None:
        stages.append(
            {
                "stage_id": "grounding_validation",
                "name": "Grounding validation",
                "status": "FAILED",
                "duration_ms": t.grounding_ms,
                "error_details": _check_failure_details(reason_codes),
            }
        )
    else:
        stages.append(
            {
                "stage_id": "grounding_validation",
                "name": "Grounding validation",
                "status": "NOT_EXECUTED",
                "duration_ms": 0,
                "reason": "No draft available for grounding validation",
            }
        )
    return stages


_CHECK_FAILURE_DETAILS = {
    "grounding_failed": "Draft citation check failed",
    "llm_invalid_output": "Draft output check failed",
}


def _check_failure_details(reason_codes: tuple[ReasonCode, ...]) -> str:
    # Name the check that stopped the draft, so a rejection is never shown as another one.
    for code in reason_codes:
        if (details := _CHECK_FAILURE_DETAILS.get(str(code))) is not None:
            return details
    return "Draft check failed"


def _trace_judge_stages(
    ctx: TraceContext, t: StageTimings, judge_critical_score_min: float
) -> list[dict[str, object]]:
    if ctx.judge_res is None:
        return [
            {
                "stage_id": "llm_judge",
                "name": "Gemini Judge",
                "status": "NOT_EXECUTED",
                "duration_ms": 0,
                "reason": "Judge evaluation was not executed",
            },
            {
                "stage_id": "critical_gates",
                "name": "Critical gates",
                "status": "NOT_EXECUTED",
                "duration_ms": 0,
                "reason": "No judge evaluation to gate",
            },
            {
                "stage_id": "regeneration",
                "name": "Regeneration",
                "status": "NOT_EXECUTED",
                "duration_ms": 0,
                "reason": "No regeneration required",
            },
        ]
    model_name = ctx.judge.model_name if ctx.judge is not None else "gemini-2.5-flash"
    scores = ctx.judge_res.verdict.scores
    can_pass = (
        not ctx.judge_res.verdict.critical_policy_violation
        and scores.factual_grounding >= judge_critical_score_min
        and scores.policy_compliance >= judge_critical_score_min
    )
    regen_executed = ctx.judge_res.regen_count > 0
    regen_stage: dict[str, object] = {
        "stage_id": "regeneration",
        "name": "Regeneration",
        "status": "SUCCESS" if regen_executed else "NOT_EXECUTED",
        "duration_ms": t.regen_ms if regen_executed else 0,
    }
    if regen_executed:
        regen_stage["inputs"] = {"attempt": ctx.judge_res.regen_count}
        regen_stage["outputs"] = {"regenerated": True}
    else:
        regen_stage["reason"] = "No regeneration required"
    return [
        {
            "stage_id": "llm_judge",
            "name": "Gemini Judge",
            "status": "SUCCESS",
            "duration_ms": t.judge_ms,
            "inputs": {"model": model_name, "provider": "google"},
            "outputs": {
                "initial_verdict": ctx.judge_res.initial_verdict.value,
                "verdict": ctx.judge_res.verdict.status.value,
            },
        },
        {
            "stage_id": "critical_gates",
            "name": "Critical gates",
            "status": "SUCCESS",
            "duration_ms": ctx.judge_res.gates_ms,
            "inputs": {"min_score": judge_critical_score_min},
            "outputs": {
                "can_pass_critical_gates": can_pass,
                "has_critical_policy_violation": (ctx.judge_res.verdict.critical_policy_violation),
            },
        },
        regen_stage,
    ]
