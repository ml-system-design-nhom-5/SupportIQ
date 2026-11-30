"""The pipeline of one release: classify, search, route, and draft when routing allows (ADR-0005).

It implements the `SuggestionPipeline` port. The model, the search, and the LLM block, so each
runs in a worker thread. The LLM is called only when routing recommends a draft; masking runs
before every call (SEC-06). A failure of the drafting step is an outcome, never an error: the
draft status is `llm_unavailable` and the reason code says which failure (contracts v1 design,
Reason codes). The authority flag comes only from routing, never from the drafting step.
Nothing of the message, the prompt, or the draft is logged (LOG-29).
"""

import asyncio
import dataclasses
import inspect
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC
from types import MappingProxyType

from app.drafting import (
    DraftJudge,
    DraftReply,
    DraftRequest,
    DraftWriter,
    InsufficiencyType,
    JudgeCallError,
    JudgeRequest,
    JudgeStatus,
    JudgeVerdict,
    LlmCallError,
    LlmFailure,
    OrderFact,
    PolicySource,
    RegenerationFeedback,
    RequestBudget,
    TokenPrices,
    TokenUsage,
    UnanswerableRequest,
    WrittenDraft,
    apply_critical_gates,
)
from app.intent import (
    AdaptiveMasker,
    AdaptiveMaskingResult,
    IntentClassifier,
    IntentDistribution,
)
from app.platform import (
    MILLISECONDS_PER_SECOND,
    EventAttributeValue,
    EventName,
    EventRecorder,
)
from app.release import LoadedRelease
from app.retrieval import DocumentSearch
from app.suggestions.application.trace_builder import (
    DraftingState,
    JudgeResult,
    RegenAttemptRecord,
    StageTimings,
    TraceContext,
    build_judge_evaluation,
    build_pipeline_trace,
    to_adaptive_masking_contract,
)
from app.suggestions.domain import (
    Analysis,
    AnalysisWarning,
    ConfidenceBand,
    DocumentIntents,
    Draft,
    DraftOutcome,
    DraftReady,
    IntentName,
    LlmUsage,
    MaskCounts,
    ModelIntent,
    MoneyAmount,
    NoDraft,
    NoDraftStatus,
    OrderFacts,
    OutcomeDetails,
    RankedDocument,
    ReasonCode,
    RoutingConfiguration,
    RoutingRecommendation,
    StaffIntent,
    StepLatencies,
    SuggestionInput,
)
from app.suggestions.domain.evidence import (
    NO_VALID_DOCUMENT,
    Evidence,
    Ranking,
    assess_evidence,
)
from app.suggestions.domain.grounding import (
    GROUNDING_FAILED,
    DraftCheckError,
    check_draft,
)
from app.suggestions.domain.masking import MaskedText, mask_personal_data, placeholders_in
from app.suggestions.domain.routing_rules import (
    IN_SCOPE_INTENTS,
    IntentAssessment,
    assess_intent,
    ordered,
    requires_authority,
    route,
)
from app.suggestions.domain.usage import UsageOutOfRangeError, contract_usage

SIGNAL_DISAGREEMENT = ReasonCode("signal_disagreement")
MISSING_INFORMATION = ReasonCode("missing_information")
JUDGE_FLAGGED = ReasonCode("judge_flagged")
_NO_MASKS = MaskCounts(email=0, phone=0, card=0)
_UNAVAILABLE = ReasonCode(LlmFailure.UNAVAILABLE.value)
_INVALID_OUTPUT = ReasonCode(LlmFailure.INVALID_OUTPUT.value)
_BUDGET_EXCEEDED = ReasonCode("budget_exceeded")
_MAX_STAFF_NOTE_CHARS = 1_000
_BPS_SCALE = 1_000


@dataclass(frozen=True, slots=True)
class PipelinePorts:
    """The adapters of the pipeline.

    Attributes:
        classifier: The intent model of the release.
        adaptive_masking: The adaptive-masking transform applied before classification.
        search: The search of the KB of the release.
        writer: The LLM step, within its budget.
        count_tokens: The number of tokens of a text, as the encoder counts them.
    """

    classifier: IntentClassifier
    search: DocumentSearch
    writer: DraftWriter
    count_tokens: Callable[[str], int]
    adaptive_masking: AdaptiveMasker | None = None
    judge: DraftJudge | None = None


@dataclass(frozen=True, slots=True)
class PipelineValues:
    """The values of the release and the settings that the pipeline reads."""

    routing: RoutingConfiguration
    mapping: DocumentIntents
    top_k_documents: int
    token_budget_tokens: int
    uncited_segment_max_chars: int
    prices: TokenPrices
    llm_budget_seconds: float = 10.0
    judge_attempt_timeout_seconds: float = 2.5
    judge_min_regen_remaining_seconds: float = 4.0
    judge_critical_score_min: float = 0.7


_StageTimings = StageTimings
_RegenAttemptRecord = RegenAttemptRecord
_Drafting = DraftingState
_JudgeResult = JudgeResult
_TraceContext = TraceContext
_to_adaptive_masking_contract = to_adaptive_masking_contract


@dataclass(frozen=True, slots=True)
class _Analyzed:
    analysis: Analysis
    evidence: Evidence
    authority_required: bool
    masking: AdaptiveMaskingResult | None
    timings: _StageTimings = dataclasses.field(default_factory=_StageTimings)


@dataclass(frozen=True, slots=True)
class _NoDraftKind:
    # A drafting step that ends without a draft: its status, and the one event that records it
    # where it is handled (LOG-17).
    status: NoDraftStatus
    event: EventName


