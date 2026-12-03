"""Integration test of the OTLP exporters: path, destination, and authorization header.

Each signal goes to its path under the one base URL of the settings, and each export carries
the authorization header that Grafana Cloud authenticates (ADR-0016, Telemetry on Grafana
Cloud, statement 4). No `OTEL_*` variable changes the destination (ADR-0039, Instrumentation
and dependencies, statement 3), and neither does a proxy variable or a `.netrc` file. The
collector here runs on the loopback address and keeps what it receives.
"""

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import SimpleLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from app.platform.adapters.log_export import create_otlp_log_exporter
from app.platform.adapters.metrics_export import create_otlp_metric_exporter
from app.platform.adapters.telemetry import create_otlp_span_exporter
from tests.unit.platform.settings_builders import TEST_OTLP_AUTHORIZATION

LOOPBACK = "127.0.0.1"
EXPORT_TIMEOUT_MS = 5_000
# A reader whose own timer never fires in the test: only its shutdown exports.
NEVER_MS = 3_600_000
# The variables that the exporters would otherwise read for the endpoint and the headers. A
# value of the shell must not reach the test (TEST-14); the test sets them on purpose.
OTEL_VARIABLES = (
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
    "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
)
ELSEWHERE = "http://192.0.2.1:4318"
# The variables that `requests` reads for a proxy. The proxy is a closed port of the loopback
# address, so an export through it fails at once.
PROXY_VARIABLES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)
CLOSED_PROXY = f"http://{LOOPBACK}:9"


@dataclass(frozen=True, slots=True)
class ReceivedExport:
    """One request that the collector received.

    Attributes:
        path: Its path, which names the signal.
        authorization: Its `Authorization` header, if any.
    """

    path: str
    authorization: str | None


class RecordingCollector(ThreadingHTTPServer):
    """A collector that answers every export with `200` and keeps its path and header."""

    def __init__(self) -> None:
        super().__init__((LOOPBACK, 0), AcceptingExportHandler)
        self.received: list[ReceivedExport] = []

    @property
    def base_url(self) -> str:
        return f"http://{LOOPBACK}:{self.server_port}"


class AcceptingExportHandler(BaseHTTPRequestHandler):
    # `http.server` calls the method of this name for a POST.
    def do_POST(self) -> None:
        if not isinstance(self.server, RecordingCollector):
            raise TypeError
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received.append(ReceivedExport(self.path, self.headers["Authorization"]))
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


def export_one_span(base_url: str, authorization: str | None) -> None:
    exporter = create_otlp_span_exporter(
        base_url, timeout_ms=EXPORT_TIMEOUT_MS, authorization=authorization
    )
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    provider.get_tracer("test").start_span("request").end()
    provider.shutdown()


def export_one_reading(base_url: str, authorization: str | None) -> None:
    exporter = create_otlp_metric_exporter(
        base_url, timeout_ms=EXPORT_TIMEOUT_MS, authorization=authorization
    )
    reader = PeriodicExportingMetricReader(
        exporter, export_interval_millis=NEVER_MS, export_timeout_millis=EXPORT_TIMEOUT_MS
    )
    provider = MeterProvider(metric_readers=(reader,), shutdown_on_exit=False)
    provider.get_meter("test").create_counter("supportiq.test").add(1)
    provider.shutdown()


def export_one_log_record(base_url: str, authorization: str | None) -> None:
    exporter = create_otlp_log_exporter(
        base_url, timeout_ms=EXPORT_TIMEOUT_MS, authorization=authorization
    )
    provider = LoggerProvider(shutdown_on_exit=False)
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    provider.get_logger("test").emit(body="startup completed")
    provider.shutdown()


SIGNALS: tuple[tuple[str, Callable[[str, str | None], None]], ...] = (
    ("/v1/traces", export_one_span),
    ("/v1/metrics", export_one_reading),
    ("/v1/logs", export_one_log_record),
)


@pytest.mark.parametrize(("path", "export"), SIGNALS, ids=["traces", "metrics", "logs"])
@pytest.mark.parametrize("authorization", [TEST_OTLP_AUTHORIZATION, None])
def test_each_signal_goes_to_its_path_with_the_authorization_header_it_was_given(
    monkeypatch: pytest.MonkeyPatch,
    collector: RecordingCollector,
    path: str,
    export: Callable[[str, str | None], None],
    authorization: str | None,
) -> None:
    for variable in OTEL_VARIABLES:
        monkeypatch.delenv(variable, raising=False)

    export(collector.base_url, authorization)

    assert collector.received == [ReceivedExport(path, authorization)]


@pytest.mark.parametrize(("path", "export"), SIGNALS, ids=["traces", "metrics", "logs"])
def test_no_otel_variable_changes_the_destination_or_the_header(
    monkeypatch: pytest.MonkeyPatch,
    collector: RecordingCollector,
    path: str,
    export: Callable[[str, str | None], None],
) -> None:
    for variable in OTEL_VARIABLES:
        value = "authorization=Basic%20other" if variable.endswith("HEADERS") else ELSEWHERE
        monkeypatch.setenv(variable, value)

    export(collector.base_url, TEST_OTLP_AUTHORIZATION)

    assert collector.received == [ReceivedExport(path, TEST_OTLP_AUTHORIZATION)]


@pytest.mark.parametrize(("path", "export"), SIGNALS, ids=["traces", "metrics", "logs"])
@pytest.mark.parametrize("authorization", [TEST_OTLP_AUTHORIZATION, None])
def test_no_proxy_or_netrc_of_the_environment_changes_the_destination_or_the_header(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    collector: RecordingCollector,
    path: str,
    export: Callable[[str, str | None], None],
    authorization: str | None,
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text(f"machine {LOOPBACK} login netrc-user password netrc-password\n")
    monkeypatch.setenv("NETRC", str(netrc))
    for variable in PROXY_VARIABLES:
        monkeypatch.setenv(variable, CLOSED_PROXY)
    for variable in ("NO_PROXY", "no_proxy", *OTEL_VARIABLES):
        monkeypatch.delenv(variable, raising=False)

    export(collector.base_url, authorization)

    assert collector.received == [ReceivedExport(path, authorization)]
