"""Frozen candidate exporter & bundle verifier for Fit3-v2+ artifacts."""

from __future__ import annotations

import datetime as dt
import gc
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification

from apps.core_backend.intent.routing import STANDARD_INTENTS_46
from pipeline.evaluation.autoeval.backends import verify_model_container_bundle
from pipeline.training.fit3_closed_form import (
    DEFAULT_PROVENANCE_OUT,
    REPO_ROOT,
    sha256_file,
    tensor_bytes_sha256,
    validate_fit3_export_paths,
)

FIT2_EXPECTED_HASHES: Dict[str, str] = {
    "weights_sha256": "f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa",
    "tokenizer_sha256": "41b9d12a4c559e4098f30173bc0f76d092c43d7b1f873e7027da45a256f30f87",
    "config_sha256": "6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2",
    "calibration_manifest_sha256": "782c88db3fcd80615c3dceabbdb96ea2be7aa769119201f94229535becc7ae39",
}


def verify_fit2_release_hashes(fit2_dir: Path) -> Dict[str, str]:
    checks = {
        "weights_sha256": fit2_dir / "model.safetensors",
        "tokenizer_sha256": fit2_dir / "tokenizer.json",
        "config_sha256": fit2_dir / "config.json",
        "calibration_manifest_sha256": fit2_dir / "calibration_manifest.json",
    }
    actual: Dict[str, str] = {}
    for k, p in checks.items():
        if not p.is_file():
            raise FileNotFoundError(f"Missing baseline Fit2 file: {p}")
        got = sha256_file(p)
        if got != FIT2_EXPECTED_HASHES[k]:
            raise RuntimeError(f"Fit2 baseline hash mismatch for {p.name}: {got} != {FIT2_EXPECTED_HASHES[k]}")
        actual[k] = got
    return actual


