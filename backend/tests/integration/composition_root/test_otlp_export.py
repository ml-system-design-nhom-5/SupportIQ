"""A failed export fails no request and does not hold up shutdown (LOG-02, ERR-09).

The application runs with its lifespan and the providers of the composition root, which
export spans, metrics, and log records. The destination is unreachable, refuses every export,
or never answers; or it keeps what it receives, to show that the shutdown flushes what is
still held (telemetry export design, Shutdown, and Errors and guardrails).
"""

import io
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus

import pytest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    InMemoryLogRecordExporter,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.composition_root import BackgroundWork, create_app
from app.composition_root.process_logging import build_redactor
from app.platform.adapters.logging_setup import JsonLogHandler, StandardLibraryEventRecorder
from app.platform.adapters.metrics_export import HTTP_SERVER_DURATION
from app.platform.settings import Settings
from tests.integration.ai_service_doubles import FakeAiService, refuse_connection
from tests.integration.application import build_settings, running_app
from tests.integration.database import WorkerDatabase
from tests.unit.platform.fakes import FakeClock

pytestmark = pytest.mark.anyio

LOOPBACK = "127.0.0.1"
EXPORT_TIMEOUT_MS = 200
# Far above the one deadline of EXPORT_TIMEOUT_MS that the three shutdowns share, and far below
# the 10 seconds of an export that the setting does not reach.
SHUTDOWN_LIMIT_SECONDS = 5
TEST_LOGGER_NAME = "tests.otlp_export"


class RefusingSpanExporter(SpanExporter):
    """A destination that refuses every batch of spans, or never answers until released."""

    def __init__(self, release: threading.Event | None) -> None:
        self._release = release

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        del spans
        if self._release is not None:
            self._release.wait()
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        """Hold nothing to release."""


class RefusingMetricExporter(MetricExporter):
    """A destination that refuses every batch of readings, or never answers until released."""

    def __init__(self, release: threading.Event | None) -> None:
        super().__init__()
        self._release = release

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: object
    ) -> MetricExportResult:
        del metrics_data, timeout_millis, kwargs
        if self._release is not None:
            self._release.wait()
        return MetricExportResult.FAILURE

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        del timeout_millis
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: object) -> None:
        del timeout_millis, kwargs


class RefusingLogExporter(LogRecordExporter):
    """A destination that refuses every batch of log records, or never answers until released."""

    def __init__(self, release: threading.Event | None) -> None:
        self._release = release

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        del batch
        if self._release is not None:
            self._release.wait()
        return LogRecordExportResult.FAILURE

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        del timeout_millis
        return True

    def shutdown(self) -> None:
        """Hold nothing to release."""


@dataclass(slots=True)
class KeepingMetricExporter(MetricExporter):
    """A destination that keeps every batch of readings it receives."""

    batches: list[MetricsData] = field(default_factory=list[MetricsData])

    def __post_init__(self) -> None:
        super().__init__()

    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: object
    ) -> MetricExportResult:
        del timeout_millis, kwargs
        self.batches.append(metrics_data)
        return MetricExportResult.SUCCESS

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        del timeout_millis
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs: object) -> None:
        del timeout_millis, kwargs

    def metric_names(self) -> set[str]:
        return {
            metric.name
            for batch in self.batches
            for resource_metrics in batch.resource_metrics
            for scope_metrics in resource_metrics.scope_metrics
            for metric in scope_metrics.metrics
        }


@pytest.fixture
def unreachable_destination() -> str:
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        port = int(probe.getsockname()[1])
    return f"http://{LOOPBACK}:{port}"


@pytest.fixture
def log_handler() -> Iterator[JsonLogHandler]:
    """Give the test a log handler of its own, outside the root logger.

    Yields:
        The handler of the test's event recorder, which the lifespan exports from.
    """
    handler = JsonLogHandler(io.StringIO(), build_redactor())
    logger = logging.getLogger(TEST_LOGGER_NAME)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    yield handler
    logger.removeHandler(handler)


@pytest.fixture
def release() -> Iterator[threading.Event]:
    """Release the blocked exports at the end of the test, so no thread outlives it.

    Yields:
        The event that the blocking exporters wait for.
    """
    event = threading.Event()
    yield event
    event.set()


