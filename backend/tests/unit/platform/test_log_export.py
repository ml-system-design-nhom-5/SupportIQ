"""Tests of the log export: each exported record is its stdout line (telemetry export design).

The handler exports through a real logger provider with an in-memory log record exporter, so
each test sees the record that an OTLP exporter would send (Logs of `backend`, statements 1
to 4).
"""

import io
import json
import logging
import re
from typing import override

import pytest
from opentelemetry._logs import SeverityNumber
from opentelemetry.sdk._logs import (
    LoggerProvider,
    LogRecordProcessor,
    ReadableLogRecord,
    ReadWriteLogRecord,
)
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import TraceFlags

from app.platform import EventName
from app.platform.adapters.logging_setup import (
    GENERIC_REDACTION_PATTERNS,
    REDACTED,
    JsonLogHandler,
    Redactor,
    StandardLibraryEventRecorder,
)

ORDER_ID_PATTERN = re.compile(r"ORD-[0-9]{5}")
REDACTOR = Redactor((*GENERIC_REDACTION_PATTERNS, ORDER_ID_PATTERN))
EMAIL = "lan.tran@example.test"
ORDER_ID = "ORD-20931"
TICKET_ID = "TCK-1042"
EXPORT_SCOPE = "app"
LIBRARY_LOGGER_NAME = "sqlalchemy.engine"
EXPORT_FAILURE_LOGGER_NAME = "opentelemetry.sdk._logs._internal.export"
LINE_NUMBER = 1
NANOSECONDS_PER_SECOND = 1_000_000_000
ONE_MICROSECOND_IN_NANOSECONDS = 1_000
SEVERITIES = [
    (EventName.TICKET_CREATED, SeverityNumber.INFO, "info"),
    (EventName.PERMISSION_DENIED, SeverityNumber.WARN, "warning"),
    (EventName.REQUEST_FAILED, SeverityNumber.ERROR, "error"),
]


class ExportBrokenError(Exception):
    """The failure of a broken export."""


class FailingLogRecordProcessor(LogRecordProcessor):
    """A log record processor that fails on every record, as a broken export would."""

    @override
    def on_emit(self, log_record: ReadWriteLogRecord) -> None:
        raise ExportBrokenError

    @override
    def shutdown(self) -> None:
        """Release nothing; the processor holds nothing."""

    @override
    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


class ExportedLog:
    """A logger whose JSON handler writes to a buffer and can export to an in-memory exporter."""

    def __init__(self) -> None:
        """Create the logger, its handler with the export off, and the logger provider."""
        self.stream = io.StringIO()
        self.exporter = InMemoryLogRecordExporter()
        self.provider = LoggerProvider(shutdown_on_exit=False)
        self.provider.add_log_record_processor(SimpleLogRecordProcessor(self.exporter))
        self.handler = JsonLogHandler(self.stream, REDACTOR)
        self.logger = logging.Logger("app.test", level=logging.DEBUG)
        self.logger.addHandler(self.handler)
        self.events = StandardLibraryEventRecorder(self.logger)

    def start_export(self) -> None:
        """Start the export to the in-memory exporter."""
        self.handler.start_export(self.provider.get_logger(EXPORT_SCOPE))

    def handle(self, logger_name: str, level: int, message: str, *arguments: str) -> None:
        """Pass one record of the named logger to the handler, as a library would log it."""
        record = self.logger.makeRecord(
            logger_name, level, __file__, LINE_NUMBER, message, arguments, None
        )
        self.logger.handle(record)

    def lines(self) -> list[dict[str, object]]:
        """Return every line written to the buffer, parsed."""
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def records(self) -> tuple[ReadableLogRecord, ...]:
        """Return every exported record."""
        return self.exporter.get_finished_logs()


@pytest.fixture
def unstarted_log() -> ExportedLog:
    return ExportedLog()


@pytest.fixture
def exported_log() -> ExportedLog:
    log = ExportedLog()
    log.start_export()
    return log


def to_line(exported: ReadableLogRecord) -> dict[str, object]:
    """Rebuild the stdout line from an exported record (Logs of `backend`, statement 2)."""
    record = exported.log_record
    return {
        **dict(record.attributes or {}),
        "message": record.body,
        "trace_id": format(record.trace_id, "032x"),
        "span_id": format(record.span_id, "016x"),
    }


def test_exported_record_rebuilds_its_stdout_line(exported_log: ExportedLog) -> None:
    exported_log.events.record(
        EventName.ACCOUNT_STATUS_CHANGED, ticket_id=TICKET_ID, old_is_active=True, duration_ms=12
    )

    (line,) = exported_log.lines()
    (exported,) = exported_log.records()

    assert to_line(exported) == line


def test_exported_record_has_the_message_as_body_and_no_trace_fields_as_attributes(
    exported_log: ExportedLog,
) -> None:
    exported_log.events.record(EventName.TICKET_CREATED, ticket_id=TICKET_ID)

    (exported,) = exported_log.records()

    assert exported.log_record.body == "Ticket created"
    assert set(exported.log_record.attributes or {}) == {
        "timestamp",
        "level",
        "service",
        "event",
        "ticket_id",
    }


def test_exported_record_inside_a_span_carries_the_trace_context_of_the_span(
    exported_log: ExportedLog,
) -> None:
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("test_span") as span:
        exported_log.events.record(EventName.TICKET_CREATED)
        context = span.get_span_context()

    (exported,) = exported_log.records()
    record = exported.log_record
    assert (record.trace_id, record.span_id, record.trace_flags) == (
        context.trace_id,
        context.span_id,
        context.trace_flags,
    )


