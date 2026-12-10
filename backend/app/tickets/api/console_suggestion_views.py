"""Map a suggestion and its two parts to the contract (`SuggestionView`).

Pseudonyms are already restored in the texts that reach this module (ADR-0010). Only a part
with a result needs the mappings of other features: its asset versions and the citations of
a ready draft. A new suggestion, whose parts are both pending, maps without them.
"""

from typing import assert_never

from pydantic import MISSING

from app.generated import (
    AiItemId,
    AnalysisPart,
    ConsoleDraftSegment,
    ConsoleIntent,
    ConsoleIntentAlternative,
    ConsoleModelIntent,
    ConsoleRouting,
    ConsoleStaffIntent,
    DraftJudgmentView,
    DraftPart,
    KbDocumentId,
    KbDocumentVersionTag,
    NoDraftPart,
    PendingAnalysisPart,
    PendingDraftPart,
    ReadyAnalysisPart,
    ReadyDraftPart,
    SuggestionView,
    UnavailableAnalysisPart,
    UnavailableDraftPart,
)
from app.generated import AiReasonCode as ContractAiReasonCode
from app.generated import ConfidenceBand as ContractConfidenceBand
from app.generated import DocumentValidity as ContractDocumentValidity
from app.generated import DraftJudgmentStatus as ContractDraftJudgmentStatus
from app.generated import IntentLabel as ContractIntentLabel
from app.generated import RankedDocument as ContractRankedDocument
from app.generated import RoutingRecommendation as ContractRoutingRecommendation
from app.generated import StepLatencies as ContractStepLatencies
from app.generated import SuggestionTrigger as ContractSuggestionTrigger
from app.generated import Warning as ContractWarning
from app.platform import UnexpectedFailureError
from app.platform.web import format_optional_timestamp, format_timestamp
from app.suggestions import (
    AiReasonCode,
    AiWarning,
    Analysis,
    AnalysisIntent,
    AnalysisState,
    CancelledPart,
    DraftJudgment,
    DraftReady,
    DraftState,
    ModelIntent,
    NoDraft,
    PendingPart,
    RankedDocument,
    StaffIntent,
    StepLatencies,
    Suggestion,
    UnavailablePart,
)
from app.tickets.api.console_citation_views import to_citation_view
from app.tickets.api.console_view_mappers import ConsoleViewMappers
from app.tickets.domain import RestoredSuggestion

type _AnalysisView = PendingAnalysisPart | ReadyAnalysisPart | UnavailableAnalysisPart
type _DraftView = PendingDraftPart | ReadyDraftPart | NoDraftPart | UnavailableDraftPart


def to_suggestion_view(restored: RestoredSuggestion, views: ConsoleViewMappers) -> SuggestionView:
    """Map a suggestion with its restored texts to the contract.

    Args:
        restored: The suggestion and its restored texts.
        views: The mappings of other features, for the asset versions and the amounts of
            order citations.

    Raises:
        UnexpectedFailureError: A part is cancelled, or a ready draft lacks its text or a
            cited order fact: a defect.
    """
    suggestion = restored.suggestion
    return _build_suggestion_view(
        suggestion,
        _to_analysis_part(suggestion, views),
        _to_draft_part(restored, views),
    )


def to_pending_suggestion_view(suggestion: Suggestion) -> SuggestionView:
    """Map a new suggestion, whose two parts wait for their results, as `createSuggestion` answers.

    Returns:
        The contract model, with both parts `pending`.

    Raises:
        UnexpectedFailureError: A part has a result already: a defect, because the starter
            inserts both parts pending.
    """
    is_new = isinstance(suggestion.analysis, PendingPart) and isinstance(
        suggestion.draft, PendingPart
    )
    if not is_new:
        raise UnexpectedFailureError
    return _build_suggestion_view(
        suggestion,
        PendingAnalysisPart(analysis_status="pending"),
        PendingDraftPart(draft_status="pending"),
    )


def _build_suggestion_view(
    suggestion: Suggestion, analysis: _AnalysisView, draft: _DraftView
) -> SuggestionView:
    return SuggestionView(
        suggestion_id=suggestion.suggestion_id,
        trigger=ContractSuggestionTrigger(suggestion.trigger.value),
        intent_override=(
            MISSING
            if suggestion.intent_override is None
            else ContractIntentLabel(suggestion.intent_override.value)
        ),
        created_at=format_timestamp(suggestion.created_at),
        trace_id=suggestion.trace_id,
        analysis=AnalysisPart(analysis),
        draft=DraftPart(draft),
    )


def _to_analysis_part(suggestion: Suggestion, views: ConsoleViewMappers) -> _AnalysisView:
    state: AnalysisState = suggestion.analysis
    match state:
        case PendingPart():
            return PendingAnalysisPart(analysis_status="pending")
        case UnavailablePart():
            return UnavailableAnalysisPart(
                analysis_status="unavailable",
                reason_codes=[ContractAiReasonCode(state.reason_code.value)],
            )
        case Analysis():
            return _to_ready_analysis(state, suggestion.analysis_warnings, views)
        case CancelledPart():
            # Only a superseded suggestion has cancelled parts, and the workspace shows the
            # current one only.
            raise UnexpectedFailureError
        case _:
            assert_never(state)


