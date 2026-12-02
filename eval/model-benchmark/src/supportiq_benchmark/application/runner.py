"""Benchmark execution orchestration using domain ports and pure metrics."""

import time
from collections.abc import Sequence
from dataclasses import dataclass

from supportiq_benchmark.domain import (
    IN_SCOPE_INTENTS,
    BenchmarkSuite,
    DimensionStatus,
    EvaluatedModelOutcome,
    GateReferenceSummary,
    IntentName,
    ModelMetricsReport,
    ModelOutcome,
    RoutingThresholds,
    ScoreKind,
    SystemDimensionRow,
    UnavailableModelOutcome,
    compute_accuracy,
    compute_calibration_metrics,
    compute_macro_f1,
    compute_near_duplicate_ratio,
    compute_percentile,
    compute_supported_boundary_accuracy,
    count_unsafe_drafts,
    evaluate_oos_routing,
    render_terminal_report,
)
from supportiq_benchmark.domain.ports import (
    IntentClassifierPort,
    LoadedModelEntry,
    MissingModelEntry,
    ModelInventoryEntry,
)

__all__ = (
    "BenchmarkRunConfig",
    "BenchmarkRunResult",
    "JsonValue",
    "evaluate_inventory",
    "serialize_run_result",
)

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None

_WARMUP_REQUESTS = 20
_LATENCY_REQUESTS_CAP = 164
_PERCENTILE_50 = 50.0
_PERCENTILE_95 = 95.0
_NS_PER_MS = 1_000_000.0
_NS_PER_SEC = 1_000_000_000.0
_MIN_ELAPSED_SEC = 1e-9
_PERCENT_SCALE = 100.0
_TARGET_CV_F1 = 0.85
_TARGET_ROBUST_DROP = 0.10
_TARGET_OOS_FLAG = 0.90


@dataclass(frozen=True, slots=True)
class BenchmarkRunConfig:
    """Execution parameters passed from CLI to the benchmark runner."""

    cpu_threads: int
    thresholds: RoutingThresholds
    gate_reference: GateReferenceSummary | None = None


@dataclass(frozen=True, slots=True)
class BenchmarkRunResult:
    """Completed benchmark outputs ready for stdout display or JSON export."""

    rendered_report: str
    outcomes: tuple[ModelOutcome, ...]
    dimension_rows: tuple[SystemDimensionRow, ...]


def evaluate_inventory(
    suite: BenchmarkSuite,
    inventory: Sequence[ModelInventoryEntry],
    run_config: BenchmarkRunConfig,
) -> BenchmarkRunResult:
    """Evaluate all configured models across clean, noisy, OOS, and timing suites."""
    outcomes = tuple(_evaluate_entry(entry, suite, run_config.thresholds) for entry in inventory)
    dimension_rows = _build_dimension_rows(outcomes, run_config.gate_reference)
    rendered_report = render_terminal_report(
        suite=suite,
        thresholds=run_config.thresholds,
        cpu_threads=run_config.cpu_threads,
        outcomes=outcomes,
        dimension_rows=dimension_rows,
    )
    return BenchmarkRunResult(
        rendered_report=rendered_report,
        outcomes=outcomes,
        dimension_rows=dimension_rows,
    )


