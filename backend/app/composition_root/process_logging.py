"""The logging of the `backend` process: redacted JSON lines on standard output (LOG-02)."""

import sys
from dataclasses import dataclass

from app.commerce import (
    ORDER_ID_PATTERN,
    PHONE_PATTERN,
    TRACKING_CODE_PATTERN,
    TRANSACTION_ID_PATTERN,
)
from app.platform import EventRecorder
from app.platform.adapters.logging_setup import (
    GENERIC_REDACTION_PATTERNS,
    JsonLogHandler,
    Redactor,
    StandardLibraryEventRecorder,
    configure_logging,
)


@dataclass(frozen=True, slots=True)
class ProcessLogging:
    """The logging of the process, set up before the settings are read.

    Attributes:
        events: Records the events of the catalog.
        handler: Writes every line to standard output; `serve` starts and stops its export
            (telemetry export design, Logs of `backend`).
    """

    events: EventRecorder
    handler: JsonLogHandler


def configure_process_logging() -> ProcessLogging:
    """Send every log record of the process to standard output as JSON lines (LOG-02)."""
    handler = JsonLogHandler(sys.stdout, build_redactor())
    return ProcessLogging(StandardLibraryEventRecorder(configure_logging(handler)), handler)


def build_redactor() -> Redactor:
    """Combine the generic patterns with the documented ID formats of commerce (LOG-30).

    Returns:
        The redactor of every log line.
    """
    return Redactor(
        (
            *GENERIC_REDACTION_PATTERNS,
            ORDER_ID_PATTERN,
            TRACKING_CODE_PATTERN,
            TRANSACTION_ID_PATTERN,
            PHONE_PATTERN,
        )
    )
