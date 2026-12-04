"""The deferred judgment of a draft, `createDraftJudgment` (ADR-0045).

The judgment rebuilds the sources of the draft as `createDraft` does, maps each citation back to
its source, calls the judge once within its own timeout, and applies the critical gates. It
never regenerates, and a technical failure of the judge is an error, never a verdict.
"""

import dataclasses

import pytest

from app.drafting import (
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeStatus,
    JudgeVerdict,
)
from app.platform import EventName, SpanName
from app.suggestions.api.responses import draft_judgment_body
from app.suggestions.application.release_pipeline import ReleasePipeline
from app.suggestions.domain import (
    Draft,
    DraftJudgmentInput,
    DraftJudgmentResult,
    DraftSegment,
    JudgeUnavailableError,
    KbDocumentCitation,
    LlmUsage,
    OrderContextCitation,
    OrderFacts,
    OrderFieldName,
    ReasonCode,
    UnmatchedCitationError,
)
from app.suggestions.domain.trace import FinalDecision
from tests.unit.platform.fakes import RecordingEventRecorder, RecordingStepTracer
from tests.unit.release.fakes import EXAMPLE_RELEASE
from tests.unit.suggestions.judge_fakes import (
    AS_OF,
    DOC,
    REFUND_INTENT,
    TRACK_ORDER,
    ScriptedJudge,
    ScriptedWriter,
    SteppingClock,
    judged_pipeline,
    judged_ports,
    judged_values,
    verdict,
)

pytestmark = pytest.mark.anyio

SNIPPET = "Orders ship in 2 days."
GREETING = DraftSegment(
    segment_id="segment-1", paragraph_index=0, text="Hello there.", citation_ids=()
)
POLICY = DraftSegment(
    segment_id="segment-2", paragraph_index=1, text="Orders ship in 2 days.", citation_ids=("S1",)
)
POLICY_CITATION = KbDocumentCitation(
    citation_id="S1", document_id=DOC.document_id, version=DOC.version, snippet=SNIPPET
)
DRAFT = Draft(segments=(GREETING, POLICY), citations=(POLICY_CITATION,))
JUDGMENT = DraftJudgmentInput(
    release_id=EXAMPLE_RELEASE.versions.release_id,
    message="Where is my order?",
    as_of=AS_OF,
    intent=TRACK_ORDER,
    is_authority_required=False,
    is_clarification=False,
    draft=DRAFT,
)
SHIPPED = OrderFacts(order_status="shipped")
STATUS_SEGMENT = DraftSegment(
    segment_id="segment-3", paragraph_index=1, text="Your order is shipped.", citation_ids=("S2",)
)
STATUS_CITATION = OrderContextCitation(citation_id="S2", field=OrderFieldName("order_status"))
DEFERRED_TIMEOUT_SECONDS = 8.0
# The judge usage of `verdict`, 10 input and 5 output tokens, at the test prices.
JUDGE_USAGE = LlmUsage(input_token_count=10, output_token_count=5, cost_micro_usd=1)
PASSING_BPS = 1_000


async def judged(
    judge_verdict: JudgeVerdict | Exception,
    request: DraftJudgmentInput = JUDGMENT,
    *,
    events: RecordingEventRecorder | None = None,
    tracer: RecordingStepTracer | None = None,
) -> tuple[ScriptedJudge, DraftJudgmentResult]:
    judge = ScriptedJudge([judge_verdict])
    pipeline = judged_pipeline(ScriptedWriter([]), judge, events=events, tracer=tracer)
    return judge, await pipeline.judge_draft(request, EXAMPLE_RELEASE)


async def test_a_passing_draft_gets_no_reason_code_and_no_note() -> None:
    _, result = await judged(verdict(JudgeStatus.PASS, issues=("Fine.",)))

    assert (result.verdict, result.reason_codes, result.staff_note) == (JudgeStatus.PASS, (), None)
    assert result.llm_usage == JUDGE_USAGE
    assert result.evaluation.final_decision is FinalDecision.DRAFT_READY


