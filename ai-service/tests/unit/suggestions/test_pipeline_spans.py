"""Each step of the pipeline runs in a span of its own, with counts and outcomes only (LOG-20).

The tracer is a fake that keeps every step span in the order it opened, with its depth, so a
test sees which steps ran, which failed, and what each one recorded (LOG-21, LOG-22).
"""

import pytest

from app.drafting import (
    DraftReply,
    DraftRequest,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeStatus,
    JudgeVerdict,
    LlmCallError,
    LlmFailure,
    TokenUsage,
    cost_micro_usd,
)
from app.platform import EventName, SpanCount, SpanName
from app.suggestions.domain import NoDraft
from tests.unit.platform.fakes import RecordedStep, RecordingEventRecorder, RecordingStepTracer
from tests.unit.release.fakes import EXAMPLE_RELEASE
from tests.unit.suggestions.judge_fakes import (
    PRICES,
    ScriptedJudge,
    ScriptedWriter,
    SteppingClock,
    judged_pipeline,
    suggestion_input,
    verdict,
    written_reply,
)

ANALYSIS_STEPS = (
    SpanName.CLASSIFY_INTENT,
    SpanName.RETRIEVE_DOCUMENTS,
    SpanName.FILTER_VALID_DOCUMENTS,
    SpanName.RERANK_DOCUMENTS,
    SpanName.ROUTE_TICKET,
)
DRAFT_STEPS = (
    SpanName.MASK_PERSONAL_DATA,
    SpanName.GENERATE_DRAFT,
    SpanName.CHECK_PLACEHOLDERS,
    SpanName.CHECK_GROUNDING,
    SpanName.MASK_PERSONAL_DATA,
    SpanName.JUDGE_DRAFT,
)
WRITER_USAGE = TokenUsage(20, 10)
BUDGET_EXCEEDED = "budget_exceeded"
# Longer than the budget of the LLM step of the builder, 10 seconds.
BUDGET_SECONDS = 20.0


class FailingWriter:
    """An LLM step that fails at the provider after it counted some tokens."""

    def write(self, request: DraftRequest) -> DraftReply:
        del request
        raise LlmCallError(LlmFailure.UNAVAILABLE, TokenUsage(7, 0))


def only(tracer: RecordingStepTracer, name: SpanName) -> RecordedStep:
    (step,) = tracer.of(name)
    return step


@pytest.mark.anyio
async def test_an_analysis_has_the_five_steps_of_analysis_with_counts_and_its_routing() -> None:
    tracer = RecordingStepTracer()
    pipeline = judged_pipeline(ScriptedWriter([]), ScriptedJudge([]), tracer=tracer)

    analysis = await pipeline.analyze(suggestion_input(), EXAMPLE_RELEASE)

    assert tracer.names() == ANALYSIS_STEPS
    assert {step.depth for step in tracer.steps} == {0}
    assert only(tracer, SpanName.RETRIEVE_DOCUMENTS).counts == {SpanCount.CANDIDATE_COUNT: 1}
    assert only(tracer, SpanName.RERANK_DOCUMENTS).counts == {
        SpanCount.DOCUMENT_COUNT: len(analysis.documents)
    }
    route = only(tracer, SpanName.ROUTE_TICKET)
    assert (route.outcome, route.reason_codes) == (
        analysis.routing.recommendation.value,
        analysis.routing.reason_codes,
    )


@pytest.mark.anyio
async def test_a_judged_draft_has_every_step_with_its_usage_counts_and_verdict() -> None:
    tracer = RecordingStepTracer()
    writer, judge = ScriptedWriter([written_reply()]), ScriptedJudge([verdict(JudgeStatus.PASS)])

    await judged_pipeline(writer, judge, tracer=tracer).draft(suggestion_input(), EXAMPLE_RELEASE)

    assert tracer.names() == ANALYSIS_STEPS + DRAFT_STEPS
    generate = only(tracer, SpanName.GENERATE_DRAFT)
    assert (generate.outcome, generate.is_failed) == ("written", False)
    assert generate.llm_usage == (20, 10, cost_micro_usd(WRITER_USAGE, PRICES))
    assert only(tracer, SpanName.CHECK_PLACEHOLDERS).outcome == "passed"
    grounding = only(tracer, SpanName.CHECK_GROUNDING)
    assert grounding.counts == {SpanCount.SEGMENT_COUNT: 1, SpanCount.CITATION_COUNT: 1}
    assert only(tracer, SpanName.JUDGE_DRAFT).outcome == JudgeStatus.PASS.value
    assert [step.counts for step in tracer.of(SpanName.MASK_PERSONAL_DATA)] == [
        {SpanCount.MASK_COUNT: 0},
        {SpanCount.MASK_COUNT: 0},
    ]


@pytest.mark.anyio
async def test_a_failed_llm_call_fails_its_step_with_its_reason_code_and_ends_the_steps() -> None:
    tracer = RecordingStepTracer()
    pipeline = judged_pipeline(FailingWriter(), ScriptedJudge([]), tracer=tracer)

    await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert tracer.names()[-1] is SpanName.GENERATE_DRAFT
    generate = only(tracer, SpanName.GENERATE_DRAFT)
    assert (generate.is_failed, generate.reason_codes) == (True, ("llm_unavailable",))
    assert generate.llm_usage == (7, 0, cost_micro_usd(TokenUsage(7, 0), PRICES))


