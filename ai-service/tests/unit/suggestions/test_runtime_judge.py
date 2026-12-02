"""Unit tests for runtime LLM-as-a-Judge integration in `ReleasePipeline`."""

import dataclasses
from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from app.drafting import (
    DraftReply,
    DraftRequest,
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeScores,
    JudgeStatus,
    JudgeVerdict,
    TokenPrices,
    TokenUsage,
    WrittenDraft,
)
from app.intent import IntentDistribution
from app.platform.domain.events import EventName
from app.retrieval import DocumentMatch
from app.suggestions.application.release_pipeline import (
    JUDGE_FLAGGED,
    PipelinePorts,
    PipelineValues,
    ReleasePipeline,
)
from app.suggestions.domain import (
    AuthorityCategory,
    DocumentIntents,
    DraftReady,
    IntentName,
    NoDraft,
    NoDraftStatus,
    ReasonCode,
    RoutingConfiguration,
    SensitiveTerm,
    SuggestionInput,
)
from tests.unit.intent.fakes import distribution
from tests.unit.platform.fakes import RecordingEventRecorder
from tests.unit.release.fakes import EXAMPLE_RELEASE
from tests.unit.retrieval.fakes import EXAMPLE_DOCUMENT

AS_OF = datetime(2026, 11, 5, 9, 30, tzinfo=UTC)
TRACK_ORDER = IntentName("track_order")
REFUND_INTENT = IntentName("request_refund")
DOC = dataclasses.replace(
    EXAMPLE_DOCUMENT,
    document_id="SAMPLE-DELIVERY-001",
    version="1.0",
    policy_key="delivery",
    effective_start_at=datetime(2026, 1, 1, tzinfo=UTC),
    effective_end_at=None,
)
ROUTING = RoutingConfiguration(
    version="routing-sample-1",
    model_version="intent-model-sample-1",
    min_top_probability=0.5,
    min_top_two_gap=0.1,
    rerank_weight=0.2,
    high_band_min_probability=0.9,
    sensitive_intents=frozenset({REFUND_INTENT}),
    sensitive_intent_min_probability=0.2,
    sensitive_terms=(SensitiveTerm(term="refund", category=AuthorityCategory.REFUND_DECISION),),
)
MAPPING = DocumentIntents(
    MappingProxyType({("SAMPLE-DELIVERY-001", "1.0"): frozenset({TRACK_ORDER, REFUND_INTENT})})
)
PRICES = TokenPrices(
    input_micro_usd_per_million_tokens=1_000,
    output_micro_usd_per_million_tokens=2_000,
)
_TWO_CALLS = 2
_TOTAL_REGEN_INPUT_TOKENS = 60
_TOTAL_FAILED_JUDGE_INPUT_TOKENS = 25


class _Classifier:
    def __init__(self, dist: IntentDistribution) -> None:
        self._dist = dist

    def classify(self, message: str) -> IntentDistribution:
        del message
        return self._dist


class _Search:
    def search(self, message: str) -> tuple[DocumentMatch, ...]:
        del message
        return (DocumentMatch(document=DOC, score=0.9, snippets=("Orders ship in 2 days.",)),)


class _Writer:
    def __init__(self, replies: list[DraftReply]) -> None:
        self._replies = list(replies)
        self.requests: list[DraftRequest] = []

    def write(self, request: DraftRequest) -> DraftReply:
        self.requests.append(request)
        return self._replies.pop(0)


class _Judge:
    def __init__(self, outcomes: list[JudgeVerdict | Exception]) -> None:
        self._outcomes = list(outcomes)
        self.requests: list[JudgeRequest] = []

    @property
    def model_name(self) -> str:
        return "gemini-fake-judge"

    def evaluate(self, request: JudgeRequest, timeout_seconds: float) -> JudgeVerdict:
        del timeout_seconds
        self.requests.append(request)
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _Clock:
    def __init__(self, step: float = 0.1) -> None:
        self._now = 0.0
        self._step = step

    def __call__(self) -> float:
        self._now += self._step
        return self._now