def test_exported_record_outside_a_span_carries_the_trace_of_the_process_from_its_line(
    exported_log: ExportedLog,
) -> None:
    exported_log.events.record(EventName.TICKET_CREATED)

    (line,) = exported_log.lines()
    (exported,) = exported_log.records()

    record = exported.log_record
    assert (format(record.trace_id, "032x"), format(record.span_id, "016x")) == (
        line["trace_id"],
        line["span_id"],
    )
    assert record.trace_flags == TraceFlags.DEFAULT


@pytest.mark.parametrize(("event", "severity_number", "severity_text"), SEVERITIES)
def test_exported_record_has_the_severity_of_the_level_of_its_line(
    exported_log: ExportedLog,
    event: EventName,
    severity_number: SeverityNumber,
    severity_text: str,
) -> None:
    exported_log.events.record(event)

    (exported,) = exported_log.records()

    assert (exported.log_record.severity_number, exported.log_record.severity_text) == (
        severity_number,
        severity_text,
    )


def test_exported_record_has_the_creation_time_of_the_record(exported_log: ExportedLog) -> None:
    record = exported_log.logger.makeRecord(
        "app.test", logging.INFO, __file__, LINE_NUMBER, "Started", (), None
    )

    exported_log.logger.handle(record)

    (exported,) = exported_log.records()
    assert exported.log_record.timestamp == pytest.approx(
        record.created * NANOSECONDS_PER_SECOND, abs=ONE_MICROSECOND_IN_NANOSECONDS
    )


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO - 1])
def test_record_below_info_is_written_but_not_exported(
    exported_log: ExportedLog, level: int
) -> None:
    exported_log.handle("app.test", level, "Retrieval scores computed")

    assert len(exported_log.lines()) == 1
    assert exported_log.records() == ()


@pytest.mark.parametrize("logger_name", ["opentelemetry", EXPORT_FAILURE_LOGGER_NAME])
def test_record_of_an_opentelemetry_logger_is_written_but_not_exported(
    exported_log: ExportedLog, logger_name: str
) -> None:
    exported_log.handle(logger_name, logging.ERROR, "Exception while exporting logs.")

    (line,) = exported_log.lines()
    assert line["logger_name"] == logger_name
    assert exported_log.records() == ()


def test_record_of_a_logger_whose_name_only_starts_like_opentelemetry_is_exported(
    exported_log: ExportedLog,
) -> None:
    exported_log.handle("opentelemetry_bridge", logging.WARNING, "Bridge started late")

    (exported,) = exported_log.records()

    assert to_line(exported)["logger_name"] == "opentelemetry_bridge"


def test_library_warning_is_exported_with_the_redacted_fields_of_its_line(
    exported_log: ExportedLog,
) -> None:
    exported_log.handle(
        LIBRARY_LOGGER_NAME,
        logging.WARNING,
        "Key (order_id)=(%s) already exists for %s",
        ORDER_ID,
        EMAIL,
    )

    (line,) = exported_log.lines()
    (exported,) = exported_log.records()

    assert to_line(exported) == line
    assert exported.log_record.body == f"Key (order_id)=({REDACTED}) already exists for {REDACTED}"


def test_email_in_a_message_appears_neither_on_stdout_nor_in_the_export(
    exported_log: ExportedLog,
) -> None:
    exported_log.logger.warning("Sign-in failed for %s", EMAIL)

    (exported,) = exported_log.records()

    assert EMAIL not in exported_log.stream.getvalue()
    assert EMAIL not in exported.to_json()


def test_record_with_an_exception_is_exported_with_only_the_error_type(
    exported_log: ExportedLog,
) -> None:
    secret_text = "The left side of the headphones makes no sound"
    error = ValueError(secret_text)
    exc_info = (ValueError, error, None)
    record = exported_log.logger.makeRecord(
        "uvicorn.error", logging.ERROR, __file__, LINE_NUMBER, "Failure", (), exc_info
    )

    exported_log.logger.handle(record)

    (exported,) = exported_log.records()
    assert to_line(exported)["error_type"] == "ValueError"
    assert secret_text not in exported.to_json()


def test_failing_export_keeps_the_line_and_writes_its_failure_to_stdout_only(
    exported_log: ExportedLog,
) -> None:
    exported_log.provider.add_log_record_processor(FailingLogRecordProcessor())

    exported_log.events.record(EventName.TICKET_CREATED)

    (line, failure) = exported_log.lines()
    assert line["event"] == "ticket.created"
    assert (failure["level"], failure["message"], failure["error_type"]) == (
        "warning",
        "Log record export failed",
        "ExportBrokenError",
    )
    assert len(exported_log.records()) == 1


def test_handler_exports_only_the_records_after_start_export(unstarted_log: ExportedLog) -> None:
    unstarted_log.events.record(EventName.STARTUP_COMPLETED)

    unstarted_log.start_export()
    unstarted_log.events.record(EventName.TICKET_CREATED)

    (exported,) = unstarted_log.records()
    assert to_line(exported)["event"] == "ticket.created"


def test_handler_exports_nothing_after_stop_export(exported_log: ExportedLog) -> None:
    exported_log.handler.stop_export()

    exported_log.events.record(EventName.TICKET_CREATED)

    assert len(exported_log.lines()) == 1
    assert exported_log.records() == ()


def test_line_is_the_same_with_and_without_the_export(exported_log: ExportedLog) -> None:
    unexported_stream = io.StringIO()
    exported_log.logger.addHandler(JsonLogHandler(unexported_stream, REDACTOR))
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("test_span"):
        exported_log.events.record(EventName.TICKET_CREATED, ticket_id=TICKET_ID)

    assert unexported_stream.getvalue() == exported_log.stream.getvalue()
