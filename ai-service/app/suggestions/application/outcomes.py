"""The draft outcomes of `ReleasePipeline`, each recorded by exactly one event (LOG-17, ERR-05).

A failure of the drafting step is an outcome, never an error: the outcome carries its reason
code, and the one event that records it is chosen here from that code alone (LOG-19; contracts
v1 design, Reason codes). Nothing of the message, the prompt, or the draft is logged (LOG-29).
"""

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.drafting import LlmFailure, TokenPrices, TokenUsage
from app.platform import (
    MILLISECONDS_PER_SECOND,
    EventAttributeValue,
    EventName,
    EventRecorder,
    SpanCount,
    SpanName,
    StepTracer,
)
from app.suggestions.application.trace_builder import DraftingState, StageTimings
from app.suggestions.domain import (
    Analysis,
    Draft,
    DraftReady,
    LlmUsage,
    MaskCounts,
    NoDraft,
    NoDraftStatus,
    OutcomeDetails,
    ReasonCode,
    StepLatencies,
)
from app.suggestions.domain.evidence import NO_VALID_DOCUMENT
from app.suggestions.domain.grounding import GROUNDING_FAILED
from app.suggestions.domain.masking import MaskedText, mask_personal_data
from app.suggestions.domain.routing_rules import ordered
from app.suggestions.domain.trace import JudgeEvaluation, PipelineTrace
from app.suggestions.domain.usage import UsageOutOfRangeError, contract_usage

MISSING_INFORMATION = ReasonCode("missing_information")
JUDGE_REJECTED = ReasonCode("judge_rejected")
UNAVAILABLE = ReasonCode(LlmFailure.UNAVAILABLE.value)
INVALID_OUTPUT = ReasonCode(LlmFailure.INVALID_OUTPUT.value)
BUDGET_EXCEEDED = ReasonCode("budget_exceeded")
_NO_MASKS = MaskCounts(email=0, phone=0, card=0)


@dataclass(frozen=True, slots=True)
class NoDraftKind:
    """A drafting step that ends without a draft: its status, and the one event that records it."""

    status: NoDraftStatus
    event: EventName


_LLM_FAILED = NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.LLM_CALL_FAILED)
_CHECK_FAILED = NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.GROUNDING_CHECK_FAILED)
_UNANSWERABLE = NoDraftKind(NoDraftStatus.ABSTAINED, EventName.DRAFT_ABSTAINED)
_JUDGE_REJECTED = NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.DRAFT_JUDGE_REJECTED)
# A judge call that failed technically: one event, `draft.judge_failed`, with its reason code.
JUDGE_FAILED = NoDraftKind(NoDraftStatus.LLM_UNAVAILABLE, EventName.DRAFT_JUDGE_FAILED)
# The final reason code alone chooses the kind of a failure outside the judge call, so each code
# always leads to the same event: a failure at the provider, an output that is unusable, or
# sources that the LLM found insufficient.
_NO_DRAFT_KINDS: Mapping[ReasonCode, NoDraftKind] = MappingProxyType(
    {
        UNAVAILABLE: _LLM_FAILED,
        INVALID_OUTPUT: _CHECK_FAILED,
        BUDGET_EXCEEDED: _LLM_FAILED,
        GROUNDING_FAILED: _CHECK_FAILED,
        JUDGE_REJECTED: _JUDGE_REJECTED,
        NO_VALID_DOCUMENT: _UNANSWERABLE,
        MISSING_INFORMATION: _UNANSWERABLE,
    }
)


@dataclass(frozen=True, slots=True)
class DraftMeta:
    """What an outcome carries besides its draft and its reason code."""

    is_clarification: bool = False
    staff_note: str | None = None
    evaluation: JudgeEvaluation | None = None
    pipeline_trace: PipelineTrace | None = None
    is_judgment_pending: bool = False


EMPTY_DRAFT_META = DraftMeta()


def elapsed_ms(monotonic: Callable[[], float], started: float) -> int:
    """Return the milliseconds since `started` on the clock `monotonic`."""
    return round((monotonic() - started) * MILLISECONDS_PER_SECOND)


def masked_and_recorded(events: EventRecorder, tracer: StepTracer, message: str) -> MaskedText:
    """Mask personal data that pseudonymization missed, in the span `mask_personal_data`.

    Each type that it masked is recorded as an event, and the span carries the number of masks.

    Args:
        events: Where the masks are recorded.
        tracer: The tracer of the steps.
        message: The text to mask.

    Returns:
        The masked text and its counts.
    """
    with tracer.step(SpanName.MASK_PERSONAL_DATA):
        masked = mask_personal_data(message)
        counts = dataclasses.asdict(masked.counts)
        tracer.record_count(SpanCount.MASK_COUNT, sum(counts.values()))
    for mask_type, count in counts.items():
        if count:
            # The type and the number only: every mask means that pseudonymization missed a
            # value (SEC-06), and the value itself never reaches a log (LOG-29).
            events.record(EventName.PERSONAL_DATA_MASKED, mask_type=mask_type, mask_count=count)
    return masked


