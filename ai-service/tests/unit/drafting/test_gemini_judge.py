"""Unit tests for `GeminiJudgeClient` structured output validation and error handling."""

import json
from http import HTTPStatus

import httpx
import pytest

from app.drafting import (
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeStatus,
    OrderFact,
    PolicySource,
)
from app.drafting.adapters.gemini_judge import GeminiJudgeClient
from app.platform.egress import create_egress_client, packaged_egress_allow_list
from tests.unit.drafting.fakes import OPTIONS, ScriptedNetwork, error_response, gemini_response
from tests.unit.platform.fakes import FakeClock

_JUDGE_REQUEST = JudgeRequest(
    message="Where is my refund for [ORDER_ID_1]?",
    intent="track_refund",
    draft_text="Your refund is processing.",
    cited_source_ids=("S1",),
    is_clarification=False,
    policy_sources=(
        PolicySource(
            source_id="S1",
            document_id="DOC-1",
            version="1.0",
            title="Refunds",
            snippet="Refunds take 5 business days.",
        ),
    ),
    order_facts=(OrderFact(source_id="S2", field="refund_status", value="processing"),),
    requires_authority=False,
)


def _client(network: ScriptedNetwork) -> GeminiJudgeClient:
    http = create_egress_client(packaged_egress_allow_list().llm_hosts, network)
    return GeminiJudgeClient(http, OPTIONS, "Judge instructions.", FakeClock())


def test_evaluate_returns_validated_verdict_and_isolates_data() -> None:
    payload = json.dumps(
        {
            "status": "FLAG",
            "insufficiency_type": None,
            "scores": {
                "factual_grounding": 0.9,
                "intent_alignment": 0.95,
                "completeness": 0.75,
                "consistency": 1.0,
                "policy_compliance": 1.0,
            },
            "critical_policy_violation": False,
            "issues": ["Missing timeline detail"],
            "unsupported_claims": [],
        }
    )
    network = ScriptedNetwork([gemini_response(payload)])
    verdict = _client(network).evaluate(_JUDGE_REQUEST, timeout_seconds=2.5)

    assert verdict.status is JudgeStatus.FLAG
    assert verdict.scores.factual_grounding == pytest.approx(0.9)
    assert verdict.issues == ("Missing timeline detail",)
    assert verdict.usage is not None
    sent = json.loads(network.requests[0].content)
    assert sent["systemInstruction"]["parts"][0]["text"] == "Judge instructions."
    user_data = json.loads(sent["contents"][0]["parts"][0]["text"])
    assert user_data["message"] == _JUDGE_REQUEST.message
    assert user_data["draft"]["text"] == _JUDGE_REQUEST.draft_text


@pytest.mark.parametrize(
    "bad_output",
    [
        "{not-json",
        json.dumps({"status": "UNKNOWN", "scores": {}, "critical_policy_violation": False}),
        json.dumps(
            {
                "status": "INSUFFICIENT",
                "insufficiency_type": None,
                "scores": {
                    "factual_grounding": 0.8,
                    "intent_alignment": 0.8,
                    "completeness": 0.8,
                    "consistency": 0.8,
                    "policy_compliance": 0.8,
                },
                "critical_policy_violation": False,
                "issues": [],
                "unsupported_claims": [],
            }
        ),
    ],
)
def test_evaluate_rejects_malformed_or_invalid_structured_output(bad_output: str) -> None:
    network = ScriptedNetwork([gemini_response(bad_output)])
    with pytest.raises(JudgeCallError) as exc:
        _client(network).evaluate(_JUDGE_REQUEST, timeout_seconds=2.5)
    assert exc.value.failure is JudgeFailure.INVALID_OUTPUT


def test_evaluate_maps_timeout_and_provider_errors_to_unavailable() -> None:
    errors = (httpx.ReadTimeout("timed out"), error_response(HTTPStatus.SERVICE_UNAVAILABLE))
    for scripted in errors:
        network = ScriptedNetwork([scripted])
        with pytest.raises(JudgeCallError) as exc:
            _client(network).evaluate(_JUDGE_REQUEST, timeout_seconds=2.5)
        assert exc.value.failure is JudgeFailure.UNAVAILABLE


def test_evaluate_rejects_non_positive_timeout_as_budget_exceeded() -> None:
    network = ScriptedNetwork([])
    with pytest.raises(JudgeCallError) as exc:
        _client(network).evaluate(_JUDGE_REQUEST, timeout_seconds=0.0)
    assert exc.value.failure is JudgeFailure.BUDGET_EXCEEDED


def test_evaluate_parses_insufficient_with_type() -> None:
    payload = json.dumps(
        {
            "status": "INSUFFICIENT",
            "insufficiency_type": "missing_source_evidence",
            "scores": {
                "factual_grounding": 0.8,
                "intent_alignment": 0.8,
                "completeness": 0.3,
                "consistency": 0.9,
                "policy_compliance": 1.0,
            },
            "critical_policy_violation": False,
            "issues": ["No return window in KB"],
            "unsupported_claims": [],
        }
    )
    network = ScriptedNetwork([gemini_response(payload)])
    verdict = _client(network).evaluate(_JUDGE_REQUEST, timeout_seconds=2.5)
    assert verdict.status is JudgeStatus.INSUFFICIENT
    assert verdict.insufficiency_type is InsufficiencyType.MISSING_SOURCE_EVIDENCE
