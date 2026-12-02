"""Loaders for Grafana `k6 --summary-export`, `docker stats`, and `ConsoleReport`."""

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from supportiq_system_eval.domain import (
    ConsoleCostReport,
    ContainerMemoryReading,
    DockerMemorySnapshot,
    K6LoadSummary,
)
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

__all__ = (
    "load_console_cost_report",
    "load_docker_stats_snapshot",
    "load_k6_summary",
)

_MEMORY_PATTERN = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$")
_K6_TOOL = "k6"
_DOCKER_TOOL = "docker stats"
_DOCKER_FLAG = "--docker-stats"
_CONSOLE_TOOL = "ConsoleReport"
_UNIT_TO_MIB: Mapping[str, float] = {
    "b": 1.0 / (1024.0 * 1024.0),
    "kib": 1.0 / 1024.0,
    "mib": 1.0,
    "gib": 1024.0,
    "tib": 1024.0 * 1024.0,
    "kb": 1000.0 / (1024.0 * 1024.0),
    "mb": 1_000_000.0 / (1024.0 * 1024.0),
    "gb": 1_000_000_000.0 / (1024.0 * 1024.0),
    "tb": 1_000_000_000_000.0 / (1024.0 * 1024.0),
}


def load_k6_summary(json_path: Path) -> K6LoadSummary:
    """Parse Grafana `k6 --summary-export` JSON metrics (`e2e_suggestion_ms` / HTTP fallback)."""
    payload = _load_json_mapping(json_path, flag_name="--k6-summary", tool_name=_K6_TOOL)
    metrics = _require_mapping(payload.get("metrics"), _K6_TOOL, json_path, "metrics")

    latency_metric = _find_first_mapping(metrics, ("e2e_suggestion_ms", "http_req_duration"))
    if latency_metric is None:
        raise SystemEvalIntegrityError.malformed_report(
            _K6_TOOL, json_path, "missing 'e2e_suggestion_ms' or 'http_req_duration'"
        )
    latency_values = _unwrap_k6_values(latency_metric)
    p50_ms = _read_number(latency_values, "med", _K6_TOOL, json_path)
    p95_ms = _read_number(latency_values, "p(95)", _K6_TOOL, json_path)
    sample_count = _read_optional_int(latency_values.get("count")) or 0

    err_metric = _find_first_mapping(metrics, ("suggestion_errors", "http_req_failed"))
    if err_metric is None:
        raise SystemEvalIntegrityError.malformed_report(
            _K6_TOOL, json_path, "missing 'suggestion_errors' or 'http_req_failed'"
        )
    error_rate = _extract_k6_rate(_unwrap_k6_values(err_metric), json_path)

    vus_metric = _find_first_mapping(metrics, ("vus_max", "vus"))
    if vus_metric is None:
        raise SystemEvalIntegrityError.malformed_report(_K6_TOOL, json_path, "missing 'vus_max'")
    vus_values = _unwrap_k6_values(vus_metric)
    vus_max = (
        _read_optional_int(vus_values.get("value"))
        or _read_optional_int(vus_values.get("max"))
        or 0
    )
    if vus_max <= 0:
        raise SystemEvalIntegrityError.malformed_report(
            _K6_TOOL, json_path, "'vus_max' must be > 0"
        )

    return K6LoadSummary(
        source_name=json_path.name,
        vus_max=vus_max,
        sample_count=sample_count,
        p50_ms=p50_ms,
        p95_ms=p95_ms,
        error_rate=error_rate,
    )


