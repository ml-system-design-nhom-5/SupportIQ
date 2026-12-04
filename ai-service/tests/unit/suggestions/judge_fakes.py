"""Fakes of the runtime judge tests: a scripted writer and judge, a clock, and the pipeline."""

import dataclasses
from datetime import UTC, datetime
from types import MappingProxyType

from app.drafting import (
    DraftReply,
    DraftRequest,
    DraftWriter,
    InsufficiencyType,
    JudgeRequest,
    JudgeScores,
    JudgeStatus,
    JudgeVerdict,
    TokenPrices,
    TokenUsage,
    WrittenDraft,
)
from app.intent import IntentDistribution
from app.retrieval import DocumentMatch
from app.suggestions.application.release_pipeline import (
    PipelinePorts,
    PipelineValues,
    ReleasePipeline,
)
from app.suggestions.domain import (
    AuthorityCategory,
    DocumentIntents,
    IntentName,
    RoutingConfiguration,
    SensitiveTerm,
    SuggestionInput,
)
from tests.unit.intent.fakes import distribution
from tests.unit.platform.fakes import RecordingEventRecorder, RecordingStepTracer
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
TWO_CALLS = 2
TOTAL_REGEN_INPUT_TOKENS = 60
TOTAL_FAILED_JUDGE_INPUT_TOKENS = 25


class FakeClassifier:
    def __init__(self, dist: IntentDistribution) -> None:
        self._dist = dist

    def classify(self, message: str) -> IntentDistribution:
        del message
        return self._dist


class FakeSearch:
    def search(self, message: str) -> tuple[DocumentMatch, ...]:
        del message
        return (DocumentMatch(document=DOC, score=0.9, snippets=("Orders ship in 2 days.",)),)


class ScriptedWriter:
    def __init__(self, replies: list[DraftReply]) -> None:
        self._replies = list(replies)
        self.requests: list[DraftRequest] = []

    def write(self, request: DraftRequest) -> DraftReply:
        self.requests.append(request)
        return self._replies.pop(0)


class ScriptedJudge:
    def __init__(self, outcomes: list[JudgeVerdict | Exception]) -> None:
        self._outcomes = list(outcomes)
        self.requests: list[JudgeRequest] = []
        self.timeouts_seconds: list[float] = []

    @property
    def model_name(self) -> str:
        return "gemini-fake-judge"

    def evaluate(self, request: JudgeRequest, timeout_seconds: float) -> JudgeVerdict:
        self.requests.append(request)
        self.timeouts_seconds.append(timeout_seconds)
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class SteppingClock:
    def __init__(self, step: float = 0.1) -> None:
        self._now = 0.0
        self._step = step

    def __call__(self) -> float:
        self._now += self._step
        return self._now


def verdict(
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


def judged_ports(
    writer: DraftWriter, judge: ScriptedJudge, dist: IntentDistribution | None = None
) -> PipelinePorts:
    return PipelinePorts(
        classifier=FakeClassifier(dist or distribution((TRACK_ORDER, 0.9), (REFUND_INTENT, 0.05))),
        search=FakeSearch(),
        writer=writer,
        count_tokens=lambda text: len(text.split()),
        judge=judge,
    )


def judged_values(*, is_judge_deferral_enabled: bool = False) -> PipelineValues:
    return PipelineValues(
        routing=ROUTING,
        mapping=MAPPING,
        top_k_documents=3,
        token_budget_tokens=1_500,
        uncited_segment_max_chars=120,
        prices=PRICES,
        is_judge_deferral_enabled=is_judge_deferral_enabled,
    )


def judged_pipeline(
    writer: DraftWriter,
    judge: ScriptedJudge,
    *,
    dist: IntentDistribution | None = None,
    clock: SteppingClock | None = None,
    events: RecordingEventRecorder | None = None,
    tracer: RecordingStepTracer | None = None,
    is_judge_deferral_enabled: bool = False,
) -> ReleasePipeline:
    return ReleasePipeline(
        judged_ports(writer, judge, dist),
        judged_values(is_judge_deferral_enabled=is_judge_deferral_enabled),
        events or RecordingEventRecorder(),
        clock or SteppingClock(),
        tracer=tracer or RecordingStepTracer(),
    )


def suggestion_input(message: str = "Where is my order?") -> SuggestionInput:
    return SuggestionInput(message=message, as_of=AS_OF)


def written_reply(
    text: str = "Orders ship in 2 days [S1].", *, is_clarification: bool = False
) -> WrittenDraft:
    return WrittenDraft(
        text=text,
        cited_source_ids=("S1",),
        is_clarification=is_clarification,
        usage=TokenUsage(20, 10),
    )