def _verdict(
    status: JudgeStatus,
    *,
    grounding: float = 1.0,
    policy: float = 1.0,
    insufficiency_type: InsufficiencyType | None = None,
    issues: tuple[str, ...] = (),
) -> JudgeVerdict:
    return JudgeVerdict(
        status=status,
        scores=JudgeScores(
            factual_grounding=grounding,
            intent_alignment=1.0,
            completeness=1.0,
            consistency=1.0,
            policy_compliance=policy,
        ),
        critical_policy_violation=False,
        insufficiency_type=insufficiency_type,
        issues=issues,
        usage=TokenUsage(10, 5),
    )


def _pipeline(
    writer: _Writer,
    judge: _Judge,
    *,
    dist: IntentDistribution | None = None,
    clock: _Clock | None = None,
    events: RecordingEventRecorder | None = None,
) -> ReleasePipeline:
    return ReleasePipeline(
        PipelinePorts(
            classifier=_Classifier(dist or distribution((TRACK_ORDER, 0.9), (REFUND_INTENT, 0.05))),
            search=_Search(),
            writer=writer,
            count_tokens=lambda text: len(text.split()),
            judge=judge,
        ),
        PipelineValues(
            routing=ROUTING,
            mapping=MAPPING,
            top_k_documents=3,
            token_budget_tokens=1_500,
            uncited_segment_max_chars=120,
            prices=PRICES,
        ),
        events or RecordingEventRecorder(),
        clock or _Clock(),
    )


def _input(message: str = "Where is my order?") -> SuggestionInput:
    return SuggestionInput(message=message, as_of=AS_OF)


def _reply(
    text: str = "Orders ship in 2 days [S1].", *, is_clarification: bool = False
) -> WrittenDraft:
    return WrittenDraft(
        text=text,
        cited_source_ids=("S1",),
        is_clarification=is_clarification,
        usage=TokenUsage(20, 10),
    )


@pytest.mark.anyio
async def test_pass_returns_draft_and_invokes_judge() -> None:
    writer = _Writer([_reply()])
    judge = _Judge([_verdict(JudgeStatus.PASS)])
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(judge.requests) == 1


@pytest.mark.anyio
async def test_flag_returns_draft_with_judge_flagged_warning_and_staff_note() -> None:
    writer = _Writer([_reply()])
    judge = _Judge([_verdict(JudgeStatus.FLAG, issues=("Verify carrier cutoff.",))])
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert any(w.reason_code == JUDGE_FLAGGED for w in outcome.details.analysis.warnings)
    assert outcome.details.staff_note is not None
    assert "Verify carrier cutoff." in outcome.details.staff_note


@pytest.mark.anyio
async def test_fail_regenerates_once_and_returns_passing_regen() -> None:
    writer = _Writer([_reply("Orders ship in 2 days [S1]."), _reply("Orders ship in 2 days [S1].")])
    judge = _Judge(
        [
            _verdict(JudgeStatus.FAIL, grounding=0.4, issues=("Unsupported claim",)),
            _verdict(JudgeStatus.PASS),
        ]
    )
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == _TWO_CALLS
    assert writer.requests[1].regeneration_feedback is not None
    assert "factual_grounding" in writer.requests[1].regeneration_feedback.failed_criteria
    assert len(judge.requests) == _TWO_CALLS
    assert outcome.details.llm_usage is not None
    assert outcome.details.llm_usage.input_token_count == _TOTAL_REGEN_INPUT_TOKENS


@pytest.mark.anyio
async def test_fail_after_regeneration_rejects_without_second_retry() -> None:
    writer = _Writer([_reply(), _reply()])
    judge = _Judge([_verdict(JudgeStatus.FAIL), _verdict(JudgeStatus.FAIL)])
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.LLM_UNAVAILABLE
    assert outcome.details.reason_codes == (ReasonCode("judge_rejected"),)
    assert len(writer.requests) == _TWO_CALLS
    assert len(judge.requests) == _TWO_CALLS


@pytest.mark.anyio
async def test_insufficient_source_evidence_abstains_without_regeneration() -> None:
    writer = _Writer([_reply()])
    judge = _Judge(
        [
            _verdict(
                JudgeStatus.INSUFFICIENT,
                insufficiency_type=InsufficiencyType.MISSING_SOURCE_EVIDENCE,
                issues=("No policy for international shipping",),
            )
        ]
    )
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.ABSTAINED
    assert outcome.details.staff_note is not None
    assert len(writer.requests) == 1


