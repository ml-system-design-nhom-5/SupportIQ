"""The port of the log export: where the fields of each exported log line go (ADR-0039)."""

from collections.abc import Mapping
from typing import Protocol

from app.platform.domain.events import EventAttributeValue


class LogExport(Protocol):
    """Queue log records that hold exactly the fields of their stdout lines (LOG-02, LOG-03)."""

    def export(
        self, fields: Mapping[str, EventAttributeValue], *, created: float, level_number: int
    ) -> None:
        """Queue one log record with exactly the fields of its stdout line.

        Args:
            fields: The fields of the line, after the allow-list and the redaction.
            created: When the record was made, in seconds since the epoch.
            level_number: The level of the record, as the `logging` module numbers it.
        """
        ...