def exporting_settings(worker_database: WorkerDatabase, endpoint: str) -> Settings:
    return build_settings(
        worker_database,
        telemetry_exporter="otlp_local",
        otlp_endpoint=endpoint,
        otlp_export_timeout_ms=EXPORT_TIMEOUT_MS,
    )


def replace_exporters(
    monkeypatch: pytest.MonkeyPatch, exporters: dict[str, Callable[[], object]]
) -> None:
    for factory, exporter in exporters.items():
        monkeypatch.setattr(
            f"app.composition_root.telemetry_wiring.{factory}", _factory_of(exporter)
        )


def _factory_of(exporter: Callable[[], object]) -> Callable[..., object]:
    def create(endpoint: str, *, timeout_ms: int, authorization: str | None) -> object:
        del endpoint, timeout_ms, authorization
        return exporter()

    return create


async def answer_and_shut_down(settings: Settings, handler: JsonLogHandler) -> tuple[int, float]:
    events = StandardLibraryEventRecorder(logging.getLogger(TEST_LOGGER_NAME))
    app = create_app(
        settings,
        events,
        FakeClock(),
        background=BackgroundWork.NONE,
        ai_service_transport=FakeAiService(refuse_connection),
        log_handler=handler,
    )
    async with running_app(app) as client:
        response = await client.get("/health/ready")
        shutdown_started = time.monotonic()
    return response.status_code, time.monotonic() - shutdown_started


async def test_an_unreachable_destination_fails_no_request_and_does_not_hold_up_shutdown(
    worker_database: WorkerDatabase, unreachable_destination: str, log_handler: JsonLogHandler
) -> None:
    settings = exporting_settings(worker_database, unreachable_destination)

    status, shutdown_seconds = await answer_and_shut_down(settings, log_handler)

    assert status == HTTPStatus.NO_CONTENT
    assert shutdown_seconds < SHUTDOWN_LIMIT_SECONDS


@pytest.mark.parametrize("is_blocking", [False, True], ids=["refusing", "blocking"])
async def test_refusing_or_blocking_exporters_fail_no_request_and_shutdown_keeps_its_deadline(
    monkeypatch: pytest.MonkeyPatch,
    worker_database: WorkerDatabase,
    log_handler: JsonLogHandler,
    release: threading.Event,
    is_blocking: bool,
) -> None:
    blocked_by = release if is_blocking else None
    replace_exporters(
        monkeypatch,
        {
            "create_otlp_span_exporter": lambda: RefusingSpanExporter(blocked_by),
            "create_otlp_metric_exporter": lambda: RefusingMetricExporter(blocked_by),
            "create_otlp_log_exporter": lambda: RefusingLogExporter(blocked_by),
        },
    )
    settings = exporting_settings(worker_database, f"http://{LOOPBACK}:4318")

    status, shutdown_seconds = await answer_and_shut_down(settings, log_handler)

    assert status == HTTPStatus.NO_CONTENT
    assert shutdown_seconds < SHUTDOWN_LIMIT_SECONDS


async def test_the_shutdown_exports_what_the_providers_still_hold(
    monkeypatch: pytest.MonkeyPatch, worker_database: WorkerDatabase, log_handler: JsonLogHandler
) -> None:
    spans = InMemorySpanExporter()
    metrics = KeepingMetricExporter()
    logs = InMemoryLogRecordExporter()
    replace_exporters(
        monkeypatch,
        {
            "create_otlp_span_exporter": lambda: spans,
            "create_otlp_metric_exporter": lambda: metrics,
            "create_otlp_log_exporter": lambda: logs,
        },
    )
    # One export a minute, so only the shutdown can export the reading of the request.
    settings = exporting_settings(worker_database, f"http://{LOOPBACK}:4318")

    status, _ = await answer_and_shut_down(settings, log_handler)

    assert status == HTTPStatus.NO_CONTENT
    assert HTTP_SERVER_DURATION in metrics.metric_names()
    assert "GET /health/ready" in {span.name for span in spans.get_finished_spans()}
    assert "shutdown.started" in [
        record.log_record.attributes.get("event")
        for record in logs.get_finished_logs()
        if record.log_record.attributes is not None
    ]