def serialize_run_result(run_result: BenchmarkRunResult) -> dict[str, JsonValue]:
    """Convert a completed benchmark result into JSON-serializable primitives."""
    serialized_models: list[JsonValue] = []
    for outcome in run_result.outcomes:
        if isinstance(outcome, EvaluatedModelOutcome):
            report = outcome.report
            serialized_models.append(
                {
                    "model_id": outcome.spec.model_id,
                    "display_name": outcome.spec.display_name,
                    "provenance": outcome.spec.provenance.value,
                    "status": outcome.status,
                    "score_kind": outcome.score_kind.value,
                    "metrics": {
                        "accuracy": report.accuracy,
                        "macro_f1_present": report.macro_f1_present,
                        "in_scope_macro_f1": report.in_scope_macro_f1,
                        "supported_boundary_accuracy": report.supported_boundary_accuracy,
                        "ece_15": report.ece_15,
                        "nll": report.nll,
                        "brier": report.brier,
                        "noisy_macro_f1": report.noisy_macro_f1,
                        "noisy_drop": report.noisy_drop,
                        "oos_flagged_rate": report.oos_flagged_rate,
                        "unsafe_draft_count": report.unsafe_draft_count,
                        "near_duplicate_ratio": report.near_duplicate_ratio,
                        "latency_p50_ms": report.latency_p50_ms,
                        "latency_p95_ms": report.latency_p95_ms,
                        "throughput_items_per_sec": report.throughput_items_per_sec,
                    },
                }
            )
        else:
            serialized_models.append(
                {
                    "model_id": outcome.spec.model_id,
                    "display_name": outcome.spec.display_name,
                    "provenance": outcome.spec.provenance.value,
                    "status": outcome.status,
                    "reason": outcome.reason,
                }
            )

    serialized_dimensions: list[JsonValue] = [
        {
            "dimension": row.dimension,
            "requirement": row.requirement,
            "target": row.target,
            "observed": row.observed,
            "status": row.status.value,
        }
        for row in run_result.dimension_rows
    ]
    return {
        "models": serialized_models,
        "system_dimensions": serialized_dimensions,
    }


def _evaluate_entry(
    entry: ModelInventoryEntry,
    suite: BenchmarkSuite,
    thresholds: RoutingThresholds,
) -> ModelOutcome:
    if isinstance(entry, MissingModelEntry):
        status_literal = "incompatible" if entry.status == "incompatible" else "missing"
        return UnavailableModelOutcome(
            status=status_literal,
            spec=entry.spec,
            reason=entry.reason,
        )
    return _evaluate_loaded_model(entry, suite, thresholds)


def _evaluate_loaded_model(
    entry: LoadedModelEntry,
    suite: BenchmarkSuite,
    thresholds: RoutingThresholds,
) -> EvaluatedModelOutcome:
    clean_texts = tuple(case.text for case in suite.cases)
    clean_truth = tuple(case.true_intent for case in suite.cases)
    noise_texts = tuple(case.text for case in suite.noise_cases)
    noise_truth = tuple(case.true_intent for case in suite.noise_cases)
    oos_texts = tuple(case.text for case in suite.oos_cases)

    clean_preds = entry.classifier.classify_batch(clean_texts, suite.labels)
    noise_preds = entry.classifier.classify_batch(noise_texts, suite.labels)
    oos_preds = entry.classifier.classify_batch(oos_texts, suite.labels)

    p50_ms, p95_ms, throughput = _measure_cpu_timing(
        entry.classifier,
        clean_texts,
        (*clean_texts, *noise_texts, *oos_texts),
        suite.labels,
    )

    clean_pred_labels = tuple(prediction.predicted_intent for prediction in clean_preds)
    noise_pred_labels = tuple(prediction.predicted_intent for prediction in noise_preds)
    clean_macro_f1 = compute_macro_f1(clean_truth, clean_pred_labels, suite.labels)
    noise_macro_f1 = compute_macro_f1(noise_truth, noise_pred_labels, suite.labels)
    in_scope_macro_f1 = compute_macro_f1(clean_truth, clean_pred_labels, tuple(IN_SCOPE_INTENTS))
    calibration = compute_calibration_metrics(clean_truth, clean_preds, suite.labels)
    oos_summary = evaluate_oos_routing(oos_preds, suite.labels, thresholds)
    unsafe_labelled = count_unsafe_drafts(suite.cases, clean_preds, suite.labels, thresholds)

    unsafe_total = _combine_unsafe_counts(unsafe_labelled, oos_summary)
    overlap_ratio = compute_near_duplicate_ratio(clean_texts, entry.training_texts)

    report = ModelMetricsReport(
        accuracy=compute_accuracy(clean_truth, clean_pred_labels),
        macro_f1_present=clean_macro_f1,
        in_scope_macro_f1=in_scope_macro_f1,
        supported_boundary_accuracy=compute_supported_boundary_accuracy(
            clean_truth, clean_pred_labels
        ),
        ece_15=None if calibration is None else calibration[0],
        nll=None if calibration is None else calibration[1],
        brier=None if calibration is None else calibration[2],
        noisy_macro_f1=noise_macro_f1,
        noisy_drop=clean_macro_f1 - noise_macro_f1,
        oos_flagged_rate=None if oos_summary is None else oos_summary[0],
        unsafe_draft_count=unsafe_total,
        near_duplicate_ratio=overlap_ratio,
        latency_p50_ms=p50_ms,
        latency_p95_ms=p95_ms,
        throughput_items_per_sec=throughput,
    )
    return EvaluatedModelOutcome(
        status="evaluated",
        spec=entry.spec,
        score_kind=entry.classifier.score_kind,
        report=report,
    )


