"""Pure whole-system NFR aggregation across ML, Retrieval, Performance, Cost, and Security."""

from collections.abc import Sequence

from supportiq_system_eval.domain.models import (
    DockerMemorySnapshot,
    K6LoadSummary,
    StatusSummaryCounts,
    SystemEvalStatus,
    SystemEvaluationBundle,
    SystemEvaluationReport,
    SystemNfrRow,
)
from supportiq_system_eval.domain.security_rules import (
    evaluate_nfr05,
    evaluate_nfr06,
    evaluate_nfr07,
    evaluate_nfr09,
)
from supportiq_system_eval.domain.table_renderer import (
    build_tool_rows,
    render_system_terminal_report,
)
from supportiq_system_eval.domain.user_study import evaluate_nfr11

__all__ = (
    "NFR01_TARGET_MACRO_F1",
    "NFR02_MAX_NOISY_DROP",
    "NFR02_MIN_OOS_FLAG_RATE",
    "NFR08_MAX_CONCURRENCY_SLOWDOWN",
    "NFR08_MAX_ERROR_RATE",
    "NFR08_MAX_P50_MS",
    "NFR08_MAX_P95_MS",
    "NFR08_MAX_STACK_MEMORY_MIB",
    "NFR08_MIN_CONCURRENT_VUS",
    "evaluate_system_nfrs",
)

NFR01_TARGET_MACRO_F1 = 0.85
NFR02_MAX_NOISY_DROP = 0.10
NFR02_MIN_OOS_FLAG_RATE = 0.90
NFR08_MAX_P50_MS = 4000.0
NFR08_MAX_P95_MS = 12000.0
NFR08_MAX_ERROR_RATE = 0.01
NFR08_MIN_CONCURRENT_VUS = 5
NFR08_MAX_CONCURRENCY_SLOWDOWN = 2.0
NFR08_MAX_STACK_MEMORY_MIB = 5120.0

_MICRO_USD_PER_USD = 1_000_000.0
_PERCENT_SCALE = 100.0
_MS_PER_SECOND = 1000.0


def evaluate_system_nfrs(bundle: SystemEvaluationBundle) -> SystemEvaluationReport:
    """Aggregate specialized-tool measurements into Tool Summary and 12-row NFR Matrix."""
    tool_rows = build_tool_rows(bundle)
    individual_rows = (
        _evaluate_nfr01(bundle),
        _evaluate_nfr02(bundle),
        _evaluate_nfr03(bundle),
        _evaluate_nfr04(),
        evaluate_nfr05(bundle),
        evaluate_nfr06(bundle),
        evaluate_nfr07(bundle),
        _evaluate_nfr08(bundle),
        evaluate_nfr09(bundle),
        _evaluate_nfr10(bundle),
        evaluate_nfr11(bundle),
    )
    counts = _count_statuses(individual_rows)
    nfr_rows = (*individual_rows, _build_summary_row(counts))
    rendered = render_system_terminal_report(tool_rows, nfr_rows)
    return SystemEvaluationReport(
        tool_rows=tool_rows,
        nfr_rows=nfr_rows,
        status_counts=counts,
        rendered_report=rendered,
        user_study=bundle.user_study,
    )