@dataclass(frozen=True, slots=True)
class OutcomeFactory:
    """Build the outcomes of one pipeline and record the one event of each."""

    events: EventRecorder
    prices: TokenPrices
    monotonic: Callable[[], float]

    def no_draft(
        self,
        drafting: DraftingState,
        code: ReasonCode,
        usage: TokenUsage | None,
        meta: DraftMeta = EMPTY_DRAFT_META,
        *,
        kind: NoDraftKind | None = None,
        extra: Mapping[str, EventAttributeValue] = MappingProxyType({}),
    ) -> NoDraft:
        """Return an outcome without a draft and record its one event.

        Args:
            drafting: The drafting step.
            code: The reason code of the drafting step.
            usage: What the LLM used, or None when it never answered.
            meta: The note, the evaluation, and the trace.
            kind: The kind of a judge failure; otherwise the code chooses it.
            extra: More attributes of the event, such as the time of a failed judge call.

        Returns:
            The outcome.
        """
        llm_usage = None
        if usage is not None:
            try:
                llm_usage = contract_usage(usage, self.prices)
            except UsageOutOfRangeError:
                code = INVALID_OUTPUT
        chosen = kind or _NO_DRAFT_KINDS[code]
        details = self.details(drafting, (code,), llm_usage, meta)
        latencies = details.step_latencies
        if chosen.event is EventName.DRAFT_ABSTAINED:
            self.events.record(
                chosen.event,
                reason_codes=joined(details.reason_codes),
                total_ms=latencies.total_ms,
                **_llm_ms(latencies),
            )
        else:
            self.events.record(
                chosen.event,
                reason_code=code,
                **_llm_ms(latencies),
                **_token_counts(details.llm_usage),
                **extra,
            )
        return NoDraft(details=details, status=chosen.status)

    def ready(
        self,
        drafting: DraftingState,
        draft: Draft,
        usage: TokenUsage | None,
        meta: DraftMeta = EMPTY_DRAFT_META,
    ) -> DraftReady | NoDraft:
        """Return an outcome with a draft and record its one event.

        Args:
            drafting: The drafting step.
            draft: The checked draft.
            usage: What the LLM used.
            meta: The note, the evaluation, and the trace.

        Returns:
            The outcome, or one without a draft when the usage is out of the contract's range.
        """
        try:
            llm_usage = contract_usage(usage, self.prices) if usage is not None else None
        except UsageOutOfRangeError:
            return self.no_draft(drafting, INVALID_OUTPUT, None)
        codes = (MISSING_INFORMATION,) if meta.is_clarification else ()
        details = self.details(drafting, codes, llm_usage, meta)
        latencies = details.step_latencies
        self.events.record(
            EventName.DRAFT_GENERATED,
            reason_codes=joined(details.reason_codes),
            segment_count=len(draft.segments),
            citation_count=len(draft.citations),
            **_token_counts(llm_usage),
            cost_micro_usd=0 if llm_usage is None else llm_usage.cost_micro_usd,
            **_llm_ms(latencies),
            total_ms=latencies.total_ms,
        )
        return DraftReady(
            details=details, draft=draft, is_judgment_pending=meta.is_judgment_pending
        )

    def details(
        self,
        drafting: DraftingState,
        codes: tuple[ReasonCode, ...],
        llm_usage: LlmUsage | None,
        meta: DraftMeta = EMPTY_DRAFT_META,
    ) -> OutcomeDetails:
        """Return what every outcome of a drafting step carries."""
        analysis = drafting.analysis
        return OutcomeDetails(
            reason_codes=ordered(frozenset((*analysis.routing.reason_codes, *codes))),
            analysis=analysis,
            versions=analysis.versions,
            step_latencies=StepLatencies(
                total_ms=elapsed_ms(self.monotonic, drafting.started),
                analysis_ms=analysis.step_latencies.analysis_ms,
                llm_ms=elapsed_ms(self.monotonic, drafting.llm_started),
            ),
            mask_counts=drafting.masked.counts,
            staff_note=meta.staff_note,
            llm_usage=llm_usage,
            evaluation=meta.evaluation,
            pipeline_trace=meta.pipeline_trace,
        )

    def without_llm(
        self,
        analysis: Analysis,
        status: NoDraftStatus,
        total_ms: int,
        trace: PipelineTrace,
    ) -> NoDraft:
        """Return the outcome of a call whose routing recommended no draft.

        Args:
            analysis: The analysis.
            status: `abstained` or `escalation_recommended`.
            total_ms: The time of the call.
            trace: The trace of the call.

        Returns:
            The outcome.
        """
        details = OutcomeDetails(
            reason_codes=analysis.routing.reason_codes,
            analysis=analysis,
            versions=analysis.versions,
            step_latencies=StepLatencies(
                total_ms=total_ms, analysis_ms=analysis.step_latencies.analysis_ms
            ),
            mask_counts=_NO_MASKS,
            pipeline_trace=trace,
        )
        event = (
            EventName.ESCALATION_RECOMMENDED
            if status is NoDraftStatus.ESCALATION_RECOMMENDED
            else EventName.DRAFT_ABSTAINED
        )
        self.events.record(
            event,
            reason_codes=joined(details.reason_codes),
            total_ms=details.step_latencies.total_ms,
        )
        return NoDraft(details=details, status=status)


def with_timings(drafting: DraftingState, **timings: int) -> StageTimings:
    """Return the stage timings of a drafting step with the given durations replaced."""
    return dataclasses.replace(drafting.timings, **timings)


def joined(codes: tuple[ReasonCode, ...]) -> str:
    """Return reason codes as one scalar (LOG-10), in the order of the contract."""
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
