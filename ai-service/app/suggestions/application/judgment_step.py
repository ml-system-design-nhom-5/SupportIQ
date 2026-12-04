"""The deferred judgment of a draft, `createDraftJudgment` (ADR-0043).

It rebuilds the sources of the draft with the analysis and the source selection of
`createDraft`, maps every citation of the draft back to its source, and calls the runtime judge
once, with the same instructions, model, key, and critical gates as `createDraft`, within its
own timeout. It never regenerates the draft and never changes it. A technical failure of the
judge is an error, never a verdict, so a draft never passes by failing (fail closed). One event
records each judgment: `draft.judgment_completed` or `draft.judgment_failed` (LOG-17). Nothing
of the message, the draft, a snippet, or a note is logged (LOG-29).
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import assert_never

from app.drafting import (
    DraftJudge,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeStatus,
    JudgeVerdict,
    TokenPrices,
    apply_critical_gates,
)
from app.platform import EventName, EventRecorder, SpanName, StepTracer
from app.suggestions.application.analysis_step import AnalysisStep
from app.suggestions.application.judge_step import JUDGE_FLAGGED
from app.suggestions.application.outcomes import (
    JUDGE_REJECTED,
    MISSING_INFORMATION,
    elapsed_ms,
    masked_and_recorded,
)
from app.suggestions.application.policy_sources import PromptSources, PromptSourceSelection
from app.suggestions.application.trace_builder import JudgeResult, TraceBuilder
from app.suggestions.application.verdicts import record_judged, staff_note_of
from app.suggestions.domain import (
    Draft,
    DraftJudgmentInput,
    DraftJudgmentResult,
    JudgeUnavailableError,
    KbDocumentCitation,
    LlmUsage,
    OrderContextCitation,
    ReasonCode,
    SuggestionInput,
    UnmatchedCitationError,
)
from app.suggestions.domain.trace import FinalDecision
from app.suggestions.domain.usage import UsageOutOfRangeError, contract_usage

# What each verdict decides for the draft that staff already see (ADR-0043, statement 5).
_DECISIONS: Mapping[JudgeStatus, tuple[FinalDecision, tuple[ReasonCode, ...]]] = MappingProxyType(
    {
        JudgeStatus.PASS: (FinalDecision.DRAFT_READY, ()),
        JudgeStatus.FLAG: (FinalDecision.DRAFT_READY, (JUDGE_FLAGGED,)),
        JudgeStatus.FAIL: (FinalDecision.JUDGE_REJECTED, (JUDGE_REJECTED,)),
        JudgeStatus.INSUFFICIENT: (FinalDecision.ABSTAINED, (MISSING_INFORMATION,)),
    }
)
_PARAGRAPH_SEPARATOR = "\n\n"


@dataclass(frozen=True, slots=True)
class JudgmentSettings:
    """The settings of a deferred judgment.

    Attributes:
        timeout_seconds: The timeout of the one judge call.
        critical_score_min: The lowest score that passes a critical gate.
        prices: The prices of the tokens of the judge model.
    """

    timeout_seconds: float
    critical_score_min: float
    prices: TokenPrices


@dataclass(frozen=True, slots=True)
class _Judged:
    # One judge call and its critical gates.
    raw_verdict: JudgeVerdict
    verdict: JudgeVerdict
    gates_ms: int


@dataclass(frozen=True, slots=True)
class DraftJudgmentStep:
    """Judge one draft whose judgment `createDraft` deferred."""

    analysis: AnalysisStep
    sources: PromptSourceSelection
    judge: DraftJudge | None
    settings: JudgmentSettings
    traces: TraceBuilder
    events: EventRecorder
    tracer: StepTracer
    monotonic: Callable[[], float]

    async def judge_draft(self, request: DraftJudgmentInput) -> DraftJudgmentResult:
        """Judge the draft of `request` once and return the verdict after the critical gates.

        Args:
            request: The validated request, for the loaded release.

        Returns:
            The verdict, its reason code, its note, and its evaluation.

        Raises:
            UnmatchedCitationError: A citation matches no source of the request.
            JudgeUnavailableError: The judge call failed technically.
        """
        sources, source_id_by_citation = await self._matched_sources(request)
        judge_request = self._judge_request(request, sources, source_id_by_citation)
        started = self.monotonic()
        judge = self.judge
        if judge is None:
            raise self._failed(JudgeFailure.UNAVAILABLE, started)
        try:
            judged = await self._evaluate_in_span(judge, judge_request)
        except JudgeCallError as error:
            raise self._failed(error.failure, started) from error
        try:
            usage = judged.raw_verdict.usage
            llm_usage = None if usage is None else contract_usage(usage, self.settings.prices)
        except UsageOutOfRangeError as error:
            raise self._failed(JudgeFailure.INVALID_OUTPUT, started) from error
        judge_ms = elapsed_ms(self.monotonic, started)
        verdict = judged.verdict
        record_judged(
            self.events,
            EventName.DRAFT_JUDGMENT_COMPLETED,
            verdict,
            judge_ms=judge_ms,
            **_token_counts(llm_usage),
        )
        decision, codes = _DECISIONS[verdict.status]
        judge_res = JudgeResult(
            verdict=verdict,
            initial_verdict=judged.raw_verdict.status,
            judge_started=started,
            judge_ended=self.monotonic(),
            gates_ms=judged.gates_ms,
            regen_count=0,
        )
        return DraftJudgmentResult(
            verdict=verdict.status,
            reason_codes=codes,
            evaluation=self.traces.judge_evaluation(judge_res, judge_ms, judge, decision),
            staff_note=_staff_note(verdict, judge_request.message),
            llm_usage=llm_usage,
        )

    async def _matched_sources(
        self, request: DraftJudgmentInput
    ) -> tuple[PromptSources, Mapping[str, str]]:
        # The first candidate evidence whose sources hold every citation of the draft is the
        # one that `createDraft` used (`AnalysisStep.evidence_candidates`).
        candidates = await self.analysis.evidence_candidates(
            SuggestionInput(message=request.message, as_of=request.as_of), request.intent
        )
        for evidence in candidates:
            sources = self.sources.select(evidence, request.order_facts)
            source_id_by_citation = matched_source_ids(request.draft, sources)
            if source_id_by_citation is not None:
                return sources, source_id_by_citation
        raise UnmatchedCitationError

    def _judge_request(
        self,
        request: DraftJudgmentInput,
        sources: PromptSources,
        source_id_by_citation: Mapping[str, str],
    ) -> JudgeRequest:
        # The message and the draft are masked again before the LLM call (SEC-06), as in
        # `createDraft`.
        masked_message = masked_and_recorded(self.events, self.tracer, request.message)
        draft_text = judged_text(request.draft, source_id_by_citation)
        masked_draft = masked_and_recorded(self.events, self.tracer, draft_text)
        return JudgeRequest(
            message=masked_message.text,
            intent=request.intent,
            draft_text=masked_draft.text,
            cited_source_ids=tuple(
                dict.fromkeys(
                    source_id_by_citation[citation.citation_id]
                    for citation in request.draft.citations
                )
            ),
            is_clarification=request.is_clarification,
            policy_sources=sources.policy_sources,
            order_facts=sources.order_facts,
            requires_authority=request.is_authority_required,
        )

    async def _evaluate_in_span(self, judge: DraftJudge, request: JudgeRequest) -> _Judged:
        # One call of the judge and its critical gates, in the span `judge_draft` with the
        # verdict, or the reason code of a failure, which goes on up (LOG-22).
        with self.tracer.step(SpanName.JUDGE_DRAFT):
            try:
                raw_verdict = await asyncio.to_thread(
                    judge.evaluate, request, self.settings.timeout_seconds
                )
            except JudgeCallError as error:
                self.tracer.record_failure(error.failure.value)
                raise
            gates_started = self.monotonic()
            verdict = apply_critical_gates(raw_verdict, self.settings.critical_score_min)
            gates_ms = elapsed_ms(self.monotonic, gates_started)
            self.tracer.record_outcome(verdict.status)
            return _Judged(raw_verdict, verdict, gates_ms)

    def _failed(self, failure: JudgeFailure, started: float) -> JudgeUnavailableError:
        # The one event of the failure, with its reason code; the exception handler records
        # none for the error (ERR-05).
        self.events.record(
            EventName.DRAFT_JUDGMENT_FAILED,
            reason_code=failure.value,
            judge_ms=elapsed_ms(self.monotonic, started),
        )
        return JudgeUnavailableError()


def matched_source_ids(draft: Draft, sources: PromptSources) -> Mapping[str, str] | None:
    """Return the source ID of each citation of a draft, or None when one matches no source.

    A KB document citation matches the passage of the same document version with the same
    snippet, and an order context citation matches the order fact of its field (ADR-0014).

    Args:
        draft: The draft.
        sources: The sources that the request rebuilds.

    Returns:
        The source ID by citation ID, or None when a citation, or a citation that a segment
        names, matches no source.
    """
    source_id_by_passage = {
        (source.document_id, source.version, source.snippet): source.source_id
        for source in sources.policy_sources
    }
    source_id_by_field = {fact.field: fact.source_id for fact in sources.order_facts}
    source_id_by_citation: dict[str, str] = {}
    for citation in draft.citations:
        match citation:
            case KbDocumentCitation():
                passage = (citation.document_id, citation.version, citation.snippet)
                source_id = source_id_by_passage.get(passage)
            case OrderContextCitation():
                source_id = source_id_by_field.get(citation.field)
            case _:
                assert_never(citation)
        if source_id is None:
            return None
        source_id_by_citation[citation.citation_id] = source_id
    named = {key for segment in draft.segments for key in segment.citation_ids}
    if not named <= source_id_by_citation.keys():
        return None
    return MappingProxyType(source_id_by_citation)


def judged_text(draft: Draft, source_id_by_citation: Mapping[str, str]) -> str:
    """Return the text of a draft in the form that the judge of `createDraft` received.

    The judge of `createDraft` reads the text that the LLM wrote, with each citation inline as
    `[S1]` or `[S1, S2]` and paragraphs apart by a blank line. A draft keeps its segments
    without their markers, so the markers of each segment follow its text, the segments of one
    paragraph are joined by a space, and the paragraphs by a blank line. The words and the
    sources are those of the written text; only where a marker stood inside a paragraph, and
    the spaces that the grounding check folded, can differ (ADR-0043).

    Args:
        draft: The draft.
        source_id_by_citation: The source ID of every citation that a segment names.

    Returns:
        The text with its citation markers.
    """
    paragraphs: dict[int, list[str]] = {}
    for segment in draft.segments:
        source_ids = ", ".join(source_id_by_citation[key] for key in segment.citation_ids)
        marked = f"{segment.text} [{source_ids}]" if source_ids else segment.text
        paragraphs.setdefault(segment.paragraph_index, []).append(marked)
    return _PARAGRAPH_SEPARATOR.join(" ".join(parts) for parts in paragraphs.values())


def _staff_note(verdict: JudgeVerdict, masked_message: str) -> str | None:
    # A note only for a verdict other than `PASS` that names an issue, as the contract says; an
    # invalid note is left out rather than failing the judgment (ADR-0010).
    if verdict.status is JudgeStatus.PASS or not verdict.issues:
        return None
    return staff_note_of(verdict, masked_message)


def _token_counts(usage: LlmUsage | None) -> dict[str, int]:
    if usage is None:
        return {}
    return {
        "input_token_count": usage.input_token_count,
        "output_token_count": usage.output_token_count,
        "cost_micro_usd": usage.cost_micro_usd,
    }