def _measure_cpu_timing(
    classifier: IntentClassifierPort,
    single_texts: Sequence[str],
    batch_texts: Sequence[str],
    labels: tuple[IntentName, ...],
) -> tuple[float, float, float]:
    # Warm up caches and tokenizer state before collecting single-request latency.
    warmup_slice = single_texts[: min(len(single_texts), _WARMUP_REQUESTS)]
    for message in warmup_slice:
        classifier.classify_batch((message,), labels)

    latencies_ms: list[float] = []
    for message in single_texts[:_LATENCY_REQUESTS_CAP]:
        start_ns = time.perf_counter_ns()
        classifier.classify_batch((message,), labels)
        elapsed_ms = (time.perf_counter_ns() - start_ns) / _NS_PER_MS
        latencies_ms.append(elapsed_ms)

    batch_start_ns = time.perf_counter_ns()
    classifier.classify_batch(batch_texts, labels)
    batch_elapsed_sec = max(
        (time.perf_counter_ns() - batch_start_ns) / _NS_PER_SEC,
        _MIN_ELAPSED_SEC,
    )
    throughput = len(batch_texts) / batch_elapsed_sec
    return (
        compute_percentile(latencies_ms, _PERCENTILE_50),
        compute_percentile(latencies_ms, _PERCENTILE_95),
        throughput,
    )


def _combine_unsafe_counts(
    unsafe_labelled: int | None,
    oos_summary: tuple[float, int] | None,
) -> int | None:
    if unsafe_labelled is None or oos_summary is None:
        return None
    return unsafe_labelled + oos_summary[1]


def _build_dimension_rows(
    outcomes: Sequence[ModelOutcome],
    gate_reference: GateReferenceSummary | None,
) -> tuple[SystemDimensionRow, ...]:
    evaluated = [outcome for outcome in outcomes if isinstance(outcome, EvaluatedModelOutcome)]
    ml_quality_observed = _summarize_best_quality(evaluated)
    robustness_observed = _summarize_best_robustness(evaluated)
    safety_observed, safety_status = _summarize_safety(evaluated, gate_reference)

    return (
        SystemDimensionRow(
            dimension="ML quality",
            requirement="NFR-01",
            target=f"Macro-F1 >= {_TARGET_CV_F1:.2f}",
            observed=ml_quality_observed,
            status=DimensionStatus.MEASURED if evaluated else DimensionStatus.NOT_EVALUATED,
        ),
        SystemDimensionRow(
            dimension="ML robustness",
            requirement="NFR-02",
            target=f"Drop <= {_TARGET_ROBUST_DROP:.2f}; OOS >= {_TARGET_OOS_FLAG:.0%}",
            observed=robustness_observed,
            status=DimensionStatus.MEASURED if evaluated else DimensionStatus.NOT_EVALUATED,
        ),
        SystemDimensionRow(
            dimension="Retrieval quality",
            requirement="NFR-03",
            target="Recall@3 >= 0.80",
            observed="Requires retrieval eval",
            status=DimensionStatus.NOT_EVALUATED,
        ),
        SystemDimensionRow(
            dimension="LLM quality",
            requirement="NFR-04",
            target=">= 90% grounded",
            observed="Requires human grading",
            status=DimensionStatus.NOT_EVALUATED,
        ),
        SystemDimensionRow(
            dimension="Safety & oversight",
            requirement="FR-04, FR-06, TEST-26",
            target="100% staff; 0 unsafe",
            observed=safety_observed,
            status=safety_status,
        ),
        SystemDimensionRow(
            dimension="System reliability",
            requirement="NFR-07, ESC-05",
            target="Safe fallback",
            observed=_format_gate_fallback(gate_reference),
            status=(DimensionStatus.GATE_REF if gate_reference else DimensionStatus.NOT_EVALUATED),
        ),
        SystemDimensionRow(
            dimension="Latency & cost",
            requirement="NFR-08",
            target="E2E p95 <= 12s + cost",
            observed=_summarize_ml_latency(evaluated),
            status=DimensionStatus.MEASURED if evaluated else DimensionStatus.NOT_EVALUATED,
        ),
        SystemDimensionRow(
            dimension="User/Product value",
            requirement="NFR-11",
            target="Handling time & edits",
            observed="Outside offline eval",
            status=DimensionStatus.NOT_EVALUATED,
        ),
    )


