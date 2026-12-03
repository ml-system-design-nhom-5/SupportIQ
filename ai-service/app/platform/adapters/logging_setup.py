"""The single logging setup of ai-service: JSON lines, allow-listed attributes (LOG-03).

Every record leaves as one JSON line with the fields of LOG-09. Only the attributes of
`ALLOWED_ATTRIBUTES` survive, as scalars (LOG-10), and every string is redacted for the
generic personal-data patterns (LOG-30). Records of libraries become `log.forwarded` events
that keep only a fixed message, the logger name, and the error type, because a library message
or traceback can quote a request value (LOG-29). This module follows the logging setup of
backend. When
telemetry is exported, `attach_log_export` passes the same fields of every line from `info` up
to the log export of the telemetry setup, so no path exports a record that stdout would not show
(ADR-0039, Content, statement 4).
"""

import json
import logging
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar, TextIO, assert_never

from opentelemetry import trace

from app.platform.domain import (
    EVENT_DESCRIPTIONS,
    SERVICE_NAME,
    TRACE_ID_FORMAT,
    AiServiceError,
    ErrorCode,
    EventAttributeValue,
    EventLevel,
    EventName,
    LogExport,
)

AI_SERVICE_LOGGER_NAME = "app"
REDACTED = "<redacted>"
# The attributes that may leave the process, besides the fixed fields of LOG-09. Each one is
# Internal data (SEC-01). An attribute that is not listed here is dropped.
ALLOWED_ATTRIBUTES = frozenset(
    {
        "reason_code",
        "duration_ms",
        "error_type",
        "release_id",
        "model_version",
        "kb_version",
        "prompt_version",
        "http_method",
        "http_route",
        "http_status_code",
        "setting_names",
        "file_name",
        "reason",
        "asset",
        "file_path",
        "mask_type",
        "mask_count",
        "logger_name",
        # The events of the pipeline: versions, counts, reason codes, and durations only, never
        # a text of the message, the KB, or the draft (LOG-29).
        "index_version",
        "mapping_version",
        "document_count",
        "recommendation",
        "reason_codes",
        "warning_count",
        "analysis_ms",
        "llm_ms",
        "total_ms",
        "segment_count",
        "citation_count",
        "input_token_count",
        "output_token_count",
        "cost_micro_usd",
        "judge_status",
        "judge_ms",
        "regen_count",
        "regen_outcome",
        "factual_grounding_bps",
        "intent_alignment_bps",
        "completeness_bps",
        "consistency_bps",
        "policy_compliance_bps",
    }
)
# Email addresses, and long random tokens such as the service token or an API key.
GENERIC_REDACTION_PATTERNS = (
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"[A-Za-z0-9_-]{40,}"),
)
# The root logger of OpenTelemetry Python, whose records are written to stdout only.
_OPENTELEMETRY_LOGGER_NAME = "opentelemetry"
# The logger of a failed log export, whose lines are written to stdout only, as `log.forwarded`
# with the logger name and the error type, like the record of a library.
_EXPORT_FAILURE_LOGGER_NAME = f"{AI_SERVICE_LOGGER_NAME}.log_export"
_EXPORT_FAILURE_MESSAGE = "A log record could not be exported, so it is dropped"
_EVENT_KEY = "supportiq_event"
_ATTRIBUTES_KEY = "supportiq_attributes"
_SPAN_ID_FORMAT = "016x"
_TRACE_ID_BYTES = 16
_SPAN_ID_BYTES = 8


