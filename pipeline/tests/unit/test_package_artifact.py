"""Unit tests for automated model artifact packaging (DATA-35, DATA-56)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.preparation.utils import STANDARD_INTENTS, compute_sha256
from pipeline.training.package_artifact import ArtifactPackagingError, package_model_artifact


def _write_valid_model_files(model_dir: Path) -> dict[str, str]:
    labels = sorted(STANDARD_INTENTS)
    config = {
        "architectures": ["DistilBertForSequenceClassification"],
        "num_labels": len(labels),
        "id2label": {str(i): label for i, label in enumerate(labels)},
    }
    (model_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (model_dir / "model.safetensors").write_bytes(b"fake-safetensors-weights")
    (model_dir / "tokenizer.json").write_text("{}", encoding="utf-8")
    (model_dir / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    return {
        name: compute_sha256(model_dir / name).lower()
        for name in ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json")
    }


def test_package_from_training_report(tmp_path: Path) -> None:
    model_dir = tmp_path / "distilbert-sample"
    model_dir.mkdir()
    _write_valid_model_files(model_dir)
    report = {
        "max_length": 64,
        "source_files": {"cleaned_sha256": "a" * 64},
        "validation": {"macro_f1_mean": 0.99, "ece_after": 0.01},
        "calibration": {"temperature": 1.15},
    }
    (model_dir / "training_report.json").write_text(json.dumps(report), encoding="utf-8")

    result = package_model_artifact(model_dir, model_version="v1.1.0")
    artifact = result["artifact"]
    assert artifact["format"] == "supportiq-model-artifact/interim-1"
    assert artifact["model_version"] == "v1.1.0"
    assert artifact["preprocessing"] == {"max_length": 64, "padding": "max_length", "truncation": True}
    assert artifact["calibration"] == {"method": "temperature_scaling", "temperature": 1.15, "ece": 0.01}
    assert (model_dir / "artifact.json").is_file()
    assert "artifact.json" in result["file_sha256"]


def test_package_from_fit3_manifests(tmp_path: Path) -> None:
    model_dir = tmp_path / "fit3-v19"
    model_dir.mkdir()
    hashes = _write_valid_model_files(model_dir)
    fit3 = {
        "model_version": "fit3-v19",
        "split_manifest_summary": {"digests_sha256": {"fit_rows": "b" * 64}},
        "internal_dev_selection": {
            "fit3_internal_dev": {"dom_dev": {"accuracy": 0.9, "macro_f1": 0.38}},
            "comb_dom_ece": 0.055,
        },
    }
    cal = {
        "model_version": "fit3-v19",
        "artifact_hashes": {
            "model.safetensors": hashes["model.safetensors"],
            "tokenizer.json": hashes["tokenizer.json"],
            "config.json": hashes["config.json"],
        },
        "tokenization": {"max_length": 64, "padding": "max_length", "truncation": True},
        "calibration": {"calibrated": True, "temperature": 1.0},
    }
    (model_dir / "fit3_manifest.json").write_text(json.dumps(fit3), encoding="utf-8")
    (model_dir / "calibration_manifest.json").write_text(json.dumps(cal), encoding="utf-8")

    result = package_model_artifact(model_dir)
    assert result["artifact"]["model_version"] == "fit3-v19"
    assert result["artifact"]["calibration"]["temperature"] == 1.0
    assert result["artifact"]["calibration"]["ece"] == 0.055


def test_package_fails_on_hash_mismatch_or_missing_metadata(tmp_path: Path) -> None:
    model_dir = tmp_path / "broken"
    model_dir.mkdir()
    _write_valid_model_files(model_dir)
    with pytest.raises(ArtifactPackagingError, match="No authoritative training metadata"):
        package_model_artifact(model_dir)

    fit3 = {
        "model_version": "fit3-v19",
        "split_manifest_summary": {"digests_sha256": {"fit_rows": "b" * 64}},
        "internal_dev_selection": {"fit3_internal_dev": {"dom_dev": {"accuracy": 0.9}}},
    }
    cal = {
        "model_version": "fit3-v19",
        "artifact_hashes": {"model.safetensors": "f" * 64},
        "tokenization": {"max_length": 64, "padding": "max_length", "truncation": True},
        "calibration": {"calibrated": False},
    }
    (model_dir / "fit3_manifest.json").write_text(json.dumps(fit3), encoding="utf-8")
    (model_dir / "calibration_manifest.json").write_text(json.dumps(cal), encoding="utf-8")
    with pytest.raises(ArtifactPackagingError, match="SHA-256 mismatch"):
        package_model_artifact(model_dir)