_LLM_FAILED = _NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.LLM_CALL_FAILED)
_CHECK_FAILED = _NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.GROUNDING_CHECK_FAILED)
_UNANSWERABLE = _NoDraftKind(NoDraftStatus.ABSTAINED, EventName.DRAFT_ABSTAINED)
# The final reason code alone chooses the kind, so each code always leads to the same event
# (LOG-19; contracts v1 design, Reason codes): a failure at the provider, an output that is
# unusable, or sources that the LLM found insufficient.
_NO_DRAFT_KINDS: Mapping[ReasonCode, _NoDraftKind] = MappingProxyType(
    {
        _UNAVAILABLE: _LLM_FAILED,
        _INVALID_OUTPUT: _CHECK_FAILED,
        _BUDGET_EXCEEDED: _LLM_FAILED,
        GROUNDING_FAILED: _CHECK_FAILED,
        NO_VALID_DOCUMENT: _UNANSWERABLE,
        MISSING_INFORMATION: _UNANSWERABLE,
    }
)


@dataclass(frozen=True, slots=True)
class _JudgeContext:
    drafting: _Drafting
    draft_request: DraftRequest
    reply: WrittenDraft
    draft: Draft
    judge: DraftJudge
    budget: RequestBudget
    regen_count: int
    regen_attempts: tuple[_RegenAttemptRecord, ...] = ()
    prior_writer_ms: int = 0
    prior_grounding_ms: int = 0
    prior_judge_ms: int = 0
    prior_gates_ms: int = 0
    regen_started: float | None = None


@dataclass(frozen=True, slots=True)
class _RegenState:
    regen_count: int = 0
    regen_attempts: tuple[_RegenAttemptRecord, ...] = ()
    prior_writer_ms: int = 0
    prior_grounding_ms: int = 0
    prior_judge_ms: int = 0
    prior_gates_ms: int = 0
    regen_started: float | None = None


_EMPTY_REGEN_STATE = _RegenState()


@dataclass(frozen=True, slots=True)
class _DraftMeta:
    is_clarification: bool = False
    staff_note: str | None = None
    evaluation: dict[str, object] | None = None
    pipeline_trace: dict[str, object] | None = None
    adaptive_masking: dict[str, object] | None = None


_EMPTY_DRAFT_META = _DraftMeta()


