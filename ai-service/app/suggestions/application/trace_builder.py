"""Build the pipeline trace and the judge evaluation of one drafting call (ARCH-15).

The builders turn what `ReleasePipeline` measured into the domain records of
`app.suggestions.domain.trace`. They read no clock but the one passed in, and they never copy a
message, a prompt, or the text of a draft into a record (ESC-05, LOG-29).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.drafting import DraftJudge, JudgeStatus, JudgeVerdict, WrittenDraft
from app.suggestions.domain import Analysis, Draft, ReasonCode
from app.suggestions.domain.masking import MaskedText
from app.suggestions.domain.trace import (
    FinalDecision,
    JudgeEvaluation,
    PipelineTrace,
    RegenerationAttempt,
    SkipReason,
    StageDurations,
    StageId,
    StageStatus,
    TraceStage,
    TraceValue,
)

JUDGE_PROVIDER = "google"
_UNAVAILABLE = ReasonCode("llm_unavailable")
_GROUNDING_FAILED = ReasonCode("grounding_failed")
_CHECK_FAILURES = frozenset({_GROUNDING_FAILED, ReasonCode("llm_invalid_output")})
_JUDGMENT_STATUS = "judgment_status"
_PENDING = "pending"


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
    regen_attempts: tuple[RegenerationAttempt, ...] = ()


@dataclass(frozen=True, slots=True)
class TraceContext:
    """Inputs needed to assemble the `PipelineTrace` of one request.

    Attributes:
        failure_reason_code: Why the writer or the judge failed, for the stage that failed.
        is_judgment_pending: Whether the judge could not evaluate the returned draft, so its
            judgment is deferred (ADR-0045).
    """

    analysis: Analysis
    drafting: DraftingState | None = None
    reply: WrittenDraft | None = None
    draft: Draft | None = None
    judge_res: JudgeResult | None = None
    judge: DraftJudge | None = None
    timings: StageTimings | None = None
    failure_reason_code: ReasonCode | None = None
    is_judgment_pending: bool = False


def can_pass_critical_gates(verdict: JudgeVerdict, critical_score_min: float) -> bool:
    """Return whether a verdict passes the critical gates on grounding and policy compliance.

    Args:
        verdict: The verdict of the judge.
        critical_score_min: The lowest score that passes a critical gate.

    Returns:
        True when there is no critical violation and both critical scores pass.
    """
    return (
        not verdict.critical_policy_violation
        and verdict.scores.factual_grounding >= critical_score_min
        and verdict.scores.policy_compliance >= critical_score_min
    )


@dataclass(frozen=True, slots=True)
class TraceBuilder:
    """Build the records of one call with the critical score and the clock of the pipeline."""

    judge_critical_score_min: float
    now: Callable[[], datetime]

    def judge_evaluation(
        self,
        judge_res: JudgeResult,
        judge_ms: int,
        judge: DraftJudge,
        final_decision: FinalDecision,
    ) -> JudgeEvaluation:
        """Return the evaluation of the last draft.

        Args:
            judge_res: The last evaluation and the regeneration history.
            judge_ms: The time of every judge call of the request together.
            judge: The judge, for the name of its model.
            final_decision: What the pipeline did after the evaluation.

        Returns:
            The evaluation.
        """
        verdict = judge_res.verdict
        return JudgeEvaluation(
            provider=JUDGE_PROVIDER,
            model=judge.model_name,
            verdict=verdict.status,
            initial_verdict=judge_res.initial_verdict,
            scores=verdict.scores,
            has_critical_policy_violation=verdict.critical_policy_violation,
            can_pass_critical_gates=can_pass_critical_gates(verdict, self.judge_critical_score_min),
            regeneration_count=judge_res.regen_count,
            execution_duration_ms=judge_ms,
            evaluated_at=self.now(),
            final_decision=final_decision,
            insufficiency_type=verdict.insufficiency_type,
            issues=verdict.issues,
            unsupported_claims=verdict.unsupported_claims,
            regeneration_attempts=judge_res.regen_attempts,
        )

    def pipeline_trace(
        self,
        ctx: TraceContext,
        outcome_status: str,
        reason_codes: tuple[ReasonCode, ...],
        total_ms: int,
    ) -> PipelineTrace:
        """Return the trace of one call, every stage in its place.

        Args:
            ctx: What the call measured.
            outcome_status: The status of the outcome, such as `draft_ready`.
            reason_codes: The reason codes of the drafting step.
            total_ms: The time of the whole call.

        Returns:
            The trace.
        """
        t = ctx.timings or (ctx.drafting.timings if ctx.drafting is not None else StageTimings())
        final = TraceStage(
            StageId.FINAL_DECISION,
            "Final decision",
            StageStatus.SUCCESS,
            0,
            outputs={
                "outcome_status": outcome_status,
                "reason_codes": tuple(str(code) for code in reason_codes),
                **_pending_judgment(ctx),
            },
        )
        stages = (
            *_analysis_stages(ctx.analysis, t),
            _writer_stage(ctx, t),
            _grounding_stage(ctx, t, reason_codes),
            *self._judge_stages(ctx, t),
            final,
        )
        return PipelineTrace(
            total_duration_ms=total_ms,
            stages=stages,
            stage_durations=StageDurations(
                classification_ms=t.distilbert_ms + t.intent_ms,
                retrieval_ms=t.retrieval_ms,
                writer_ms=t.writer_ms,
                grounding_validation_ms=t.grounding_ms,
                judge_ms=t.judge_ms,
                regeneration_ms=t.regen_ms,
                total_ms=total_ms,
            ),
        )

    def _judge_stages(self, ctx: TraceContext, t: StageTimings) -> tuple[TraceStage, ...]:
        judge_res = ctx.judge_res
        if judge_res is None:
            return _judge_not_run(ctx, t)
        verdict = judge_res.verdict
        regeneration = (
            TraceStage(
                StageId.REGENERATION,
                "Regeneration",
                StageStatus.SUCCESS,
                t.regen_ms,
                inputs={"attempt": judge_res.regen_count},
                outputs={"regenerated": True},
            )
            if judge_res.regen_count > 0
            else _not_run(StageId.REGENERATION, "Regeneration", SkipReason.NO_REGENERATION_NEEDED)
        )
        model_name = ctx.judge.model_name if ctx.judge is not None else ""
        return (
            TraceStage(
                StageId.LLM_JUDGE,
                "Gemini Judge",
                StageStatus.SUCCESS,
                t.judge_ms,
                inputs={"model": model_name, "provider": JUDGE_PROVIDER},
                outputs={
                    "initial_verdict": judge_res.initial_verdict.value.lower(),
                    "verdict": verdict.status.value.lower(),
                },
            ),
            TraceStage(
                StageId.CRITICAL_GATES,
                "Critical gates",
                StageStatus.SUCCESS,
                judge_res.gates_ms,
                inputs={"min_score": self.judge_critical_score_min},
                outputs={
                    "can_pass_critical_gates": can_pass_critical_gates(
                        verdict, self.judge_critical_score_min
                    ),
                    "has_critical_policy_violation": verdict.critical_policy_violation,
                },
            ),
            regeneration,
        )


def _not_run(stage_id: StageId, name: str, reason: SkipReason) -> TraceStage:
    return TraceStage(stage_id, name, StageStatus.NOT_EXECUTED, 0, skip_reason=reason)


def _analysis_stages(analysis: Analysis, t: StageTimings) -> tuple[TraceStage, ...]:
    return (
        TraceStage(
            StageId.TEXT_NORMALIZATION,
            "Text normalization",
            StageStatus.SUCCESS,
            t.norm_ms,
            inputs={"rule": "normalize_placeholders"},
            outputs={"normalized": True},
        ),
        TraceStage(
            StageId.DISTILBERT_INFERENCE,
            "DistilBERT inference",
            StageStatus.SUCCESS,
            t.distilbert_ms,
            inputs={"model_version": analysis.versions.model_version},
            outputs={"top_intent": analysis.intent.label},
        ),
        TraceStage(
            StageId.INTENT_CLASSIFICATION,
            "Intent classification",
            StageStatus.SUCCESS,
            t.intent_ms,
            inputs={"intent": analysis.intent.label},
            outputs={
                "intent": analysis.intent.label,
                "is_in_scope": analysis.is_in_scope,
                "recommendation": analysis.routing.recommendation.value,
            },
        ),
        TraceStage(
            StageId.KNOWLEDGE_RETRIEVAL,
            "Knowledge retrieval",
            StageStatus.SUCCESS,
            t.retrieval_ms,
            inputs={"top_k": len(analysis.documents)},
            outputs={"document_count": len(analysis.documents)},
        ),
    )


def _writer_stage(ctx: TraceContext, t: StageTimings) -> TraceStage:
    name = "Gemini writer"
    if ctx.reply is not None:
        return TraceStage(
            StageId.DRAFT_GENERATION,
            name,
            StageStatus.SUCCESS,
            t.writer_ms,
            inputs={"intent": ctx.analysis.intent.label},
            outputs={"is_clarification": ctx.reply.is_clarification},
        )
    if ctx.drafting is not None:
        return TraceStage(
            StageId.DRAFT_GENERATION,
            name,
            StageStatus.FAILED,
            t.writer_ms,
            failure_reason_code=ctx.failure_reason_code or _UNAVAILABLE,
        )
    return _not_run(StageId.DRAFT_GENERATION, name, SkipReason.ROUTING_DID_NOT_RECOMMEND_A_DRAFT)


def _grounding_stage(
    ctx: TraceContext, t: StageTimings, reason_codes: tuple[ReasonCode, ...]
) -> TraceStage:
    name = "Grounding validation"
    if ctx.draft is not None:
        return TraceStage(
            StageId.GROUNDING_VALIDATION,
            name,
            StageStatus.SUCCESS,
            t.grounding_ms,
            inputs={"citation_count": len(ctx.draft.citations)},
            outputs={"grounded": True},
        )
    if ctx.reply is not None:
        # Name the check that stopped the draft, so a rejection is never shown as another one.
        failure = next((code for code in reason_codes if code in _CHECK_FAILURES), None)
        return TraceStage(
            StageId.GROUNDING_VALIDATION,
            name,
            StageStatus.FAILED,
            t.grounding_ms,
            failure_reason_code=failure or _GROUNDING_FAILED,
        )
    return _not_run(StageId.GROUNDING_VALIDATION, name, SkipReason.NO_DRAFT_TO_CHECK)


def _judge_not_run(ctx: TraceContext, t: StageTimings) -> tuple[TraceStage, ...]:
    # A judge call that failed keeps its failure; a judge that never ran says why.
    if ctx.draft is not None and ctx.failure_reason_code is not None:
        judge = TraceStage(
            StageId.LLM_JUDGE,
            "Gemini Judge",
            StageStatus.FAILED,
            t.judge_ms,
            outputs=_pending_judgment(ctx),
            failure_reason_code=ctx.failure_reason_code,
        )
    else:
        judge = _not_run(StageId.LLM_JUDGE, "Gemini Judge", SkipReason.NO_DRAFT_TO_JUDGE)
    return (
        judge,
        _not_run(StageId.CRITICAL_GATES, "Critical gates", SkipReason.NO_EVALUATION_TO_GATE),
        _not_run(StageId.REGENERATION, "Regeneration", SkipReason.NO_REGENERATION_NEEDED),
    )


def _pending_judgment(ctx: TraceContext) -> dict[str, TraceValue]:
    # A deferred judgment is named where the judge failed and in the final decision, so the
    # trace never shows a returned draft as judged (ADR-0045).
    return {_JUDGMENT_STATUS: _PENDING} if ctx.is_judgment_pending else {}
