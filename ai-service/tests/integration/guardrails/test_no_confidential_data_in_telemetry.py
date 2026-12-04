"""No Confidential or Secret value reaches the encoded telemetry of ai-service (LOG-29, LOG-30).

Each test runs a replica with `TELEMETRY_EXPORTER=otlp_local`, whose telemetry client sends to a
recording network, so every encoded OTLP body of spans, metrics, and logs is kept. Confidential
samples go through the pipeline: the text of the message, a placeholder and an order ID, the text
of the prompt, the text of the draft, and an exception whose message holds text. A library log
record that quotes text keeps only its fixed message, logger name, and error type, on stdout and
in the export. None of the samples may appear in any body (ADR-0039, Content, statement 5;
TEST-26).
"""

import dataclasses
import io
import logging
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.composition_root import cli, create_app, telemetry_wiring
from app.composition_root.web_application import ServicePorts
from app.intent import IntentDistribution
from app.platform.adapters.egress import (
    create_egress_client,
    create_local_telemetry_client,
    packaged_egress_allow_list,
)
from app.platform.adapters.logging_setup import (
    GENERIC_REDACTION_PATTERNS,
    Redactor,
    StandardLibraryEventRecorder,
    configure_logging,
)
from app.suggestions.application.release_pipeline import (
    PipelinePorts,
    PipelineValues,
    ReleasePipeline,
)
from tests.integration.application import (
    SERVICE_TOKEN_HEADERS,
    build_settings,
    running_app,
)
from tests.unit.composition_root.fakes import (
    KB_RELEASE_CHANGES,
    LONG_DOCUMENT,
    SHORT_DOCUMENT,
    load_fake_models,
)
from tests.unit.drafting.fakes import (
    SYSTEM_INSTRUCTIONS,
    ScriptedNetwork,
    answer,
    gemini_response,
    judge_pass_payload,
)
from tests.unit.platform.fakes import LLM_ENVIRONMENT, FakeClock, RecordingNetwork
from tests.unit.release.fakes import EXAMPLE_VERSIONS, StaticReleaseSource
from tests.unit.release.release_folder import with_changes, write_release
from tests.unit.retrieval.fakes import StaticKbDocuments
from tests.unit.suggestions.judge_fakes import MAPPING, PRICES, ROUTING, FakeSearch, ScriptedWriter

LOCAL_TELEMETRY = {"telemetry_exporter": "otlp_local", "otlp_endpoint": "http://otel-lgtm:4318"}
AS_OF = "2026-11-05T09:30:00Z"
MESSAGE_TEXT = "Where is my refund for the zebra-umbrella kettle"
PLACEHOLDER = "[ORDER_ID_1]"
ORDER_ID = "ORD-77123"
MESSAGE = f"{MESSAGE_TEXT}. Order {PLACEHOLDER} is {ORDER_ID}."
DRAFT_TEXT = "Refunds go back to the card"
EXCEPTION_TEXT = "the classifier choked on the parcel of Mrs Example"
SIGNAL_PATHS = ("/v1/traces", "/v1/metrics", "/v1/logs")
LIBRARY_LOGGER = "some.library"
# The defaults of the settings of the pipeline; the request fails before any of them counts.
TOP_K_DOCUMENTS = 3
TOKEN_BUDGET_TOKENS = 1_500
UNCITED_SEGMENT_MAX_CHARS = 40


class SampleTextError(Exception):
    """An unexpected failure whose message holds text of a message."""

    def __init__(self) -> None:
        super().__init__(EXCEPTION_TEXT)


class RaisingClassifier:
    """An intent model that fails with text in its error."""

    def classify(self, message: str) -> IntentDistribution:
        del message
        raise SampleTextError


@pytest.fixture(autouse=True)
def restored_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = tuple(root.handlers), root.level
    yield
    for handler in tuple(root.handlers):
        root.removeHandler(handler)
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)


def record_telemetry(monkeypatch: pytest.MonkeyPatch, network: RecordingNetwork) -> None:
    def create_client(endpoint: str) -> httpx.Client:
        return create_local_telemetry_client(endpoint, network)

    monkeypatch.setattr(telemetry_wiring, "create_local_telemetry_client", create_client)


def event_recorder() -> StandardLibraryEventRecorder:
    return StandardLibraryEventRecorder(
        configure_logging(io.StringIO(), Redactor(GENERIC_REDACTION_PATTERNS))
    )


def bodies(network: RecordingNetwork) -> dict[str, bytes]:
    return {
        path: b"".join(request.content for request in network.requests if request.url.path == path)
        for path in SIGNAL_PATHS
    }


def leaks(network: RecordingNetwork, samples: tuple[str, ...]) -> list[tuple[str, str]]:
    return [
        (path, sample)
        for path, body in bodies(network).items()
        for sample in samples
        if sample.encode() in body
    ]


async def post(app: FastAPI, path: str, payload: dict[str, str]) -> httpx.Response:
    async with running_app(app) as client:
        return await client.post(path, json=payload, headers=SERVICE_TOKEN_HEADERS)