class LoggingNotConfiguredError(AiServiceError):
    """The log export was attached before `configure_logging` ran: a defect of the wiring."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(self) -> None:
        """Build the error with its fixed message."""
        super().__init__("The log export needs the JSON lines of configure_logging first.")


@dataclass(frozen=True, slots=True)
class _EventAttributes:
    values: tuple[tuple[str, EventAttributeValue], ...]


class Redactor:
    """Replace every match of the known personal-data patterns with `REDACTED`."""

    def __init__(self, patterns: Iterable[re.Pattern[str]]) -> None:
        """Keep the patterns.

        Args:
            patterns: The patterns to redact, applied in order.
        """
        self._patterns = tuple(patterns)

    def redact(self, text: str) -> str:
        """Return the text with every known pattern replaced.

        Args:
            text: Any text that leaves the process.

        Returns:
            The redacted text.
        """
        for pattern in self._patterns:
            text = pattern.sub(REDACTED, text)
        return text


class JsonLogFormatter(logging.Formatter):
    """Format a record as one JSON line with the fields of LOG-09."""

    def __init__(self, redactor: Redactor) -> None:
        """Keep the redactor.

        Args:
            redactor: The redactor applied to every string of the line.
        """
        super().__init__()
        self._redactor = redactor
        # A library can log outside every request, as uvicorn does at startup. These IDs keep
        # such lines searchable, per process (LOG-06).
        self._process_trace: dict[str, EventAttributeValue] = {
            "trace_id": secrets.token_hex(_TRACE_ID_BYTES),
            "span_id": secrets.token_hex(_SPAN_ID_BYTES),
        }

    def format(self, record: logging.LogRecord) -> str:
        """Return the record as one JSON line.

        Args:
            record: The record to format.

        Returns:
            The JSON line, without a line break.
        """
        return json.dumps(self.fields(record), ensure_ascii=False, separators=(",", ":"))

    def fields(self, record: logging.LogRecord) -> dict[str, EventAttributeValue]:
        """Return the fields of the line of a record, after the allow-list and the redaction.

        The JSON line and the exported log record both come from these fields, so an export
        holds exactly what stdout shows (ADR-0039, Content, statement 4).

        Args:
            record: The record.

        Returns:
            The fields of LOG-09 and the allow-listed attributes, by name.
        """
        event = record.__dict__.get(_EVENT_KEY)
        line: dict[str, EventAttributeValue] = {
            "timestamp": _format_timestamp(record.created),
            "level": _level_name(record.levelno),
            "service": SERVICE_NAME,
        }
        # The text of a library record is never kept, only the fixed message of `log.forwarded`:
        # no redaction pattern covers every value that it can quote (LOG-29).
        name = event if isinstance(event, EventName) else EventName.LOG_FORWARDED
        line["event"] = name.value
        line["message"] = EVENT_DESCRIPTIONS[name].message
        if name is EventName.LOG_FORWARDED:
            line["logger_name"] = record.name
        line.update(_trace_fields(self._process_trace))
        line.update(self._allowed_attributes(record))
        if record.exc_info is not None and record.exc_info[0] is not None:
            line["error_type"] = record.exc_info[0].__qualname__
        return line

    def _allowed_attributes(self, record: logging.LogRecord) -> dict[str, EventAttributeValue]:
        attributes = record.__dict__.get(_ATTRIBUTES_KEY)
        if not isinstance(attributes, _EventAttributes):
            return {}
        return {
            name: self._redactor.redact(value) if isinstance(value, str) else value
            for name, value in attributes.values
            if name in ALLOWED_ATTRIBUTES
        }


class LogExportHandler(logging.Handler):
    """Pass the fields of each line from `info` up to the log export, after stdout has it.

    Records of the loggers under `opentelemetry` are written to stdout only, so an export
    failure is never exported again (ADR-0039, Content, statement 4).
    """

    def __init__(self, formatter: JsonLogFormatter, export: LogExport) -> None:
        """Keep the formatter of the stdout line and the export.

        Args:
            formatter: The formatter of the stdout handler, so both build the same fields.
            export: Where the fields go.
        """
        super().__init__(logging.INFO)
        self._json = formatter
        self._export = export
        self.addFilter(_is_not_opentelemetry)

    def emit(self, record: logging.LogRecord) -> None:
        """Pass the fields of the record to the export, which queues it without I/O.

        It never raises: the logging call of a request would receive the error, and an export
        never fails a request (LOG-02; ADR-0039, Reliability, statement 2). A failure is logged
        once, to stdout only, with a fixed message and its error type, never the record. The
        record of `handleError` is not used, because it prints the message and its arguments.

        Args:
            record: The record that the stdout handler has written.
        """
        try:
            self._export.export(
                self._json.fields(record), created=record.created, level_number=record.levelno
            )
        # The one catch-all of the log export, as in a top-level task runner (PY-21): it logs
        # the error type once and drops the record.
        except Exception:
            logging.getLogger(_EXPORT_FAILURE_LOGGER_NAME).warning(
                _EXPORT_FAILURE_MESSAGE, exc_info=True
            )


class StandardLibraryEventRecorder:
    """Implement the `EventRecorder` port with the standard `logging` module."""

    def __init__(self, logger: logging.Logger) -> None:
        """Keep the logger.

        Args:
            logger: The logger from `configure_logging`.
        """
        self._logger = logger

    def record(self, event: EventName, /, **attributes: EventAttributeValue) -> None:
        """Log one event of the catalog with its fixed level and message.

        Args:
            event: The event from the catalog.
            **attributes: Scalar attributes. The formatter drops those not allow-listed.
        """
        description = EVENT_DESCRIPTIONS[event]
        self._logger.log(
            _level_number(description.level),
            description.message,
            extra={
                _EVENT_KEY: event,
                _ATTRIBUTES_KEY: _EventAttributes(tuple(sorted(attributes.items()))),
            },
        )


def configure_logging(stream: TextIO, redactor: Redactor) -> logging.Logger:
    """Send every log record of the process to the stream as JSON lines (LOG-02, LOG-03).

    Library records below `warning` are dropped. Records of ai-service from `info` up are
    kept. `debug` is off, as LOG-15 requires in shared environments.

    Args:
        stream: Where the lines go, standard output in production.
        redactor: The redactor applied to every string.

    Returns:
        The logger of ai-service, for `StandardLibraryEventRecorder`.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter(redactor))
    root = logging.getLogger()
    for existing in tuple(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    service_logger = logging.getLogger(AI_SERVICE_LOGGER_NAME)
    service_logger.setLevel(logging.INFO)
    # Uvicorn's access log holds the raw path and query. Request logs come from the request
    # logging middleware instead, with the route template only.
    logging.getLogger("uvicorn.access").disabled = True
    return service_logger


def attach_log_export(export: LogExport) -> None:
    """Export every line of the process from `info` up, besides writing it to stdout.

    The export handler goes after the stdout handler of `configure_logging`, so each line is
    written to stdout first and at once; only the export runs in the background (telemetry
    export and dashboards design, Shutdown, statement 5).

    Args:
        export: The log export of the telemetry setup.

    Raises:
        LoggingNotConfiguredError: `configure_logging` has not set up the stdout handler.
    """
    root = logging.getLogger()
    formatters = [
        handler.formatter
        for handler in root.handlers
        if isinstance(handler.formatter, JsonLogFormatter)
    ]
    if not formatters:
        raise LoggingNotConfiguredError
    root.addHandler(LogExportHandler(formatters[0], export))


def detach_log_export() -> None:
    """Stop the log export before its provider shuts down; stdout keeps every line."""
    root = logging.getLogger()
    for handler in tuple(root.handlers):
        if isinstance(handler, LogExportHandler):
            root.removeHandler(handler)


def _is_not_opentelemetry(record: logging.LogRecord) -> bool:
    # A record of the export itself stays on stdout too, so a failing export never loops.
    if record.name == _EXPORT_FAILURE_LOGGER_NAME:
        return False
    return record.name != _OPENTELEMETRY_LOGGER_NAME and not record.name.startswith(
        f"{_OPENTELEMETRY_LOGGER_NAME}."
    )


def _format_timestamp(created: float) -> str:
    moment = datetime.fromtimestamp(created, UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _trace_fields(process_trace: dict[str, EventAttributeValue]) -> dict[str, EventAttributeValue]:
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return process_trace
    return {
        "trace_id": format(span_context.trace_id, TRACE_ID_FORMAT),
        "span_id": format(span_context.span_id, _SPAN_ID_FORMAT),
    }


def _level_name(level_number: int) -> str:
    if level_number >= logging.ERROR:
        return EventLevel.ERROR.value
    if level_number >= logging.WARNING:
        return EventLevel.WARNING.value
    if level_number >= logging.INFO:
        return EventLevel.INFO.value
    return EventLevel.DEBUG.value


def _level_number(level: EventLevel) -> int:
    match level:
        case EventLevel.DEBUG:
            return logging.DEBUG
        case EventLevel.INFO:
            return logging.INFO
        case EventLevel.WARNING:
            return logging.WARNING
        case EventLevel.ERROR:
            return logging.ERROR
        case _:
            assert_never(level)
