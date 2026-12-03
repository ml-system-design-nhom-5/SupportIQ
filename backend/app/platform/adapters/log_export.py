"""The export of the log lines of backend as OpenTelemetry log records (LOG-01).

The logging setup builds the fields of each line once, after the allow-list and the redaction,
and writes the line to stdout. This module turns the same fields into one log record and hands
it to the logger of the export, whose batch log record processor exports it in the background
(telemetry export design, Logs of `backend` and Shutdown, statement 5). It also creates that
logger provider and its OTLP exporter. The log modules of OpenTelemetry Python are not declared
stable, so this is the only module that imports them, at the pinned 1.45.x versions (Shutdown,
statement 6).
"""

import logging
from collections.abc import Mapping
from typing import assert_never

from opentelemetry import trace
from opentelemetry._logs import Logger, SeverityNumber
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider, LogRecordLimits
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.trace import NonRecordingSpan, SpanContext

from app.platform.adapters.telemetry import (
    ATTRIBUTE_COUNT_LIMIT,
    BATCH_EXPORT_TIMEOUT_MS,
    EXPORT_BATCH_SIZE,
    LOGS_PATH,
    export_headers,
    export_session,
    signal_endpoint,
)
from app.platform.domain import MILLISECONDS_PER_SECOND, EventAttributeValue, EventLevel

# The fields of a line that are not attributes of its log record: the body and the trace context.
_BODY_FIELD = "message"
_TRACE_ID_FIELD = "trace_id"
_SPAN_ID_FIELD = "span_id"
_RECORD_FIELDS = frozenset({_BODY_FIELD, _TRACE_ID_FIELD, _SPAN_ID_FIELD})
_LEVEL_FIELD = "level"
_LOWEST_EXPORTED_LEVEL = logging.INFO
# The loggers of the OpenTelemetry SDK and exporters, which report export failures.
_OPENTELEMETRY_LOGGER_NAME = "opentelemetry"
_HEXADECIMAL_BASE = 16
_NANOSECONDS_PER_SECOND = 1_000_000_000
# The documented defaults of the SDK, given as arguments so that no `OTEL_BLRP_*` variable
# can change them.
_LOG_BATCH_QUEUE_SIZE = 2_048
_LOG_BATCH_DELAY_MS = 1_000
# The name of the logger that receives the exported records.
EXPORTED_LOGGER_NAME = "app"

# The logger that receives the exported records, from the logger provider of the process.
type ExportedLogger = Logger
# The provider of that logger, so that no other module imports the log modules of the SDK.
type ExportingLoggerProvider = LoggerProvider


def is_exported(record: logging.LogRecord) -> bool:
    """Tell whether a record leaves the process as a log record, besides its stdout line.

    Records from `info` up are exported, as `debug` stays off in shared environments (LOG-15).
    Records of the `opentelemetry` loggers stay on stdout, so an export failure is never
    exported and cannot fail again (telemetry export design, Logs of `backend`, statements 3
    and 4).
    """
    is_of_opentelemetry = record.name == _OPENTELEMETRY_LOGGER_NAME or record.name.startswith(
        f"{_OPENTELEMETRY_LOGGER_NAME}."
    )
    return record.levelno >= _LOWEST_EXPORTED_LEVEL and not is_of_opentelemetry


def export_log_line(
    exported_logger: ExportedLogger,
    record: logging.LogRecord,
    fields: Mapping[str, EventAttributeValue],
) -> None:
    """Hand the fields of one stdout line to the logger of the export as one log record.

    The body is the `message` of the line, `trace_id` and `span_id` become the trace context
    of the record, so Grafana links the line to its trace, and every other field becomes an
    attribute with the same name and value (telemetry export design, Logs of `backend`,
    statement 2). The logger only queues the record for its log record processor.

    Args:
        exported_logger: The logger of the export.
        record: The record of the line, for its creation time.
        fields: The fields of the line, after the allow-list and the redaction (LOG-09).
    """
    level = EventLevel(fields[_LEVEL_FIELD])
    exported_logger.emit(
        timestamp=int(record.created * _NANOSECONDS_PER_SECOND),
        context=_trace_context(fields),
        severity_number=_severity_number(level),
        severity_text=level.value,
        body=fields[_BODY_FIELD],
        attributes={name: value for name, value in fields.items() if name not in _RECORD_FIELDS},
    )


def create_otlp_log_exporter(
    endpoint: str, *, timeout_ms: int, authorization: str | None
) -> LogRecordExporter:
    """Create the OTLP/HTTP exporter of log records.

    Args:
        endpoint: The base URL of the destination; the exporter adds `/v1/logs`.
        timeout_ms: The longest wait for one export (ERR-09).
        authorization: The value of the `Authorization` header of every export, a secret, or
            None to send no such header.
    """
    return OTLPLogExporter(
        endpoint=signal_endpoint(endpoint, LOGS_PATH),
        timeout=timeout_ms / MILLISECONDS_PER_SECOND,
        headers=export_headers(authorization),
        compression=Compression.NoCompression,
        session=export_session(),
    )


def create_logger_provider(
    exporter: LogRecordExporter, resource: Resource
) -> ExportingLoggerProvider:
    """Create the logger provider whose batch processor exports the log records.

    Args:
        exporter: Where the log records go.
        resource: The resource of every log record, from `telemetry_resource`.

    Returns:
        The provider, never installed as a global. The composition root shuts it down.
    """
    provider = LoggerProvider(
        resource=resource,
        shutdown_on_exit=False,
        log_record_limits=LogRecordLimits(
            max_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_attribute_length=LogRecordLimits.UNSET,
            max_log_record_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_log_record_attribute_length=LogRecordLimits.UNSET,
        ),
    )
    provider.add_log_record_processor(
        BatchLogRecordProcessor(
            exporter,
            schedule_delay_millis=_LOG_BATCH_DELAY_MS,
            max_export_batch_size=EXPORT_BATCH_SIZE,
            export_timeout_millis=BATCH_EXPORT_TIMEOUT_MS,
            max_queue_size=_LOG_BATCH_QUEUE_SIZE,
        )
    )
    return provider


def _trace_context(fields: Mapping[str, EventAttributeValue]) -> Context:
    span_context = SpanContext(
        trace_id=int(str(fields[_TRACE_ID_FIELD]), _HEXADECIMAL_BASE),
        span_id=int(str(fields[_SPAN_ID_FIELD]), _HEXADECIMAL_BASE),
        is_remote=False,
        # The line carries the IDs of the current span, so the flags are that span's. Outside
        # a span, they are the default flags of the invalid span: no trace was sampled.
        trace_flags=trace.get_current_span().get_span_context().trace_flags,
    )
    return trace.set_span_in_context(NonRecordingSpan(span_context), Context())


def _severity_number(level: EventLevel) -> SeverityNumber:
    match level:
        case EventLevel.DEBUG:
            return SeverityNumber.DEBUG
        case EventLevel.INFO:
            return SeverityNumber.INFO
        case EventLevel.WARNING:
            return SeverityNumber.WARN
        case EventLevel.ERROR:
            return SeverityNumber.ERROR
        case _:
            assert_never(level)
