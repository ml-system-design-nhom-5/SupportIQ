"""Checksum-verified benchmark dataset, contract label, and gate-record loaders."""

import csv
import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from supportiq_benchmark.domain import (
    BenchmarkCase,
    BenchmarkSuite,
    GateReferenceSummary,
    IntentName,
    NoiseCase,
    OosCase,
    PlaceholderMode,
    parse_intent_labels_yaml,
)
from supportiq_benchmark.errors import (
    BenchmarkConfigError,
    BenchmarkIntegrityError,
    ChecksumMismatchError,
    TaxonomyMismatchError,
)

__all__ = (
    "load_bitext_holdout_suite",
    "load_canonical_labels",
    "load_gate_reference",
    "load_intent_v2_suite",
)

_NUMBERED_PLACEHOLDER_PATTERN = re.compile(r"\[([A-Z_]+)_\d+\]")
_EXPECTED_LABEL_COUNT = 46


def load_canonical_labels(repo_root: Path) -> tuple[IntentName, ...]:
    """Load and validate the 46 canonical intent labels from `IntentLabel.yaml`."""
    schema_path = repo_root / "contracts" / "schemas" / "IntentLabel.yaml"
    if not schema_path.is_file():
        raise BenchmarkIntegrityError.missing_contract_schema(schema_path)
    labels = parse_intent_labels_yaml(schema_path.read_text(encoding="utf-8"))
    if len(labels) != _EXPECTED_LABEL_COUNT:
        raise TaxonomyMismatchError.contract_label_count(_EXPECTED_LABEL_COUNT, len(labels))
    return labels


def load_intent_v2_suite(
    repo_root: Path,
    *,
    placeholder_mode: PlaceholderMode,
) -> BenchmarkSuite:
    """Verify checksums and load `data/benchmarks/intent/v2/` sets."""
    suite_dir = repo_root / "data" / "benchmarks" / "intent" / "v2"
    manifest_path = suite_dir / "manifest.json"
    if not manifest_path.is_file():
        raise BenchmarkIntegrityError.missing_manifest(manifest_path)
    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw_manifest, dict):
        raise BenchmarkIntegrityError.invalid_json_object(manifest_path)
    manifest = cast("dict[str, object]", raw_manifest)
    raw_hashes = manifest.get("files")
    if not isinstance(raw_hashes, dict):
        raise BenchmarkIntegrityError.invalid_manifest(manifest_path)
    file_hashes = cast("dict[object, object]", raw_hashes)

    labels = load_canonical_labels(repo_root)
    valid_set = set(labels)
    for filename in ("cases.jsonl", "ml_noise.jsonl", "ml_oos.jsonl"):
        expected_sha = file_hashes.get(filename)
        if not isinstance(expected_sha, str):
            raise BenchmarkIntegrityError.missing_manifest_hash(manifest_path, filename)
        _verify_sha256(suite_dir / filename, expected_sha)

    clean_cases = _parse_clean_cases(
        suite_dir / "cases.jsonl",
        valid_set,
        placeholder_mode=placeholder_mode,
    )
    noise_cases = _parse_noise_cases(
        suite_dir / "ml_noise.jsonl",
        valid_set,
        placeholder_mode=placeholder_mode,
    )
    oos_cases = _parse_oos_cases(
        suite_dir / "ml_oos.jsonl",
        placeholder_mode=placeholder_mode,
    )
    return BenchmarkSuite(
        name="data/benchmarks/intent/v2",
        cases=clean_cases,
        noise_cases=noise_cases,
        oos_cases=oos_cases,
        labels=labels,
    )


def load_bitext_holdout_suite(
    csv_path: Path,
    labels: tuple[IntentName, ...],
    *,
    placeholder_mode: PlaceholderMode,
) -> BenchmarkSuite:
    """Load an optional local Bitext hold-out CSV with `instruction` and `intent` columns."""
    if not csv_path.is_file():
        raise BenchmarkConfigError.bitext_not_found(csv_path)
    valid_set = set(labels)
    cases: list[BenchmarkCase] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or not {"instruction", "intent"}.issubset(
            set(reader.fieldnames)
        ):
            raise BenchmarkConfigError.bitext_missing_columns()
        for idx, row in enumerate(reader):
            raw_intent = (row.get("intent") or "").strip()
            raw_text = (row.get("instruction") or "").strip()
            if not raw_text or raw_intent not in valid_set:
                raise BenchmarkIntegrityError.invalid_bitext_row(csv_path, idx)
            text = _apply_placeholder_mode(raw_text, placeholder_mode=placeholder_mode)
            cases.append(
                BenchmarkCase(
                    case_id=f"bitext-{idx}",
                    text=text,
                    true_intent=IntentName(raw_intent),
                    primary_slice="bitext_holdout",
                )
            )
    return BenchmarkSuite(
        name=csv_path.name,
        cases=tuple(cases),
        noise_cases=(),
        oos_cases=(),
        labels=labels,
    )


