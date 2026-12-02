"""Loader for paired NFR-11 handling-time records exported by `backend` `export_decisions`."""

import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from supportiq_system_eval.domain import UserStudyPair, UserStudySummary, summarize_user_study
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

__all__ = ("load_user_study_decisions",)

_TOOL_NAME = "UserStudy"
_FLAG_NAME = "--user-study-decisions"
_VALID_HANDLING_MODES = frozenset({"manual", "assisted"})


def load_user_study_decisions(jsonl_path: Path) -> UserStudySummary:
    """Parse `export_decisions` JSONL into paired study timings and decision counts."""
    if not jsonl_path.is_file():
        raise SystemEvalConfigError.report_not_found(_FLAG_NAME, jsonl_path)
    try:
        raw_text = jsonl_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, str(error)
        ) from error
    if not raw_text.strip():
        raise SystemEvalIntegrityError.malformed_report(_TOOL_NAME, jsonl_path, "empty file")

    pair_times: dict[str, dict[str, float]] = {}
    approve_count = 0
    edit_count = 0
    reject_count = 0

    for line in raw_text.splitlines():
        if not line.strip():
            continue
        record = _parse_record_line(line, jsonl_path)
        delta_approve, delta_edit, delta_reject = _tally_record_decisions(record, jsonl_path)
        approve_count += delta_approve
        edit_count += delta_edit
        reject_count += delta_reject
        _record_pair_timing(record, pair_times, jsonl_path)

    pairs = _collect_complete_pairs(pair_times, jsonl_path)
    return summarize_user_study(
        jsonl_path.name,
        pairs,
        approve_count=approve_count,
        edit_count=edit_count,
        reject_count=reject_count,
    )


def _collect_complete_pairs(
    pair_times: Mapping[str, Mapping[str, float]],
    jsonl_path: Path,
) -> tuple[UserStudyPair, ...]:
    pairs = tuple(
        UserStudyPair(
            study_pair_id=pair_id,
            manual_handling_ms=times["manual"],
            assisted_handling_ms=times["assisted"],
        )
        for pair_id, times in sorted(pair_times.items())
        if "manual" in times and "assisted" in times
    )
    if not pairs:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, "no complete manual/assisted study pairs found"
        )
    return pairs


def _parse_record_line(raw_line: str, jsonl_path: Path) -> Mapping[str, object]:
    try:
        parsed = json.loads(raw_line)
    except json.JSONDecodeError as error:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, str(error)
        ) from error
    if not isinstance(parsed, dict):
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, "expected JSON object per line"
        )
    # Boundary JSONL parsing.
    return cast("dict[str, object]", parsed)


def _tally_record_decisions(
    record: Mapping[str, object],
    jsonl_path: Path,
) -> tuple[int, int, int]:
    raw_decisions = record.get("decisions")
    if raw_decisions is None:
        return (0, 0, 0)
    if not isinstance(raw_decisions, list):
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, "'decisions' must be an array"
        )
    approve_count = 0
    edit_count = 0
    reject_count = 0
    # Boundary JSONL parsing.
    entries = cast("list[object]", raw_decisions)
    for raw_entry in entries:
        if not isinstance(raw_entry, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _TOOL_NAME, jsonl_path, "decision entry must be a JSON object"
            )
        # Boundary JSONL parsing.
        decision_type = cast("dict[str, object]", raw_entry).get("decision_type")
        if decision_type == "approve":
            approve_count += 1
        elif decision_type == "edit":
            edit_count += 1
        elif decision_type == "reject":
            reject_count += 1
    return (approve_count, edit_count, reject_count)


def _record_pair_timing(
    record: Mapping[str, object],
    pair_times: dict[str, dict[str, float]],
    jsonl_path: Path,
) -> None:
    raw_pair_id = record.get("study_pair_id")
    if raw_pair_id is None or raw_pair_id == "":
        return
    if not isinstance(raw_pair_id, str):
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, "'study_pair_id' must be a string"
        )
    raw_mode = record.get("handling_mode")
    if not isinstance(raw_mode, str) or raw_mode not in _VALID_HANDLING_MODES:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, f"invalid 'handling_mode' for pair {raw_pair_id!r}"
        )
    raw_time = record.get("handling_time_ms")
    if raw_time is None:
        return
    if isinstance(raw_time, bool) or not isinstance(raw_time, int | float):
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, f"invalid 'handling_time_ms' for pair {raw_pair_id!r}"
        )
    handling_ms = float(raw_time)
    if not math.isfinite(handling_ms) or handling_ms < 0.0:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, f"negative or non-finite time for pair {raw_pair_id!r}"
        )
    bucket = pair_times.setdefault(raw_pair_id, {})
    if raw_mode in bucket:
        raise SystemEvalIntegrityError.malformed_report(
            _TOOL_NAME, jsonl_path, f"duplicate {raw_mode!r} entry for pair {raw_pair_id!r}"
        )
    bucket[raw_mode] = handling_ms
