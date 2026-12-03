"""Reading the exported log records and metric readings, for the guardrail tests (TEST-26).

The log records go through the same handler as the stdout lines, to an in-memory exporter.
The readings go through the meter provider and Views of `backend`, to the in-memory reader of
the `exported_metrics` fixture (telemetry export design, Errors and guardrails).
"""

from dataclasses import dataclass

from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from app.platform.adapters.logging_setup import JsonLogHandler

EXPORTED_LOGGER_NAME = "guardrail"


@dataclass(frozen=True, slots=True)
class LogExport:
    """An export of log records that keeps them in memory.

    Attributes:
        exporter: Holds every exported record.
        provider: The logger provider of the export.
    """

    exporter: InMemoryLogRecordExporter
    provider: LoggerProvider


def start_log_export(handler: JsonLogHandler) -> LogExport:
    """Make the handler export every record it writes, to memory, as `serve` does.

    Args:
        handler: The handler of the test's log lines.

    Returns:
        The export, whose exporter holds the records.
    """
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider(shutdown_on_exit=False)
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler.start_export(provider.get_logger(EXPORTED_LOGGER_NAME))
    return LogExport(exporter, provider)


def log_records_as_text(export: LogExport) -> str:
    """Write the body and the attributes of every exported log record as one text.

    Returns:
        The text that a guardrail test searches.
    """
    return repr(
        [
            (finished.log_record.body, dict(finished.log_record.attributes or {}))
            for finished in export.exporter.get_finished_logs()
        ]
    )


def metric_attributes(reader: InMemoryMetricReader) -> dict[str, list[dict[str, object]]]:
    """Return the attributes of every data point of every metric that the reader collects.

    Args:
        reader: The reader of `exported_metrics`.

    Returns:
        The attributes of each data point, by metric name.
    """
    data = reader.get_metrics_data()
    if data is None:
        return {}
    return {
        metric.name: [dict(point.attributes or {}) for point in metric.data.data_points]
        for resource_metrics in data.resource_metrics
        for scope_metrics in resource_metrics.scope_metrics
        for metric in scope_metrics.metrics
    }