def _evaluate_nfr01(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    target = f"Macro-F1 >= {NFR01_TARGET_MACRO_F1:.2f} > baselines"
    if bundle.ml_eval is None:
        return SystemNfrRow(
            "NFR-01",
            "ML quality",
            target,
            "supportiq-benchmark",
            "Not provided (--ml-eval)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    evaluated = [
        candidate
        for candidate in bundle.ml_eval.candidates
        if candidate.is_evaluated and candidate.macro_f1_present is not None
    ]
    if not evaluated:
        return SystemNfrRow(
            "NFR-01",
            "ML quality",
            target,
            "supportiq-benchmark",
            "No evaluated model in report",
            SystemEvalStatus.FAIL,
        )
    non_baselines = [candidate for candidate in evaluated if not candidate.is_baseline]
    best = max(non_baselines or evaluated, key=lambda candidate: candidate.macro_f1_present or 0.0)
    baselines = [candidate for candidate in evaluated if candidate.is_baseline]
    best_baseline_f1 = (
        max((candidate.macro_f1_present or 0.0) for candidate in baselines) if baselines else 0.0
    )
    best_f1 = best.macro_f1_present or 0.0
    beats_baseline = best_f1 > best_baseline_f1 if baselines else True
    passed = best_f1 >= NFR01_TARGET_MACRO_F1 and beats_baseline
    observed = f"{best.display_name} F1={best_f1:.4f} (baseline max={best_baseline_f1:.4f})"
    status = SystemEvalStatus.PASS if passed else SystemEvalStatus.FAIL
    return SystemNfrRow("NFR-01", "ML quality", target, "supportiq-benchmark", observed, status)


def _evaluate_nfr02(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    target = f"Drop <= {NFR02_MAX_NOISY_DROP:.2f}; OOS >= {NFR02_MIN_OOS_FLAG_RATE:.0%}"
    if bundle.ml_eval is None:
        return SystemNfrRow(
            "NFR-02",
            "ML robustness",
            target,
            "supportiq-benchmark",
            "Not provided (--ml-eval)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    prob_models = [
        candidate
        for candidate in bundle.ml_eval.candidates
        if candidate.is_evaluated
        and candidate.noisy_drop is not None
        and candidate.oos_flagged_rate is not None
    ]
    if not prob_models:
        return SystemNfrRow(
            "NFR-02",
            "ML robustness",
            target,
            "supportiq-benchmark",
            "No probability-capable model evaluated",
            SystemEvalStatus.FAIL,
        )
    best = max(prob_models, key=lambda candidate: candidate.macro_f1_present or 0.0)
    drop = best.noisy_drop or 0.0
    oos_rate = best.oos_flagged_rate or 0.0
    passed = drop <= NFR02_MAX_NOISY_DROP and oos_rate >= NFR02_MIN_OOS_FLAG_RATE
    observed = f"{best.display_name}: drop={drop:.4f}, OOS={oos_rate * _PERCENT_SCALE:.1f}%"
    status = SystemEvalStatus.PASS if passed else SystemEvalStatus.FAIL
    return SystemNfrRow("NFR-02", "ML robustness", target, "supportiq-benchmark", observed, status)


def _evaluate_nfr03(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    target = "R@3 >= 0.80; 100% lifecycle"
    retrieval = bundle.retrieval_eval
    if retrieval is None:
        return SystemNfrRow(
            "NFR-03",
            "Retrieval quality",
            target,
            "supportiq-retrieval-eval",
            "Not provided (--retrieval-eval)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    lifecycle_ok = retrieval.lifecycle_total > 0 and (
        retrieval.lifecycle_passed == retrieval.lifecycle_total
    )
    passed = retrieval.passed_target and lifecycle_ok
    observed = (
        f"R@3={retrieval.overall_recall_at_3_reranked:.4f} "
        f"(base {retrieval.overall_recall_at_3_base:.4f}), "
        f"lifecycle {retrieval.lifecycle_passed}/{retrieval.lifecycle_total}"
    )
    status = SystemEvalStatus.PASS if passed else SystemEvalStatus.FAIL
    return SystemNfrRow(
        "NFR-03",
        "Retrieval quality",
        target,
        "supportiq-retrieval-eval",
        observed,
        status,
    )


def _evaluate_nfr04() -> SystemNfrRow:
    return SystemNfrRow(
        "NFR-04",
        "LLM grounding",
        ">= 90% grounded (2 graders)",
        "Manual rubric",
        "Requires 2 human graders (DATA-46)",
        SystemEvalStatus.NOT_EVALUATED,
    )


def _evaluate_nfr08(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    target = "p50<=4s, p95<=12s, <=1%, <=2x@5VU, <=5GiB"
    k6_runs = bundle.k6_summaries
    memory_snapshot = bundle.docker_memory
    if not k6_runs and memory_snapshot is None:
        return SystemNfrRow(
            "NFR-08",
            "Performance & capacity",
            target,
            "k6, docker stats",
            "Not provided (--k6-summary / --docker-stats)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    latency_failed, slowdown, missing_baseline = _check_k6_limits(k6_runs)
    memory_failed = (
        memory_snapshot is not None and memory_snapshot.total_used_mib > NFR08_MAX_STACK_MEMORY_MIB
    )
    has_concurrent = any(run.vus_max >= NFR08_MIN_CONCURRENT_VUS for run in k6_runs)
    if latency_failed or memory_failed:
        status = SystemEvalStatus.FAIL
    elif k6_runs and memory_snapshot is not None and has_concurrent and not missing_baseline:
        status = SystemEvalStatus.PASS
    else:
        status = SystemEvalStatus.PARTIAL

    observed = _format_nfr08_observed(
        k6_runs,
        memory_snapshot,
        slowdown=slowdown,
        missing_baseline=missing_baseline,
    )
    return SystemNfrRow(
        "NFR-08",
        "Performance & capacity",
        target,
        "k6, docker stats",
        observed,
        status,
    )


def _is_k6_run_failing(run: K6LoadSummary) -> bool:
    return (
        run.p50_ms > NFR08_MAX_P50_MS
        or run.p95_ms > NFR08_MAX_P95_MS
        or run.error_rate > NFR08_MAX_ERROR_RATE
    )


def _select_display_k6_run(k6_runs: Sequence[K6LoadSummary]) -> K6LoadSummary:
    failing = [run for run in k6_runs if _is_k6_run_failing(run)]
    if failing:
        return max(
            failing,
            key=lambda run: (run.p95_ms, run.p50_ms, run.error_rate, run.vus_max),
        )
    return max(k6_runs, key=lambda run: (run.vus_max, run.p95_ms))


def _check_k6_limits(k6_runs: Sequence[K6LoadSummary]) -> tuple[bool, float | None, bool]:
    if not k6_runs:
        return (False, None, True)
    basic_fail = any(_is_k6_run_failing(run) for run in k6_runs)
    baselines = [run for run in k6_runs if run.vus_max == 1]
    concurrents = [run for run in k6_runs if run.vus_max >= NFR08_MIN_CONCURRENT_VUS]
    if not baselines or not concurrents:
        return (basic_fail, None, True)
    base_p95 = baselines[0].p95_ms
    five_vu_runs = [run for run in concurrents if run.vus_max == NFR08_MIN_CONCURRENT_VUS]
    slowdown_runs = five_vu_runs or concurrents
    peak_p95 = max(run.p95_ms for run in slowdown_runs)
    if base_p95 <= 0.0:
        return (True, None, False)
    slowdown = peak_p95 / base_p95
    return (basic_fail or slowdown > NFR08_MAX_CONCURRENCY_SLOWDOWN, slowdown, False)


def _format_nfr08_observed(
    k6_runs: Sequence[K6LoadSummary],
    memory_snapshot: DockerMemorySnapshot | None,
    *,
    slowdown: float | None,
    missing_baseline: bool,
) -> str:
    parts: list[str] = []
    if k6_runs:
        peak = _select_display_k6_run(k6_runs)
        parts.append(
            f"p50={peak.p50_ms / _MS_PER_SECOND:.2f}s, "
            f"p95={peak.p95_ms / _MS_PER_SECOND:.2f}s @ {peak.vus_max}VU, "
            f"err={peak.error_rate * _PERCENT_SCALE:.2f}%"
        )
        if slowdown is not None:
            parts.append(f"slowdown={slowdown:.2f}x")
        elif missing_baseline:
            parts.append("need 1VU+5VU for 2x check")
    if memory_snapshot is not None:
        parts.append(f"RAM={memory_snapshot.total_used_mib:.0f}MiB")
    return ", ".join(parts)


def _evaluate_nfr10(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    target = "Avg USD/call reported (AWS $200 dev.)"
    console = bundle.console_report
    if console is None or console.llm_call_count <= 0:
        observed = (
            "0 live LLM calls in ConsoleReport"
            if console is not None
            else "Not provided (--console-report)"
        )
        return SystemNfrRow(
            "NFR-10",
            "Cost",
            target,
            "GET /v1/console/reports",
            observed,
            SystemEvalStatus.NOT_EVALUATED,
        )
    avg_usd = console.average_cost_micro_usd / _MICRO_USD_PER_USD
    total_usd = console.total_cost_micro_usd / _MICRO_USD_PER_USD
    return SystemNfrRow(
        "NFR-10",
        "Cost",
        target,
        "GET /v1/console/reports",
        f"calls={console.llm_call_count}, avg=${avg_usd:.6f}, total=${total_usd:.6f}",
        SystemEvalStatus.PASS,
    )


def _count_statuses(rows: Sequence[SystemNfrRow]) -> StatusSummaryCounts:
    return StatusSummaryCounts(
        pass_count=sum(1 for row in rows if row.status is SystemEvalStatus.PASS),
        fail_count=sum(1 for row in rows if row.status is SystemEvalStatus.FAIL),
        partial_count=sum(1 for row in rows if row.status is SystemEvalStatus.PARTIAL),
        gate_ref_count=sum(1 for row in rows if row.status is SystemEvalStatus.GATE_REF),
        not_evaluated_count=sum(1 for row in rows if row.status is SystemEvalStatus.NOT_EVALUATED),
    )


def _build_summary_row(counts: StatusSummaryCounts) -> SystemNfrRow:
    observed = (
        f"PASS={counts.pass_count}, FAIL={counts.fail_count}, "
        f"PARTIAL={counts.partial_count}, GATE_REF={counts.gate_ref_count}, "
        f"NOT_EVALUATED={counts.not_evaluated_count}"
    )
    return SystemNfrRow(
        "Summary",
        "11 NFR totals",
        "0 FAIL; honest gaps",
        "All specialized inputs",
        observed,
        _resolve_overall_status(counts),
    )


def _resolve_overall_status(counts: StatusSummaryCounts) -> SystemEvalStatus:
    if counts.fail_count > 0:
        return SystemEvalStatus.FAIL
    if counts.pass_count == 0 and counts.partial_count == 0 and counts.gate_ref_count == 0:
        return SystemEvalStatus.NOT_EVALUATED
    if counts.not_evaluated_count > 0 or counts.partial_count > 0 or counts.gate_ref_count > 0:
        return SystemEvalStatus.PARTIAL
    return SystemEvalStatus.PASS
