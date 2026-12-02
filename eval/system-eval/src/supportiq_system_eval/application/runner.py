"""Application orchestration and JSON serialization for whole-system NFR evaluation."""

from supportiq_system_eval.domain import (
    SystemEvaluationBundle,
    SystemEvaluationReport,
    UserStudySummary,
    evaluate_system_nfrs,
    is_user_study_passing,
)

__all__ = (
    "JsonValue",
    "evaluate_system_bundle",
    "serialize_system_report",
)

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None


def evaluate_system_bundle(bundle: SystemEvaluationBundle) -> SystemEvaluationReport:
    """Evaluate all system quality requirements from specialized-tool inputs."""
    return evaluate_system_nfrs(bundle)


def serialize_system_report(report: SystemEvaluationReport) -> dict[str, JsonValue]:
    """Serialize Tool Summary Table and 12-row System NFR Matrix into JSON primitives."""
    serialized_tools: list[JsonValue] = [
        {
            "tool": row.tool_name,
            "source": row.source_label,
            "observed": row.summary_text,
            "passed": row.passed,
        }
        for row in report.tool_rows
    ]
    serialized_rows: list[JsonValue] = [
        {
            "requirement_id": row.requirement_id,
            "attribute": row.attribute,
            "target": row.target,
            "tool_sources": row.tool_sources,
            "observed": row.observed,
            "status": row.status.value,
        }
        for row in report.nfr_rows
    ]
    counts = report.status_counts
    payload: dict[str, JsonValue] = {
        "tool_inputs": serialized_tools,
        "nfr_matrix": serialized_rows,
        "status_counts": {
            "pass": counts.pass_count,
            "fail": counts.fail_count,
            "partial": counts.partial_count,
            "gate_ref": counts.gate_ref_count,
            "not_evaluated": counts.not_evaluated_count,
        },
    }
    if report.user_study is not None:
        payload["user_study"] = _serialize_user_study(report.user_study)
    return payload


def _serialize_user_study(study: UserStudySummary) -> dict[str, JsonValue]:
    total_decisions = study.approve_count + study.edit_count + study.reject_count
    return {
        "source": study.source_name,
        "pair_count": study.pair_count,
        "manual_median_ms": study.manual_median_ms,
        "assisted_median_ms": study.assisted_median_ms,
        "time_reduction_percent": study.time_reduction_percent,
        "wilcoxon_statistic": study.wilcoxon_statistic,
        "wilcoxon_p_value": study.wilcoxon_p_value,
        "passed": is_user_study_passing(study),
        "decisions": {
            "approve_count": study.approve_count,
            "edit_count": study.edit_count,
            "reject_count": study.reject_count,
            "approve_rate": _decision_rate(study.approve_count, total_decisions),
            "edit_rate": _decision_rate(study.edit_count, total_decisions),
            "reject_rate": _decision_rate(study.reject_count, total_decisions),
        },
    }


def _decision_rate(count: int, total: int) -> float:
    return 0.0 if total <= 0 else count / total
