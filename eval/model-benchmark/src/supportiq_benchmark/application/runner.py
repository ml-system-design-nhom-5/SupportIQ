"""Benchmark execution orchestration using domain ports and pure metrics."""

import time
from collections.abc import Sequence
from dataclasses import dataclass

from supportiq_benchmark.domain import (
    IN_SCOPE_INTENTS,
    BenchmarkSuite,
    EvaluatedModelOutcome,
    IntentName,
    ModelMetricsReport,
    ModelOutcome,
    RoutingThresholds,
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


@dataclass(frozen=True, slots=True)
class BenchmarkRunConfig:
    """Execution parameters passed from CLI to the ML benchmark runner."""

    cpu_threads: int
    thresholds: RoutingThresholds


@dataclass(frozen=True, slots=True)
class BenchmarkRunResult:
    """Completed ML benchmark outputs ready for stdout display or JSON export."""

    rendered_report: str
    outcomes: tuple[ModelOutcome, ...]


def evaluate_inventory(
    suite: BenchmarkSuite,
    inventory: Sequence[ModelInventoryEntry],
    run_config: BenchmarkRunConfig,
) -> BenchmarkRunResult:
    """Evaluate all configured models across clean, noisy, OOS, and timing suites."""
    outcomes = tuple(_evaluate_entry(entry, suite, run_config.thresholds) for entry in inventory)
    rendered_report = render_terminal_report(
        suite=suite,
        thresholds=run_config.thresholds,
        cpu_threads=run_config.cpu_threads,
        outcomes=outcomes,
    )
    return BenchmarkRunResult(
        rendered_report=rendered_report,
        outcomes=outcomes,
    )


def serialize_run_result(run_result: BenchmarkRunResult) -> dict[str, JsonValue]:
    """Convert a completed ML benchmark result into JSON-serializable primitives."""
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

    return {"models": serialized_models}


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
