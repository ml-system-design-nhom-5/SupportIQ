"""In-memory fakes of the suggestions ports, built from the contract's examples (ARCH-27).

`EXAMPLE_ANALYSIS` is `contracts/examples/createAnalysis/draft.json`, `EXAMPLE_DRAFT_READY` is
`createDraft/draft-ready.json`, `EXAMPLE_LLM_UNAVAILABLE` is `createDraft/llm-unavailable.json`,
`EXAMPLE_ABSTAINED` is `createDraft/abstained.json`, `EXAMPLE_ESCALATION_RECOMMENDED` is
`createDraft/escalation-recommended.json`, `EXAMPLE_JUDGMENT_PENDING` is
`createDraft/judgment-pending.json`, and `EXAMPLE_JUDGMENT_PASS` and `EXAMPLE_JUDGMENT_FAIL` are
`createDraftJudgment/pass.json` and `createDraftJudgment/fail.json`.
"""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from app.drafting import JudgeScores, JudgeStatus
from app.release import LoadedRelease
from app.suggestions.domain import (
    Analysis,
    ConfidenceBand,
    DocumentValidity,
    Draft,
    DraftJudgmentInput,
    DraftJudgmentResult,
    DraftOutcome,
    DraftReady,
    DraftSegment,
    IntentCandidate,
    IntentName,
    JudgeUnavailableError,
    KbDocumentCitation,
    LlmUsage,
    MaskCounts,
    ModelIntent,
    NoDraft,
    NoDraftStatus,
    OrderContextCitation,
    OrderFieldName,
    OutcomeDetails,
    RankedDocument,
    ReasonCode,
    Routing,
    RoutingRecommendation,
    StepLatencies,
    SuggestionInput,
)
from app.suggestions.domain.trace import FinalDecision, JudgeEvaluation
from tests.unit.release.fakes import EXAMPLE_VERSIONS

SAMPLE_START = datetime(2026, 1, 1, tzinfo=UTC)
SAMPLE_END = datetime(2027, 1, 1, tzinfo=UTC)
SAMPLE_REFUND_SNIPPET = "This is sample text. It is not KB content and not a policy."

EXAMPLE_ANALYSIS = Analysis(
    intent=ModelIntent(
        label=IntentName("refund_status"), probability=0.91, confidence_band=ConfidenceBand.HIGH
    ),
    alternatives=(
        IntentCandidate(label=IntentName("request_refund"), probability=0.05),
        IntentCandidate(label=IntentName("return_product"), probability=0.02),
    ),
    is_in_scope=True,
    documents=(
        RankedDocument(
            document_id="SAMPLE-REFUND-001",
            version="1.0",
            title="Sample refund document",
            policy_key="sample_refund_review",
            effective_start_at=SAMPLE_START,
            effective_end_at=None,
            validity=DocumentValidity.VALID,
            rank=1,
            snippet=SAMPLE_REFUND_SNIPPET,
        ),
        RankedDocument(
            document_id="SAMPLE-RETURN-001",
            version="2.0",
            title="Sample return document",
            policy_key="sample_return_window",
            effective_start_at=SAMPLE_START,
            effective_end_at=SAMPLE_END,
            validity=DocumentValidity.VALID,
            rank=2,
            snippet="This is another sample text. It is not KB content and not a policy.",
        ),
    ),
    routing=Routing(recommendation=RoutingRecommendation.DRAFT, reason_codes=()),
    warnings=(),
    versions=EXAMPLE_VERSIONS,
    step_latencies=StepLatencies(total_ms=176, analysis_ms=176),
)

EXAMPLE_DRAFT_READY = DraftReady(
    details=OutcomeDetails(
        reason_codes=(),
        analysis=EXAMPLE_ANALYSIS,
        versions=EXAMPLE_VERSIONS,
        step_latencies=StepLatencies(total_ms=3420, analysis_ms=176, llm_ms=3205),
        mask_counts=MaskCounts(email=0, phone=0, card=0),
        staff_note="Check each statement against its cited source before you send a reply.",
        llm_usage=LlmUsage(input_token_count=1180, output_token_count=96, cost_micro_usd=210),
    ),
    draft=Draft(
        segments=(
            DraftSegment(
                segment_id="s1",
                paragraph_index=0,
                text="Hello [NAME_1], thank you for your patience.",
                citation_ids=(),
            ),
            DraftSegment(
                segment_id="s2",
                paragraph_index=1,
                text="Your refund request for order [ORDER_ID_1] is under review.",
                citation_ids=("c2",),
            ),
            DraftSegment(
                segment_id="s3",
                paragraph_index=1,
                text=(
                    "This sample sentence stands for a policy statement from the cited document."
                ),
                citation_ids=("c1",),
            ),
        ),
        citations=(
            KbDocumentCitation(
                citation_id="c1",
                document_id="SAMPLE-REFUND-001",
                version="1.0",
                snippet=SAMPLE_REFUND_SNIPPET,
            ),
            OrderContextCitation(citation_id="c2", field=OrderFieldName("refund_status")),
        ),
    ),
)

