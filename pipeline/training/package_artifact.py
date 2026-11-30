"""Automated model artifact packaging for ai-service (DATA-35, DATA-56).

Derives ``artifact.json`` (``supportiq-model-artifact/interim-1``) directly from authoritative
training metadata (``training_report.json`` from ``train_distilbert_robust.py`` or
``fit3_manifest.json`` + ``calibration_manifest.json``), verifies 46-label parity and SHA-256
checksums, and fails explicitly on missing or inconsistent metadata.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any

from pipeline.preparation.utils import STANDARD_INTENTS, compute_sha256, save_json

MODEL_ARTIFACT_FORMAT = "supportiq-model-artifact/interim-1"
ARTIFACT_FILE_NAME = "artifact.json"
REQUIRED_MODEL_FILES = (
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
)
_MAX_POSITIONS = 512
_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_METRIC_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class ArtifactPackagingError(ValueError):
    """Raised when model files or training metadata are missing, corrupt, or inconsistent."""


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ArtifactPackagingError(f"Required file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArtifactPackagingError(f"Failed to parse JSON at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ArtifactPackagingError(f"Expected JSON object in {path}")
    return data


def _validate_model_config(model_dir: Path) -> tuple[str, ...]:
    config = _read_json(model_dir / "config.json")
    architectures = config.get("architectures")
    if not isinstance(architectures, list) or "DistilBertForSequenceClassification" not in architectures:
        raise ArtifactPackagingError(
            f"Unsupported architectures in {model_dir / 'config.json'}: {architectures!r}"
        )

    label_count = len(STANDARD_INTENTS)
    num_labels = config.get("num_labels")
    if num_labels is not None and num_labels != label_count:
        raise ArtifactPackagingError(
            f"Expected num_labels={label_count} (or null), found {num_labels!r}"
        )

    id2label = config.get("id2label")
    if not isinstance(id2label, dict):
        raise ArtifactPackagingError("config.json is missing 'id2label' mapping")

    expected_keys = [str(i) for i in range(label_count)]
    if set(id2label.keys()) != set(expected_keys):
        raise ArtifactPackagingError(
            f"config.json id2label keys must be '0'..'{label_count - 1}'"
        )

    labels = tuple(str(id2label[k]) for k in expected_keys)
    if set(labels) != STANDARD_INTENTS:
        missing = sorted(STANDARD_INTENTS - set(labels))
        extra = sorted(set(labels) - STANDARD_INTENTS)
        raise ArtifactPackagingError(
            f"config.json id2label does not match 46 STANDARD_INTENTS (missing={missing}, extra={extra})"
        )
    return labels


def _validate_required_files(model_dir: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for name in REQUIRED_MODEL_FILES:
        file_path = model_dir / name
        if not file_path.is_file():
            raise ArtifactPackagingError(f"Missing required model file: {file_path}")
        checksums[name] = compute_sha256(file_path).lower()
    _read_json(model_dir / "tokenizer_config.json")
    return checksums


def _validate_sha256(value: Any, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise ArtifactPackagingError(f"{field_name} must be a 64-char hex SHA-256 string")
    normalized = value.strip().lower()
    if not _SHA256_PATTERN.fullmatch(normalized):
        raise ArtifactPackagingError(f"{field_name} is not a valid SHA-256 hex digest: {value!r}")
    return normalized


def _validate_metrics(metrics: dict[str, float]) -> dict[str, float]:
    if not metrics:
        raise ArtifactPackagingError("metrics_summary.metrics must contain at least one metric")
    validated: dict[str, float] = {}
    for key, val in metrics.items():
        if not _METRIC_NAME_PATTERN.fullmatch(key):
            raise ArtifactPackagingError(f"Invalid metric name {key!r}")
        fval = float(val)
        if not math.isfinite(fval):
            raise ArtifactPackagingError(f"Non-finite metric value for {key!r}: {val!r}")
        validated[key] = fval
    return validated


def _derive_from_training_report(
    model_dir: Path, report: dict[str, Any], model_version: str | None
) -> dict[str, Any]:
    version = model_version or model_dir.name
    if not _VERSION_PATTERN.fullmatch(version):
        raise ArtifactPackagingError(f"Invalid model_version: {version!r}")

    max_length = report.get("max_length")
    if not isinstance(max_length, int) or not (1 <= max_length <= _MAX_POSITIONS):
        raise ArtifactPackagingError(f"Invalid max_length in training_report.json: {max_length!r}")

    source_files = report.get("source_files") or {}
    data_sha = _validate_sha256(
        source_files.get("cleaned_sha256"), field_name="source_files.cleaned_sha256"
    )

    validation = report.get("validation") or {}
    raw_metrics: dict[str, float] = {}
    for src_key, dst_key in (
        ("macro_f1_mean", "cv_macro_f1_mean"),
        ("noisy_macro_f1_mean", "cv_noisy_macro_f1_mean"),
        ("accuracy_mean", "cv_accuracy_mean"),
        ("ece_after", "cv_ece_after"),
    ):
        if isinstance(validation.get(src_key), (int, float)):
            raw_metrics[dst_key] = float(validation[src_key])

    dev_set = report.get("dev_set") or {}
    if isinstance(dev_set.get("macro_f1_present_labels"), (int, float)):
        raw_metrics["dev_macro_f1_present"] = float(dev_set["macro_f1_present_labels"])

    cal_info = report.get("calibration") or {}
    calibration: dict[str, Any] | None = None
    if isinstance(cal_info.get("temperature"), (int, float)) and float(cal_info["temperature"]) > 0:
        calibration = {
            "method": "temperature_scaling",
            "temperature": float(cal_info["temperature"]),
        }
        if isinstance(validation.get("ece_after"), (int, float)):
            calibration["ece"] = float(validation["ece_after"])

    return {
        "format": MODEL_ARTIFACT_FORMAT,
        "model_version": version,
        "preprocessing": {
            "max_length": max_length,
            "padding": "max_length",
            "truncation": True,
        },
        "training_data_manifest_sha256": data_sha,
        "metrics_summary": {
            "run_id": version,
            "metrics": _validate_metrics(raw_metrics),
        },
        "calibration": calibration,
    }


def _derive_from_fit3_manifests(
    model_dir: Path,
    fit3: dict[str, Any],
    cal_manifest: dict[str, Any],
    checksums: dict[str, str],
    model_version: str | None,
) -> dict[str, Any]:
    declared_version = fit3.get("model_version")
    cal_version = cal_manifest.get("model_version")
    if declared_version != cal_version:
        raise ArtifactPackagingError(
            f"Version mismatch between fit3_manifest ({declared_version!r}) and calibration_manifest ({cal_version!r})"
        )
    version = model_version or str(declared_version)
    if not _VERSION_PATTERN.fullmatch(version):
        raise ArtifactPackagingError(f"Invalid model_version: {version!r}")

    # Verify artifact hashes declared in calibration_manifest.json if present.
    declared_hashes = cal_manifest.get("artifact_hashes") or {}
    for fname, expected_hash in declared_hashes.items():
        if fname in checksums:
            expected_norm = _validate_sha256(expected_hash, field_name=f"artifact_hashes.{fname}")
            if checksums[fname] != expected_norm:
                raise ArtifactPackagingError(
                    f"SHA-256 mismatch for {fname}: expected {expected_norm}, got {checksums[fname]}"
                )

    tok = cal_manifest.get("tokenization") or {}
    max_length = tok.get("max_length")
    padding = tok.get("padding")
    truncation = tok.get("truncation")
    if not isinstance(max_length, int) or not (1 <= max_length <= _MAX_POSITIONS):
        raise ArtifactPackagingError(f"Invalid tokenization.max_length: {max_length!r}")
    if padding != "max_length" or truncation is not True:
        raise ArtifactPackagingError(
            f"Unsupported tokenization settings: padding={padding!r}, truncation={truncation!r}"
        )

    digests = (fit3.get("split_manifest_summary") or {}).get("digests_sha256") or {}
    data_sha = _validate_sha256(
        digests.get("fit_rows"), field_name="split_manifest_summary.digests_sha256.fit_rows"
    )

    sel = fit3.get("internal_dev_selection") or {}
    dom_dev = (sel.get("fit3_internal_dev") or {}).get("dom_dev") or {}
    raw_metrics: dict[str, float] = {}
    for src_key, dst_key in (
        ("accuracy", "dom_dev_accuracy"),
        ("macro_f1", "dom_dev_macro_f1"),
        ("scope_accuracy", "dom_dev_scope_accuracy"),
        ("ece", "dom_dev_ece"),
    ):
        if isinstance(dom_dev.get(src_key), (int, float)):
            raw_metrics[dst_key] = float(dom_dev[src_key])

    cal_block = cal_manifest.get("calibration") or {}
    calibration: dict[str, Any] | None = None
    if cal_block.get("calibrated") is True:
        temp = cal_block.get("temperature")
        if not isinstance(temp, (int, float)) or float(temp) <= 0:
            raise ArtifactPackagingError(f"Invalid calibration temperature: {temp!r}")
        calibration = {
            "method": "temperature_scaling",
            "temperature": float(temp),
        }
        if isinstance(sel.get("comb_dom_ece"), (int, float)):
            calibration["ece"] = float(sel["comb_dom_ece"])

    return {
        "format": MODEL_ARTIFACT_FORMAT,
        "model_version": version,
        "preprocessing": {
            "max_length": max_length,
            "padding": "max_length",
            "truncation": True,
        },
        "training_data_manifest_sha256": data_sha,
        "metrics_summary": {
            "run_id": version,
            "metrics": _validate_metrics(raw_metrics),
        },
        "calibration": calibration,
    }


def package_model_artifact(
    model_dir: str | Path,
    *,
    model_version: str | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate a trained model directory and write ``artifact.json`` from training metadata.

    Returns a summary dict containing ``artifact_path``, ``artifact``, and ``file_sha256``.
    """
    directory = Path(model_dir)
    if not directory.is_dir():
        raise ArtifactPackagingError(f"Model directory does not exist: {directory}")

    checksums = _validate_required_files(directory)
    _validate_model_config(directory)

    report_path = directory / "training_report.json"
    fit3_path = directory / "fit3_manifest.json"
    cal_path = directory / "calibration_manifest.json"

    if report_path.is_file():
        artifact_doc = _derive_from_training_report(
            directory, _read_json(report_path), model_version
        )
    elif fit3_path.is_file() and cal_path.is_file():
        artifact_doc = _derive_from_fit3_manifests(
            directory,
            _read_json(fit3_path),
            _read_json(cal_path),
            checksums,
            model_version,
        )
    else:
        raise ArtifactPackagingError(
            f"No authoritative training metadata found in {directory} "
            "(expected training_report.json or fit3_manifest.json + calibration_manifest.json)"
        )

    dest = Path(output_path) if output_path is not None else directory / ARTIFACT_FILE_NAME
    save_json(artifact_doc, dest)
    checksums[dest.name] = compute_sha256(dest).lower()
    return {
        "artifact_path": str(dest),
        "artifact": artifact_doc,
        "file_sha256": checksums,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Package and validate supportiq-model-artifact/interim-1 artifact.json."
    )
    parser.add_argument("--model-dir", required=True, help="Directory with model weights & metadata")
    parser.add_argument("--model-version", default=None, help="Override model_version if needed")
    parser.add_argument("--output", default=None, help="Output path (default: <model-dir>/artifact.json)")
    args = parser.parse_args()

    result = package_model_artifact(
        args.model_dir,
        model_version=args.model_version,
        output_path=args.output,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