@pytest.mark.anyio
async def test_no_text_of_a_draft_reaches_the_spans_the_metrics_or_the_logs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    telemetry_network = RecordingNetwork()
    record_telemetry(monkeypatch, telemetry_network)
    gemini = ScriptedNetwork(
        [
            gemini_response(answer(f"{DRAFT_TEXT} [S1].", ("S1",))),
            gemini_response(
                judge_pass_payload(), usage={"promptTokenCount": 0, "candidatesTokenCount": 0}
            ),
        ]
    )

    def create_llm_client(hosts: frozenset[str]) -> httpx.Client:
        return create_egress_client(hosts, gemini)

    monkeypatch.setattr(cli, "create_egress_client", create_llm_client)
    monkeypatch.setattr(cli, "load_release_models", load_fake_models)
    manifest = write_release(tmp_path, assets=with_changes(KB_RELEASE_CHANGES))
    app = cli.build_application(build_settings(manifest, LOCAL_TELEMETRY), event_recorder())

    response = await post(app, "/v1/drafts", {"message": MESSAGE, "as_of": AS_OF})

    assert response.json()["status"] == "draft_ready"
    assert all(bodies(telemetry_network).values())
    samples = (
        MESSAGE_TEXT,
        PLACEHOLDER,
        ORDER_ID,
        DRAFT_TEXT,
        SYSTEM_INSTRUCTIONS.rstrip("."),
        str(LONG_DOCUMENT["body"])[:20],
        str(SHORT_DOCUMENT["title"]),
        LLM_ENVIRONMENT["GEMINI_API_KEY"],
        LLM_ENVIRONMENT["JUDGE_GEMINI_API_KEY"],
        str(SERVICE_TOKEN_HEADERS["Authorization"]).removeprefix("Bearer "),
    )
    assert leaks(telemetry_network, samples) == []


@pytest.mark.anyio
async def test_an_exception_with_text_leaves_only_its_type(monkeypatch: pytest.MonkeyPatch) -> None:
    telemetry_network = RecordingNetwork()
    record_telemetry(monkeypatch, telemetry_network)
    events = event_recorder()
    settings = build_settings(telemetry=LOCAL_TELEMETRY)
    telemetry = telemetry_wiring.build_replica_telemetry(settings, packaged_egress_allow_list())
    telemetry_wiring.export_log_lines(telemetry)
    pipeline = ReleasePipeline(
        PipelinePorts(
            classifier=RaisingClassifier(),
            search=FakeSearch(),
            writer=ScriptedWriter([]),
            count_tokens=lambda text: len(text.split()),
        ),
        PipelineValues(
            routing=ROUTING,
            mapping=MAPPING,
            top_k_documents=TOP_K_DOCUMENTS,
            token_budget_tokens=TOKEN_BUDGET_TOKENS,
            uncited_segment_max_chars=UNCITED_SEGMENT_MAX_CHARS,
            prices=PRICES,
        ),
        events,
        time.monotonic,
        tracer=telemetry.step_tracer(dataclasses.asdict(EXAMPLE_VERSIONS)),
    )
    ports = ServicePorts(StaticReleaseSource(), pipeline, StaticKbDocuments())
    egress = create_egress_client(packaged_egress_allow_list().llm_hosts, RecordingNetwork())
    app = create_app(settings, events, FakeClock(), ports, egress, telemetry=telemetry)

    response = await post(app, "/v1/analyses", {"message": MESSAGE, "as_of": AS_OF})

    assert response.status_code == httpx.codes.INTERNAL_SERVER_ERROR
    exported = bodies(telemetry_network)
    assert b"SampleTextError" in exported["/v1/traces"]
    assert b"SampleTextError" in exported["/v1/logs"]
    assert leaks(telemetry_network, (EXCEPTION_TEXT, MESSAGE_TEXT, ORDER_ID)) == []


def test_a_library_record_that_quotes_text_keeps_only_its_fixed_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    telemetry_network = RecordingNetwork()
    record_telemetry(monkeypatch, telemetry_network)
    stdout = io.StringIO()
    configure_logging(stdout, Redactor(GENERIC_REDACTION_PATTERNS))
    settings = build_settings(telemetry=LOCAL_TELEMETRY)
    telemetry = telemetry_wiring.build_replica_telemetry(settings, packaged_egress_allow_list())
    telemetry_wiring.export_log_lines(telemetry)

    logging.getLogger(LIBRARY_LOGGER).warning(
        "Could not parse %s", MESSAGE, exc_info=SampleTextError()
    )
    telemetry.shut_down()

    exported = bodies(telemetry_network)["/v1/logs"]
    assert LIBRARY_LOGGER.encode() in exported
    assert b"SampleTextError" in exported
    assert LIBRARY_LOGGER in stdout.getvalue()
    samples = (MESSAGE_TEXT, PLACEHOLDER, ORDER_ID, EXCEPTION_TEXT, "Could not parse")
    assert leaks(telemetry_network, samples) == []
    assert [sample for sample in samples if sample in stdout.getvalue()] == []
