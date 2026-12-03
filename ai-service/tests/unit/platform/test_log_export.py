"""An exported log record holds exactly the fields of its stdout line (ADR-0039, Content, 4).

Lines go to an in-memory stream and records to an in-memory exporter, so nothing connects.
"""

import io
import json
import logging
from collections.abc import Iterator, Mapping

import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.platform import EventAttributeValue, EventName
from app.platform.adapters.logging_setup import (
    AI_SERVICE_LOGGER_NAME,
    GENERIC_REDACTION_PATTERNS,
    LoggingNotConfiguredError,
    Redactor,
    StandardLibraryEventRecorder,
    attach_log_export,
    configure_logging,
    detach_log_export,
)
from app.platform.adapters.telemetry import (
    ExportSchedule,
    LogRecordExport,
    OtlpLogExporter,
    Telemetry,
    TelemetryExporters,
    build_resource,
    create_telemetry,
)
from tests.unit.platform.fakes import RecordingMetricExporter

SCHEDULE = ExportSchedule(timeout_ms=10_000, metric_interval_ms=60_000)
OPENTELEMETRY_LOGGER = "opentelemetry.sdk._shared_internal"
TRACE_ID_BYTES = 16
EXPORT_ERROR_TEXT = "Where is my order ORD-77123"


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    handlers, level = tuple(root.handlers), root.level
    service_level = logging.getLogger(AI_SERVICE_LOGGER_NAME).level
    output = io.StringIO()
    yield output
    for handler in tuple(root.handlers):
        root.removeHandler(handler)
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)
    logging.getLogger(AI_SERVICE_LOGGER_NAME).setLevel(service_level)


def exported_logging(
    stream: io.StringIO,
) -> tuple[StandardLibraryEventRecorder, Telemetry, InMemoryLogRecordExporter]:
    logs = InMemoryLogRecordExporter()
    exporters = TelemetryExporters(
        spans=InMemorySpanExporter(), metrics=RecordingMetricExporter(), logs=logs
    )
    telemetry = create_telemetry(build_resource("0.1.0"), exporters, SCHEDULE)
    events = StandardLibraryEventRecorder(
        configure_logging(stream, Redactor(GENERIC_REDACTION_PATTERNS))
    )
    attach_log_export(LogRecordExport(telemetry.logger_provider))
    return events, telemetry, logs


def exported(telemetry: Telemetry, logs: InMemoryLogRecordExporter) -> list[ReadableLogRecord]:
    telemetry.logger_provider.force_flush()
    return list(logs.get_finished_logs())


def test_an_exported_record_holds_exactly_the_fields_of_its_stdout_line(
    stream: io.StringIO,
) -> None:
    events, telemetry, logs = exported_logging(stream)

    events.record(EventName.REQUEST_COMPLETED, http_method="POST", http_status_code=200)

    (line,) = [json.loads(text) for text in stream.getvalue().splitlines()]
    (record,) = exported(telemetry, logs)
    api_record = record.log_record
    assert api_record.body == line["message"]
    assert format(api_record.trace_id or 0, "032x") == line["trace_id"]
    assert format(api_record.span_id or 0, "016x") == line["span_id"]
    assert dict(api_record.attributes or {}) == {
        name: value
        for name, value in line.items()
        if name not in {"message", "trace_id", "span_id"}
    }
    assert api_record.severity_text == "info"


def test_debug_is_written_to_stdout_but_never_exported(stream: io.StringIO) -> None:
    _events, telemetry, logs = exported_logging(stream)
    logging.getLogger(AI_SERVICE_LOGGER_NAME).setLevel(logging.DEBUG)

    logging.getLogger(f"{AI_SERVICE_LOGGER_NAME}.test").debug("Developer detail")

    assert len(stream.getvalue().splitlines()) == 1
    assert exported(telemetry, logs) == []


def test_a_record_of_opentelemetry_is_written_to_stdout_only(stream: io.StringIO) -> None:
    _events, telemetry, logs = exported_logging(stream)

    logging.getLogger(OPENTELEMETRY_LOGGER).warning("Exception while exporting Span.")

    (line,) = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert (line["event"], line["logger_name"]) == ("log.forwarded", OPENTELEMETRY_LOGGER)
    assert exported(telemetry, logs) == []


class FailingLogExport:
    """A log export that fails with text in its error, as a broken SDK would."""

    def export(
        self, fields: Mapping[str, EventAttributeValue], *, created: float, level_number: int
    ) -> None:
        del fields, created, level_number
        raise ExportBrokenError


class ExportBrokenError(Exception):
    """A failure of the log export whose message must never reach a line."""

    def __init__(self) -> None:
        super().__init__(EXPORT_ERROR_TEXT)


def test_a_failing_log_export_never_fails_the_logging_call(stream: io.StringIO) -> None:
    events = StandardLibraryEventRecorder(
        configure_logging(stream, Redactor(GENERIC_REDACTION_PATTERNS))
    )
    attach_log_export(FailingLogExport())

    events.record(EventName.REQUEST_COMPLETED, http_method="POST", http_status_code=200)

    original, failure = [json.loads(text) for text in stream.getvalue().splitlines()]
    assert original["event"] == "request.completed"
    assert (failure["event"], failure["logger_name"], failure["error_type"]) == (
        "log.forwarded",
        "app.log_export",
        "ExportBrokenError",
    )
    assert failure["message"] == "Library log record"
    assert EXPORT_ERROR_TEXT not in stream.getvalue()


def test_shutdown_detaches_the_log_export_and_stdout_keeps_every_line(
    stream: io.StringIO,
) -> None:
    events, telemetry, logs = exported_logging(stream)

    detach_log_export()
    events.record(EventName.SHUTDOWN_STARTED)

    assert len(stream.getvalue().splitlines()) == 1
    assert exported(telemetry, logs) == []


def test_the_log_export_needs_the_json_lines_first(stream: io.StringIO) -> None:
    # The fixture keeps the handlers of pytest, none of which writes JSON lines.
    del stream
    telemetry = create_telemetry(build_resource("0.1.0"), None, SCHEDULE)

    with pytest.raises(LoggingNotConfiguredError):
        attach_log_export(LogRecordExport(telemetry.logger_provider))


def test_a_log_batch_is_encoded_as_otlp_protobuf_and_posted_once(stream: io.StringIO) -> None:
    events, telemetry, logs = exported_logging(stream)
    events.record(EventName.SHUTDOWN_STARTED)
    posted: list[bytes] = []

    OtlpLogExporter(posted.append).export(exported(telemetry, logs))

    (body,) = posted
    request = ExportLogsServiceRequest.FromString(body)
    record = request.resource_logs[0].scope_logs[0].log_records[0]
    assert record.body.string_value == "The ai-service replica is shutting down"
    assert len(record.trace_id) == TRACE_ID_BYTES