@pytest.mark.parametrize(
    ("text", "failed_step", "reason_code"),
    [
        (
            "Your order [ORDER_ID_9] ships soon [S1].",
            SpanName.CHECK_PLACEHOLDERS,
            "llm_invalid_output",
        ),
        ("You get a refund in 5 days.", SpanName.CHECK_GROUNDING, "grounding_failed"),
    ],
)
@pytest.mark.anyio
async def test_a_failed_check_fails_its_own_step_and_no_later_step_runs(
    text: str, failed_step: SpanName, reason_code: str
) -> None:
    tracer = RecordingStepTracer()
    writer = ScriptedWriter([written_reply(text)])

    await judged_pipeline(writer, ScriptedJudge([]), tracer=tracer).draft(
        suggestion_input(), EXAMPLE_RELEASE
    )

    assert tracer.names()[-1] is failed_step
    step = only(tracer, failed_step)
    assert (step.is_failed, step.reason_codes) == (True, (reason_code,))


@pytest.mark.anyio
async def test_a_regeneration_holds_the_steps_of_its_second_draft() -> None:
    tracer = RecordingStepTracer()
    writer = ScriptedWriter([written_reply(), written_reply()])
    judge = ScriptedJudge(
        [verdict(JudgeStatus.FAIL, grounding=0.2, issues=("x",)), verdict(JudgeStatus.PASS)]
    )

    await judged_pipeline(writer, judge, tracer=tracer).draft(suggestion_input(), EXAMPLE_RELEASE)

    regeneration = tracer.names().index(SpanName.REGENERATE_DRAFT)
    assert tracer.steps[regeneration].depth == 0
    nested = tracer.steps[regeneration + 1 :]
    assert {step.depth for step in nested} == {1}
    assert SpanName.GENERATE_DRAFT in {step.name for step in nested}
    assert [step.outcome for step in tracer.of(SpanName.JUDGE_DRAFT)] == [
        JudgeStatus.FAIL.value,
        JudgeStatus.PASS.value,
    ]


@pytest.mark.anyio
async def test_the_judge_step_names_the_verdict_after_its_critical_gates_as_the_event_does() -> (
    None
):
    tracer, events = RecordingStepTracer(), RecordingEventRecorder()
    writer = ScriptedWriter([written_reply(), written_reply()])
    # The judge passes the draft, but its grounding is below the critical gate, so it fails.
    judge = ScriptedJudge(
        [verdict(JudgeStatus.PASS, grounding=0.2, issues=("x",)), verdict(JudgeStatus.PASS)]
    )

    await judged_pipeline(writer, judge, tracer=tracer, events=events).draft(
        suggestion_input(), EXAMPLE_RELEASE
    )

    judged = [str(event.attributes["judge_status"]) for event in events.of(EventName.DRAFT_JUDGED)]
    assert [step.outcome for step in tracer.of(SpanName.JUDGE_DRAFT)] == judged
    assert judged == [JudgeStatus.FAIL.value, JudgeStatus.PASS.value]


class AdvancingClock(SteppingClock):
    """A stepping clock that a slow judge can move far forward."""

    def advance(self, seconds: float) -> None:
        self._now += seconds


class SlowJudge(ScriptedJudge):
    """A judge that answers after the whole budget of the LLM step has passed."""

    def __init__(self, clock: AdvancingClock) -> None:
        super().__init__([verdict(JudgeStatus.PASS)])
        self._clock = clock

    def evaluate(self, request: JudgeRequest, timeout_seconds: float) -> JudgeVerdict:
        self._clock.advance(BUDGET_SECONDS)
        return super().evaluate(request, timeout_seconds)


@pytest.mark.anyio
async def test_a_budget_spent_by_the_judge_call_fails_its_step_as_the_outcome_does() -> None:
    tracer, events, clock = RecordingStepTracer(), RecordingEventRecorder(), AdvancingClock()
    pipeline = judged_pipeline(
        ScriptedWriter([written_reply()]),
        SlowJudge(clock),
        tracer=tracer,
        events=events,
        clock=clock,
    )

    outcome = await pipeline.draft(suggestion_input(), EXAMPLE_RELEASE)

    assert isinstance(outcome, NoDraft)
    assert outcome.details.reason_codes == (BUDGET_EXCEEDED,)
    (failed,) = events.of(EventName.DRAFT_JUDGE_FAILED)
    assert failed.attributes["reason_code"] == BUDGET_EXCEEDED
    judged = only(tracer, SpanName.JUDGE_DRAFT)
    assert (judged.is_failed, judged.reason_codes) == (True, (BUDGET_EXCEEDED,))


@pytest.mark.anyio
async def test_a_failed_judge_call_fails_its_step_with_its_reason_code() -> None:
    tracer = RecordingStepTracer()
    failure = JudgeCallError(JudgeFailure.UNAVAILABLE, TokenUsage(3, 0))
    writer, judge = ScriptedWriter([written_reply()]), ScriptedJudge([failure])

    await judged_pipeline(writer, judge, tracer=tracer).draft(suggestion_input(), EXAMPLE_RELEASE)

    judged = only(tracer, SpanName.JUDGE_DRAFT)
    assert (judged.is_failed, judged.reason_codes) == (True, ("llm_unavailable",))
