"""The single logging setup of backend: JSON lines, allow-listed attributes, redaction (LOG-03).

Every record leaves as one JSON line with the fields of LOG-09. Only the attributes of
`ALLOWED_ATTRIBUTES` survive, as scalars (LOG-10), and every string is redacted for the
known personal-data patterns (LOG-30). Records of libraries become `log.forwarded` events
whose message is redacted and whose traceback is reduced to the error type, because a driver
message can quote a statement parameter such as an order ID. Once the composition root starts
the export, the same fields of each record from `info` up also leave as an OpenTelemetry log
record (`log_export`).
"""

import json
import logging
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TextIO, assert_never

from opentelemetry import trace

from app.platform.adapters.log_export import ExportedLogger, export_log_line, is_exported
from app.platform.domain import (
    EVENT_DESCRIPTIONS,
    SERVICE_NAME,
    TRACE_ID_FORMAT,
    EventAttributeValue,
    EventLevel,
    EventName,
)

BACKEND_LOGGER_NAME = "app"
REDACTED = "<redacted>"
# The attributes that may leave the process, besides the fixed fields of LOG-09. Each one is
# Internal data (SEC-01). An attribute that is not listed here is dropped.
ALLOWED_ATTRIBUTES = frozenset(
    {
        "ticket_id",
        "suggestion_id",
        "suggestion_part",
        "suggestion_trigger",
        "attempt_number",
        "ai_service_operation",
        "draft_status",
        "decision_type",
        "reason_code",
        "pseudonym_type",
        "stream_end_reason",
        "judgment_status",
        "judgment_end_cause",
        "wait_ms",
        "duration_ms",
        "error_type",
        "release_id",
        "model_version",
        "kb_version",
        "prompt_version",
        "account_id",
        "role",
        "target_account_id",
        "old_role",
        "new_role",
        "old_is_active",
        "new_is_active",
        "is_signed_out_elsewhere",
        "is_signed_out_everywhere",
        "operation_id",
        "http_method",
        "http_route",
        "http_status_code",
        "setting_names",
        "logger_name",
        "revision",
    }
)
# Patterns that no component defines: email addresses, and long random tokens such as a raw
# session identifier. The composition root adds the documented ID formats of commerce.
GENERIC_REDACTION_PATTERNS = (
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"[A-Za-z0-9_-]{40,}"),
)
_EVENT_KEY = "supportiq_event"
_ATTRIBUTES_KEY = "supportiq_attributes"
_SPAN_ID_FORMAT = "016x"
_TRACE_ID_BYTES = 16
_SPAN_ID_BYTES = 8
_EXPORT_FAILED_MESSAGE = "Log record export failed"
# The failure line has no source line of its own.
_NO_LINE_NUMBER = 0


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