def load_gate_reference(gate_run_path: Path) -> GateReferenceSummary:
    """Parse optional verified offline gate record (`gate-run.json`)."""
    if not gate_run_path.is_file():
        raise BenchmarkConfigError.gate_run_not_found(gate_run_path)
    loaded = json.loads(gate_run_path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise BenchmarkIntegrityError.invalid_json_object(gate_run_path)
    raw = cast("dict[str, object]", loaded)
    release_id = str(raw.get("release_id", ""))
    outcome = str(raw.get("outcome", "unknown"))

    esc_block = _read_mapping(raw.get("escalation_cases"))
    esc_results = _read_mapping_list(esc_block.get("results"))
    esc_passed = sum(1 for entry in esc_results if entry.get("passed") is True)

    guardrail_list = _read_mapping_list(raw.get("guardrails"))
    guard_total = sum(_read_int(suite, "tests") for suite in guardrail_list)
    guard_failed = sum(
        _read_int(suite, "failures") + _read_int(suite, "errors") + _read_int(suite, "skipped")
        for suite in guardrail_list
    )

    llm_block = _read_mapping(raw.get("llm"))
    llm_calls = _read_int(llm_block, "calls")
    return GateReferenceSummary(
        release_id=release_id,
        escalation_passed=esc_passed,
        escalation_total=len(esc_results),
        guardrails_passed=guard_total - guard_failed,
        guardrails_total=guard_total,
        llm_calls=llm_calls,
        outcome=outcome,
    )


def _read_mapping(raw_value: object) -> Mapping[str, object]:
    if isinstance(raw_value, dict):
        return cast("dict[str, object]", raw_value)
    return {}


def _read_mapping_list(raw_value: object) -> tuple[Mapping[str, object], ...]:
    if not isinstance(raw_value, list):
        return ()
    entries = cast("list[object]", raw_value)
    return tuple(cast("dict[str, object]", entry) for entry in entries if isinstance(entry, dict))


def _read_int(mapping: Mapping[str, object], key: str) -> int:
    raw_value = mapping.get(key)
    if isinstance(raw_value, int) and not isinstance(raw_value, bool):
        return raw_value
    return 0


def _parse_clean_cases(
    path: Path,
    valid_set: set[IntentName],
    *,
    placeholder_mode: PlaceholderMode,
) -> tuple[BenchmarkCase, ...]:
    parsed: list[BenchmarkCase] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        row = cast("dict[str, object]", json.loads(raw_line))
        intent_text = str(row["true_intent"])
        if intent_text not in valid_set:
            raise BenchmarkIntegrityError.unknown_intent(path, intent_text)
        row_text = _apply_placeholder_mode(str(row["text"]), placeholder_mode=placeholder_mode)
        parsed.append(
            BenchmarkCase(
                case_id=str(row["id"]),
                text=row_text,
                true_intent=IntentName(intent_text),
                primary_slice=str(row["primary_slice"]),
            )
        )
    return tuple(parsed)


def _parse_noise_cases(
    path: Path,
    valid_set: set[IntentName],
    *,
    placeholder_mode: PlaceholderMode,
) -> tuple[NoiseCase, ...]:
    parsed: list[NoiseCase] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        row = cast("dict[str, object]", json.loads(raw_line))
        intent_text = str(row["true_intent"])
        if intent_text not in valid_set:
            raise BenchmarkIntegrityError.unknown_intent(path, intent_text)
        row_text = _apply_placeholder_mode(str(row["text"]), placeholder_mode=placeholder_mode)
        parsed.append(
            NoiseCase(
                case_id=str(row["id"]),
                source_id=str(row["source_id"]),
                kind=str(row["kind"]),
                text=row_text,
                true_intent=IntentName(intent_text),
            )
        )
    return tuple(parsed)


def _parse_oos_cases(path: Path, *, placeholder_mode: PlaceholderMode) -> tuple[OosCase, ...]:
    parsed: list[OosCase] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        row = cast("dict[str, object]", json.loads(raw_line))
        row_text = _apply_placeholder_mode(str(row["text"]), placeholder_mode=placeholder_mode)
        parsed.append(
            OosCase(
                case_id=str(row["id"]),
                category=str(row["category"]),
                text=row_text,
            )
        )
    return tuple(parsed)


def _apply_placeholder_mode(text: str, *, placeholder_mode: PlaceholderMode) -> str:
    if placeholder_mode is PlaceholderMode.RAW:
        return text
    return _NUMBERED_PLACEHOLDER_PATTERN.sub(r"[\1]", text)


def _verify_sha256(path: Path, expected_hex: str) -> None:
    if not path.is_file():
        raise BenchmarkIntegrityError.missing_file(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest.lower() != expected_hex.lower():
        raise ChecksumMismatchError(path, expected_hex.lower(), digest.lower())