EXAMPLE_LLM_UNAVAILABLE = NoDraft(
    details=OutcomeDetails(
        reason_codes=(ReasonCode("llm_unavailable"),),
        analysis=EXAMPLE_ANALYSIS,
        versions=EXAMPLE_VERSIONS,
        step_latencies=StepLatencies(total_ms=10190, analysis_ms=176, llm_ms=10000),
        mask_counts=MaskCounts(email=1, phone=0, card=0),
        staff_note=(
            "Draft generation is unavailable. "
            "Review the retrieved sources and write a reply manually."
        ),
    ),
    status=NoDraftStatus.LLM_UNAVAILABLE,
)


EXAMPLE_ABSTAINED = NoDraft(
    details=OutcomeDetails(
        reason_codes=(ReasonCode("low_confidence"),),
        analysis=replace(
            EXAMPLE_ANALYSIS,
            intent=ModelIntent(
                label=IntentName("cancel_order"),
                probability=0.41,
                confidence_band=ConfidenceBand.LOW,
            ),
            alternatives=(
                IntentCandidate(label=IntentName("change_order"), probability=0.33),
                IntentCandidate(label=IntentName("track_order"), probability=0.12),
            ),
            documents=(replace(EXAMPLE_ANALYSIS.documents[1], rank=1),),
            routing=Routing(
                recommendation=RoutingRecommendation.ABSTAIN,
                reason_codes=(ReasonCode("low_confidence"),),
            ),
            step_latencies=StepLatencies(total_ms=179, analysis_ms=179),
        ),
        versions=EXAMPLE_VERSIONS,
        step_latencies=StepLatencies(total_ms=181, analysis_ms=179),
        mask_counts=MaskCounts(email=0, phone=0, card=0),
        staff_note=(
            "The intent is uncertain. Confirm the intent or choose another to get a draft."
        ),
    ),
    status=NoDraftStatus.ABSTAINED,
)

EXAMPLE_ESCALATION_RECOMMENDED = NoDraft(
    details=OutcomeDetails(
        reason_codes=(ReasonCode("human_agent_requested"),),
        analysis=replace(
            EXAMPLE_ANALYSIS,
            intent=ModelIntent(
                label=IntentName("human_agent"),
                probability=0.97,
                confidence_band=ConfidenceBand.HIGH,
            ),
            alternatives=(IntentCandidate(label=IntentName("customer_service"), probability=0.02),),
            documents=(),
            routing=Routing(
                recommendation=RoutingRecommendation.ESCALATE,
                reason_codes=(ReasonCode("human_agent_requested"),),
            ),
            step_latencies=StepLatencies(total_ms=168, analysis_ms=168),
        ),
        versions=EXAMPLE_VERSIONS,
        step_latencies=StepLatencies(total_ms=170, analysis_ms=168),
        mask_counts=MaskCounts(email=0, phone=0, card=0),
        staff_note=(
            "The customer asks to talk to a person. Escalation to a manager is recommended."
        ),
    ),
    status=NoDraftStatus.ESCALATION_RECOMMENDED,
)


EXAMPLE_JUDGMENT_PASS = DraftJudgmentResult(
    verdict=JudgeStatus.PASS,
    reason_codes=(),
    evaluation=JudgeEvaluation(
        provider="google",
        model="gemini-2.5-flash",
        verdict=JudgeStatus.PASS,
        initial_verdict=JudgeStatus.PASS,
        scores=JudgeScores(
            factual_grounding=0.95,
            intent_alignment=0.9,
            completeness=0.85,
            consistency=0.95,
            policy_compliance=0.95,
        ),
        has_critical_policy_violation=False,
        can_pass_critical_gates=True,
        regeneration_count=0,
        execution_duration_ms=1120,
        evaluated_at=datetime(2026, 11, 5, 8, 12, 46, tzinfo=UTC),
        final_decision=FinalDecision.DRAFT_READY,
    ),
    llm_usage=LlmUsage(input_token_count=1240, output_token_count=88, cost_micro_usd=215),
)