@pytest.mark.parametrize(
    ("judge_verdict", "reason_code", "decision"),
    [
        (verdict(JudgeStatus.FLAG), "judge_flagged", FinalDecision.DRAFT_READY),
        (verdict(JudgeStatus.FAIL), "judge_rejected", FinalDecision.JUDGE_REJECTED),
        (
            verdict(
                JudgeStatus.INSUFFICIENT,
                insufficiency_type=InsufficiencyType.MISSING_SOURCE_EVIDENCE,
            ),
            "missing_information",
            FinalDecision.ABSTAINED,
        ),
    ],
)
async def test_a_verdict_other_than_pass_adds_its_one_reason_code(
    judge_verdict: JudgeVerdict, reason_code: str, decision: FinalDecision
) -> None:
    _, result = await judged(judge_verdict)

    assert result.reason_codes == (ReasonCode(reason_code),)
    assert result.evaluation.final_decision is decision


async def test_the_critical_gates_turn_a_pass_with_weak_grounding_into_a_fail() -> None:
    _, result = await judged(verdict(JudgeStatus.PASS, grounding=0.4))

    assert result.verdict is JudgeStatus.FAIL
    assert result.evaluation.initial_verdict is JudgeStatus.PASS
    assert result.evaluation.has_critical_gate_override


async def test_a_flag_with_an_issue_gets_a_staff_note_that_names_it() -> None:
    _, result = await judged(verdict(JudgeStatus.FLAG, issues=("Check the carrier cutoff.",)))

    assert result.staff_note == (
        "Judge flagged this draft for staff review before sending. "
        "Issues: Check the carrier cutoff."
    )


async def test_a_note_with_a_placeholder_that_the_message_lacks_is_left_out() -> None:
    _, result = await judged(verdict(JudgeStatus.FLAG, issues=("Ask [NAME_9] again.",)))

    assert result.verdict is JudgeStatus.FLAG
    assert result.staff_note is None


async def test_a_verdict_without_an_issue_gets_no_staff_note() -> None:
    _, result = await judged(verdict(JudgeStatus.FAIL))

    assert result.staff_note is None


async def test_the_judge_reads_the_draft_with_its_citation_markers_and_its_sources() -> None:
    judge, _ = await judged(verdict(JudgeStatus.PASS))

    (request,) = judge.requests
    assert request.draft_text == "Hello there.\n\nOrders ship in 2 days. [S1]"
    assert request.cited_source_ids == ("S1",)
    assert [source.snippet for source in request.policy_sources] == [SNIPPET]
    assert (request.intent, request.requires_authority) == (TRACK_ORDER, False)


async def test_the_judge_gets_the_deferred_timeout() -> None:
    judge, _ = await judged(verdict(JudgeStatus.PASS))

    assert judge.timeouts_seconds == [DEFERRED_TIMEOUT_SECONDS]


async def test_a_deferred_judge_of_its_own_judges_instead_of_the_inline_judge() -> None:
    # `serve` wires the Gemini judge without the retries of the inline judge, called once.
    inline = ScriptedJudge([])
    deferred = ScriptedJudge([verdict(JudgeStatus.PASS)])
    ports = dataclasses.replace(judged_ports(ScriptedWriter([]), inline), deferred_judge=deferred)
    pipeline = ReleasePipeline(
        ports,
        judged_values(),
        RecordingEventRecorder(),
        SteppingClock(),
        tracer=RecordingStepTracer(),
    )

    await pipeline.judge_draft(JUDGMENT, EXAMPLE_RELEASE)

    assert inline.requests == []
    assert deferred.timeouts_seconds == [DEFERRED_TIMEOUT_SECONDS]


async def test_the_flags_of_the_request_reach_the_judge() -> None:
    request = dataclasses.replace(JUDGMENT, is_authority_required=True, is_clarification=True)

    judge, _ = await judged(verdict(JudgeStatus.PASS), request)

    assert (judge.requests[0].requires_authority, judge.requests[0].is_clarification) == (
        True,
        True,
    )


async def test_an_order_context_citation_maps_to_the_order_fact_of_its_field() -> None:
    draft = Draft(
        segments=(GREETING, POLICY, STATUS_SEGMENT),
        citations=(POLICY_CITATION, STATUS_CITATION),
    )
    request = dataclasses.replace(JUDGMENT, draft=draft, order_facts=SHIPPED)

    judge, _ = await judged(verdict(JudgeStatus.PASS), request)

    (judge_request,) = judge.requests
    assert judge_request.draft_text == (
        "Hello there.\n\nOrders ship in 2 days. [S1] Your order is shipped. [S2]"
    )
    assert [(fact.field, fact.value) for fact in judge_request.order_facts] == [
        ("order_status", "shipped")
    ]