def load_docker_stats_snapshot(ndjson_path: Path) -> DockerMemorySnapshot:
    """Parse `docker stats --no-stream --format json` NDJSON or JSON array into MiB totals."""
    if not ndjson_path.is_file():
        raise SystemEvalConfigError.report_not_found(_DOCKER_FLAG, ndjson_path)
    raw_text = ndjson_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        raise SystemEvalIntegrityError.malformed_report(_DOCKER_TOOL, ndjson_path, "empty file")

    rows = _parse_docker_json_records(raw_text, ndjson_path)
    readings = [_build_container_reading(entry, ndjson_path) for entry in rows]
    if not readings:
        raise SystemEvalIntegrityError.malformed_report(
            _DOCKER_TOOL, ndjson_path, "no container records found"
        )
    total_mib = sum(reading.used_mib for reading in readings)
    return DockerMemorySnapshot(readings=tuple(readings), total_used_mib=total_mib)


def load_console_cost_report(json_path: Path) -> ConsoleCostReport:
    """Parse recorded LLM cost and workflow metrics from `GET /v1/console/reports`."""
    raw = _load_json_mapping(json_path, flag_name="--console-report", tool_name=_CONSOLE_TOOL)
    payload: Mapping[str, object] = raw
    wrapped_value = raw.get("value")
    if "llm_cost_micro_usd" not in raw and isinstance(wrapped_value, dict):
        payload = cast("dict[str, object]", wrapped_value)

    cost_block = _require_mapping(
        payload.get("llm_cost_micro_usd"), _CONSOLE_TOOL, json_path, "llm_cost_micro_usd"
    )
    total_cost = _read_int_field(cost_block, "total", _CONSOLE_TOOL, json_path)
    llm_calls = _read_int_field(cost_block, "llm_call_count", _CONSOLE_TOOL, json_path)
    avg_cost = (
        _read_number(cost_block, "average", _CONSOLE_TOOL, json_path)
        if llm_calls > 0
        else (_read_optional_number(cost_block.get("average")) or 0.0)
    )

    latency_block = _optional_mapping(payload.get("end_to_end_latency"))
    ticket_count = _read_optional_int(latency_block.get("ticket_count")) or 0
    e2e_p50 = _read_optional_number(latency_block.get("p50_ms"))
    e2e_p95 = _read_optional_number(latency_block.get("p95_ms"))

    decisions = _optional_mapping(payload.get("draft_decisions"))
    closed_block = _optional_mapping(_optional_mapping(payload.get("ticket_counts")).get("closed"))
    return ConsoleCostReport(
        ticket_count=ticket_count,
        llm_call_count=llm_calls,
        total_cost_micro_usd=total_cost,
        average_cost_micro_usd=avg_cost,
        e2e_p50_ms=e2e_p50,
        e2e_p95_ms=e2e_p95,
        approve_count=_read_optional_int(decisions.get("approve_count")) or 0,
        edit_count=_read_optional_int(decisions.get("edit_count")) or 0,
        reject_count=_read_optional_int(decisions.get("reject_count")) or 0,
        assisted_closed_count=_read_optional_int(closed_block.get("assisted_count")) or 0,
        manual_closed_count=_read_optional_int(closed_block.get("manual_count")) or 0,
    )


def _build_container_reading(
    entry: Mapping[str, object],
    ndjson_path: Path,
) -> ContainerMemoryReading:
    container_name = str(entry.get("Name") or entry.get("Container") or "").strip()
    raw_usage = entry.get("MemUsage")
    if not container_name or not isinstance(raw_usage, str):
        raise SystemEvalIntegrityError.malformed_report(
            _DOCKER_TOOL, ndjson_path, "missing 'Name' or 'MemUsage'"
        )
    used_mib = _parse_memory_usage_mib(raw_usage, ndjson_path)
    return ContainerMemoryReading(container_name=container_name, used_mib=used_mib)