class JsonLogHandler(logging.StreamHandler[TextIO]):
    """Write each record as one JSON line with the fields of LOG-09, and export the same fields.

    The line is written synchronously, so a crash never loses it. While the export is on, the
    same fields go to the logger of the export, which only queues them (telemetry export
    design, Shutdown, statement 5). The export is off until `start_export`, because the
    process logs before it reads its settings.
    """

    def __init__(self, stream: TextIO, redactor: Redactor) -> None:
        """Keep the stream and the redactor, with the export off.

        Args:
            stream: Where the lines go, standard output in production.
            redactor: The redactor applied to every string of the line.
        """
        super().__init__(stream)
        self._redactor = redactor
        # A library can log outside every span, as uvicorn does at startup. These IDs keep such
        # lines searchable, per process (LOG-06).
        self._process_trace: dict[str, EventAttributeValue] = {
            "trace_id": secrets.token_hex(_TRACE_ID_BYTES),
            "span_id": secrets.token_hex(_SPAN_ID_BYTES),
        }
        self._exported_logger: ExportedLogger | None = None

    def start_export(self, exported_logger: ExportedLogger) -> None:
        """Hand the fields of every later exported record to the logger of the export.

        A record is exported from `info` up, unless an `opentelemetry` logger wrote it
        (`is_exported`).

        Args:
            exported_logger: The logger of the export, from the logger provider of the process.
        """
        self.acquire()
        try:
            self._exported_logger = exported_logger
        finally:
            self.release()

    def stop_export(self) -> None:
        """Stop the export: once this returns, no record reaches the logger of the export.

        It waits for a record that is being written, so the composition root can shut the
        logger provider down right after it.
        """
        self.acquire()
        try:
            self._exported_logger = None
        finally:
            self.release()

    def emit(self, record: logging.LogRecord) -> None:
        """Write the record as one JSON line, then export the same fields if the export is on."""
        try:
            fields = self._build_fields(record)
            self._write_line(fields)
            self._export(record, fields)
        except RecursionError:
            raise
        except Exception:
            # The error policy of `logging.StreamHandler.emit`, which this method replaces: a
            # line that cannot be written never fails the code that logged.
            self.handleError(record)

    def _export(self, record: logging.LogRecord, fields: dict[str, EventAttributeValue]) -> None:
        exported_logger = self._exported_logger
        if exported_logger is None or not is_exported(record):
            return
        try:
            export_log_line(exported_logger, record, fields)
        except Exception as error:
            # An export never fails the code that logged (LOG-02). The failure becomes a line of
            # its own, which is never exported, so it cannot fail again (telemetry export
            # design, Logs of `backend`, statement 4).
            self._write_line(self._build_fields(_export_failure(error)))

    def _write_line(self, fields: dict[str, EventAttributeValue]) -> None:
        line = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
        self.stream.write(line + self.terminator)
        self.flush()

    def _build_fields(self, record: logging.LogRecord) -> dict[str, EventAttributeValue]:
        event = record.__dict__.get(_EVENT_KEY)
        line: dict[str, EventAttributeValue] = {
            "timestamp": _format_timestamp(record.created),
            "level": _level_name(record.levelno),
            "service": SERVICE_NAME,
        }
        if isinstance(event, EventName):
            line["event"] = event.value
            line["message"] = EVENT_DESCRIPTIONS[event].message
        else:
            line["event"] = EventName.LOG_FORWARDED.value
            line["message"] = self._redactor.redact(record.getMessage())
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
            **attributes: Scalar attributes. The handler drops those not allow-listed.
        """
        self._log(event, EVENT_DESCRIPTIONS[event].level, attributes)

    def record_handled_input(self, event: EventName, /, **attributes: EventAttributeValue) -> None:
        """Log one event that handled input caused, at its handled-input level.

        Args:
            event: The event from the catalog. An event without a handled-input level keeps
                its level.
            **attributes: Scalar attributes. The handler drops those not allow-listed.
        """
        description = EVENT_DESCRIPTIONS[event]
        level = description.handled_input_level or description.level
        self._log(event, level, attributes)

    def _log(
        self,
        event: EventName,
        level: EventLevel,
        attributes: Mapping[str, EventAttributeValue],
    ) -> None:
        self._logger.log(
            _level_number(level),
            EVENT_DESCRIPTIONS[event].message,
            extra={
                _EVENT_KEY: event,
                _ATTRIBUTES_KEY: _EventAttributes(tuple(sorted(attributes.items()))),
            },
        )


def configure_logging(handler: JsonLogHandler) -> logging.Logger:
    """Send every log record of the process to the handler (LOG-02, LOG-03).

    Library records below `warning` are dropped. Records of backend from `info` up are kept.
    `debug` is off, as LOG-15 requires in shared environments.

    Args:
        handler: The handler of every record. The composition root keeps it, to start the
            export once the settings are read and to stop it before the logger provider
            shuts down.

    Returns:
        The logger of backend, for `StandardLibraryEventRecorder`.
    """
    root = logging.getLogger()
    for existing in tuple(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    backend_logger = logging.getLogger(BACKEND_LOGGER_NAME)
    backend_logger.setLevel(logging.INFO)
    # Uvicorn's access log holds the raw path and query, which can hold an order ID. Request
    # logs come from the request logging middleware instead, with the route template only.
    logging.getLogger("uvicorn.access").disabled = True
    return backend_logger


def _export_failure(error: Exception) -> logging.LogRecord:
    return logging.LogRecord(
        name=__name__,
        level=logging.WARNING,
        pathname=__file__,
        lineno=_NO_LINE_NUMBER,
        msg=_EXPORT_FAILED_MESSAGE,
        args=None,
        exc_info=(type(error), error, error.__traceback__),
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
