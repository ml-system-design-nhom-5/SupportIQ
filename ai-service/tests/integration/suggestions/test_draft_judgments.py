"""`createDraftJudgment` and the pending judgment of `createDraft` over HTTP (ADR-0045)."""

import json
from http import HTTPStatus
from pathlib import Path

import pytest

from app.platform import EventName
from app.suggestions import UnmatchedCitationError
from tests.contract.outcomes import VALID_DRAFT_JUDGMENT, VALID_SUGGESTION
from tests.integration.application import SERVICE_TOKEN_HEADERS, running_ai_service
from tests.unit.release.fakes import StaticReleaseSource
from tests.unit.suggestions.fakes import (
    EXAMPLE_JUDGMENT_FAIL,
    EXAMPLE_JUDGMENT_PENDING,
    FailingPipeline,
    FakePipeline,
    RefusingJudgmentPipeline,
)

pytestmark = pytest.mark.anyio

EXAMPLES = Path(__file__).parents[4] / "contracts/examples"
DRAFT_JUDGMENTS = "/v1/draft-judgments"
PROBLEM_TYPE_PREFIX = "urn:supportiq:problem:"


def example(name: str) -> dict[str, object]:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))["value"]


async def test_a_draft_with_a_pending_judgment_is_the_body_of_its_example() -> None:
    pipeline = FakePipeline(outcome=EXAMPLE_JUDGMENT_PENDING)
    async with running_ai_service(pipeline=pipeline) as service:
        response = await service.client.post(
            "/v1/drafts", json=VALID_SUGGESTION, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.OK
    assert response.json() == example("createDraft/judgment-pending.json")


@pytest.mark.parametrize(
    ("pipeline", "example_name"),
    [
        (FakePipeline(), "createDraftJudgment/pass.json"),
        (FakePipeline(judgment=EXAMPLE_JUDGMENT_FAIL), "createDraftJudgment/fail.json"),
    ],
)
async def test_a_judgment_is_the_body_of_the_pipeline_verdict(
    pipeline: FakePipeline, example_name: str
) -> None:
    async with running_ai_service(pipeline=pipeline) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.OK
    assert response.json() == example(example_name)


async def test_a_judgment_for_another_release_is_an_invalid_request() -> None:
    pipeline = FakePipeline()
    body = VALID_DRAFT_JUDGMENT | {"release_id": "release-other"}
    async with running_ai_service(pipeline=pipeline) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=body, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    expected = example("problems/release-mismatch.json")
    assert (response.json()["type"], response.json()["detail"]) == (
        expected["type"],
        expected["detail"],
    )
    assert pipeline.judgment_requests == []


async def test_a_citation_that_matches_no_source_is_an_invalid_request() -> None:
    pipeline = RefusingJudgmentPipeline(judgment_error=UnmatchedCitationError())
    async with running_ai_service(pipeline=pipeline) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert response.json()["type"] == PROBLEM_TYPE_PREFIX + "invalid-request"
    assert "This is sample text" not in response.text


async def test_a_judge_failure_is_not_ready_and_never_a_verdict() -> None:
    async with running_ai_service(pipeline=RefusingJudgmentPipeline()) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    expected = example("problems/judge-unavailable.json")
    assert (response.json()["type"], response.json()["detail"]) == (
        expected["type"],
        expected["detail"],
    )
    # The judgment step records the failure with its reason code; the handler adds nothing.
    assert EventName.REQUEST_REFUSED not in service.events.names()


async def test_without_a_loaded_release_a_judgment_is_not_ready() -> None:
    pipeline = FakePipeline()
    async with running_ai_service(StaticReleaseSource(None), pipeline=pipeline) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json()["type"] == PROBLEM_TYPE_PREFIX + "not-ready"
    (refused,) = service.events.of(EventName.REQUEST_REFUSED)
    assert refused.attributes == {"error_type": "ReleaseNotLoadedError"}
    assert pipeline.judgment_requests == []


@pytest.mark.parametrize(
    ("changes", "location"),
    [
        ({"draft": {"segments": [], "citations": []}}, "body.draft.segments"),
        ({"ticket_id": "T-1"}, "body.ticket_id"),
        ({"as_of": "2026-11-05T09:30:00"}, "body.as_of"),
        ({"intent": "refund_now"}, "body.intent"),
        ({"is_clarification": "no"}, "body.is_clarification"),
    ],
)
async def test_a_judgment_request_that_breaks_the_contract_names_only_the_location(
    changes: dict[str, object], location: str
) -> None:
    pipeline = FakePipeline()
    async with running_ai_service(pipeline=pipeline) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT | changes, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert location in response.json()["detail"]
    assert "refund_now" not in response.text
    assert pipeline.judgment_requests == []


async def test_a_failure_of_the_judgment_is_an_internal_error_without_the_draft() -> None:
    async with running_ai_service(pipeline=FailingPipeline()) as service:
        response = await service.client.post(
            DRAFT_JUDGMENTS, json=VALID_DRAFT_JUDGMENT, headers=SERVICE_TOKEN_HEADERS
        )

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert "under review" not in response.text