def _parse_docker_json_records(
    raw_text: str, ndjson_path: Path
) -> tuple[Mapping[str, object], ...]:
    records: list[Mapping[str, object]] = []
    if raw_text.startswith("["):
        try:
            loaded = json.loads(raw_text)
        except json.JSONDecodeError as error:
            raise SystemEvalIntegrityError.malformed_report(
                _DOCKER_TOOL, ndjson_path, str(error)
            ) from error
        if not isinstance(loaded, list) or not loaded:
            raise SystemEvalIntegrityError.malformed_report(
                _DOCKER_TOOL, ndjson_path, "expected non-empty JSON array"
            )
        for entry in cast("list[object]", loaded):
            if not isinstance(entry, dict):
                raise SystemEvalIntegrityError.malformed_report(
                    _DOCKER_TOOL, ndjson_path, "expected container JSON object"
                )
            records.append(cast("dict[str, object]", entry))
        return tuple(records)

    for line in raw_text.splitlines():
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as error:
            raise SystemEvalIntegrityError.malformed_report(
                _DOCKER_TOOL, ndjson_path, str(error)
            ) from error
        if not isinstance(parsed, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _DOCKER_TOOL, ndjson_path, "expected NDJSON container object"
            )
        records.append(cast("dict[str, object]", parsed))
    return tuple(records)


def _parse_memory_usage_mib(raw_usage: str, source_path: Path) -> float:
    used_part = raw_usage.split("/", maxsplit=1)[0].strip()
    match = _MEMORY_PATTERN.match(used_part)
    if match is None:
        raise SystemEvalIntegrityError.malformed_report(
            _DOCKER_TOOL, source_path, f"invalid MemUsage {raw_usage!r}"
        )
    magnitude = float(match.group(1))
    factor = _UNIT_TO_MIB.get(match.group(2).lower())
    if factor is None or not math.isfinite(magnitude):
        raise SystemEvalIntegrityError.malformed_report(
            _DOCKER_TOOL, source_path, f"unsupported memory unit {raw_usage!r}"
        )
    return magnitude * factor


def _extract_k6_rate(values: Mapping[str, object], source_path: Path) -> float:
    rate_value = _read_optional_number(values.get("value"))
    if rate_value is None:
        rate_value = _read_optional_number(values.get("rate"))
    if rate_value is None:
        raise SystemEvalIntegrityError.malformed_report(
            _K6_TOOL, source_path, "missing error rate value"
        )
    if rate_value < 0.0 or rate_value > 1.0:
        raise SystemEvalIntegrityError.malformed_report(
            _K6_TOOL, source_path, "error rate must be in [0, 1]"
        )
    return rate_value


def _unwrap_k6_values(metric: Mapping[str, object]) -> Mapping[str, object]:
    nested = metric.get("values")
    if isinstance(nested, dict):
        return cast("dict[str, object]", nested)
    return metric


def _find_first_mapping(
    metrics: Mapping[str, object],
    candidate_keys: tuple[str, ...],
) -> Mapping[str, object] | None:
    for key in candidate_keys:
        found = metrics.get(key)
        if isinstance(found, dict):
            return cast("dict[str, object]", found)
    return None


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


def _require_mapping(
    raw_value: object,
    tool_name: str,
    source_path: Path,
    field_name: str,
) -> Mapping[str, object]:
    if not isinstance(raw_value, dict):
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, f"missing object '{field_name}'"
        )
    return cast("dict[str, object]", raw_value)


def _optional_mapping(raw_value: object) -> Mapping[str, object]:
    if isinstance(raw_value, dict):
        return cast("dict[str, object]", raw_value)
    return {}


def _read_number(
    mapping: Mapping[str, object],
    key: str,
    tool_name: str,
    source_path: Path,
) -> float:
    parsed = _read_optional_number(mapping.get(key))
    if parsed is None:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, f"missing finite number '{key}'"
        )
    return parsed


def _read_int_field(
    mapping: Mapping[str, object],
    key: str,
    tool_name: str,
    source_path: Path,
) -> int:
    parsed = _read_optional_int(mapping.get(key))
    if parsed is None:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, f"missing integer '{key}'"
        )
    return parsed


def _read_optional_number(raw_value: object) -> float | None:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int | float):
        return None
    converted = float(raw_value)
    return converted if math.isfinite(converted) else None


def _read_optional_int(raw_value: object) -> int | None:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        return None
    return raw_value
