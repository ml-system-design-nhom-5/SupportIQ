"""The pipeline of one release: classify, search, route, and draft when routing allows (ADR-0005).

It implements the `SuggestionPipeline` port. The model, the search, and the LLM block, so each
runs in a worker thread. The LLM is called only when routing recommends a draft; masking runs
before every call (SEC-06). A failure of the drafting step is an outcome, never an error: the
draft status is `llm_unavailable` and the reason code says which failure (contracts v1 design,
Reason codes). The authority flag comes only from routing, never from the drafting step.
Nothing of the message, the prompt, or the draft is logged (LOG-29).

The analysis runs in `analysis_step`, the runtime judge in `judge_step`, the deferred judgment
of `createDraftJudgment` in `judgment_step`, and every outcome is built and recorded in
`outcomes`.
"""

import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from app.drafting import (
    DraftJudge,
    DraftReply,
    DraftRequest,
    DraftWriter,
    LlmCallError,
    RequestBudget,
    TokenPrices,
    TokenUsage,
    UnanswerableRequest,
    WrittenDraft,
    cost_micro_usd,
)
from app.intent import IntentClassifier
from app.platform import EventRecorder, SpanCount, SpanName, StepOutcome, StepTracer
from app.release import LoadedRelease
from app.retrieval import DocumentSearch
from app.suggestions.application.analysis_step import AnalysisStep, Analyzed
from app.suggestions.application.judge_step import (
    FIRST_ATTEMPT,
    JUDGE_FLAGGED,
    JudgeContext,
    JudgeSettings,
    JudgeStep,
    RegenState,
)
from app.suggestions.application.judgment_step import DraftJudgmentStep, JudgmentSettings
from app.suggestions.application.outcomes import (
    INVALID_OUTPUT,
    DraftMeta,
    OutcomeFactory,
    elapsed_ms,
    masked_and_recorded,
    with_timings,
)
from app.suggestions.application.policy_sources import PromptSourceSelection
from app.suggestions.application.trace_builder import DraftingState, TraceBuilder, TraceContext
from app.suggestions.domain import (
    Analysis,
    DocumentIntents,
    Draft,
    DraftJudgmentInput,
    DraftJudgmentResult,
    DraftOutcome,
    NoDraft,
    NoDraftStatus,
    ReasonCode,
    RoutingConfiguration,
    RoutingRecommendation,
    SuggestionInput,
)
from app.suggestions.domain.evidence import NO_VALID_DOCUMENT
from app.suggestions.domain.grounding import (
    DraftCheckError,
    check_grounding,
    check_placeholders,
)
from app.suggestions.domain.usage import UsageOutOfRangeError, contract_usage

__all__ = ["JUDGE_FLAGGED", "PipelinePorts", "PipelineValues", "ReleasePipeline"]


@dataclass(frozen=True, slots=True)
class PipelinePorts:
    """The adapters of the pipeline.

    Attributes:
        classifier: The intent model of the release.
        search: The search of the KB of the release.
        writer: The LLM step, within its budget.
        count_tokens: The number of tokens of a text, as the encoder counts them.
        judge: The runtime judge; None only where no judge is wired, such as some tests.
        deferred_judge: The judge of `createDraftJudgment`, called once with its own timeout
            (ADR-0045, deferred runtime judge design); None to use `judge`.
    """

    classifier: IntentClassifier
    search: DocumentSearch
    writer: DraftWriter
    count_tokens: Callable[[str], int]
    judge: DraftJudge | None = None
    deferred_judge: DraftJudge | None = None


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
    judge_attempt_timeout_seconds: float = 4.5
    judge_min_regen_remaining_seconds: float = 4.0
    judge_critical_score_min: float = 0.7
    is_judge_deferral_enabled: bool = False
    judge_deferred_timeout_seconds: float = 8.0