def export_frozen_candidate(
    *,
    candidate_id: str,
    display_name: str,
    fit2_dir: Path,
    out_dir: Path,
    provenance_out: Path,
    params: Dict[str, Any],
    temperature: float,
    calibration_method: str,
    calibration_sample_count: int,
    selective_rejector: Optional[Dict[str, Any]],
    split_manifest: Dict[str, Any],
    internal_dev_selection: Dict[str, Any],
    repro_command: str,
    seed: int = 20261113,
) -> Dict[str, Any]:
    """Freeze weights, calibration manifest, selective_rejector, and provenance cleanly."""
    resolved_out, resolved_prov = validate_fit3_export_paths(
        out_dir=out_dir,
        provenance_out=provenance_out,
        fit2_dir=fit2_dir,
        canonical_provenance_path=DEFAULT_PROVENANCE_OUT,
    )
    fit3_v1_dir = (REPO_ROOT / "artifacts/models/candidates/fit3-v1").resolve()
    if resolved_out == fit3_v1_dir or resolved_out.is_relative_to(fit3_v1_dir):
        raise ValueError(f"Refusing to overwrite frozen fit3-v1 directory: {resolved_out}")

    fit2_hashes = verify_fit2_release_hashes(fit2_dir)
    if float(temperature) < 1.0:
        raise ValueError(f"Calibration temperature must be >= 1.0, got {temperature}")

    head_scope = str(params["head_scope"])
    if head_scope not in ("classifier", "pre_and_classifier"):
        raise ValueError(f"Unsupported head_scope: {head_scope}")
    frozen_prefixes = ("distilbert.",) if head_scope == "pre_and_classifier" else ("distilbert.", "pre_classifier.")

    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to("cpu").eval()
    id2label = {int(k): str(v) for k, v in model.config.id2label.items()}
    if [id2label[i] for i in range(46)] != list(STANDARD_INTENTS_46):
        raise ValueError("Baseline id2label mismatch vs STANDARD_INTENTS_46")

    pre_frozen_hashes = {
        name: tensor_bytes_sha256(param)
        for name, param in model.named_parameters()
        if any(name.startswith(pref) for pref in frozen_prefixes)
    }

    with torch.no_grad():
        if head_scope == "pre_and_classifier":
            model.pre_classifier.weight.copy_(torch.tensor(params["pre_W"], dtype=model.pre_classifier.weight.dtype))
            model.pre_classifier.bias.copy_(torch.tensor(params["pre_b"], dtype=model.pre_classifier.bias.dtype))
        model.classifier.weight.copy_(torch.tensor(params["W"], dtype=model.classifier.weight.dtype))
        model.classifier.bias.copy_(torch.tensor(params["b"], dtype=model.classifier.bias.dtype))

    for name, expected_h in pre_frozen_hashes.items():
        got_h = tensor_bytes_sha256(dict(model.named_parameters())[name])
        if got_h != expected_h:
            raise AssertionError(f"Frozen parameter mutated during update: {name}")

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    resolved_prov.parent.mkdir(parents=True, exist_ok=True)
    model.config._name_or_path = str(candidate_id)

    rej_payload: Dict[str, Any]
    if selective_rejector is not None and bool(selective_rejector.get("enabled", False)):
        rej_payload = {
            "enabled": True,
            "type": "logistic_regression_v1",
            "feature_spec": str(selective_rejector["feature_spec"]),
            "feature_dim": int(selective_rejector["feature_dim"]),
            "scaler_mean": [float(x) for x in selective_rejector["scaler_mean"]],
            "scaler_scale": [float(x) for x in selective_rejector["scaler_scale"]],
            "weights": [float(x) for x in selective_rejector["weights"]],
            "bias": float(selective_rejector["bias"]),
            "threshold": float(selective_rejector["threshold"]),
            "reject_when": "below",
            "positive_label": "in_scope",
        }
    else:
        rej_payload = {
            "enabled": False,
            "type": "logistic_regression_v1",
            "feature_spec": "logit_geometry_v1",
            "feature_dim": 8,
            "scaler_mean": [0.0] * 8,
            "scaler_scale": [1.0] * 8,
            "weights": [0.0] * 8,
            "bias": 0.0,
            "threshold": 0.0,
            "reject_when": "below",
            "positive_label": "in_scope",
        }

    with tempfile.TemporaryDirectory(dir=resolved_out.parent, prefix=f".staging_{candidate_id}_") as stage_root:
        stage_dir = Path(stage_root) / "bundle"
        stage_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(stage_dir), safe_serialization=True)
        for tok_fname in ("tokenizer.json", "tokenizer_config.json", "vocab.txt", "special_tokens_map.json"):
            src_p = fit2_dir / tok_fname
            if src_p.is_file():
                shutil.copy2(src_p, stage_dir / tok_fname)

        reloaded = AutoModelForSequenceClassification.from_pretrained(str(stage_dir), local_files_only=True).eval()
        rel_params = dict(reloaded.named_parameters())
        for name, expected_h in pre_frozen_hashes.items():
            if tensor_bytes_sha256(rel_params[name]) != expected_h:
                raise AssertionError(f"Reloaded frozen parameter mismatch: {name}")

        art_hashes = {
            "model.safetensors": sha256_file(stage_dir / "model.safetensors"),
            "tokenizer.json": sha256_file(stage_dir / "tokenizer.json"),
            "config.json": sha256_file(stage_dir / "config.json"),
        }
        if art_hashes["tokenizer.json"] != fit2_hashes["tokenizer_sha256"]:
            raise AssertionError("Exported tokenizer.json SHA-256 differs from Fit2!")
        if art_hashes["model.safetensors"] == fit2_hashes["weights_sha256"]:
            raise AssertionError("Exported weights SHA-256 equals Fit2 (no effective change)!")

        cal_manifest = {
            "schema_version": "selective_calibration.v1",
            "model_version": str(candidate_id),
            "weights_sha256": art_hashes["model.safetensors"],
            "tokenizer_sha256": art_hashes["tokenizer.json"],
            "config_sha256": art_hashes["config.json"],
            "artifact_hashes": art_hashes,
            "tokenization": {"max_length": 64, "padding": "max_length", "truncation": True},
            "label_space": {
                "num_labels": 46,
                "valid_46_label_bijection": True,
                "id2label": {str(i): lbl for i, lbl in enumerate(STANDARD_INTENTS_46)},
            },
            "calibration": {
                "method": calibration_method,
                "temperature": float(temperature),
                "min_temperature": 1.0,
                "calibrated": True,
                "calibration_sample_count": int(calibration_sample_count),
            },
            "selective_rejector": rej_payload,
        }
        stage_cal_path = stage_dir / "calibration_manifest.json"
        stage_cal_path.write_bytes((json.dumps(cal_manifest, indent=2) + "\n").encode("utf-8"))
        cal_sha = sha256_file(stage_cal_path)

        bundle_check, container = verify_model_container_bundle(
            {
                "model_dir": stage_dir,
                "calibration_manifest_path": stage_cal_path,
                "expected_model_version": str(candidate_id),
                "expected_weights_sha256": art_hashes["model.safetensors"],
                "expected_tokenizer_sha256": art_hashes["tokenizer.json"],
                "expected_config_sha256": art_hashes["config.json"],
                "expected_calibration_sha256": cal_sha,
            }
        )
        if not bundle_check.get("ok") or container is None:
            raise RuntimeError(f"ModelContainer bundle verification failed: {bundle_check}")

        container_info = {
            "model_version": container.verified_model_version or container.model_version,
            "model_checksum": container.model_checksum,
            "calibration_checksum": container.calibration_checksum,
            "temperature": container.calibration_temperature,
            "selective_rejector_enabled": bool((container._selective_rejector or {}).get("enabled", False)),
            "verified": bool(bundle_check.get("ok") and getattr(container, "verified", False)),
        }

        provenance = {
            "schema_version": "supportiq_fit3_provenance.v2",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "model_version": str(candidate_id),
            "display_name": str(display_name),
            "head_scope": head_scope,
            "fit2_baseline_verified": fit2_hashes,
            "artifact_dir": str(resolved_out.relative_to(REPO_ROOT)).replace("\\", "/") if resolved_out.is_relative_to(REPO_ROOT) else str(resolved_out),
            "artifact_hashes": {
                "weights_sha256": art_hashes["model.safetensors"],
                "tokenizer_sha256": art_hashes["tokenizer.json"],
                "config_sha256": art_hashes["config.json"],
                "calibration_manifest_sha256": cal_sha,
            },
            "calibration": cal_manifest["calibration"],
            "selective_rejector": {
                "enabled": rej_payload["enabled"],
                "feature_spec": rej_payload["feature_spec"],
                "feature_dim": rej_payload["feature_dim"],
                "threshold": rej_payload["threshold"],
            },
            "reproducibility": {
                "command": repro_command,
                "seed": seed,
                "frozen_tensor_prefixes": list(frozen_prefixes),
                "frozen_tensor_count": len(pre_frozen_hashes),
            },
            "split_manifest_summary": {
                "counts": split_manifest.get("counts"),
                "digests_sha256": split_manifest.get("digests_sha256"),
                "leakage_audit": split_manifest.get("leakage_audit"),
                "cache_sha256": split_manifest.get("cache_sha256"),
            },
            "internal_dev_selection": internal_dev_selection,
            "model_container_check": container_info,
        }
        (stage_dir / "fit3_manifest.json").write_bytes((json.dumps(provenance, indent=2) + "\n").encode("utf-8"))

        del model, reloaded, container
        gc.collect()
        if resolved_out.exists():
            raise FileExistsError(f"Output directory appeared concurrently before publish: {resolved_out}")
        shutil.move(str(stage_dir), str(resolved_out))

    with tempfile.NamedTemporaryFile(dir=resolved_prov.parent, prefix=f".staging_prov_{candidate_id}_", suffix=".json", delete=False) as tf:
        stage_prov_path = Path(tf.name)
    try:
        stage_prov_path.write_bytes((json.dumps(provenance, indent=2) + "\n").encode("utf-8"))
        if resolved_prov.exists():
            raise FileExistsError(f"Provenance output appeared concurrently before publish: {resolved_prov}")
        stage_prov_path.replace(resolved_prov)
    finally:
        if stage_prov_path.exists():
            stage_prov_path.unlink()
    return provenance
