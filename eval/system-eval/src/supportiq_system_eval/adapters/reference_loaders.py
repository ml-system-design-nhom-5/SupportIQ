"""Loaders for ML benchmark JSON, NFR-03 retrieval JSON, and `supportiq-release` gate records."""

import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from supportiq_system_eval.domain import (
    GateReferenceSummary,
    MlCandidateSummary,
    MlEvalSummary,
    RetrievalReferenceSummary,
)
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

__all__ = (
    "load_gate_reference",
    "load_ml_eval_summary",
    "load_retrieval_reference",
)

_BASELINE_IDS = frozenset({"multinomial_nb", "logistic_regression", "linear_svm"})
_ML_TOOL = "supportiq-benchmark"
_RETRIEVAL_TOOL = "supportiq-retrieval-eval"


def load_ml_eval_summary(json_path: Path) -> MlEvalSummary:
    """Parse structured JSON emitted by `supportiq-benchmark --json-out`."""
    payload = _load_json_mapping(json_path, flag_name="--ml-eval", tool_name=_ML_TOOL)
    section: Mapping[str, object] = payload
    raw_v2 = payload.get("intent_v2")
    if isinstance(raw_v2, dict):
        section = cast("dict[str, object]", raw_v2)

    raw_models = section.get("models")
    if not isinstance(raw_models, list):
        raise SystemEvalIntegrityError.malformed_report(
            _ML_TOOL, json_path, "missing 'models' array"
        )
    candidates = tuple(
        _parse_ml_candidate(raw_entry, json_path) for raw_entry in cast("list[object]", raw_models)
    )
    return MlEvalSummary(dataset_name="data/benchmarks/intent/v2", candidates=candidates)


def load_retrieval_reference(summary_path: Path) -> RetrievalReferenceSummary:
    """Parse JSON summary emitted by `supportiq-retrieval-eval --json-out`."""
    payload = _load_json_mapping(
        summary_path,
        flag_name="--retrieval-eval",
        tool_name=_RETRIEVAL_TOOL,
    )
    summary = payload.get("summary")
    if not isinstance(summary, dict):
        raise SystemEvalIntegrityError.malformed_report(
            _RETRIEVAL_TOOL, summary_path, "missing 'summary' object"
        )
    fields = cast("dict[str, object]", summary)
    return RetrievalReferenceSummary(
        dataset_name=str(fields.get("dataset_name", "data/benchmarks/retrieval/v1")),
        overall_recall_at_3_base=float(cast("float | int", fields.get("base_recall_at_3", 0.0))),
        overall_recall_at_3_reranked=float(
            cast("float | int", fields.get("reranked_recall_at_3", 0.0))
        ),
        lifecycle_passed=_read_int_default(fields, "lifecycle_passed", 0),
        lifecycle_total=_read_int_default(fields, "lifecycle_total", 0),
        passed_target=bool(fields.get("passed_target", False)),
    )


def load_gate_reference(gate_run_path: Path) -> GateReferenceSummary:
    """Parse verified offline release gate record (`gate-run.json`)."""
    raw = _load_json_mapping(
        gate_run_path,
        flag_name="--gate-run",
        tool_name="supportiq-release",
    )
    release_id = str(raw.get("release_id", ""))
    outcome = str(raw.get("outcome", "unknown"))

    esc_block = _optional_mapping(raw.get("escalation_cases"))
    esc_results = _optional_mapping_list(esc_block.get("results"))
    esc_passed = sum(1 for entry in esc_results if entry.get("passed") is True)

    guardrail_list = _optional_mapping_list(raw.get("guardrails"))
    guard_total = sum(_read_int_default(suite, "tests", 0) for suite in guardrail_list)
    guard_failed = sum(
        _read_int_default(suite, "failures", 0)
        + _read_int_default(suite, "errors", 0)
        + _read_int_default(suite, "skipped", 0)
        for suite in guardrail_list
    )

    llm_block = _optional_mapping(raw.get("llm"))
    return GateReferenceSummary(
        release_id=release_id,
        escalation_passed=esc_passed,
        escalation_total=len(esc_results),
        guardrails_passed=guard_total - guard_failed,
        guardrails_total=guard_total,
        llm_calls=_read_int_default(llm_block, "calls", 0),
        outcome=outcome,
    )


def _parse_ml_candidate(raw_entry: object, source_path: Path) -> MlCandidateSummary:
    if not isinstance(raw_entry, dict):
        raise SystemEvalIntegrityError.malformed_report(
            _ML_TOOL, source_path, "invalid candidate entry"
        )
    entry = cast("dict[str, object]", raw_entry)
    model_id = str(entry.get("model_id", ""))
    display_name = str(entry.get("display_name", model_id))
    is_evaluated = str(entry.get("status", "")) == "evaluated"
    metrics = _optional_mapping(entry.get("metrics"))
    return MlCandidateSummary(
        model_id=model_id,
        display_name=display_name,
        is_baseline=model_id in _BASELINE_IDS,
        is_evaluated=is_evaluated,
        score_kind=str(entry["score_kind"]) if entry.get("score_kind") is not None else None,
        macro_f1_present=_read_optional_number(metrics.get("macro_f1_present")),
        accuracy=_read_optional_number(metrics.get("accuracy")),
        noisy_macro_f1=_read_optional_number(metrics.get("noisy_macro_f1")),
        noisy_drop=_read_optional_number(metrics.get("noisy_drop")),
        oos_flagged_rate=_read_optional_number(metrics.get("oos_flagged_rate")),
        latency_p95_ms=_read_optional_number(metrics.get("latency_p95_ms")),
    )


def _load_json_mapping(path: Path, *, flag_name: str, tool_name: str) -> Mapping[str, object]:
    if not path.is_file():
        raise SystemEvalConfigError.report_not_found(flag_name, path)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, str(error)) from error
    if not isinstance(loaded, dict):
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, "expected JSON object")
    return cast("dict[str, object]", loaded)


def _optional_mapping(raw_value: object) -> Mapping[str, object]:
    if isinstance(raw_value, dict):
        return cast("dict[str, object]", raw_value)
    return {}


def _optional_mapping_list(raw_value: object) -> tuple[Mapping[str, object], ...]:
    if not isinstance(raw_value, list):
        return ()
    entries = cast("list[object]", raw_value)
    return tuple(cast("dict[str, object]", entry) for entry in entries if isinstance(entry, dict))


def _read_int_default(mapping: Mapping[str, object], key: str, default: int) -> int:
    raw_value = mapping.get(key)
    if isinstance(raw_value, int) and not isinstance(raw_value, bool):
        return raw_value
    return default


def _read_optional_number(raw_value: object) -> float | None:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int | float):
        return None
    converted = float(raw_value)
    return converted if math.isfinite(converted) else None