class _WriterOutcome(StrEnum):
    # The outcome of the span `generate_draft` when the LLM answered.
    WRITTEN = "written"
    UNANSWERABLE = "unanswerable"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ReleasePipeline:
    """Implement the `SuggestionPipeline` port with the assets of one release."""

    def __init__(
        self,
        ports: PipelinePorts,
        values: PipelineValues,
        events: EventRecorder,
        monotonic: Callable[[], float],
        *,
        tracer: StepTracer,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        """Keep the adapters, the values, the event recorder, the tracer, and the clocks.

        Args:
            ports: The adapters of the pipeline.
            values: The values of the release and the settings.
            events: Where the pipeline records its events.
            monotonic: A clock in seconds that never goes back, for latencies.
            tracer: Runs each step in a span of its own (LOG-20).
            now: The wall clock in UTC, for the time of a judge evaluation.
        """
        self._ports = ports
        self._values = values
        self._events = events
        self._monotonic = monotonic
        self._tracer = tracer
        self._outcomes = OutcomeFactory(events, values.prices, monotonic)
        self._traces = TraceBuilder(values.judge_critical_score_min, now)
        self._analysis = AnalysisStep(
            classifier=ports.classifier,
            search=ports.search,
            routing=values.routing,
            mapping=values.mapping,
            top_k_documents=values.top_k_documents,
            events=events,
            monotonic=monotonic,
            tracer=tracer,
        )
        self._judge_step = JudgeStep(
            settings=JudgeSettings(
                attempt_timeout_seconds=values.judge_attempt_timeout_seconds,
                min_regen_remaining_seconds=values.judge_min_regen_remaining_seconds,
                critical_score_min=values.judge_critical_score_min,
                is_deferral_enabled=values.is_judge_deferral_enabled,
            ),
            outcomes=self._outcomes,
            traces=self._traces,
            events=events,
            monotonic=monotonic,
            regenerate=self._write_and_check,
            tracer=tracer,
        )
        self._sources = PromptSourceSelection(ports.count_tokens, values.token_budget_tokens)
        self._judgment_step = DraftJudgmentStep(
            analysis=self._analysis,
            sources=self._sources,
            judge=ports.deferred_judge or ports.judge,
            settings=JudgmentSettings(
                timeout_seconds=values.judge_deferred_timeout_seconds,
                critical_score_min=values.judge_critical_score_min,
                prices=values.prices,
            ),
            traces=self._traces,
            events=events,
            tracer=tracer,
            monotonic=monotonic,
        )

    async def analyze(self, request: SuggestionInput, release: LoadedRelease) -> Analysis:
        """Run the pipeline up to routing, without the LLM.

        Args:
            request: The validated request.
            release: The loaded release.

        Returns:
            The analysis.
        """
        analyzed = await self._analysis.run(request, release, self._monotonic())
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
        analyzed = await self._analysis.run(request, release, started)
        analysis = analyzed.analysis
        recommendation = analysis.routing.recommendation
        if recommendation is not RoutingRecommendation.DRAFT:
            status = (
                NoDraftStatus.ESCALATION_RECOMMENDED
                if recommendation is RoutingRecommendation.ESCALATE
                else NoDraftStatus.ABSTAINED
            )
            total_ms = elapsed_ms(self._monotonic, started)
            trace = self._traces.pipeline_trace(
                TraceContext(analysis=analysis, timings=analyzed.timings),
                status.value,
                analysis.routing.reason_codes,
                total_ms,
            )
            return self._outcomes.without_llm(analysis, status, total_ms, trace)
        return await self._drafted(request, analyzed, started)

    async def judge_draft(
        self, request: DraftJudgmentInput, release: LoadedRelease
    ) -> DraftJudgmentResult:
        """Judge a draft whose judgment `draft` deferred, once, without regenerating it.

        Args:
            request: The validated request, for the loaded release.
            release: The loaded release, which the use case checked against the request.

        Returns:
            The verdict after the critical gates.
        """
        del release
        return await self._judgment_step.judge_draft(request)

    async def _drafted(
        self, request: SuggestionInput, analyzed: Analyzed, started: float
    ) -> DraftOutcome:
        analysis = analyzed.analysis
        masked = masked_and_recorded(self._events, self._tracer, request.message)
        sources = self._sources.select(analyzed.evidence, request.order_facts)
        draft_request = DraftRequest(
            message=masked.text,
            intent=analysis.intent.label,
            policy_sources=sources.policy_sources,
            order_facts=sources.order_facts,
            requires_authority=analyzed.authority_required,
        )
        llm_started = self._monotonic()
        budget = RequestBudget(llm_started + self._values.llm_budget_seconds, self._monotonic)
        drafting = DraftingState(analysis, masked, started, llm_started, analyzed.timings)
        return await self._write_and_check(drafting, draft_request, budget, FIRST_ATTEMPT)

    async def _write_and_check(
        self,
        drafting: DraftingState,
        draft_request: DraftRequest,
        budget: RequestBudget,
        state: RegenState,
    ) -> DraftOutcome:
        # Write a draft, check its grounding, and send a checked draft to the judge.
        writer_started = drafting.llm_started if state.regen_count == 0 else self._monotonic()
        try:
            reply, writer_tracked_budget = await self._generate(
                draft_request,
                budget,
                self._values.judge_attempt_timeout_seconds if state.regen_count == 0 else 0.0,
            )
        except LlmCallError as error:
            if not self._writer_tracks_budget():
                budget.add_usage(error.usage)
            code = ReasonCode(error.failure.value)
            writer_ms = state.prior_writer_ms + elapsed_ms(self._monotonic, writer_started)
            trace_ctx = TraceContext(
                analysis=drafting.analysis,
                drafting=drafting,
                timings=with_timings(drafting, writer_ms=writer_ms, regen_ms=self._regen_ms(state)),
                failure_reason_code=code,
            )
            return self._no_draft(drafting, trace_ctx, code, budget)
        writer_ms = state.prior_writer_ms + elapsed_ms(self._monotonic, writer_started)
        if not writer_tracked_budget:
            budget.add_usage(reply.usage)
        if isinstance(reply, UnanswerableRequest):
            trace_ctx = TraceContext(
                analysis=drafting.analysis,
                drafting=drafting,
                timings=with_timings(drafting, writer_ms=writer_ms, regen_ms=self._regen_ms(state)),
                failure_reason_code=NO_VALID_DOCUMENT,
            )
            return self._no_draft(drafting, trace_ctx, NO_VALID_DOCUMENT, budget)
        grounding_started = self._monotonic()
        checked = self._check_written_reply(drafting, draft_request, reply, budget)
        grounding_ms = state.prior_grounding_ms + elapsed_ms(self._monotonic, grounding_started)
        if isinstance(checked, NoDraft):
            return checked
        if self._ports.judge is None:
            return self._ready_without_judge(
                drafting, reply, checked, budget, (writer_ms, grounding_ms, state)
            )
        carried = RegenState(
            regen_count=state.regen_count,
            regen_attempts=state.regen_attempts,
            prior_writer_ms=writer_ms,
            prior_grounding_ms=grounding_ms,
            prior_judge_ms=state.prior_judge_ms,
            prior_gates_ms=state.prior_gates_ms,
            regen_started=state.regen_started,
        )
        return await self._judge_step.evaluate(
            JudgeContext(
                drafting, draft_request, reply, checked, self._ports.judge, budget, carried
            )
        )

    def _ready_without_judge(
        self,
        drafting: DraftingState,
        reply: WrittenDraft,
        checked: Draft,
        budget: RequestBudget,
        measured: tuple[int, int, RegenState],
    ) -> DraftOutcome:
        writer_ms, grounding_ms, state = measured
        timings = with_timings(
            drafting,
            writer_ms=writer_ms,
            grounding_ms=grounding_ms,
            regen_ms=self._regen_ms(state),
        )
        trace = self._traces.pipeline_trace(
            TraceContext(
                analysis=drafting.analysis,
                drafting=drafting,
                reply=reply,
                draft=checked,
                timings=timings,
            ),
            "draft_ready",
            (),
            elapsed_ms(self._monotonic, drafting.started),
        )
        meta = DraftMeta(is_clarification=reply.is_clarification, pipeline_trace=trace)
        return self._outcomes.ready(drafting, checked, budget.usage, meta)

    async def _generate(
        self, request: DraftRequest, budget: RequestBudget, min_reserve_seconds: float
    ) -> tuple[DraftReply, bool]:
        # One LLM step, retries included, in the span `generate_draft` with its token usage and
        # cost (LOG-21). A failed call marks the span with its reason code and goes on up.
        with self._tracer.step(SpanName.GENERATE_DRAFT):
            try:
                reply, tracked = await asyncio.to_thread(
                    self._call_writer, request, budget, min_reserve_seconds
                )
            except LlmCallError as error:
                self._record_llm_usage(error.usage)
                self._tracer.record_failure(error.failure.value)
                raise
            self._record_llm_usage(reply.usage)
            outcome = (
                _WriterOutcome.UNANSWERABLE
                if isinstance(reply, UnanswerableRequest)
                else _WriterOutcome.WRITTEN
            )
            self._tracer.record_outcome(outcome)
            return reply, tracked

    def _record_llm_usage(self, usage: TokenUsage | None) -> None:
        if usage is None:
            return
        self._tracer.record_llm_usage(
            usage.input_token_count,
            usage.output_token_count,
            cost_micro_usd(usage, self._values.prices),
        )

    def _check_written_reply(
        self,
        drafting: DraftingState,
        draft_request: DraftRequest,
        reply: WrittenDraft,
        budget: RequestBudget,
    ) -> Draft | NoDraft:
        trace_ctx = TraceContext(analysis=drafting.analysis, drafting=drafting, reply=reply)
        try:
            contract_usage(budget.usage or reply.usage, self._values.prices)
        except UsageOutOfRangeError:
            return self._no_draft(drafting, trace_ctx, INVALID_OUTPUT, None)
        try:
            with self._tracer.step(SpanName.CHECK_PLACEHOLDERS):
                self._traced_check(lambda: check_placeholders(reply, draft_request))
            with self._tracer.step(SpanName.CHECK_GROUNDING):
                draft = self._traced_check(
                    lambda: check_grounding(
                        reply, draft_request, self._values.uncited_segment_max_chars
                    )
                )
                self._tracer.record_count(SpanCount.SEGMENT_COUNT, len(draft.segments))
                self._tracer.record_count(SpanCount.CITATION_COUNT, len(draft.citations))
        except DraftCheckError as error:
            return self._no_draft(drafting, trace_ctx, error.reason_code, budget)
        return draft

    def _traced_check[Checked](self, check: Callable[[], Checked]) -> Checked:
        # The outcome of one check on the span of its step; a failure goes on up (LOG-22).
        try:
            checked = check()
        except DraftCheckError as error:
            self._tracer.record_failure(error.reason_code)
            raise
        self._tracer.record_outcome(StepOutcome.PASSED)
        return checked

    def _no_draft(
        self,
        drafting: DraftingState,
        trace_ctx: TraceContext,
        code: ReasonCode,
        budget: RequestBudget | None,
    ) -> NoDraft:
        trace = self._traces.pipeline_trace(
            trace_ctx, "no_draft", (code,), elapsed_ms(self._monotonic, drafting.started)
        )
        usage = None if budget is None else budget.usage
        return self._outcomes.no_draft(drafting, code, usage, DraftMeta(pipeline_trace=trace))

    def _regen_ms(self, state: RegenState) -> int:
        if state.regen_started is None:
            return 0
        return elapsed_ms(self._monotonic, state.regen_started)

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