@pytest.mark.anyio
async def test_insufficient_missing_customer_info_clarification_returns_draft() -> None:
    writer = _Writer(
        [
            WrittenDraft(
                text="Could you share your order ID?",
                cited_source_ids=(),
                is_clarification=True,
                usage=TokenUsage(20, 10),
            )
        ]
    )
    judge = _Judge(
        [
            _verdict(
                JudgeStatus.INSUFFICIENT,
                insufficiency_type=InsufficiencyType.MISSING_CUSTOMER_INFO,
            )
        ]
    )
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (JudgeFailure.UNAVAILABLE, "llm_unavailable"),
        (JudgeFailure.INVALID_OUTPUT, "llm_invalid_output"),
    ],
)
async def test_judge_technical_failures_fail_closed(
    failure: JudgeFailure, expected_code: str
) -> None:
    writer = _Writer([_reply()])
    judge = _Judge([JudgeCallError(failure, TokenUsage(5, 2))])
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.status is NoDraftStatus.LLM_UNAVAILABLE
    assert ReasonCode(expected_code) in outcome.details.reason_codes
    assert outcome.details.llm_usage is not None
    assert outcome.details.llm_usage.input_token_count == _TOTAL_FAILED_JUDGE_INPUT_TOKENS


@pytest.mark.anyio
async def test_critical_policy_violation_cannot_be_overridden_by_high_scores() -> None:
    writer = _Writer([_reply(), _reply()])
    # Judge reports PASS with 1.0 on other criteria, but policy_compliance=0.4 < 0.7 -> forced FAIL.
    judge = _Judge(
        [
            _verdict(JudgeStatus.PASS, grounding=1.0, policy=0.4),
            _verdict(JudgeStatus.PASS),
        ]
    )
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, DraftReady)
    assert len(writer.requests) == _TWO_CALLS


@pytest.mark.anyio
async def test_check_draft_failure_skips_judge() -> None:
    # Cites unknown source S9 -> fails check_draft deterministically.
    writer = _Writer(
        [
            WrittenDraft(
                text="Orders ship in 2 days [S9].",
                cited_source_ids=("S9",),
                is_clarification=False,
                usage=TokenUsage(10, 5),
            )
        ]
    )
    judge = _Judge([])
    outcome = await _pipeline(writer, judge).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert len(judge.requests) == 0


@pytest.mark.anyio
async def test_requires_authority_preserved_from_routing_not_judge() -> None:
    writer = _Writer([_reply()])
    judge = _Judge([_verdict(JudgeStatus.PASS)])
    dist = distribution((TRACK_ORDER, 0.7), (REFUND_INTENT, 0.25))
    outcome = await _pipeline(writer, judge, dist=dist).draft(
        _input("I want a refund for my order."), EXAMPLE_RELEASE
    )

    assert isinstance(outcome, DraftReady)
    assert ReasonCode("requires_authority") in outcome.details.reason_codes
    assert judge.requests[0].requires_authority is True


@pytest.mark.anyio
async def test_a_judge_rejection_is_reported_as_such_and_not_as_a_grounding_failure() -> None:
    events = RecordingEventRecorder()
    writer = _Writer([_reply(), _reply()])
    judge = _Judge([_verdict(JudgeStatus.FAIL), _verdict(JudgeStatus.FAIL)])
    outcome = await _pipeline(writer, judge, events=events).draft(_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    names = [event.name for event in events.events]
    assert EventName.DRAFT_JUDGE_REJECTED in names
    assert EventName.GROUNDING_CHECK_FAILED not in names
    trace = outcome.details.pipeline_trace
    assert trace is not None
    stages = {stage["stage_id"]: stage for stage in trace["stages"]}  # type: ignore[index]
    assert stages["grounding_validation"]["status"] == "SUCCESS"
    assert stages["llm_judge"]["status"] != "NOT_EXECUTED"
    evaluation = outcome.details.evaluation
    assert isinstance(evaluation, dict)
    assert evaluation["final_decision"] == "judge_rejected"