async def test_a_draft_whose_intent_staff_chose_is_judged_with_the_staff_ranking() -> None:
    request = dataclasses.replace(JUDGMENT, intent=REFUND_INTENT)

    judge, _ = await judged(verdict(JudgeStatus.PASS), request)

    assert judge.requests[0].intent == REFUND_INTENT


@pytest.mark.parametrize(
    "draft",
    [
        Draft(
            segments=(POLICY,),
            citations=(dataclasses.replace(POLICY_CITATION, snippet="Another passage."),),
        ),
        Draft(
            segments=(POLICY,),
            citations=(dataclasses.replace(POLICY_CITATION, version="9.0"),),
        ),
        Draft(segments=(STATUS_SEGMENT,), citations=(STATUS_CITATION,)),
        Draft(segments=(POLICY,), citations=()),
    ],
    ids=["other-snippet", "other-version", "order-field-without-context", "unknown-citation"],
)
async def test_a_citation_that_matches_no_source_is_refused_without_a_judge_call(
    draft: Draft,
) -> None:
    judge = ScriptedJudge([])
    pipeline = judged_pipeline(ScriptedWriter([]), judge)

    with pytest.raises(UnmatchedCitationError):
        await pipeline.judge_draft(dataclasses.replace(JUDGMENT, draft=draft), EXAMPLE_RELEASE)

    assert judge.requests == []


@pytest.mark.parametrize(
    "failure",
    [JudgeFailure.UNAVAILABLE, JudgeFailure.INVALID_OUTPUT, JudgeFailure.BUDGET_EXCEEDED],
)
async def test_a_technical_judge_failure_is_an_error_recorded_once_with_its_reason(
    failure: JudgeFailure,
) -> None:
    events = RecordingEventRecorder()
    judge = ScriptedJudge([JudgeCallError(failure)])
    pipeline = judged_pipeline(ScriptedWriter([]), judge, events=events)

    with pytest.raises(JudgeUnavailableError):
        await pipeline.judge_draft(JUDGMENT, EXAMPLE_RELEASE)

    (failed,) = events.of(EventName.DRAFT_JUDGMENT_FAILED)
    assert failed.attributes["reason_code"] == failure.value
    assert EventName.DRAFT_JUDGMENT_COMPLETED not in events.names()


async def test_a_judgment_records_one_event_with_the_verdict_and_its_scores() -> None:
    events = RecordingEventRecorder()

    await judged(verdict(JudgeStatus.PASS), events=events)

    (completed,) = events.of(EventName.DRAFT_JUDGMENT_COMPLETED)
    assert completed.attributes["judge_status"] == "PASS"
    assert completed.attributes["factual_grounding_bps"] == PASSING_BPS
    assert EventName.DRAFT_JUDGED not in events.names()
    assert EventName.ANALYSIS_COMPLETED not in events.names()


async def test_a_judgment_runs_the_judge_in_its_span_with_the_verdict() -> None:
    tracer = RecordingStepTracer()

    await judged(verdict(JudgeStatus.FLAG), tracer=tracer)

    (span,) = tracer.of(SpanName.JUDGE_DRAFT)
    assert span.outcome == "FLAG"


async def test_personal_data_left_in_the_message_is_masked_before_the_judge_call() -> None:
    request = dataclasses.replace(JUDGMENT, message="Where is my order? Mail me at a@example.com")

    judge, _ = await judged(verdict(JudgeStatus.PASS), request)

    assert "a@example.com" not in judge.requests[0].message


async def test_the_body_of_a_judgment_follows_the_contract() -> None:
    _, result = await judged(verdict(JudgeStatus.FAIL, issues=("Unsupported claim.",)))

    body = draft_judgment_body(result).model_dump(mode="json", exclude_unset=True)

    assert (body["verdict"], body["reason_codes"]) == ("fail", ["judge_rejected"])
    assert body["evaluation"]["final_decision"] == "judge_rejected"
    assert body["staff_note"].endswith("Issues: Unsupported claim.")
