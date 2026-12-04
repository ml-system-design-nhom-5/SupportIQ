"""The runtime judge step of `ReleasePipeline` (runtime LLM-as-a-Judge design, ESC-05).

A draft that passed the grounding check goes to the judge. `PASS` shows it, `FLAG` shows it
with the warning `judge_flagged`, `INSUFFICIENT` asks staff for information, and `FAIL` starts
one regeneration when the budget allows it; a second `FAIL` discards the draft with
`judge_rejected`. A judge call that fails technically discards the draft too, so the judge never
lets a draft through by failing (fail closed). Every outcome is recorded by one event (LOG-17).
"""

import asyncio
import dataclasses
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, cast

from app.drafting import (
    DraftJudge,
    DraftRequest,
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeStatus,
    JudgeVerdict,
    RegenerationFeedback,
    RequestBudget,
    WrittenDraft,
    apply_critical_gates,
)
from app.platform import EventName, EventRecorder, SpanName, StepTracer
from app.suggestions.application.outcomes import (
    BUDGET_EXCEEDED,
    INVALID_OUTPUT,
    JUDGE_FAILED,
    JUDGE_REJECTED,
    MISSING_INFORMATION,
    DraftMeta,
    OutcomeFactory,
    elapsed_ms,
    masked_and_recorded,
)
from app.suggestions.application.trace_builder import (
    DraftingState,
    JudgeResult,
    StageTimings,
    TraceBuilder,
    TraceContext,
    can_pass_critical_gates,
)
from app.suggestions.domain import AnalysisWarning, Draft, DraftOutcome, NoDraft, ReasonCode
from app.suggestions.domain.masking import placeholders_in
from app.suggestions.domain.trace import (
    AttemptOutcome,
    FinalDecision,
    JudgeEvaluation,
    PipelineTrace,
    RegenerationAttempt,
    SubsequentEvaluation,
)

JUDGE_FLAGGED = ReasonCode("judge_flagged")
_MAX_STAFF_NOTE_CHARS = 1_000
_BPS_SCALE = 1_000
_CRITERIA = (
    "factual_grounding",
    "policy_compliance",
    "intent_alignment",
    "completeness",
    "consistency",
)


@dataclass(frozen=True, slots=True)
class JudgeSettings:
    """The settings of the judge step."""

    attempt_timeout_seconds: float
    min_regen_remaining_seconds: float
    critical_score_min: float


@dataclass(frozen=True, slots=True)
class RegenState:
    """What a regeneration carries over from the first attempt."""

    regen_count: int = 0
    regen_attempts: tuple[RegenerationAttempt, ...] = ()
    prior_writer_ms: int = 0
    prior_grounding_ms: int = 0
    prior_judge_ms: int = 0
    prior_gates_ms: int = 0
    regen_started: float | None = None


FIRST_ATTEMPT = RegenState()


@dataclass(frozen=True, slots=True)
class JudgeContext:
    """One draft that passed the grounding check, on its way to the judge."""

    drafting: DraftingState
    draft_request: DraftRequest
    reply: WrittenDraft
    draft: Draft
    judge: DraftJudge
    budget: RequestBudget
    state: RegenState


@dataclass(frozen=True, slots=True)
class _GatedVerdict:
    # The verdict of one judge call, before and after its critical gates.
    raw_verdict: JudgeVerdict
    verdict: JudgeVerdict
    gates_ms: int


# Runs the writer, the grounding check, and the judge again with the feedback of the judge.
type Regenerate = Callable[
    [DraftingState, DraftRequest, RequestBudget, RegenState], Awaitable[DraftOutcome]
]


