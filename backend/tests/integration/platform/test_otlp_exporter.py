"""Integration test of the OTLP exporter: each export carries its authorization header.

Grafana Cloud authenticates every export by this header (ADR-0016, Telemetry on Grafana Cloud,
statement 4). The collector here runs on the loopback address and keeps what it receives.
"""

import threading
from collections.abc import Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from app.platform.adapters.telemetry import create_otlp_span_exporter
from tests.unit.platform.settings_builders import TEST_OTLP_AUTHORIZATION

LOOPBACK = "127.0.0.1"
EXPORT_TIMEOUT_MS = 5_000
# The exporter also reads these variables itself, outside the settings (deploy/README.md, Render
# settings), so a value of the shell must not reach the test (TEST-14).
HEADERS_VARIABLE = "OTEL_EXPORTER_OTLP_HEADERS"
TRACES_HEADERS_VARIABLE = "OTEL_EXPORTER_OTLP_TRACES_HEADERS"


class RecordingCollector(ThreadingHTTPServer):
    """A collector that answers every export with `200` and keeps its `Authorization` header."""

    def __init__(self) -> None:
        super().__init__((LOOPBACK, 0), AcceptingExportHandler)
        self.authorizations: list[str | None] = []

    @property
    def traces_endpoint(self) -> str:
        return f"http://{LOOPBACK}:{self.server_port}/v1/traces"


class AcceptingExportHandler(BaseHTTPRequestHandler):
    # `http.server` calls the method of this name for a POST.
    def do_POST(self) -> None:
        if not isinstance(self.server, RecordingCollector):
            raise TypeError
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.authorizations.append(self.headers["Authorization"])
        self.send_response(HTTPStatus.OK)
        self.end_headers()


@pytest.fixture
def collector() -> Iterator[RecordingCollector]:
    with RecordingCollector() as server:
        serving = threading.Thread(target=server.serve_forever)
        serving.start()
        yield server
        server.shutdown()
        serving.join()


@pytest.mark.parametrize("authorization", [TEST_OTLP_AUTHORIZATION, None])
def test_each_export_carries_the_authorization_header_that_it_was_given(
    monkeypatch: pytest.MonkeyPatch, collector: RecordingCollector, authorization: str | None
) -> None:
    monkeypatch.delenv(HEADERS_VARIABLE, raising=False)
    monkeypatch.delenv(TRACES_HEADERS_VARIABLE, raising=False)
    exporter = create_otlp_span_exporter(
        collector.traces_endpoint, timeout_ms=EXPORT_TIMEOUT_MS, authorization=authorization
    )
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    provider.get_tracer("test").start_span("request").end()
    provider.shutdown()

    assert collector.authorizations == [authorization]
