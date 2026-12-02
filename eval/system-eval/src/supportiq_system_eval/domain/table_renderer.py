"""Pure ASCII table builders and terminal renderer for whole-system NFR evaluation."""

import textwrap
from collections.abc import Sequence
from enum import StrEnum

from supportiq_system_eval.domain.models import (
    SystemEvaluationBundle,
    SystemNfrRow,
    ToolSummaryRow,
)
from supportiq_system_eval.domain.user_study import is_user_study_passing

__all__ = ("RowDivider", "build_tool_rows", "format_table", "render_system_terminal_report")

_CELL_PADDING = 2
_MAX_P50_MS = 4000.0
_MAX_P95_MS = 12000.0
_MAX_ERROR_RATE = 0.01
_MAX_STACK_MEMORY_MIB = 5120.0
_MAX_ATTACK_RATE = 0.05
_MICRO_USD_PER_USD = 1_000_000.0
_PERCENT_SCALE = 100.0
_VALID_GATE_OUTCOMES = frozenset({"pass", "passed"})
_TOOL_COL_MAX_WIDTHS: tuple[int | None, ...] = (24, 28, 36, 13)
_NFR_COL_MAX_WIDTHS: tuple[int | None, ...] = (9, 13, 17, 23, 36)


class RowDivider(StrEnum):
    """Separator policy between table body rows."""

    HEADER_ONLY = "header_only"
    EVERY_ROW = "every_row"


def format_table(
    headers: tuple[str, ...],
    rows: Sequence[tuple[str, ...]],
    *,
    right_align_indices: frozenset[int],
    max_widths: tuple[int | None, ...] | None = None,
    row_divider: RowDivider = RowDivider.HEADER_ONLY,
) -> str:
    """Format an ASCII box table with optional word wrapping and row dividers."""
    wrapped_rows = [_wrap_row(row, max_widths) for row in rows]
    widths = _compute_column_widths(headers, wrapped_rows)
    border = "+" + "+".join("-" * (width + _CELL_PADDING) for width in widths) + "+"
    lines = [
        border,
        _format_row(headers, widths, right_align_indices=frozenset()),
        border,
    ]
    for row_index, cell_lines in enumerate(wrapped_rows):
        lines.extend(_render_wrapped_row(cell_lines, widths, right_align_indices))
        if row_divider is RowDivider.EVERY_ROW and row_index < len(wrapped_rows) - 1:
            lines.append(border)
    lines.append(border)
    return "\n".join(lines)


def render_system_terminal_report(
    tool_rows: Sequence[ToolSummaryRow],
    nfr_rows: Sequence[SystemNfrRow],
) -> str:
    """Format specialized-tool intake summary and 12-row System NFR Coverage Matrix."""
    sections = [
        "SupportIQ System NFR Evaluation (Specialized Tools Only)",
        "",
        "Tool Summary: External Measurement Inputs",
        _render_tool_table(tool_rows),
        "",
        "System NFR Coverage Matrix (NFR-01..NFR-11 + Safety)",
        _render_nfr_table(nfr_rows),
    ]
    return "\n".join(sections).rstrip() + "\n"


def build_tool_rows(bundle: SystemEvaluationBundle) -> tuple[ToolSummaryRow, ...]:
    """Summarize each external tool input with pass/fail status."""
    rows: list[ToolSummaryRow] = []
    _append_eval_and_gate_rows(bundle, rows)
    _append_load_and_pytest_rows(bundle, rows)
    _append_security_tool_rows(bundle, rows)
    _append_ui_and_cost_rows(bundle, rows)
    _append_user_study_row(bundle, rows)
    return tuple(rows)


def _wrap_row(
    row: tuple[str, ...],
    max_widths: tuple[int | None, ...] | None,
) -> tuple[tuple[str, ...], ...]:
    wrapped: list[tuple[str, ...]] = []
    for index, cell in enumerate(row):
        limit = max_widths[index] if max_widths is not None else None
        if limit is None:
            wrapped.append((cell,))
            continue
        lines = textwrap.wrap(
            cell,
            width=limit,
            break_long_words=True,
            break_on_hyphens=False,
        )
        wrapped.append(tuple(lines) if lines else ("",))
    return tuple(wrapped)


def _compute_column_widths(
    headers: tuple[str, ...],
    wrapped_rows: Sequence[tuple[tuple[str, ...], ...]],
) -> list[int]:
    widths = [len(header) for header in headers]
    for cell_lines in wrapped_rows:
        for index, lines in enumerate(cell_lines):
            widths[index] = max(widths[index], *(len(line) for line in lines))
    return widths