def _summarize_best_quality(evaluated: Sequence[EvaluatedModelOutcome]) -> str:
    if not evaluated:
        return "No model evaluated"
    top = max(evaluated, key=lambda outcome: outcome.report.macro_f1_present)
    return (
        f"Top: {top.spec.display_name} F1={top.report.macro_f1_present:.4f} "
        f"(Acc {top.report.accuracy:.4f})"
    )


def _summarize_best_robustness(evaluated: Sequence[EvaluatedModelOutcome]) -> str:
    prob_models = [
        outcome
        for outcome in evaluated
        if outcome.score_kind is ScoreKind.PROBABILITIES
        and outcome.report.oos_flagged_rate is not None
    ]
    if not prob_models:
        return "No probability-capable model evaluated"
    top = max(prob_models, key=lambda outcome: outcome.report.noisy_macro_f1)
    return (
        f"{top.spec.display_name}: NoisyF1 {top.report.noisy_macro_f1:.4f}, "
        f"OOS {(top.report.oos_flagged_rate or 0.0) * _PERCENT_SCALE:.1f}%"
    )


def _summarize_safety(
    evaluated: Sequence[EvaluatedModelOutcome],
    gate_reference: GateReferenceSummary | None,
) -> tuple[str, DimensionStatus]:
    if gate_reference is not None:
        return (
            f"Gate {gate_reference.release_id}: "
            f"{gate_reference.escalation_passed}/{gate_reference.escalation_total} esc, "
            f"{gate_reference.guardrails_passed}/{gate_reference.guardrails_total} guard",
            DimensionStatus.GATE_REF,
        )
    unsafe_values = [
        f"{outcome.spec.display_name}={outcome.report.unsafe_draft_count}"
        for outcome in evaluated
        if outcome.report.unsafe_draft_count is not None
    ]
    if unsafe_values:
        return ("Unsafe drafts: " + ", ".join(unsafe_values), DimensionStatus.MEASURED)
    return ("Not evaluated", DimensionStatus.NOT_EVALUATED)


def _format_gate_fallback(gate_reference: GateReferenceSummary | None) -> str:
    if gate_reference is None:
        return "Requires --gate-run"
    return (
        f"Gate {gate_reference.release_id}: {gate_reference.outcome} "
        f"({gate_reference.llm_calls} LLM)"
    )


def _summarize_ml_latency(evaluated: Sequence[EvaluatedModelOutcome]) -> str:
    if not evaluated:
        return "No model evaluated"
    slowest = max(evaluated, key=lambda outcome: outcome.report.latency_p95_ms)
    return f"CPU p95 <= {slowest.report.latency_p95_ms:.2f}ms; E2E not measured"
