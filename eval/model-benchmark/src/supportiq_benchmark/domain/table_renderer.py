"""Pure tabular terminal formatter producing clean comparison tables."""

from collections.abc import Sequence

from supportiq_benchmark.domain.models import (
    BenchmarkSuite,
    EvaluatedModelOutcome,
    ModelOutcome,
    RoutingThresholds,
    SystemDimensionRow,
)

__all__ = ("render_terminal_report",)

_DEFAULT_DECIMAL_FORMAT = "{:.4f}"
_PERCENT_FORMAT = "{:.1f}%"
_MILLISECONDS_FORMAT = "{:.2f}"
_THROUGHPUT_FORMAT = "{:.0f}"
_PERCENT_SCALE = 100.0
_QUALITY_NUMERIC_START = 2
_QUALITY_COL_COUNT = 10
_ROBUSTNESS_NUMERIC_START = 1
_ROBUSTNESS_COL_COUNT = 9
_CELL_PADDING = 2


def render_terminal_report(
    suite: BenchmarkSuite,
    thresholds: RoutingThresholds,
    cpu_threads: int,
    outcomes: Sequence[ModelOutcome],
    dimension_rows: Sequence[SystemDimensionRow],
) -> str:
    """Format benchmark summary header and all three clean terminal tables."""
    sections = [
        _render_header(suite, thresholds, cpu_threads),
        "",
        "Table 1: ML Quality & Calibration (Same inputs, zero test tuning)",
        _render_quality_table(outcomes),
        "",
        "Table 2: ML Robustness, Safety & CPU Latency",
        _render_robustness_table(outcomes),
        "",
        "Table 3: 8-Dimension System Coverage (Live ML + Honest Unmeasured Boundaries)",
        _render_dimension_table(dimension_rows),
        _render_unavailable_notes(outcomes),
    ]
    return "\n".join(line for line in sections if line is not None).rstrip() + "\n"


def _render_header(
    suite: BenchmarkSuite,
    thresholds: RoutingThresholds,
    cpu_threads: int,
) -> str:
    return (
        f"SupportIQ Benchmark | Dataset: {suite.name} "
        f"(clean={len(suite.cases)}, noise={len(suite.noise_cases)}, oos={len(suite.oos_cases)}) | "
        f"Thresholds: tau={thresholds.min_top_probability:.2f}, "
        f"delta={thresholds.min_top_two_gap:.2f} | CPU threads={cpu_threads}"
    )


def _render_quality_table(outcomes: Sequence[ModelOutcome]) -> str:
    headers = (
        "Model",
        "Origin",
        "Acc",
        "F1-All",
        "F1-12",
        "FR-05",
        "ECE",
        "NLL",
        "Brier",
        "Overlap",
    )
    rows: list[tuple[str, ...]] = []
    for outcome in outcomes:
        if isinstance(outcome, EvaluatedModelOutcome):
            report = outcome.report
            rows.append(
                (
                    outcome.spec.display_name,
                    outcome.spec.provenance.value,
                    _DEFAULT_DECIMAL_FORMAT.format(report.accuracy),
                    _DEFAULT_DECIMAL_FORMAT.format(report.macro_f1_present),
                    _DEFAULT_DECIMAL_FORMAT.format(report.in_scope_macro_f1),
                    _DEFAULT_DECIMAL_FORMAT.format(report.supported_boundary_accuracy),
                    _opt_float(report.ece_15, _DEFAULT_DECIMAL_FORMAT),
                    _opt_float(report.nll, _DEFAULT_DECIMAL_FORMAT),
                    _opt_float(report.brier, _DEFAULT_DECIMAL_FORMAT),
                    _opt_pct(report.near_duplicate_ratio),
                )
            )
            continue
        status_tag = outcome.status.upper()
        rows.append(
            (
                outcome.spec.display_name,
                outcome.spec.provenance.value,
                status_tag,
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
            )
        )
    return _format_table(
        headers,
        rows,
        right_align_indices=frozenset(range(_QUALITY_NUMERIC_START, _QUALITY_COL_COUNT)),
    )


def _render_robustness_table(outcomes: Sequence[ModelOutcome]) -> str:
    headers = (
        "Model",
        "CleanF1",
        "NoisyF1",
        "Drop",
        "OOSFlag",
        "Unsafe",
        "p50(ms)",
        "p95(ms)",
        "Items/s",
    )
    rows: list[tuple[str, ...]] = []
    for outcome in outcomes:
        if isinstance(outcome, EvaluatedModelOutcome):
            report = outcome.report
            rows.append(
                (
                    outcome.spec.display_name,
                    _DEFAULT_DECIMAL_FORMAT.format(report.macro_f1_present),
                    _DEFAULT_DECIMAL_FORMAT.format(report.noisy_macro_f1),
                    _DEFAULT_DECIMAL_FORMAT.format(report.noisy_drop),
                    _opt_pct(report.oos_flagged_rate),
                    "N/A" if report.unsafe_draft_count is None else str(report.unsafe_draft_count),
                    _MILLISECONDS_FORMAT.format(report.latency_p50_ms),
                    _MILLISECONDS_FORMAT.format(report.latency_p95_ms),
                    _THROUGHPUT_FORMAT.format(report.throughput_items_per_sec),
                )
            )
            continue
        rows.append(
            (
                outcome.spec.display_name,
                outcome.status.upper(),
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
                "-",
            )
        )
    return _format_table(
        headers,
        rows,
        right_align_indices=frozenset(range(_ROBUSTNESS_NUMERIC_START, _ROBUSTNESS_COL_COUNT)),
    )


def _render_dimension_table(dimension_rows: Sequence[SystemDimensionRow]) -> str:
    headers = ("Dimension", "Req", "Target", "Observed", "Status")
    rows = [
        (row.dimension, row.requirement, row.target, row.observed, row.status.value)
        for row in dimension_rows
    ]
    return _format_table(headers, rows, right_align_indices=frozenset())


def _render_unavailable_notes(outcomes: Sequence[ModelOutcome]) -> str | None:
    missing_notes = [
        f"- {outcome.spec.display_name} [{outcome.status.upper()}]: {outcome.reason}"
        for outcome in outcomes
        if not isinstance(outcome, EvaluatedModelOutcome)
    ]
    if not missing_notes:
        return None
    return "\nNotes:\n" + "\n".join(missing_notes)


def _format_table(
    headers: tuple[str, ...],
    rows: Sequence[tuple[str, ...]],
    *,
    right_align_indices: frozenset[int],
) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))
    border = "+" + "+".join("-" * (width + _CELL_PADDING) for width in widths) + "+"
    header_line = _format_row(headers, widths, right_align_indices=frozenset())
    body_lines = [_format_row(row, widths, right_align_indices=right_align_indices) for row in rows]
    return "\n".join([border, header_line, border, *body_lines, border])


def _format_row(
    cells: Sequence[str],
    widths: Sequence[int],
    *,
    right_align_indices: frozenset[int],
) -> str:
    formatted = [
        cell.rjust(widths[idx]) if idx in right_align_indices else cell.ljust(widths[idx])
        for idx, cell in enumerate(cells)
    ]
    return "| " + " | ".join(formatted) + " |"


def _opt_float(value: float | None, fmt: str) -> str:
    return "N/A" if value is None else fmt.format(value)


def _opt_pct(ratio: float | None) -> str:
    return "N/A" if ratio is None else _PERCENT_FORMAT.format(ratio * _PERCENT_SCALE)