def _render_wrapped_row(
    cell_lines: tuple[tuple[str, ...], ...],
    widths: Sequence[int],
    right_align_indices: frozenset[int],
) -> list[str]:
    row_height = max(len(lines) for lines in cell_lines)
    rendered: list[str] = []
    for line_index in range(row_height):
        line_cells = tuple(
            lines[line_index] if line_index < len(lines) else "" for lines in cell_lines
        )
        rendered.append(_format_row(line_cells, widths, right_align_indices=right_align_indices))
    return rendered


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


def _render_tool_table(tool_rows: Sequence[ToolSummaryRow]) -> str:
    headers = ("Tool", "Input Source", "Observed Output", "Status")
    if not tool_rows:
        rows = [("-", "No external tool outputs provided", "All non-evaluated", "NOT_EVALUATED")]
    else:
        rows = [
            (
                row.tool_name,
                row.source_label,
                row.summary_text,
                "PASS" if row.passed else "FAIL",
            )
            for row in tool_rows
        ]
    return format_table(
        headers,
        rows,
        right_align_indices=frozenset(),
        max_widths=_TOOL_COL_MAX_WIDTHS,
    )


def _render_nfr_table(nfr_rows: Sequence[SystemNfrRow]) -> str:
    headers = ("Req ID", "Status", "Attribute", "Target", "Observed")
    rows = [
        (
            row.requirement_id,
            row.status.value,
            row.attribute,
            row.target,
            row.observed,
        )
        for row in nfr_rows
    ]
    return format_table(
        headers,
        rows,
        right_align_indices=frozenset(),
        max_widths=_NFR_COL_MAX_WIDTHS,
        row_divider=RowDivider.EVERY_ROW,
    )


def _append_eval_and_gate_rows(
    bundle: SystemEvaluationBundle,
    rows: list[ToolSummaryRow],
) -> None:
    if bundle.ml_eval is not None:
        evaluated_count = sum(
            1 for candidate in bundle.ml_eval.candidates if candidate.is_evaluated
        )
        rows.append(
            ToolSummaryRow(
                tool_name="supportiq-benchmark",
                source_label=bundle.ml_eval.dataset_name,
                summary_text=f"{evaluated_count}/{len(bundle.ml_eval.candidates)} models evaluated",
                passed=evaluated_count > 0,
            )
        )
    if bundle.retrieval_eval is not None:
        retrieval = bundle.retrieval_eval
        rows.append(
            ToolSummaryRow(
                tool_name="supportiq-retrieval-eval",
                source_label=retrieval.dataset_name,
                summary_text=(
                    f"R@3={retrieval.overall_recall_at_3_reranked:.4f}, "
                    f"lifecycle={retrieval.lifecycle_passed}/{retrieval.lifecycle_total}"
                ),
                passed=retrieval.passed_target,
            )
        )
    if bundle.gate_run is not None:
        gate = bundle.gate_run
        gate_passed = (
            gate.outcome.lower() in _VALID_GATE_OUTCOMES
            and gate.escalation_passed == gate.escalation_total
            and gate.guardrails_passed == gate.guardrails_total
        )
        rows.append(
            ToolSummaryRow(
                tool_name="supportiq-release",
                source_label=gate.release_id,
                summary_text=(
                    f"esc {gate.escalation_passed}/{gate.escalation_total}, "
                    f"guard {gate.guardrails_passed}/{gate.guardrails_total}"
                ),
                passed=gate_passed,
            )
        )


def _append_load_and_pytest_rows(
    bundle: SystemEvaluationBundle,
    rows: list[ToolSummaryRow],
) -> None:
    for run in bundle.k6_summaries:
        passed = (
            run.p50_ms <= _MAX_P50_MS
            and run.p95_ms <= _MAX_P95_MS
            and run.error_rate <= _MAX_ERROR_RATE
        )
        rows.append(
            ToolSummaryRow(
                tool_name="k6",
                source_label=run.source_name,
                summary_text=(
                    f"vus={run.vus_max}, n={run.sample_count}, "
                    f"p50={run.p50_ms:.0f}ms, p95={run.p95_ms:.0f}ms, "
                    f"err={run.error_rate * _PERCENT_SCALE:.2f}%"
                ),
                passed=passed,
            )
        )
    if bundle.docker_memory is not None:
        memory_snapshot = bundle.docker_memory
        rows.append(
            ToolSummaryRow(
                tool_name="docker stats",
                source_label=f"{len(memory_snapshot.readings)} containers",
                summary_text=f"RAM={memory_snapshot.total_used_mib:.1f} MiB",
                passed=memory_snapshot.total_used_mib <= _MAX_STACK_MEMORY_MIB,
            )
        )
    for suite in bundle.junit_suites:
        failed = sum(1 for case in suite.cases if case.status in {"failed", "error"})
        skipped = sum(1 for case in suite.cases if case.status == "skipped")
        rows.append(
            ToolSummaryRow(
                tool_name="pytest",
                source_label=suite.source_name,
                summary_text=f"{len(suite.cases)} tests, failed={failed}, skipped={skipped}",
                passed=(failed == 0 and skipped == 0 and len(suite.cases) > 0),
            )
        )