def _to_ready_analysis(
    analysis: Analysis, warnings: tuple[AiWarning, ...], views: ConsoleViewMappers
) -> ReadyAnalysisPart:
    # `warnings` are those that staff acknowledge, with the judge's flag of the draft
    # (`Suggestion.analysis_warnings`).
    return ReadyAnalysisPart(
        analysis_status="ready",
        intent=ConsoleIntent(_to_intent(analysis.intent)),
        alternatives=[
            ConsoleIntentAlternative(
                label=ContractIntentLabel(item.label.value), probability=item.probability
            )
            for item in analysis.alternatives
        ],
        is_in_scope=analysis.is_in_scope,
        documents=[_to_document(document) for document in analysis.documents],
        routing=ConsoleRouting(
            recommendation=ContractRoutingRecommendation(analysis.routing.recommendation.value),
            reason_codes=_to_reason_codes(analysis.routing.reason_codes),
        ),
        warnings=[
            ContractWarning(
                warning_id=AiItemId(item.warning_id),
                reason_code=ContractAiReasonCode(item.reason_code.value),
            )
            for item in warnings
        ],
        versions=views.to_asset_versions_view(analysis.versions),
        step_latencies=_to_latencies(analysis.step_latencies),
    )


def _to_intent(intent: AnalysisIntent) -> ConsoleModelIntent | ConsoleStaffIntent:
    match intent:
        case ModelIntent():
            return ConsoleModelIntent(
                source="model",
                label=ContractIntentLabel(intent.label.value),
                probability=intent.probability,
                confidence_band=ContractConfidenceBand(intent.confidence_band.value),
            )
        case StaffIntent():
            return ConsoleStaffIntent(source="staff", label=ContractIntentLabel(intent.label.value))
        case _:
            assert_never(intent)


def _to_draft_part(restored: RestoredSuggestion, views: ConsoleViewMappers) -> _DraftView:
    state: DraftState = restored.suggestion.draft
    match state:
        case PendingPart():
            return PendingDraftPart(draft_status="pending")
        case UnavailablePart():
            return UnavailableDraftPart(
                draft_status="unavailable",
                reason_codes=[ContractAiReasonCode(state.reason_code.value)],
            )
        case DraftReady():
            return _to_ready_draft(restored, state, views)
        case NoDraft():
            return NoDraftPart(
                draft_status=state.status.value,
                reason_codes=_to_reason_codes(state.details.reason_codes),
                staff_note=MISSING if restored.staff_note is None else restored.staff_note,
                versions=views.to_asset_versions_view(state.details.versions),
                step_latencies=_to_latencies(state.details.step_latencies),
            )
        case CancelledPart():
            raise UnexpectedFailureError
        case _:
            assert_never(state)


def _to_ready_draft(
    restored: RestoredSuggestion, draft: DraftReady, views: ConsoleViewMappers
) -> ReadyDraftPart:
    sent_context = restored.suggestion.sent_order_context
    if restored.draft_text is None:
        raise UnexpectedFailureError
    return ReadyDraftPart(
        draft_status="draft_ready",
        segments=[
            ConsoleDraftSegment(
                segment_id=AiItemId(segment.segment_id),
                paragraph_index=segment.paragraph_index,
                text=text,
                citation_ids=[AiItemId(citation_id) for citation_id in segment.citation_ids],
            )
            for segment, text in zip(draft.draft.segments, restored.segment_texts, strict=True)
        ],
        citations=[
            to_citation_view(citation, sent_context, views.orders)
            for citation in draft.draft.citations
        ],
        text=restored.draft_text,
        reason_codes=_to_reason_codes(draft.details.reason_codes),
        staff_note=MISSING if restored.staff_note is None else restored.staff_note,
        versions=views.to_asset_versions_view(draft.details.versions),
        step_latencies=_to_latencies(draft.details.step_latencies),
        judgment=(
            MISSING
            if restored.suggestion.judgment is None
            else _to_judgment(restored.suggestion.judgment, restored.judgment_staff_note)
        ),
    )


def _to_judgment(judgment: DraftJudgment, staff_note: str | None) -> DraftJudgmentView:
    # The status that consumers see, its warning, and the restored note of the verdict
    # (ADR-0045); `cancelled` reads as `unavailable` (`DraftJudgment.shown_status`).
    warning = judgment.warning
    return DraftJudgmentView(
        status=ContractDraftJudgmentStatus(judgment.shown_status.value),
        warning=(
            MISSING
            if warning is None
            else ContractWarning(
                warning_id=AiItemId(warning.warning_id),
                reason_code=ContractAiReasonCode(warning.reason_code.value),
            )
        ),
        staff_note=MISSING if staff_note is None else staff_note,
        completed_at=format_optional_timestamp(judgment.completed_at),
    )


def _to_document(document: RankedDocument) -> ContractRankedDocument:
    return ContractRankedDocument(
        document_id=KbDocumentId(document.document_id),
        version=KbDocumentVersionTag(document.version),
        title=document.title,
        policy_key=document.policy_key,
        effective_start_at=format_timestamp(document.effective_start_at),
        effective_end_at=format_optional_timestamp(document.effective_end_at),
        validity=ContractDocumentValidity(document.validity.value),
        rank=document.rank,
        snippet=document.snippet,
    )


def _to_latencies(latencies: StepLatencies) -> ContractStepLatencies:
    return ContractStepLatencies(
        total_ms=latencies.total_ms,
        analysis_ms=latencies.analysis_ms,
        llm_ms=MISSING if latencies.llm_ms is None else latencies.llm_ms,
    )


def _to_reason_codes(codes: tuple[AiReasonCode, ...]) -> list[ContractAiReasonCode]:
    return [ContractAiReasonCode(code.value) for code in codes]
