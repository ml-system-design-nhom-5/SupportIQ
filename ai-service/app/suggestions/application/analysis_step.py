"""The analysis step of `ReleasePipeline`: classify, search, rank, and route (ADR-0005).

The model and the search block, so each runs in a worker thread. The analysis never calls the
LLM, and the authority flag comes only from routing (SEC-26).
"""

import asyncio
import dataclasses
from collections.abc import Callable
from dataclasses import dataclass

from app.intent import IntentClassifier, IntentDistribution
from app.platform import EventName, EventRecorder, SpanCount, SpanName, StepTracer
from app.release import LoadedRelease
from app.retrieval import DocumentMatch, DocumentSearch
from app.suggestions.application.outcomes import elapsed_ms, joined
from app.suggestions.application.trace_builder import StageTimings
from app.suggestions.domain import (
    Analysis,
    AnalysisWarning,
    ConfidenceBand,
    DocumentIntents,
    IntentName,
    ModelIntent,
    RankedDocument,
    ReasonCode,
    RoutingConfiguration,
    StaffIntent,
    StepLatencies,
    SuggestionInput,
)
from app.suggestions.domain.evidence import Evidence, Ranking, assess_validity, rank_evidence
from app.suggestions.domain.routing_rules import (
    IN_SCOPE_INTENTS,
    IntentAssessment,
    assess_intent,
    requires_authority,
    route,
)

SIGNAL_DISAGREEMENT = ReasonCode("signal_disagreement")


@dataclass(frozen=True, slots=True)
class Analyzed:
    """The analysis of one request, with the evidence and the timings that drafting needs."""

    analysis: Analysis
    evidence: Evidence
    authority_required: bool
    timings: StageTimings = dataclasses.field(default_factory=StageTimings)


@dataclass(frozen=True, slots=True)
class AnalysisStep:
    """Run the pipeline up to routing."""

    classifier: IntentClassifier
    search: DocumentSearch
    routing: RoutingConfiguration
    mapping: DocumentIntents
    top_k_documents: int
    events: EventRecorder
    monotonic: Callable[[], float]
    tracer: StepTracer

    async def run(
        self, request: SuggestionInput, release: LoadedRelease, started: float
    ) -> Analyzed:
        """Analyze one request.

        Args:
            request: The validated request.
            release: The loaded release.
            started: When the call started, on the clock of latencies.

        Returns:
            The analysis, the evidence, the authority flag, and the timings.
        """
        distilbert_started = self.monotonic()
        distribution = await self._classified(request.message)
        distilbert_ms = elapsed_ms(self.monotonic, distilbert_started)

        retrieval_started = self.monotonic()
        matches = await self._searched(request.message)
        intent_started = self.monotonic()
        intent = assess_intent(distribution, request.intent_override, self.routing)
        evidence = self._evidence(request, distribution, intent, matches)
        retrieval_ms = elapsed_ms(self.monotonic, retrieval_started)
        with self.tracer.step(SpanName.ROUTE_TICKET):
            authority = requires_authority(
                request.message, distribution, request.intent_override, self.routing
            )
            routing = route(intent, evidence.reason_codes, authority_required=authority)
            self.tracer.record_outcome(routing.recommendation, routing.reason_codes)
        intent_ms = elapsed_ms(self.monotonic, intent_started)
        label = intent.intent.label
        warnings = (
            (AnalysisWarning(warning_id="warning-1", reason_code=SIGNAL_DISAGREEMENT),)
            if evidence.disagreement
            else ()
        )
        analysis_ms = elapsed_ms(self.monotonic, started)
        self.events.record(
            EventName.ANALYSIS_COMPLETED,
            recommendation=routing.recommendation.value,
            reason_codes=joined(routing.reason_codes),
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
        timings = StageTimings(
            distilbert_ms=distilbert_ms, intent_ms=intent_ms, retrieval_ms=retrieval_ms
        )
        return Analyzed(analysis, evidence, authority, timings)

    async def evidence_candidates(
        self, request: SuggestionInput, intent: IntentName
    ) -> tuple[Evidence, ...]:
        """Rebuild the evidence that `run` found for a draft of `intent`, without an event.

        A deferred judgment knows the intent of the draft but not whether staff chose it
        (ADR-0043). When the model gives the same intent, `run` ranked with the distribution
        of the model, as for a message without a staff choice; that evidence comes first. The
        evidence ranked with `intent` as the staff choice always follows, for a draft whose
        intent staff chose.

        Args:
            request: The message and `as_of` of the draft, without a staff choice.
            intent: The intent of the analysis of the draft.

        Returns:
            One or two candidate evidences, in the order to try them.
        """
        distribution = await self._classified(request.message)
        matches = await self._searched(request.message)
        model = assess_intent(distribution, None, self.routing)
        chosen = dataclasses.replace(request, intent_override=intent)
        staff = self._evidence(
            chosen, distribution, assess_intent(distribution, intent, self.routing), matches
        )
        if model.intent.label != intent:
            return (staff,)
        return (self._evidence(request, distribution, model, matches), staff)

    async def _classified(self, message: str) -> IntentDistribution:
        with self.tracer.step(SpanName.CLASSIFY_INTENT):
            return await asyncio.to_thread(self.classifier.classify, message)

    async def _searched(self, message: str) -> tuple[DocumentMatch, ...]:
        with self.tracer.step(SpanName.RETRIEVE_DOCUMENTS):
            matches = await asyncio.to_thread(self.search.search, message)
            self.tracer.record_count(SpanCount.CANDIDATE_COUNT, len(matches))
        return matches

    def _evidence(
        self,
        request: SuggestionInput,
        distribution: IntentDistribution,
        intent: IntentAssessment,
        matches: tuple[DocumentMatch, ...],
    ) -> Evidence:
        with self.tracer.step(SpanName.FILTER_VALID_DOCUMENTS):
            validated = assess_validity(matches, request.as_of)
            self.tracer.record_count(SpanCount.DOCUMENT_COUNT, len(validated))
        with self.tracer.step(SpanName.RERANK_DOCUMENTS):
            evidence = rank_evidence(validated, self._ranking(request, distribution, intent))
            self.tracer.record_count(SpanCount.DOCUMENT_COUNT, len(evidence.documents))
        return evidence

    def _ranking(
        self, request: SuggestionInput, distribution: IntentDistribution, intent: IntentAssessment
    ) -> Ranking:
        return Ranking(
            mapping=self.mapping,
            probability_of=_probability_of(distribution, request.intent_override),
            top_intent=intent.intent.label,
            rerank_weight=self.routing.rerank_weight,
            top_k=self.top_k_documents,
        )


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
