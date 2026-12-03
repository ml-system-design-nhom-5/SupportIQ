"""A telemetry destination that fails or hangs never fails or delays a request (LOG-02).

The replica exports with `TELEMETRY_EXPORTER=otlp_local` through the client of the egress module,
whose network is a fake, so nothing connects. A flush runs the export that the batch processor
would run in the background.
"""

import threading
from http import HTTPStatus

import anyio
import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from app.composition_root import create_app, telemetry_wiring
from app.composition_root.telemetry_wiring import ReplicaTelemetry, build_replica_telemetry
from app.platform.adapters.egress import (
    create_egress_client,
    create_local_telemetry_client,
    packaged_egress_allow_list,
)
from tests.integration.application import build_ports, build_settings, running_app
from tests.unit.platform.fakes import (
    BlockingNetwork,
    FailingNetwork,
    FakeClock,
    RecordingEventRecorder,
    RecordingNetwork,
)

LOCAL_ENDPOINT = "http://otel-lgtm:4318"
LOCAL_TELEMETRY = {"telemetry_exporter": "otlp_local", "otlp_endpoint": LOCAL_ENDPOINT}
LIVENESS = "/health/live"
# A bound on each wait of the test, so a defect fails it instead of hanging CI (ERR-21).
WAIT_SECONDS = 10
OTEL_VARIABLES = {
    "OTEL_RESOURCE_ATTRIBUTES": "service.name=other,ticket_id=ticket-1",
    "OTEL_SERVICE_NAME": "other",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example.test:4318",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://collector.example.test:4318/v1/traces",
    "OTEL_TRACES_EXPORTER": "console",
    "OTEL_BSP_SCHEDULE_DELAY": "1",
}


def local_replica_telemetry(
    monkeypatch: pytest.MonkeyPatch, network: httpx.BaseTransport
) -> ReplicaTelemetry:
    def create_client(endpoint: str) -> httpx.Client:
        return create_local_telemetry_client(endpoint, network)

    monkeypatch.setattr(telemetry_wiring, "create_local_telemetry_client", create_client)
    return build_replica_telemetry(
        build_settings(telemetry=LOCAL_TELEMETRY), packaged_egress_allow_list()
    )


def replica_app(telemetry: ReplicaTelemetry) -> FastAPI:
    egress = create_egress_client(packaged_egress_allow_list().llm_hosts, RecordingNetwork())
    return create_app(
        build_settings(),
        RecordingEventRecorder(),
        FakeClock(),
        build_ports(),
        egress,
        telemetry=telemetry,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "network", [FailingNetwork(), RecordingNetwork(HTTPStatus.SERVICE_UNAVAILABLE)]
)
async def test_a_destination_that_fails_never_fails_a_request(
    monkeypatch: pytest.MonkeyPatch, network: FailingNetwork | RecordingNetwork
) -> None:
    telemetry = local_replica_telemetry(monkeypatch, network)
    app = replica_app(telemetry)

    async with running_app(app) as client:
        first = await client.get(LIVENESS)
        telemetry.telemetry.tracer_provider.force_flush()
        second = await client.get(LIVENESS)

    assert (first.status_code, second.status_code) == (HTTPStatus.NO_CONTENT,) * 2
    assert len(network.requests) >= 1


@pytest.mark.anyio
async def test_a_destination_that_never_answers_never_delays_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    network = BlockingNetwork()
    telemetry = local_replica_telemetry(monkeypatch, network)
    app = replica_app(telemetry)

    async with running_app(app) as client:
        await client.get(LIVENESS)
        flush = threading.Thread(
            target=telemetry.telemetry.tracer_provider.force_flush, daemon=True
        )
        flush.start()
        assert network.entered.wait(timeout=WAIT_SECONDS)
        with anyio.fail_after(WAIT_SECONDS):
            during_the_export = await client.get(LIVENESS)
        network.released.set()

    assert during_the_export.status_code == HTTPStatus.NO_CONTENT


@pytest.mark.anyio
async def test_no_otel_variable_changes_the_destination_or_the_resource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in OTEL_VARIABLES.items():
        monkeypatch.setenv(name, value)
    network = RecordingNetwork()
    telemetry = local_replica_telemetry(monkeypatch, network)
    app = replica_app(telemetry)

    async with running_app(app) as client:
        await client.get(LIVENESS)
        telemetry.telemetry.tracer_provider.force_flush()

    (request,) = [request for request in network.requests if request.url.path == "/v1/traces"]
    assert str(request.url) == f"{LOCAL_ENDPOINT}/v1/traces"
    resource = ExportTraceServiceRequest.FromString(request.content).resource_spans[0].resource
    attributes = {attribute.key: attribute.value.string_value for attribute in resource.attributes}
    assert attributes == {"service.name": "ai-service", "service.version": "0.1.0"}
