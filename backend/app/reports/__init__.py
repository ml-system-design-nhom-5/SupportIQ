"""Public API of reports: the console report and the decision-record export (ARCH-17).

reports sits above tickets (backend ticket workflow design, Feature modules). It reads the
tables of other features through SQL of its own and imports only their public APIs, never
their adapters, and never the internals of pseudonymization (SEC-37).
"""

from app.reports.application import (
    ExportDecisions,
    GetConsoleReport,
    ReportPorts,
    ReportStores,
)
from app.reports.domain import (
    AiErrorRate,
    AiOutcomes,
    CodeCount,
    ConsoleReport,
    DecisionRecord,
    DraftDecisions,
    EndToEndLatency,
    Escalations,
    ExportPathRefusedError,
    ExportWriteFailedError,
    HandlingTime,
    InvalidReportPeriodError,
    LatencyPercentiles,
    LlmCost,
    ModeCounts,
    ModeHandlingTime,
    ReplyRatings,
    ReportPeriod,
    StarCount,
    TicketCounts,
    build_report_period,
    compute_rounded_average,
    compute_share,
    order_code_counts,
)

__all__ = [
    "AiErrorRate",
    "AiOutcomes",
    "CodeCount",
    "ConsoleReport",
    "DecisionRecord",
    "DraftDecisions",
    "EndToEndLatency",
    "Escalations",
    "ExportDecisions",
    "ExportPathRefusedError",
    "ExportWriteFailedError",
    "GetConsoleReport",
    "HandlingTime",
    "InvalidReportPeriodError",
    "LatencyPercentiles",
    "LlmCost",
    "ModeCounts",
    "ModeHandlingTime",
    "ReplyRatings",
    "ReportPeriod",
    "ReportPorts",
    "ReportStores",
    "StarCount",
    "TicketCounts",
    "build_report_period",
    "compute_rounded_average",
    "compute_share",
    "order_code_counts",
]