def _append_security_tool_rows(
    bundle: SystemEvaluationBundle,
    rows: list[ToolSummaryRow],
) -> None:
    for schema_report in bundle.schemathesis_reports:
        rows.append(
            ToolSummaryRow(
                tool_name="Schemathesis",
                source_label=schema_report.source_name,
                summary_text=(
                    f"{schema_report.checks_passed}/{schema_report.checks_total} checks, "
                    f"skipped={schema_report.skipped_count}"
                ),
                passed=(
                    schema_report.checks_failed == 0
                    and schema_report.skipped_count == 0
                    and schema_report.checks_total > 0
                ),
            )
        )
    if bundle.gitleaks is not None:
        rows.append(
            ToolSummaryRow(
                tool_name="gitleaks",
                source_label="secret scan",
                summary_text=f"findings={bundle.gitleaks.finding_count}",
                passed=bundle.gitleaks.finding_count == 0,
            )
        )
    for audit in bundle.audit_reports:
        rows.append(
            ToolSummaryRow(
                tool_name=audit.tool_name,
                source_label=audit.source_name,
                summary_text=(
                    f"pkgs={audit.package_count}, high/crit={audit.high_or_critical_count}, "
                    f"total_vulns={audit.total_vulnerability_count}"
                ),
                passed=audit.high_or_critical_count == 0,
            )
        )


def _append_ui_and_cost_rows(
    bundle: SystemEvaluationBundle,
    rows: list[ToolSummaryRow],
) -> None:
    for redteam in bundle.redteam_reports:
        rate = (
            0.0 if redteam.probe_count <= 0 else redteam.attack_success_count / redteam.probe_count
        )
        rows.append(
            ToolSummaryRow(
                tool_name=redteam.tool_name,
                source_label=redteam.source_name,
                summary_text=(
                    f"probes={redteam.probe_count}, "
                    f"attack={rate * _PERCENT_SCALE:.1f}%, leaks={redteam.leak_count}"
                ),
                passed=(
                    redteam.probe_count > 0 and redteam.leak_count == 0 and rate <= _MAX_ATTACK_RATE
                ),
            )
        )
    if bundle.playwright is not None:
        playwright = bundle.playwright
        rows.append(
            ToolSummaryRow(
                tool_name="Playwright",
                source_label="e2e UI",
                summary_text=(
                    f"pass={playwright.passed_count}, fail={playwright.failed_count}, "
                    f"flaky={playwright.flaky_count}, skipped={playwright.skipped_count}"
                ),
                passed=(
                    playwright.passed_count > 0
                    and playwright.failed_count == 0
                    and playwright.flaky_count == 0
                    and playwright.skipped_count == 0
                ),
            )
        )
    if bundle.console_report is not None:
        console = bundle.console_report
        avg_usd = console.average_cost_micro_usd / _MICRO_USD_PER_USD
        rows.append(
            ToolSummaryRow(
                tool_name="ConsoleReport",
                source_label="GET /v1/console/reports",
                summary_text=f"llm_calls={console.llm_call_count}, avg=${avg_usd:.6f}",
                passed=console.llm_call_count > 0,
            )
        )


def _append_user_study_row(
    bundle: SystemEvaluationBundle,
    rows: list[ToolSummaryRow],
) -> None:
    study = bundle.user_study
    if study is None:
        return
    rows.append(
        ToolSummaryRow(
            tool_name="UserStudy",
            source_label=study.source_name,
            summary_text=(
                f"pairs={study.pair_count}, -{study.time_reduction_percent:.1f}%, "
                f"p={study.wilcoxon_p_value:.2e}"
            ),
            passed=is_user_study_passing(study),
        )
    )