@dataclass(frozen=True, slots=True)
class JudgeStep:
    """Evaluate a checked draft and turn the verdict into an outcome."""

    settings: JudgeSettings
    outcomes: OutcomeFactory
    traces: TraceBuilder
    events: EventRecorder
    monotonic: Callable[[], float]
    regenerate: Regenerate
    tracer: StepTracer

    async def evaluate(self, ctx: JudgeContext) -> DraftOutcome:
        """Evaluate the draft of `ctx` and return the outcome of its verdict.

        Args:
            ctx: The checked draft and what it was written from.

        Returns:
            The outcome; a failure of the judge is an outcome without a draft.
        """
        if ctx.budget.exhausted():
            return self._failed(ctx, BUDGET_EXCEEDED, judge_started=None)
        masked_draft = masked_and_recorded(self.events, self.tracer, ctx.reply.text)
        judge_request = JudgeRequest(
            message=ctx.draft_request.message,
            intent=ctx.draft_request.intent,
            draft_text=masked_draft.text,
            cited_source_ids=ctx.reply.cited_source_ids,
            is_clarification=ctx.reply.is_clarification,
            policy_sources=ctx.draft_request.policy_sources,
            order_facts=ctx.draft_request.order_facts,
            requires_authority=ctx.draft_request.requires_authority,
        )
        judge_started = self.monotonic()
        timeout = min(self.settings.attempt_timeout_seconds, ctx.budget.remaining())
        try:
            gated = await self._evaluate_in_span(ctx, judge_request, timeout)
        except JudgeCallError as error:
            if not _judge_tracks_budget(ctx.judge):
                ctx.budget.add_usage(error.usage)
            return self._failed(ctx, ReasonCode(error.failure.value), judge_started)
        raw_verdict, verdict, gates_ms = gated.raw_verdict, gated.verdict, gated.gates_ms
        this_judge_ms = elapsed_ms(self.monotonic, judge_started)
        self._record_judged(verdict, this_judge_ms, ctx.state.regen_count)
        judge_res = JudgeResult(
            verdict=verdict,
            initial_verdict=raw_verdict.status,
            judge_started=judge_started,
            judge_ended=self.monotonic(),
            gates_ms=ctx.state.prior_gates_ms + gates_ms,
            regen_count=ctx.state.regen_count,
            regen_attempts=self._with_subsequent(
                ctx, verdict, this_judge_ms, len(masked_draft.text)
            ),
        )
        return await self._dispatch(ctx, judge_res, len(masked_draft.text))

    async def _evaluate_in_span(
        self, ctx: JudgeContext, request: JudgeRequest, attempt_seconds: float
    ) -> _GatedVerdict:
        # One call of the judge (with bounded retries when supported) and its critical gates, in
        # the span `judge_draft`. A budget spent by the call is a failure of the judge step.
        tracks_budget = _judge_tracks_budget(ctx.judge)
        with self.tracer.step(SpanName.JUDGE_DRAFT):
            try:
                if tracks_budget:
                    budgeted = cast("_BudgetedJudge", ctx.judge)
                    raw_verdict = await asyncio.to_thread(
                        budgeted.evaluate, request, attempt_seconds, ctx.budget
                    )
                else:
                    raw_verdict = await asyncio.to_thread(
                        ctx.judge.evaluate, request, attempt_seconds
                    )
            except JudgeCallError as error:
                self.tracer.record_failure(error.failure.value)
                raise
            if not tracks_budget:
                ctx.budget.add_usage(raw_verdict.usage)
            if ctx.budget.exhausted():
                self.tracer.record_failure(BUDGET_EXCEEDED)
                raise JudgeCallError(JudgeFailure.BUDGET_EXCEEDED)
            gates_started = self.monotonic()
            verdict = apply_critical_gates(raw_verdict, self.settings.critical_score_min)
            gates_ms = elapsed_ms(self.monotonic, gates_started)
            self.tracer.record_outcome(verdict.status)
            return _GatedVerdict(raw_verdict, verdict, gates_ms)

    def _with_subsequent(
        self, ctx: JudgeContext, verdict: JudgeVerdict, judge_ms: int, draft_chars: int
    ) -> tuple[RegenerationAttempt, ...]:
        # The evaluation of a regenerated draft completes the record of its attempt.
        attempts = ctx.state.regen_attempts
        if ctx.state.regen_count == 0 or not attempts:
            return attempts
        subsequent = SubsequentEvaluation(
            verdict=verdict.status,
            has_critical_policy_violation=verdict.critical_policy_violation,
            can_pass_critical_gates=can_pass_critical_gates(
                verdict, self.settings.critical_score_min
            ),
            issues=verdict.issues,
            unsupported_claims=verdict.unsupported_claims,
            execution_duration_ms=judge_ms,
        )
        last = dataclasses.replace(
            attempts[-1],
            regenerated_draft_char_count=draft_chars,
            subsequent_evaluation=subsequent,
            final_outcome=AttemptOutcome.of(verdict.status),
        )
        return (*attempts[:-1], last)

    async def _dispatch(
        self, ctx: JudgeContext, judge_res: JudgeResult, draft_chars: int
    ) -> DraftOutcome:
        status = judge_res.verdict.status
        judge_ms = ctx.state.prior_judge_ms + elapsed_ms(self.monotonic, judge_res.judge_started)
        timings = self._timings(ctx, judge_ms, judge_res.gates_ms)
        if status is JudgeStatus.PASS:
            evaluation = self._evaluation(ctx, judge_res, judge_ms, FinalDecision.DRAFT_READY)
            meta = DraftMeta(
                is_clarification=ctx.reply.is_clarification,
                evaluation=evaluation,
                pipeline_trace=self._trace(ctx, judge_res, timings, "draft_ready", ()),
            )
            return self.outcomes.ready(ctx.drafting, ctx.draft, ctx.budget.usage, meta)
        if status is JudgeStatus.INSUFFICIENT:
            evaluation = self._evaluation(ctx, judge_res, judge_ms, FinalDecision.ABSTAINED)
            return self._insufficient(ctx, judge_res, evaluation, timings)
        if ctx.state.regen_count == 0 and status is JudgeStatus.FLAG:
            evaluation = self._evaluation(ctx, judge_res, judge_ms, FinalDecision.DRAFT_READY)
            return self._flagged(ctx, judge_res, evaluation, timings)
        if (
            ctx.state.regen_count == 0
            and status is JudgeStatus.FAIL
            and ctx.budget.can_run(self.settings.min_regen_remaining_seconds)
        ):
            return await self._regenerated(ctx, judge_res, judge_ms, draft_chars)
        evaluation = self._evaluation(ctx, judge_res, judge_ms, FinalDecision.JUDGE_REJECTED)
        meta = DraftMeta(
            evaluation=evaluation,
            pipeline_trace=self._trace(ctx, judge_res, timings, "no_draft", (JUDGE_REJECTED,)),
        )
        return self.outcomes.no_draft(ctx.drafting, JUDGE_REJECTED, ctx.budget.usage, meta)

    async def _regenerated(
        self, ctx: JudgeContext, judge_res: JudgeResult, judge_ms: int, draft_chars: int
    ) -> DraftOutcome:
        feedback = self._feedback(judge_res.verdict)
        attempt = RegenerationAttempt(
            attempt_number=1, original_draft_char_count=draft_chars, judge_feedback=feedback
        )
        self.events.record(EventName.DRAFT_REGENERATED, regen_count=1)
        state = RegenState(
            regen_count=1,
            regen_attempts=(*judge_res.regen_attempts, attempt),
            prior_writer_ms=ctx.state.prior_writer_ms,
            prior_grounding_ms=ctx.state.prior_grounding_ms,
            prior_judge_ms=judge_ms,
            prior_gates_ms=judge_res.gates_ms,
            regen_started=self.monotonic(),
        )
        request = dataclasses.replace(ctx.draft_request, regeneration_feedback=feedback)
        # The writer, the checks, and the judge of the one regeneration are steps of their own,
        # under this span.
        with self.tracer.step(SpanName.REGENERATE_DRAFT):
            return await self.regenerate(ctx.drafting, request, ctx.budget, state)

    def _insufficient(
        self,
        ctx: JudgeContext,
        judge_res: JudgeResult,
        evaluation: JudgeEvaluation,
        timings: StageTimings,
    ) -> DraftOutcome:
        verdict = judge_res.verdict
        if (
            ctx.state.regen_count == 0
            and verdict.insufficiency_type is InsufficiencyType.MISSING_CUSTOMER_INFO
            and ctx.reply.is_clarification
        ):
            meta = DraftMeta(
                is_clarification=True,
                evaluation=dataclasses.replace(
                    evaluation, final_decision=FinalDecision.DRAFT_READY
                ),
                pipeline_trace=self._trace(ctx, judge_res, timings, "draft_ready", ()),
            )
            return self.outcomes.ready(ctx.drafting, ctx.draft, ctx.budget.usage, meta)
        note = _staff_note(verdict, ctx.draft_request.message)
        if note is None:
            return self._invalid_note(ctx, judge_res, evaluation, timings)
        meta = DraftMeta(
            staff_note=note,
            evaluation=evaluation,
            pipeline_trace=self._trace(ctx, judge_res, timings, "no_draft", (MISSING_INFORMATION,)),
        )
        return self.outcomes.no_draft(ctx.drafting, MISSING_INFORMATION, ctx.budget.usage, meta)

    def _flagged(
        self,
        ctx: JudgeContext,
        judge_res: JudgeResult,
        evaluation: JudgeEvaluation,
        timings: StageTimings,
    ) -> DraftOutcome:
        note = _staff_note(judge_res.verdict, ctx.drafting.masked.text)
        if note is None:
            return self._invalid_note(ctx, judge_res, evaluation, timings)
        warnings = ctx.drafting.analysis.warnings
        warning = AnalysisWarning(
            warning_id=f"warning-{len(warnings) + 1}", reason_code=JUDGE_FLAGGED
        )
        analysis = dataclasses.replace(ctx.drafting.analysis, warnings=(*warnings, warning))
        drafting = dataclasses.replace(ctx.drafting, analysis=analysis)
        flagged = dataclasses.replace(ctx, drafting=drafting)
        meta = DraftMeta(
            is_clarification=ctx.reply.is_clarification,
            staff_note=note,
            evaluation=evaluation,
            pipeline_trace=self._trace(
                flagged, judge_res, timings, "draft_ready", (JUDGE_FLAGGED,)
            ),
        )
        return self.outcomes.ready(drafting, ctx.draft, ctx.budget.usage, meta)

    def _invalid_note(
        self,
        ctx: JudgeContext,
        judge_res: JudgeResult,
        evaluation: JudgeEvaluation,
        timings: StageTimings,
    ) -> NoDraft:
        # A note with a placeholder that the message does not hold is invalid output (ADR-0010).
        meta = DraftMeta(
            evaluation=dataclasses.replace(
                evaluation, final_decision=FinalDecision.LLM_UNAVAILABLE
            ),
            pipeline_trace=self._trace(ctx, judge_res, timings, "no_draft", (INVALID_OUTPUT,)),
        )
        return self.outcomes.no_draft(ctx.drafting, INVALID_OUTPUT, ctx.budget.usage, meta)

    def _failed(self, ctx: JudgeContext, code: ReasonCode, judge_started: float | None) -> NoDraft:
        # One event records the failure where it is handled (LOG-17, ERR-05): `draft.judge_failed`
        # for a judge call that failed, or the event of the code when the budget ran out first.
        this_judge_ms = 0 if judge_started is None else elapsed_ms(self.monotonic, judge_started)
        judge_ms = ctx.state.prior_judge_ms + this_judge_ms
        timings = self._timings(ctx, judge_ms, ctx.state.prior_gates_ms)
        trace = self.traces.pipeline_trace(
            TraceContext(
                analysis=ctx.drafting.analysis,
                drafting=ctx.drafting,
                reply=ctx.reply,
                draft=ctx.draft,
                judge=ctx.judge,
                timings=timings,
                failure_reason_code=code,
            ),
            "no_draft",
            (code,),
            elapsed_ms(self.monotonic, ctx.drafting.started),
        )
        meta = DraftMeta(pipeline_trace=trace)
        if judge_started is None:
            return self.outcomes.no_draft(ctx.drafting, code, ctx.budget.usage, meta)
        return self.outcomes.no_draft(
            ctx.drafting,
            code,
            ctx.budget.usage,
            meta,
            kind=JUDGE_FAILED,
            extra={"judge_ms": this_judge_ms, "regen_count": ctx.state.regen_count},
        )

    def _timings(self, ctx: JudgeContext, judge_ms: int, gates_ms: int) -> StageTimings:
        started = ctx.state.regen_started
        return dataclasses.replace(
            ctx.drafting.timings,
            writer_ms=ctx.state.prior_writer_ms,
            grounding_ms=ctx.state.prior_grounding_ms,
            judge_ms=judge_ms,
            gates_ms=gates_ms,
            regen_ms=elapsed_ms(self.monotonic, started) if started is not None else 0,
        )

    def _trace(
        self,
        ctx: JudgeContext,
        judge_res: JudgeResult,
        timings: StageTimings,
        outcome_status: str,
        codes: tuple[ReasonCode, ...],
    ) -> PipelineTrace:
        return self.traces.pipeline_trace(
            TraceContext(
                analysis=ctx.drafting.analysis,
                drafting=ctx.drafting,
                reply=ctx.reply,
                draft=ctx.draft,
                judge_res=judge_res,
                judge=ctx.judge,
                timings=timings,
            ),
            outcome_status,
            codes,
            elapsed_ms(self.monotonic, ctx.drafting.started),
        )

    def _evaluation(
        self,
        ctx: JudgeContext,
        judge_res: JudgeResult,
        judge_ms: int,
        decision: FinalDecision,
    ) -> JudgeEvaluation:
        return self.traces.judge_evaluation(judge_res, judge_ms, ctx.judge, decision)

    def _feedback(self, verdict: JudgeVerdict) -> RegenerationFeedback:
        threshold = self.settings.critical_score_min
        scores = verdict.scores
        below = {
            "factual_grounding": scores.factual_grounding < threshold,
            "policy_compliance": (
                scores.policy_compliance < threshold or verdict.critical_policy_violation
            ),
            "intent_alignment": scores.intent_alignment < threshold,
            "completeness": scores.completeness < threshold,
            "consistency": scores.consistency < threshold,
        }
        return RegenerationFeedback(
            failed_criteria=tuple(name for name in _CRITERIA if below[name]),
            issues=tuple(
                masked_and_recorded(self.events, self.tracer, item).text for item in verdict.issues
            ),
            unsupported_claims=tuple(
                masked_and_recorded(self.events, self.tracer, item).text
                for item in verdict.unsupported_claims
            ),
        )

    def _record_judged(self, verdict: JudgeVerdict, judge_ms: int, regen_count: int) -> None:
        scores = verdict.scores
        self.events.record(
            EventName.DRAFT_JUDGED,
            judge_status=verdict.status.value,
            judge_ms=judge_ms,
            regen_count=regen_count,
            factual_grounding_bps=round(scores.factual_grounding * _BPS_SCALE),
            intent_alignment_bps=round(scores.intent_alignment * _BPS_SCALE),
            completeness_bps=round(scores.completeness * _BPS_SCALE),
            consistency_bps=round(scores.consistency * _BPS_SCALE),
            policy_compliance_bps=round(scores.policy_compliance * _BPS_SCALE),
        )


def _staff_note(verdict: JudgeVerdict, prompt_message: str) -> str | None:
    # The note names at most two issues; one with a placeholder that the message does not hold
    # makes the note invalid (ADR-0010).
    if verdict.status is JudgeStatus.INSUFFICIENT:
        base = (
            "Insufficient evidence in retrieved KB or order context "
            "to draft a policy-grounded reply."
        )
    else:
        base = "Judge flagged this draft for staff review before sending."
    detail = "; ".join(verdict.issues[:2])
    note = f"{base} Issues: {detail}" if detail else base
    note = note[:_MAX_STAFF_NOTE_CHARS].strip()
    if not note or not placeholders_in(note) <= placeholders_in(prompt_message):
        return None
    return note


class _BudgetedJudge(Protocol):
    def evaluate(
        self,
        request: JudgeRequest,
        timeout_seconds: float,
        budget: RequestBudget | None = None,
    ) -> JudgeVerdict: ...


def _judge_tracks_budget(judge: DraftJudge) -> bool:
    return "budget" in inspect.signature(judge.evaluate).parameters