class ReleasePipeline:
    """Implement the `SuggestionPipeline` port with the assets of one release."""

    def __init__(
        self,
        ports: PipelinePorts,
        values: PipelineValues,
        events: EventRecorder,
        monotonic: Callable[[], float],
    ) -> None:
        """Keep the adapters, the values, the event recorder, and the clock of latencies.

        Args:
            ports: The adapters of the pipeline.
            values: The values of the release and the settings.
            events: Where the pipeline records its events.
            monotonic: A clock in seconds that never goes back.
        """
        self._ports = ports
        self._values = values
        self._events = events
        self._monotonic = monotonic

    async def analyze(self, request: SuggestionInput, release: LoadedRelease) -> Analysis:
        """Run the pipeline up to routing, without the LLM.

        Args:
            request: The validated request.
            release: The loaded release.

        Returns:
            The analysis.
        """
        started = self._monotonic()
        analyzed = await self._analyzed(request, release, started)
        return analyzed.analysis

    async def draft(self, request: SuggestionInput, release: LoadedRelease) -> DraftOutcome:
        """Run the whole pipeline, with the LLM when routing recommends a draft.

        Args:
            request: The validated request.
            release: The loaded release.

        Returns:
            The draft outcome; a failure of the drafting step is an outcome.
        """
        started = self._monotonic()
        analyzed = await self._analyzed(request, release, started)
        analysis = analyzed.analysis
        recommendation = analysis.routing.recommendation
        if recommendation is not RoutingRecommendation.DRAFT:
            status = (
                NoDraftStatus.ESCALATION_RECOMMENDED
                if recommendation is RoutingRecommendation.ESCALATE
                else NoDraftStatus.ABSTAINED
            )
            return self._without_llm(analysis, status, started, analyzed.masking, analyzed.timings)
        return await self._drafted(request, analyzed, started)

    async def _drafted(
        self, request: SuggestionInput, analyzed: _Analyzed, started: float
    ) -> DraftOutcome:
        analysis = analyzed.analysis
        masked = self._masked(request.message)
        policy_sources = self._policy_sources(analyzed.evidence)
        draft_request = DraftRequest(
            message=masked.text,
            intent=analysis.intent.label,
            policy_sources=policy_sources,
            # Order facts are numbered after the policy sources, so every source ID is unique.
            order_facts=_order_facts(request.order_facts, first_source=len(policy_sources) + 1),
            requires_authority=analyzed.authority_required,
        )
        llm_started = self._monotonic()
        budget = RequestBudget(llm_started + self._values.llm_budget_seconds, self._monotonic)
        drafting = _Drafting(analysis, masked, started, llm_started, analyzed.timings)
        return await self._run_generation_and_judge(
            drafting, draft_request, budget, masking=analyzed.masking
        )

    async def _run_generation_and_judge(
        self,
        drafting: _Drafting,
        draft_request: DraftRequest,
        budget: RequestBudget,
        *,
        masking: AdaptiveMaskingResult | None = None,
        state: _RegenState = _EMPTY_REGEN_STATE,
    ) -> DraftOutcome:
        writer_started = drafting.llm_started if state.regen_count == 0 else self._monotonic()
        try:
            reply, writer_tracked_budget = await asyncio.to_thread(
                self._call_writer,
                draft_request,
                budget,
                self._values.judge_attempt_timeout_seconds if state.regen_count == 0 else 0.0,
            )
        except LlmCallError as error:
            writer_ms = state.prior_writer_ms + self._elapsed_ms(writer_started)
            regen_ms = (
                self._elapsed_ms(state.regen_started) if state.regen_started is not None else 0
            )
            timings = dataclasses.replace(drafting.timings, writer_ms=writer_ms, regen_ms=regen_ms)
            if not self._writer_tracks_budget():
                budget.add_usage(error.usage)
            code = ReasonCode(error.failure.value)
            trace = self._build_pipeline_trace(
                _TraceContext(
                    analysis=drafting.analysis,
                    drafting=drafting,
                    masking=masking,
                    timings=timings,
                ),
                "no_draft",
                (code,),
                self._elapsed_ms(drafting.started),
            )
            return self._no_draft(
                drafting,
                code,
                budget.usage,
                _DraftMeta(
                    pipeline_trace=trace,
                    adaptive_masking=_to_adaptive_masking_contract(masking),
                ),
            )
        writer_ms = state.prior_writer_ms + self._elapsed_ms(writer_started)
        if not writer_tracked_budget:
            budget.add_usage(reply.usage)
        if isinstance(reply, UnanswerableRequest):
            return self._unanswerable_outcome(drafting, budget, masking, state, writer_ms)
        grounding_started = self._monotonic()
        checked = self._check_written_reply(drafting, draft_request, reply, budget, masking=masking)
        grounding_ms = state.prior_grounding_ms + self._elapsed_ms(grounding_started)
        if isinstance(checked, NoDraft):
            outcome: DraftOutcome = checked
        elif self._ports.judge is not None:
            ctx = _JudgeContext(
                drafting,
                draft_request,
                reply,
                checked,
                self._ports.judge,
                budget,
                state.regen_count,
                regen_attempts=state.regen_attempts,
                prior_writer_ms=writer_ms,
                prior_grounding_ms=grounding_ms,
                prior_judge_ms=state.prior_judge_ms,
                prior_gates_ms=state.prior_gates_ms,
                regen_started=state.regen_started,
            )
            outcome = await self._evaluate_and_handle(ctx, masking=masking)
        else:
            regen_ms = (
                self._elapsed_ms(state.regen_started) if state.regen_started is not None else 0
            )
            timings = dataclasses.replace(
                drafting.timings,
                writer_ms=writer_ms,
                grounding_ms=grounding_ms,
                regen_ms=regen_ms,
            )
            outcome = self._judge_not_configured_outcome(
                drafting,
                reply,
                checked,
                (budget.usage, masking, timings),
            )
        return outcome

    def _unanswerable_outcome(
        self,
        drafting: _Drafting,
        budget: RequestBudget,
        masking: AdaptiveMaskingResult | None,
        state: _RegenState,
        writer_ms: int,
    ) -> NoDraft:
        regen_ms = self._elapsed_ms(state.regen_started) if state.regen_started is not None else 0
        timings = dataclasses.replace(drafting.timings, writer_ms=writer_ms, regen_ms=regen_ms)
        trace = self._build_pipeline_trace(
            _TraceContext(
                analysis=drafting.analysis,
                drafting=drafting,
                masking=masking,
                timings=timings,
            ),
            "no_draft",
            (NO_VALID_DOCUMENT,),
            self._elapsed_ms(drafting.started),
        )
        return self._no_draft(
            drafting,
            NO_VALID_DOCUMENT,
            budget.usage,
            _DraftMeta(
                pipeline_trace=trace,
                adaptive_masking=_to_adaptive_masking_contract(masking),
            ),
        )

    def _judge_not_configured_outcome(
        self,
        drafting: _Drafting,
        reply: WrittenDraft,
        checked: Draft,
        extras: tuple[TokenUsage | None, AdaptiveMaskingResult | None, _StageTimings],
    ) -> DraftOutcome:
        usage, masking, timings = extras
        trace = self._build_pipeline_trace(
            _TraceContext(
                analysis=drafting.analysis,
                drafting=drafting,
                reply=reply,
                draft=checked,
                masking=masking,
                timings=timings,
            ),
            "draft_ready",
            (),
            self._elapsed_ms(drafting.started),
        )
        meta = _DraftMeta(
            is_clarification=reply.is_clarification,
            pipeline_trace=trace,
            adaptive_masking=_to_adaptive_masking_contract(masking),
        )
        return self._ready_outcome(drafting, checked, usage, meta)

    def _check_written_reply(
        self,
        drafting: _Drafting,
        draft_request: DraftRequest,
        reply: WrittenDraft,
        budget: RequestBudget,
        *,
        masking: AdaptiveMaskingResult | None = None,
    ) -> Draft | NoDraft:
        try:
            contract_usage(budget.usage or reply.usage, self._values.prices)
            return check_draft(reply, draft_request, self._values.uncited_segment_max_chars)
        except UsageOutOfRangeError:
            trace = self._build_pipeline_trace(
                _TraceContext(
                    analysis=drafting.analysis, drafting=drafting, reply=reply, masking=masking
                ),
                "no_draft",
                (_INVALID_OUTPUT,),
                self._elapsed_ms(drafting.started),
            )
            return self._no_draft(
                drafting,
                _INVALID_OUTPUT,
                None,
                _DraftMeta(
                    pipeline_trace=trace,
                    adaptive_masking=_to_adaptive_masking_contract(masking),
                ),
            )
        except DraftCheckError as error:
            trace = self._build_pipeline_trace(
                _TraceContext(
                    analysis=drafting.analysis, drafting=drafting, reply=reply, masking=masking
                ),
                "no_draft",
                (error.reason_code,),
                self._elapsed_ms(drafting.started),
            )
            return self._no_draft(
                drafting,
                error.reason_code,
                budget.usage,
                _DraftMeta(
                    pipeline_trace=trace,
                    adaptive_masking=_to_adaptive_masking_contract(masking),
                ),
            )

    def _budget_exhausted_outcome(
        self, ctx: _JudgeContext, masking: AdaptiveMaskingResult | None
    ) -> NoDraft:
        timings = dataclasses.replace(
            ctx.drafting.timings,
            writer_ms=ctx.prior_writer_ms,
            grounding_ms=ctx.prior_grounding_ms,
            judge_ms=ctx.prior_judge_ms,
            gates_ms=ctx.prior_gates_ms,
            regen_ms=self._elapsed_ms(ctx.regen_started) if ctx.regen_started else 0,
        )
        trace = self._build_pipeline_trace(
            _TraceContext(
                analysis=ctx.drafting.analysis,
                drafting=ctx.drafting,
                reply=ctx.reply,
                draft=ctx.draft,
                judge=ctx.judge,
                masking=masking,
                timings=timings,
            ),
            "no_draft",
            (_BUDGET_EXCEEDED,),
            self._elapsed_ms(ctx.drafting.started),
        )
        return self._no_draft(
            ctx.drafting,
            _BUDGET_EXCEEDED,
            ctx.budget.usage,
            _DraftMeta(
                pipeline_trace=trace,
                adaptive_masking=_to_adaptive_masking_contract(masking),
            ),
        )

    def _judge_no_draft(
        self,
        ctx: _JudgeContext,
        code: ReasonCode,
        judge_ms: int,
        masking: AdaptiveMaskingResult | None,
    ) -> NoDraft:
        timings = dataclasses.replace(
            ctx.drafting.timings,
            writer_ms=ctx.prior_writer_ms,
            grounding_ms=ctx.prior_grounding_ms,
            judge_ms=judge_ms,
            gates_ms=ctx.prior_gates_ms,
            regen_ms=self._elapsed_ms(ctx.regen_started) if ctx.regen_started else 0,
        )
        trace = self._build_pipeline_trace(
            _TraceContext(
                analysis=ctx.drafting.analysis,
                drafting=ctx.drafting,
                reply=ctx.reply,
                draft=ctx.draft,
                judge=ctx.judge,
                masking=masking,
                timings=timings,
            ),
            "no_draft",
            (code,),
            self._elapsed_ms(ctx.drafting.started),
        )
        return self._no_draft(
            ctx.drafting,
            code,
            ctx.budget.usage,
            _DraftMeta(
                pipeline_trace=trace,
                adaptive_masking=_to_adaptive_masking_contract(masking),
            ),
        )

    async def _evaluate_and_handle(
        self, ctx: _JudgeContext, masking: AdaptiveMaskingResult | None = None
    ) -> DraftOutcome:
        if ctx.budget.exhausted():
            return self._budget_exhausted_outcome(ctx, masking)
        masked_draft = self._masked(ctx.reply.text)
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
        judge_started = self._monotonic()
        timeout = min(self._values.judge_attempt_timeout_seconds, ctx.budget.remaining())
        try:
            raw_verdict = await asyncio.to_thread(ctx.judge.evaluate, judge_request, timeout)
        except JudgeCallError as error:
            ctx.budget.add_usage(error.usage)
            self._record_judge_failure(error.failure.value, judge_started, ctx.regen_count)
            judge_ms = ctx.prior_judge_ms + self._elapsed_ms(judge_started)
            return self._judge_no_draft(ctx, ReasonCode(error.failure.value), judge_ms, masking)

        ctx.budget.add_usage(raw_verdict.usage)
        if ctx.budget.exhausted():
            self._record_judge_failure(_BUDGET_EXCEEDED, judge_started, ctx.regen_count)
            judge_ms = ctx.prior_judge_ms + self._elapsed_ms(judge_started)
            return self._judge_no_draft(ctx, _BUDGET_EXCEEDED, judge_ms, masking)

        gates_started = self._monotonic()
        verdict = apply_critical_gates(raw_verdict, self._values.judge_critical_score_min)
        gates_ms = self._elapsed_ms(gates_started)
        judge_ended = self._monotonic()
        this_judge_ms = self._elapsed_ms(judge_started)
        self._record_judge_event(verdict, this_judge_ms, ctx.regen_count)

        attempts = ctx.regen_attempts
        if ctx.regen_count > 0 and attempts:
            last = attempts[-1]
            threshold = self._values.judge_critical_score_min
            sub_can_pass = (
                not verdict.critical_policy_violation
                and verdict.scores.factual_grounding >= threshold
                and verdict.scores.policy_compliance >= threshold
            )
            attempts = (
                *attempts[:-1],
                dataclasses.replace(
                    last,
                    regenerated_draft=masked_draft.text,
                    subsequent_evaluation=verdict,
                    subsequent_judge_ms=this_judge_ms,
                    subsequent_can_pass=sub_can_pass,
                    final_outcome=verdict.status.value,
                ),
            )

        judge_result = _JudgeResult(
            verdict=verdict,
            initial_verdict=raw_verdict.status,
            judge_started=judge_started,
            judge_ended=judge_ended,
            gates_ms=ctx.prior_gates_ms + gates_ms,
            regen_count=ctx.regen_count,
            regen_attempts=attempts,
        )
        return await self._dispatch_verdict(
            ctx, judge_result, masking=masking, masked_draft_text=masked_draft.text
        )

    async def _dispatch_verdict(
        self,
        ctx: _JudgeContext,
        judge_res: _JudgeResult,
        masking: AdaptiveMaskingResult | None = None,
        masked_draft_text: str | None = None,
    ) -> DraftOutcome:
        verdict = judge_res.verdict
        judge_ms = ctx.prior_judge_ms + self._elapsed_ms(judge_res.judge_started)
        regen_ms = self._elapsed_ms(ctx.regen_started) if ctx.regen_started else 0
        timings = dataclasses.replace(
            ctx.drafting.timings,
            writer_ms=ctx.prior_writer_ms,
            grounding_ms=ctx.prior_grounding_ms,
            judge_ms=judge_ms,
            gates_ms=judge_res.gates_ms,
            regen_ms=regen_ms,
        )
        trace_ctx = _TraceContext(
            analysis=ctx.drafting.analysis,
            drafting=ctx.drafting,
            reply=ctx.reply,
            draft=ctx.draft,
            judge_res=judge_res,
            judge=ctx.judge,
            masking=masking,
            timings=timings,
        )
        adaptive_contract = _to_adaptive_masking_contract(masking)
        if verdict.status in (JudgeStatus.PASS, JudgeStatus.INSUFFICIENT):
            decision = "draft_ready" if verdict.status is JudgeStatus.PASS else "abstained"
            eval_model = self._build_judge_evaluation(
                judge_res, judge_ms, ctx.judge, final_decision=decision
            )
            if verdict.status is JudgeStatus.INSUFFICIENT:
                return self._insufficient_outcome(ctx, judge_res, eval_model, masking, timings)
            trace = self._build_pipeline_trace(
                trace_ctx,
                "draft_ready",
                (),
                self._elapsed_ms(ctx.drafting.started),
            )
            meta = _DraftMeta(
                is_clarification=ctx.reply.is_clarification,
                evaluation=eval_model,
                pipeline_trace=trace,
                adaptive_masking=adaptive_contract,
            )
            return self._ready_outcome(ctx.drafting, ctx.draft, ctx.budget.usage, meta)
        if ctx.regen_count == 0 and verdict.status is JudgeStatus.FLAG:
            eval_model = self._build_judge_evaluation(
                judge_res, judge_ms, ctx.judge, final_decision="draft_ready"
            )
            return self._flagged_outcome(ctx, judge_res, eval_model, masking, timings)
        if (
            ctx.regen_count == 0
            and verdict.status is JudgeStatus.FAIL
            and ctx.budget.can_run(self._values.judge_min_regen_remaining_seconds)
        ):
            feedback = self._build_regen_feedback(verdict)
            original_draft_text = (
                masked_draft_text
                if masked_draft_text is not None
                else self._masked(ctx.reply.text).text
            )
            attempt = _RegenAttemptRecord(
                attempt_number=1,
                original_draft=original_draft_text,
                judge_feedback=feedback,
                final_outcome="regeneration_started",
            )
            regen_request = dataclasses.replace(ctx.draft_request, regeneration_feedback=feedback)
            self._events.record(EventName.DRAFT_REGENERATED, regen_count=1)
            outcome: DraftOutcome = await self._run_generation_and_judge(
                ctx.drafting,
                regen_request,
                ctx.budget,
                masking=masking,
                state=_RegenState(
                    regen_count=1,
                    regen_attempts=(*judge_res.regen_attempts, attempt),
                    prior_writer_ms=ctx.prior_writer_ms,
                    prior_grounding_ms=ctx.prior_grounding_ms,
                    prior_judge_ms=judge_ms,
                    prior_gates_ms=judge_res.gates_ms,
                    regen_started=self._monotonic(),
                ),
            )
        else:
            outcome = self._grounding_failed_outcome(
                ctx, judge_res, trace_ctx, adaptive_contract, judge_ms
            )
        return outcome

    def _grounding_failed_outcome(
        self,
        ctx: _JudgeContext,
        judge_res: _JudgeResult,
        trace_ctx: _TraceContext,
        adaptive_contract: dict[str, object] | None,
        judge_ms: int,
    ) -> NoDraft:
        eval_model = self._build_judge_evaluation(
            judge_res, judge_ms, ctx.judge, final_decision="grounding_failed"
        )
        fallback_trace = self._build_pipeline_trace(
            trace_ctx,
            "no_draft",
            (GROUNDING_FAILED,),
            self._elapsed_ms(ctx.drafting.started),
        )
        return self._no_draft(
            ctx.drafting,
            GROUNDING_FAILED,
            ctx.budget.usage,
            _DraftMeta(
                evaluation=eval_model,
                pipeline_trace=fallback_trace,
                adaptive_masking=adaptive_contract,
            ),
        )

    def _insufficient_outcome(
        self,
        ctx: _JudgeContext,
        judge_res: _JudgeResult,
        eval_model: dict[str, object],
        masking: AdaptiveMaskingResult | None = None,
        timings: _StageTimings | None = None,
    ) -> DraftOutcome:
        verdict = judge_res.verdict
        adaptive_contract = _to_adaptive_masking_contract(masking)
        trace_ctx = _TraceContext(
            analysis=ctx.drafting.analysis,
            drafting=ctx.drafting,
            reply=ctx.reply,
            draft=ctx.draft,
            judge_res=judge_res,
            judge=ctx.judge,
            masking=masking,
            timings=timings,
        )
        if (
            ctx.regen_count == 0
            and verdict.insufficiency_type is InsufficiencyType.MISSING_CUSTOMER_INFO
            and ctx.reply.is_clarification
        ):
            eval_ready = {**eval_model, "final_decision": "draft_ready"}
            trace = self._build_pipeline_trace(
                trace_ctx,
                "draft_ready",
                (),
                self._elapsed_ms(ctx.drafting.started),
            )
            meta = _DraftMeta(
                is_clarification=True,
                evaluation=eval_ready,
                pipeline_trace=trace,
                adaptive_masking=adaptive_contract,
            )
            return self._ready_outcome(
                ctx.drafting,
                ctx.draft,
                ctx.budget.usage,
                meta,
            )
        note = self._validated_staff_note(verdict, ctx.draft_request.message)
        if note is None:
            eval_invalid = {**eval_model, "final_decision": "llm_unavailable"}
            trace = self._build_pipeline_trace(
                trace_ctx,
                "no_draft",
                (_INVALID_OUTPUT,),
                self._elapsed_ms(ctx.drafting.started),
            )
            return self._no_draft(
                ctx.drafting,
                _INVALID_OUTPUT,
                ctx.budget.usage,
                _DraftMeta(
                    evaluation=eval_invalid,
                    pipeline_trace=trace,
                    adaptive_masking=adaptive_contract,
                ),
            )
        trace = self._build_pipeline_trace(
            trace_ctx,
            "no_draft",
            (MISSING_INFORMATION,),
            self._elapsed_ms(ctx.drafting.started),
        )
        meta = _DraftMeta(
            staff_note=note,
            evaluation=eval_model,
            pipeline_trace=trace,
            adaptive_masking=adaptive_contract,
        )
        return self._no_draft(
            ctx.drafting,
            MISSING_INFORMATION,
            ctx.budget.usage,
            meta,
        )

    def _record_judge_failure(self, category: str, judge_started: float, regen_count: int) -> None:
        self._events.record(
            EventName.DRAFT_JUDGE_FAILED,
            judge_error_category=category,
            judge_ms=self._elapsed_ms(judge_started),
            regen_count=regen_count,
        )

    def _flagged_outcome(
        self,
        ctx: _JudgeContext,
        judge_res: _JudgeResult,
        eval_model: dict[str, object],
        masking: AdaptiveMaskingResult | None = None,
        timings: _StageTimings | None = None,
    ) -> DraftOutcome:
        verdict = judge_res.verdict
        adaptive_contract = _to_adaptive_masking_contract(masking)
        note = self._validated_staff_note(verdict, ctx.drafting.masked.text)
        if note is None:
            eval_invalid = {**eval_model, "final_decision": "llm_unavailable"}
            trace = self._build_pipeline_trace(
                _TraceContext(
                    analysis=ctx.drafting.analysis,
                    drafting=ctx.drafting,
                    reply=ctx.reply,
                    draft=ctx.draft,
                    judge_res=judge_res,
                    judge=ctx.judge,
                    masking=masking,
                    timings=timings,
                ),
                "no_draft",
                (_INVALID_OUTPUT,),
                self._elapsed_ms(ctx.drafting.started),
            )
            return self._no_draft(
                ctx.drafting,
                _INVALID_OUTPUT,
                ctx.budget.usage,
                _DraftMeta(
                    evaluation=eval_invalid,
                    pipeline_trace=trace,
                    adaptive_masking=adaptive_contract,
                ),
            )
        warnings = ctx.drafting.analysis.warnings
        new_warning = AnalysisWarning(
            warning_id=f"warning-{len(warnings) + 1}", reason_code=JUDGE_FLAGGED
        )
        updated_analysis = dataclasses.replace(
            ctx.drafting.analysis, warnings=(*warnings, new_warning)
        )
        updated_drafting = dataclasses.replace(ctx.drafting, analysis=updated_analysis)
        trace = self._build_pipeline_trace(
            _TraceContext(
                analysis=updated_analysis,
                drafting=updated_drafting,
                reply=ctx.reply,
                draft=ctx.draft,
                judge_res=judge_res,
                judge=ctx.judge,
                masking=masking,
                timings=timings,
            ),
            "draft_ready",
            (JUDGE_FLAGGED,),
            self._elapsed_ms(ctx.drafting.started),
        )
        meta = _DraftMeta(
            is_clarification=ctx.reply.is_clarification,
            staff_note=note,
            evaluation=eval_model,
            pipeline_trace=trace,
            adaptive_masking=adaptive_contract,
        )
        return self._ready_outcome(
            updated_drafting,
            ctx.draft,
            ctx.budget.usage,
            meta,
        )

    def _ready_outcome(
        self,
        drafting: _Drafting,
        draft: Draft,
        usage: TokenUsage | None,
        meta: _DraftMeta = _EMPTY_DRAFT_META,
    ) -> DraftOutcome:
        try:
            llm_usage = contract_usage(usage, self._values.prices) if usage is not None else None
        except UsageOutOfRangeError:
            return self._no_draft(drafting, _INVALID_OUTPUT, None)
        codes = (MISSING_INFORMATION,) if meta.is_clarification else ()
        details = self._details(drafting, codes, llm_usage, meta)
        latencies = details.step_latencies
        self._events.record(
            EventName.DRAFT_GENERATED,
            reason_codes=_joined(details.reason_codes),
            segment_count=len(draft.segments),
            citation_count=len(draft.citations),
            **_token_counts(llm_usage),
            cost_micro_usd=0 if llm_usage is None else llm_usage.cost_micro_usd,
            **_llm_ms(latencies),
            total_ms=latencies.total_ms,
        )
        return DraftReady(details=details, draft=draft)

    def _writer_tracks_budget(self) -> bool:
        return "budget" in inspect.signature(self._ports.writer.write).parameters

    def _call_writer(
        self,
        request: DraftRequest,
        budget: RequestBudget,
        min_reserve_seconds: float,
    ) -> tuple[DraftReply, bool]:
        writer = self._ports.writer
        params = inspect.signature(writer.write).parameters
        if "budget" in params and "min_reserve_seconds" in params:
            return (
                writer.write(request, budget=budget, min_reserve_seconds=min_reserve_seconds),  # type: ignore[call-arg]  # BudgetedDraftWriter accepts shared budget
                True,
            )
        if "budget" in params:
            return writer.write(request, budget=budget), True  # type: ignore[call-arg]  # optional budget parameter
        return writer.write(request), False

    def _build_regen_feedback(self, verdict: JudgeVerdict) -> RegenerationFeedback:
        scores = verdict.scores
        failed: list[str] = []
        threshold = self._values.judge_critical_score_min
        if scores.factual_grounding < threshold:
            failed.append("factual_grounding")
        if scores.policy_compliance < threshold or verdict.critical_policy_violation:
            failed.append("policy_compliance")
        if scores.intent_alignment < threshold:
            failed.append("intent_alignment")
        if scores.completeness < threshold:
            failed.append("completeness")
        if scores.consistency < threshold:
            failed.append("consistency")
        masked_issues = tuple(self._masked(item).text for item in verdict.issues)
        masked_claims = tuple(self._masked(item).text for item in verdict.unsupported_claims)
        return RegenerationFeedback(
            failed_criteria=tuple(failed),
            issues=masked_issues,
            unsupported_claims=masked_claims,
        )

    def _validated_staff_note(self, verdict: JudgeVerdict, prompt_message: str) -> str | None:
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

    def _record_judge_event(self, verdict: JudgeVerdict, judge_ms: int, regen_count: int) -> None:
        scores = verdict.scores
        self._events.record(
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

    async def _analyzed(
        self, request: SuggestionInput, release: LoadedRelease, started: float
    ) -> _Analyzed:
        masking = None
        message_for_model = request.message
        if self._ports.adaptive_masking is not None:
            masking = await asyncio.to_thread(self._ports.adaptive_masking.mask, request.message)
            if masking.execution_status == "EXECUTED":
                message_for_model = masking.masked_text

        distilbert_started = self._monotonic()
        distribution = await asyncio.to_thread(self._ports.classifier.classify, message_for_model)
        distilbert_ms = self._elapsed_ms(distilbert_started)

        retrieval_started = self._monotonic()
        matches = await asyncio.to_thread(self._ports.search.search, request.message)
        values = self._values
        intent_started = self._monotonic()
        intent = assess_intent(distribution, request.intent_override, values.routing)
        label = intent.intent.label
        evidence = assess_evidence(
            matches,
            request.as_of,
            Ranking(
                mapping=values.mapping,
                probability_of=_probability_of(distribution, request.intent_override),
                top_intent=label,
                rerank_weight=values.routing.rerank_weight,
                top_k=values.top_k_documents,
            ),
        )
        retrieval_ms = self._elapsed_ms(retrieval_started)
        authority = requires_authority(
            request.message, distribution, request.intent_override, values.routing
        )
        routing = route(intent, evidence.reason_codes, authority_required=authority)
        intent_ms = self._elapsed_ms(intent_started)
        warnings = (
            (AnalysisWarning(warning_id="warning-1", reason_code=SIGNAL_DISAGREEMENT),)
            if evidence.disagreement
            else ()
        )
        analysis_ms = self._elapsed_ms(started)
        timings = _StageTimings(
            norm_ms=0,
            masking_ms=masking.duration_ms if masking is not None else 0,
            distilbert_ms=distilbert_ms,
            intent_ms=intent_ms,
            retrieval_ms=retrieval_ms,
        )
        self._events.record(
            EventName.ANALYSIS_COMPLETED,
            recommendation=routing.recommendation.value,
            reason_codes=_joined(routing.reason_codes),
            document_count=len(evidence.documents),
            warning_count=len(warnings),
            analysis_ms=analysis_ms,
        )
        analysis = Analysis(
            intent=_with_disagreement(intent, disagreement=evidence.disagreement),
            alternatives=intent.alternatives,
            is_in_scope=label in IN_SCOPE_INTENTS,
            documents=tuple(
                RankedDocument(
                    document_id=ranked.document.document_id,
                    version=ranked.document.version,
                    title=ranked.document.title,
                    policy_key=ranked.document.policy_key,
                    effective_start_at=ranked.document.effective_start_at,
                    effective_end_at=ranked.document.effective_end_at,
                    validity=ranked.validity,
                    rank=rank,
                    snippet=ranked.snippets[0],
                )
                for rank, ranked in enumerate(evidence.documents, start=1)
            ),
            routing=routing,
            warnings=warnings,
            versions=release.versions,
            step_latencies=StepLatencies(total_ms=analysis_ms, analysis_ms=analysis_ms),
        )
        return _Analyzed(
            analysis=analysis,
            evidence=evidence,
            authority_required=authority,
            masking=masking,
            timings=timings,
        )

    def _masked(self, message: str) -> MaskedText:
        masked = mask_personal_data(message)
        for mask_type, count in dataclasses.asdict(masked.counts).items():
            if count:
                # The type and the number only: every mask means that pseudonymization missed a
                # value (SEC-06), and the value itself never reaches a log (LOG-29).
                self._events.record(
                    EventName.PERSONAL_DATA_MASKED, mask_type=mask_type, mask_count=count
                )
        return masked

    def _policy_sources(self, evidence: Evidence) -> tuple[PolicySource, ...]:
        sources: list[PolicySource] = []
        tokens = 0
        for ranked in evidence.valid_documents():
            for snippet in ranked.snippets:
                snippet_tokens = self._ports.count_tokens(snippet)
                if sources and tokens + snippet_tokens > self._values.token_budget_tokens:
                    continue
                tokens += snippet_tokens
                sources.append(
                    PolicySource(
                        source_id=f"S{len(sources) + 1}",
                        document_id=ranked.document.document_id,
                        version=ranked.document.version,
                        title=ranked.document.title,
                        snippet=snippet,
                    )
                )
        return tuple(sources)

    def _no_draft(
        self,
        drafting: _Drafting,
        code: ReasonCode,
        usage: TokenUsage | None,
        meta: _DraftMeta = _EMPTY_DRAFT_META,
    ) -> NoDraft:
        llm_usage = None
        if usage is not None:
            try:
                llm_usage = contract_usage(usage, self._values.prices)
            except UsageOutOfRangeError:
                code = _INVALID_OUTPUT
        kind = _NO_DRAFT_KINDS[code]
        details = self._details(drafting, (code,), llm_usage, meta)
        latencies = details.step_latencies
        if kind.event is EventName.DRAFT_ABSTAINED:
            self._events.record(
                kind.event,
                reason_codes=_joined(details.reason_codes),
                total_ms=latencies.total_ms,
                **_llm_ms(latencies),
            )
        else:
            self._events.record(
                kind.event,
                reason_code=code,
                **_llm_ms(latencies),
                **_token_counts(details.llm_usage),
            )
        return NoDraft(details=details, status=kind.status)

    def _details(
        self,
        drafting: _Drafting,
        codes: tuple[ReasonCode, ...],
        llm_usage: LlmUsage | None,
        meta: _DraftMeta = _EMPTY_DRAFT_META,
    ) -> OutcomeDetails:
        analysis = drafting.analysis
        return OutcomeDetails(
            reason_codes=ordered(frozenset((*analysis.routing.reason_codes, *codes))),
            analysis=analysis,
            versions=analysis.versions,
            step_latencies=StepLatencies(
                total_ms=self._elapsed_ms(drafting.started),
                analysis_ms=analysis.step_latencies.analysis_ms,
                llm_ms=self._elapsed_ms(drafting.llm_started),
            ),
            mask_counts=drafting.masked.counts,
            staff_note=meta.staff_note,
            llm_usage=llm_usage,
            evaluation=meta.evaluation,
            pipeline_trace=meta.pipeline_trace,
            adaptive_masking=meta.adaptive_masking,
        )

    def _without_llm(
        self,
        analysis: Analysis,
        status: NoDraftStatus,
        started: float,
        masking: AdaptiveMaskingResult | None = None,
        timings: _StageTimings | None = None,
    ) -> NoDraft:
        total_ms = self._elapsed_ms(started)
        trace = self._build_pipeline_trace(
            _TraceContext(analysis=analysis, masking=masking, timings=timings),
            status.value,
            analysis.routing.reason_codes,
            total_ms,
        )
        details = OutcomeDetails(
            reason_codes=analysis.routing.reason_codes,
            analysis=analysis,
            versions=analysis.versions,
            step_latencies=StepLatencies(
                total_ms=total_ms,
                analysis_ms=analysis.step_latencies.analysis_ms,
            ),
            mask_counts=_NO_MASKS,
            pipeline_trace=trace,
            adaptive_masking=_to_adaptive_masking_contract(masking),
        )
        event = (
            EventName.ESCALATION_RECOMMENDED
            if status is NoDraftStatus.ESCALATION_RECOMMENDED
            else EventName.DRAFT_ABSTAINED
        )
        self._events.record(
            event,
            reason_codes=_joined(details.reason_codes),
            total_ms=details.step_latencies.total_ms,
        )
        return NoDraft(details=details, status=status)

    def _build_judge_evaluation(
        self,
        judge_res: _JudgeResult,
        judge_ms: int,
        judge: DraftJudge,
        *,
        final_decision: str,
    ) -> dict[str, object]:
        return build_judge_evaluation(
            judge_res,
            judge_ms,
            judge,
            final_decision=final_decision,
            judge_critical_score_min=self._values.judge_critical_score_min,
        )

    def _build_pipeline_trace(
        self,
        ctx: _TraceContext,
        outcome_status: str,
        reason_codes: tuple[ReasonCode, ...],
        total_ms: int,
    ) -> dict[str, object]:
        return build_pipeline_trace(
            ctx,
            outcome_status,
            reason_codes,
            total_ms,
            judge_critical_score_min=self._values.judge_critical_score_min,
        )

    def _elapsed_ms(self, started: float) -> int:
        return round((self._monotonic() - started) * MILLISECONDS_PER_SECOND)


def _joined(codes: tuple[ReasonCode, ...]) -> str:
    # One scalar for a list (LOG-10): the codes in the order of the contract.
    return ",".join(codes)


def _llm_ms(latencies: StepLatencies) -> dict[str, EventAttributeValue]:
    return {} if latencies.llm_ms is None else {"llm_ms": latencies.llm_ms}


def _token_counts(usage: LlmUsage | None) -> dict[str, EventAttributeValue]:
    if usage is None:
        return {}
    return {
        "input_token_count": usage.input_token_count,
        "output_token_count": usage.output_token_count,
    }


def _probability_of(
    distribution: IntentDistribution, override: IntentName | None
) -> Callable[[IntentName], float]:
    # A staff choice replaces the distribution (ADR-0005, statement 7).
    if override is not None:
        return lambda intent: 1.0 if intent == override else 0.0
    return distribution.probability_of


def _with_disagreement(
    intent: IntentAssessment, *, disagreement: bool
) -> ModelIntent | StaffIntent:
    # A disagreement lowers the band to `medium` at most (ADR-0005, statement 4).
    model = intent.intent
    if (
        disagreement
        and isinstance(model, ModelIntent)
        and model.confidence_band is ConfidenceBand.HIGH
    ):
        return dataclasses.replace(model, confidence_band=ConfidenceBand.MEDIUM)
    return model


def _format_money(money: MoneyAmount) -> str:
    curr = money.currency.upper()
    if curr == "USD":
        return f"${money.amount_minor / 100:.2f}"
    if curr == "VND":
        return f"{money.amount_minor:,} VND"
    return f"{money.amount_minor} {money.currency}"


def order_facts(facts: OrderFacts | None, first_source: int) -> tuple[OrderFact, ...]:
    """Format order context fields into citations for the draft prompt (SEC-05, ADR-0014)."""
    # The fields that the prompt needs, in the one text form that a draft repeats (SEC-05,
    # ADR-0014): a status as it is, a time as its date in UTC, and formatted currency amounts.
    if facts is None:
        return ()
    texts = (
        ("order_status", facts.order_status),
        ("shipment_status", facts.shipment_status),
        ("refund_status", facts.refund_status),
    )
    dates = (
        ("placed_at", facts.placed_at),
        ("estimated_delivery_at", facts.estimated_delivery_at),
        ("delivered_at", facts.delivered_at),
        ("refund_requested_at", facts.refund_requested_at),
    )
    moneys = (
        ("order_total", facts.order_total),
        ("shipping_cost", facts.shipping_cost),
        ("refund_amount", facts.refund_amount),
    )
    values = (
        [(field, value) for field, value in texts if value is not None]
        + [
            (field, moment.astimezone(UTC).date().isoformat())
            for field, moment in dates
            if moment is not None
        ]
        + [(field, _format_money(amount)) for field, amount in moneys if amount is not None]
    )
    return tuple(
        OrderFact(source_id=f"S{first_source + index}", field=field, value=value)
        for index, (field, value) in enumerate(values)
    )


_order_facts = order_facts