EXAMPLE_JUDGMENT_PENDING = replace(
    EXAMPLE_DRAFT_READY,
    details=replace(
        EXAMPLE_DRAFT_READY.details,
        step_latencies=StepLatencies(total_ms=9990, analysis_ms=176, llm_ms=9802),
    ),
    is_judgment_pending=True,
)

EXAMPLE_JUDGMENT_FAIL = DraftJudgmentResult(
    verdict=JudgeStatus.FAIL,
    reason_codes=(ReasonCode("judge_rejected"),),
    evaluation=replace(
        EXAMPLE_JUDGMENT_PASS.evaluation,
        verdict=JudgeStatus.FAIL,
        initial_verdict=JudgeStatus.FLAG,
        scores=JudgeScores(
            factual_grounding=0.55,
            intent_alignment=0.9,
            completeness=0.8,
            consistency=0.9,
            policy_compliance=0.9,
        ),
        can_pass_critical_gates=False,
        execution_duration_ms=1310,
        final_decision=FinalDecision.JUDGE_REJECTED,
        issues=("The second sentence is not supported by the cited source.",),
        unsupported_claims=("The review ends within two days.",),
    ),
    staff_note=(
        "Judge flagged this draft for staff review before sending. "
        "Issues: The second sentence is not supported by the cited source."
    ),
    llm_usage=LlmUsage(input_token_count=1240, output_token_count=120, cost_micro_usd=222),
)


@dataclass(slots=True)
class FakePipeline:
    """A pipeline that answers fixed results and keeps every request it received."""

    analysis: Analysis = EXAMPLE_ANALYSIS
    outcome: DraftOutcome = EXAMPLE_DRAFT_READY
    judgment: DraftJudgmentResult = EXAMPLE_JUDGMENT_PASS
    requests: list[tuple[SuggestionInput, LoadedRelease]] = field(
        default_factory=list[tuple[SuggestionInput, LoadedRelease]]
    )
    judgment_requests: list[tuple[DraftJudgmentInput, LoadedRelease]] = field(
        default_factory=list[tuple[DraftJudgmentInput, LoadedRelease]]
    )

    async def analyze(self, request: SuggestionInput, release: LoadedRelease) -> Analysis:
        """Keep the request and return the fixed analysis.

        Args:
            request: The validated request.
            release: The loaded release.
        """
        self.requests.append((request, release))
        return self.analysis

    async def draft(self, request: SuggestionInput, release: LoadedRelease) -> DraftOutcome:
        """Keep the request and return the fixed outcome.

        Args:
            request: The validated request.
            release: The loaded release.
        """
        self.requests.append((request, release))
        return self.outcome

    async def judge_draft(
        self, request: DraftJudgmentInput, release: LoadedRelease
    ) -> DraftJudgmentResult:
        """Keep the request and return the fixed verdict.

        Args:
            request: The validated request.
            release: The loaded release.
        """
        self.judgment_requests.append((request, release))
        return self.judgment


class FailingPipeline:
    """A pipeline that fails unexpectedly, as a defect would."""

    async def analyze(self, request: SuggestionInput, release: LoadedRelease) -> Analysis:
        """Raise the failure.

        Args:
            request: The validated request.
            release: The loaded release.

        Raises:
            RuntimeError: Always.
        """
        del request, release
        message = "pipeline failed"
        raise RuntimeError(message)

    async def draft(self, request: SuggestionInput, release: LoadedRelease) -> DraftOutcome:
        """Raise the failure.

        Args:
            request: The validated request.
            release: The loaded release.

        Raises:
            RuntimeError: Always.
        """
        del request, release
        message = "pipeline failed"
        raise RuntimeError(message)

    async def judge_draft(
        self, request: DraftJudgmentInput, release: LoadedRelease
    ) -> DraftJudgmentResult:
        """Raise the failure.

        Args:
            request: The validated request.
            release: The loaded release.

        Raises:
            RuntimeError: Always.
        """
        del request, release
        message = "pipeline failed"
        raise RuntimeError(message)


@dataclass(slots=True)
class RefusingJudgmentPipeline(FakePipeline):
    """A pipeline whose judgments fail with one error, such as a judge that is unavailable."""

    judgment_error: Exception = field(default_factory=JudgeUnavailableError)

    async def judge_draft(
        self, request: DraftJudgmentInput, release: LoadedRelease
    ) -> DraftJudgmentResult:
        """Keep the request and raise the error.

        Args:
            request: The validated request.
            release: The loaded release.

        Raises:
            Exception: The chosen error.
        """
        self.judgment_requests.append((request, release))
        raise self.judgment_error
