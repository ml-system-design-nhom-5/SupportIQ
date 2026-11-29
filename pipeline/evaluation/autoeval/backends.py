"""Inference backends for the intent model.

* ``model_container``: uses ``apps.ml_inference.app.ModelContainer`` directly with explicit
  calibration manifest + artifact provenance verification (default for Fit2).
* ``torch``: the Hugging Face stack for legacy pinned v1.0.0 runs (requires torch + transformers).
* ``numpy``: a pure-numpy re-implementation (npbert) so CI or a lightweight machine can evaluate
  legacy released weights without installing torch.  ``parity`` checks both agree.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_FILE = REPO_ROOT / "apps" / "ml_inference" / "app.py"
_REQUIRED_MODEL_FILES = ("model.safetensors", "tokenizer.json", "config.json")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _resolve_repo_path(raw: str | Path, repo_root: Path = REPO_ROOT) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (repo_root / p)


def _display_path(path: Path, repo_root: Path = REPO_ROOT) -> str:
    try:
        return str(path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def pinned_manifest() -> dict[str, str]:
    """Read EXPECTED_MANIFEST from the ML service source without importing torch/fastapi."""
    tree = ast.parse(SERVICE_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "EXPECTED_MANIFEST" for t in node.targets):
            return ast.literal_eval(node.value)
    raise RuntimeError(f"EXPECTED_MANIFEST not found in {SERVICE_FILE}")


def pinned_46_labels() -> set[str]:
    """Read EXPECTED_46_LABELS from the ML service source without importing torch/fastapi."""
    tree = ast.parse(SERVICE_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "EXPECTED_46_LABELS" for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise RuntimeError(f"EXPECTED_46_LABELS not found in {SERVICE_FILE}")


def resolve_ml_profile(
    config: dict[str, Any],
    profile: str | None = None,
    *,
    model_dir_override: str | Path | None = None,
    calibration_manifest_override: str | Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Resolve active ML evaluation profile and artifact paths (fail-closed on unknown profile)."""
    ml_cfg = config.get("ml") or {}
    profiles = ml_cfg.get("profiles")
    if isinstance(profiles, dict) and profiles:
        active_name = profile or ml_cfg.get("profile") or ("fit2" if "fit2" in profiles else next(iter(profiles)))
        if active_name not in profiles:
            raise ValueError(f"unknown ml profile {active_name!r}; expected one of {sorted(profiles)}")
        raw_profile = dict(profiles[active_name])
    else:
        if profile is not None and profile != "legacy":
            raise ValueError(f"ml profile {profile!r} requested but config defines no ml.profiles")
        active_name = "legacy"
        raw_profile = {
            "mode": "legacy",
            "model_version": None,
            "model_dir": ml_cfg.get("model_dir", "artifacts/models/trained/distilbert-supportiq"),
            "model_dir_fallbacks": ml_cfg.get("model_dir_fallbacks", []),
            "calibration_manifest": ml_cfg.get("calibration_manifest"),
            "run_ai_service_analyze": False,
        }

    mode = str(raw_profile.get("mode") or ("model_container" if active_name == "fit2" else "legacy"))
    if mode not in ("model_container", "legacy"):
        raise ValueError(f"unsupported ml profile mode {mode!r}")

    searched_dirs: list[str] = []
    used_fallback = False
    if model_dir_override is not None:
        resolved_dir = _resolve_repo_path(model_dir_override, repo_root)
        searched_dirs.append(_display_path(resolved_dir, repo_root))
    else:
        primary = _resolve_repo_path(raw_profile["model_dir"], repo_root)
        searched_dirs.append(_display_path(primary, repo_root))
        resolved_dir = primary
        primary_has_any = primary.is_dir() and any((primary / name).exists() for name in _REQUIRED_MODEL_FILES)
        if not primary_has_any:
            for fb in raw_profile.get("model_dir_fallbacks") or []:
                fb_path = _resolve_repo_path(fb, repo_root)
                searched_dirs.append(_display_path(fb_path, repo_root))
                if fb_path.is_dir() and (fb_path / "model.safetensors").is_file():
                    resolved_dir = fb_path
                    used_fallback = True
                    break

    raw_cal = calibration_manifest_override if calibration_manifest_override is not None else raw_profile.get("calibration_manifest")
    cal_path: Path | None = None
    if raw_cal is not None and str(raw_cal).strip():
        cal_candidate = Path(str(raw_cal).strip())
        if cal_candidate.is_absolute():
            cal_path = cal_candidate
        elif len(cal_candidate.parts) == 1:
            cal_path = resolved_dir / cal_candidate
        else:
            cal_path = _resolve_repo_path(cal_candidate, repo_root)

    return {
        "profile": active_name,
        "mode": mode,
        "expected_model_version": raw_profile.get("model_version"),
        "model_dir": resolved_dir,
        "model_dir_display": _display_path(resolved_dir, repo_root),
        "searched_model_dirs": searched_dirs,
        "used_fallback_dir": used_fallback,
        "calibration_manifest_path": cal_path,
        "calibration_manifest_display": _display_path(cal_path, repo_root) if cal_path is not None else None,
        "expected_weights_sha256": (raw_profile.get("expected_weights_sha256") or "").lower() or None,
        "expected_tokenizer_sha256": (raw_profile.get("expected_tokenizer_sha256") or "").lower() or None,
        "expected_config_sha256": (raw_profile.get("expected_config_sha256") or "").lower() or None,
        "expected_calibration_sha256": (raw_profile.get("expected_calibration_sha256") or "").lower() or None,
        "run_ai_service_analyze": bool(raw_profile.get("run_ai_service_analyze", mode == "model_container")),
    }


def check_ml_artifacts_from_config(
    config_path: Path,
    profile: str | None = None,
    *,
    repo_root: Path = REPO_ROOT,
) -> tuple[bool, str]:
    """Preflight check used by wrapper scripts (e.g., scripts/docker_checks.py)."""
    cfg_file = _resolve_repo_path(config_path, repo_root)
    config = json.loads(cfg_file.read_text(encoding="utf-8"))
    resolved = resolve_ml_profile(config, profile=profile, repo_root=repo_root)
    model_dir: Path = resolved["model_dir"]
    missing = [name for name in _REQUIRED_MODEL_FILES if not (model_dir / name).is_file()]
    if resolved["mode"] == "model_container":
        cal_path: Path | None = resolved["calibration_manifest_path"]
        if cal_path is None or not cal_path.is_file():
            missing.append(cal_path.name if cal_path is not None else "calibration_manifest.json")
    if missing:
        searched = ", ".join(resolved["searched_model_dirs"])
        return (
            False,
            f"profile={resolved['profile']}: restore {', '.join(missing)} in {resolved['model_dir_display']} (searched: {searched}).",
        )
    return (
        True,
        f"profile={resolved['profile']} model_version={resolved['expected_model_version']} model_dir={resolved['model_dir_display']}",
    )


def verify_model(model_dir: Path) -> dict[str, Any]:
    """Same acceptance checks as apps/ml_inference (legacy checksums + 46-label bijection)."""
    manifest = pinned_manifest()
    expected_labels = pinned_46_labels()
    out: dict[str, Any] = {
        "profile": "legacy",
        "mode": "legacy",
        "model_dir": str(model_dir),
        "pinned_model_version": manifest.get("model_version"),
        "expected_model_version": manifest.get("model_version"),
        "model_version": manifest.get("model_version"),
    }
    files = {k: model_dir / k for k in _REQUIRED_MODEL_FILES}
    missing = [k for k, p in files.items() if not p.exists()]
    if missing:
        out.update(ok=False, error=f"missing files: {missing}")
        return out
    out["weights_sha256"] = sha256_file(files["model.safetensors"]).lower()
    out["tokenizer_sha256"] = sha256_file(files["tokenizer.json"]).lower()
    out["config_sha256"] = sha256_file(files["config.json"]).lower()
    out["checksum_match"] = (
        out["weights_sha256"] == manifest["weights_sha256"].lower()
        and out["tokenizer_sha256"] == manifest["tokenizer_sha256"].lower()
    )
    cfg = json.loads(files["config.json"].read_text(encoding="utf-8"))
    id2label = {int(k): v for k, v in cfg.get("id2label", {}).items()}
    out["n_labels"] = len(id2label)
    out["label_bijection"] = set(id2label) == set(range(46)) and set(id2label.values()) == expected_labels
    out["verified"] = bool(out["checksum_match"] and out["label_bijection"])
    out["model_mode"] = "trained" if out["verified"] else "unavailable"
    out["ok"] = out["verified"]
    return out


def verify_model_container_bundle(
    profile_cfg: dict[str, Any],
    *,
    container_factory=None,
) -> tuple[dict[str, Any], Any | None]:
    """Fail-closed provenance + runtime verification using apps.ml_inference.app.ModelContainer."""
    model_dir: Path = Path(profile_cfg["model_dir"])
    cal_path: Path | None = Path(profile_cfg["calibration_manifest_path"]) if profile_cfg.get("calibration_manifest_path") else None
    expected_version = profile_cfg.get("expected_model_version")
    errors: list[str] = []

    out: dict[str, Any] = {
        "profile": profile_cfg.get("profile", "fit2"),
        "mode": "model_container",
        "engine_source": "apps.ml_inference.app.ModelContainer",
        "model_dir": str(model_dir),
        "model_dir_display": profile_cfg.get("model_dir_display", str(model_dir)),
        "used_fallback_dir": bool(profile_cfg.get("used_fallback_dir", False)),
        "calibration_manifest_path": str(cal_path) if cal_path is not None else None,
        "calibration_manifest_display": profile_cfg.get("calibration_manifest_display"),
        "expected_model_version": expected_version,
        "pinned_model_version": expected_version,
        "model_version": None,
        "model_mode": "unavailable",
        "verified": False,
        "trained_ready": False,
        "checksum_match": False,
        "calibration_checksum_match": False,
        "version_match": False,
        "label_bijection": False,
        "ok": False,
    }

    files = {k: model_dir / k for k in _REQUIRED_MODEL_FILES}
    missing = [k for k, p in files.items() if not p.is_file()]
    if cal_path is None:
        missing.append("calibration_manifest.json (not configured)")
    elif not cal_path.is_file():
        missing.append(f"calibration_manifest ({cal_path.name})")
    if missing:
        msg = f"missing required artifacts: {missing}"
        out["errors"] = [msg]
        out["error"] = msg
        return out, None

    weights_sha = sha256_file(files["model.safetensors"]).lower()
    tokenizer_sha = sha256_file(files["tokenizer.json"]).lower()
    config_sha = sha256_file(files["config.json"]).lower()
    cal_sha = sha256_file(cal_path).lower()
    out.update(
        weights_sha256=weights_sha,
        tokenizer_sha256=tokenizer_sha,
        config_sha256=config_sha,
        calibration_manifest_sha256=cal_sha,
    )

    exp_weights = profile_cfg.get("expected_weights_sha256")
    exp_tok = profile_cfg.get("expected_tokenizer_sha256")
    exp_cfg = profile_cfg.get("expected_config_sha256")
    exp_cal = profile_cfg.get("expected_calibration_sha256")

    weights_ok = exp_weights is None or weights_sha == exp_weights
    tok_ok = exp_tok is None or tokenizer_sha == exp_tok
    cfg_ok = exp_cfg is None or config_sha == exp_cfg
    cal_ok = exp_cal is None or cal_sha == exp_cal
    if not weights_ok:
        errors.append(f"weights_sha256 mismatch: expected {exp_weights}, got {weights_sha}")
    if not tok_ok:
        errors.append(f"tokenizer_sha256 mismatch: expected {exp_tok}, got {tokenizer_sha}")
    if not cfg_ok:
        errors.append(f"config_sha256 mismatch: expected {exp_cfg}, got {config_sha}")
    if not cal_ok:
        errors.append(f"calibration_manifest_sha256 mismatch: expected {exp_cal}, got {cal_sha}")

    out["checksum_match"] = bool(weights_ok and tok_ok and cfg_ok)
    out["calibration_checksum_match"] = bool(cal_ok)

    # Validate config.json label bijection
    try:
        cfg_json = json.loads(files["config.json"].read_text(encoding="utf-8"))
        id2label = {int(k): v for k, v in (cfg_json.get("id2label") or {}).items()}
        expected_labels = pinned_46_labels()
        out["n_labels"] = len(id2label)
        out["label_bijection"] = set(id2label) == set(range(46)) and set(id2label.values()) == expected_labels
        if not out["label_bijection"]:
            errors.append(f"config.json id2label failed 46-label bijection check (n={len(id2label)})")
    except Exception as exc:
        errors.append(f"invalid config.json: {type(exc).__name__}: {exc}")

    # Parse calibration manifest metadata for auditability
    manifest_model_version = None
    try:
        cal_json = json.loads(cal_path.read_text(encoding="utf-8"))
        manifest_model_version = cal_json.get("model_version")
        cal_section = cal_json.get("calibration") if isinstance(cal_json.get("calibration"), dict) else cal_json
        rej_section = cal_json.get("selective_rejector") if isinstance(cal_json.get("selective_rejector"), dict) else {}
        out["calibration_schema_version"] = cal_json.get("schema_version")
        out["calibration_temperature"] = cal_section.get("temperature")
        out["calibration_enabled"] = cal_section.get("calibrated")
        out["selective_rejector_enabled"] = bool(rej_section.get("enabled", False)) if rej_section else False
    except Exception as exc:
        errors.append(f"invalid calibration_manifest.json: {type(exc).__name__}: {exc}")

    if errors:
        out["errors"] = errors
        out["error"] = "; ".join(errors)
        return out, None

    # Load through real serving ModelContainer (never falls back to heuristic_demo when calibration_manifest_path is set)
    try:
        if container_factory is None:
            from apps.ml_inference.app import ModelContainer
            container = ModelContainer()
        else:
            container = container_factory()
        container.load(model_dir=model_dir, calibration_manifest_path=cal_path)
    except Exception as exc:
        msg = f"ModelContainer load failed: {type(exc).__name__}: {exc}"
        out["errors"] = [msg]
        out["error"] = msg
        return out, None

    actual_version = getattr(container, "verified_model_version", None) or getattr(container, "model_version", None)
    actual_mode = getattr(container, "model_mode", "unavailable")
    actual_verified = bool(getattr(container, "verified", False))
    actual_trained_ready = bool(container.is_trained_ready()) if hasattr(container, "is_trained_ready") else False
    is_dev_fallback = bool(getattr(container, "_is_dev_fallback", False))

    out.update(
        model_version=actual_version,
        model_mode=actual_mode,
        verified=actual_verified,
        trained_ready=actual_trained_ready,
        is_dev_fallback=is_dev_fallback,
        container_device=str(getattr(container, "device", "unknown")),
    )

    if is_dev_fallback or actual_mode != "trained":
        errors.append(f"refusing non-trained runtime mode: model_mode={actual_mode!r}, dev_fallback={is_dev_fallback}")
    if not actual_verified or not actual_trained_ready:
        errors.append(
            f"ModelContainer not trained-ready/verified (verified={actual_verified}, trained_ready={actual_trained_ready})"
        )
    if getattr(container, "model_checksum", None) != weights_sha:
        errors.append(
            f"container model_checksum mismatch: expected {weights_sha}, got {getattr(container, 'model_checksum', None)!r}"
        )
    if getattr(container, "tokenizer_checksum", None) != tokenizer_sha:
        errors.append(
            f"container tokenizer_checksum mismatch: expected {tokenizer_sha}, got {getattr(container, 'tokenizer_checksum', None)!r}"
        )
    if getattr(container, "calibration_checksum", None) != cal_sha:
        errors.append(
            f"container calibration_checksum mismatch: expected {cal_sha}, got {getattr(container, 'calibration_checksum', None)!r}"
        )
    version_match = bool(actual_version) and (expected_version is None or actual_version == expected_version)
    if manifest_model_version and actual_version != manifest_model_version:
        version_match = False
        errors.append(f"container model_version {actual_version!r} != manifest model_version {manifest_model_version!r}")
    if expected_version and actual_version != expected_version:
        errors.append(f"model_version mismatch: expected {expected_version!r}, got {actual_version!r}")
    out["version_match"] = version_match

    if errors:
        out["errors"] = errors
        out["error"] = "; ".join(errors)
        out["ok"] = False
        return out, None

    out["ok"] = True
    return out, container


class ModelContainerBackend:
    """Adapter wrapping a verified apps.ml_inference.app.ModelContainer for AutoEval."""

    name = "model_container"

    def __init__(self, container: Any, *, expected_model_version: str | None = None):
        self.container = container
        self.expected_model_version = expected_model_version
        self.id2label = dict(container.id2label)
        self.latencies_ms: list[float] = []

    def predict(self, text: str, k: int = 3) -> dict[str, Any]:
        t0 = time.perf_counter()
        raw = self.container.predict(text, top_k_count=len(self.id2label))
        self.latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        if raw.get("model_mode") != "trained" or raw.get("verified") is not True:
            raise RuntimeError(
                f"ModelContainer returned unverified/non-trained prediction: "
                f"model_mode={raw.get('model_mode')!r}, verified={raw.get('verified')!r}"
            )
        if self.expected_model_version and raw.get("model_version") != self.expected_model_version:
            raise RuntimeError(
                f"ModelContainer version drift during inference: "
                f"expected {self.expected_model_version!r}, got {raw.get('model_version')!r}"
            )

        raw_top_k = raw.get("top_k") or []
        probs_by_label: dict[str, float] = {}
        ordered_items: list[tuple[str, float]] = []
        for item in raw_top_k:
            if hasattr(item, "intent") and hasattr(item, "probability"):
                lbl, prob = str(item.intent), float(item.probability)
            else:
                lbl, prob = str(item["intent"]), float(item["probability"])
            probs_by_label[lbl] = prob
            ordered_items.append((lbl, prob))

        probs = [p for _, p in ordered_items]
        entropy = float(-sum(p * math.log(max(p, 1e-12)) for p in probs))

        return {
            "intent": str(raw["intent"]),
            "confidence": float(raw["confidence"]),
            "margin": float(raw["margin"]),
            "top_k": [[lbl, round(prob, 4)] for lbl, prob in ordered_items[:k]],
            "entropy": entropy,
            "probs_by_label": probs_by_label,
            "score_kind": raw.get("score_kind"),
            "raw_confidence": raw.get("raw_confidence"),
            "raw_margin": raw.get("raw_margin"),
            "calibration_temperature": raw.get("calibration_temperature"),
            "model_version": raw.get("model_version"),
            "model_mode": raw.get("model_mode"),
            "verified": raw.get("verified"),
            "selective_accepted": raw.get("selective_accepted"),
            "selective_score": raw.get("selective_score"),
            "selective_threshold": raw.get("selective_threshold"),
            "rejected_by_experimental_adapter": raw.get("rejected_by_experimental_adapter"),
        }


class NumpyBackend:
    name = "numpy"

    def __init__(self, model_dir: Path):
        from .npbert import DistilBertClassifier
        self.model = DistilBertClassifier(str(model_dir))
        self.id2label = self.model.id2label

    def logits(self, text: str) -> np.ndarray:
        ids, _ = self.model.tok.encode(text)
        return self.model.logits(ids).astype(np.float64)


class TorchBackend:
    name = "torch"

    def __init__(self, model_dir: Path, max_length: int = 64):
        import torch  # noqa: F401
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
        self.model = AutoModelForSequenceClassification.from_pretrained(str(model_dir), local_files_only=True).eval()
        self.id2label = {int(k): v for k, v in self.model.config.id2label.items()}
        self.max_length = max_length

    def logits(self, text: str) -> np.ndarray:
        # Mirrors apps/ml_inference/app.py: max_length=64, padding="max_length", truncation.
        enc = self.tok(text, max_length=self.max_length, padding="max_length", truncation=True, return_tensors="pt")
        with self.torch.inference_mode():
            return self.model(**enc).logits[0].double().cpu().numpy()


def load_backend(model_dir: Path, preferred: str = "auto"):
    """``torch`` must succeed; ``auto`` tries torch then falls back to numpy (reason kept on the backend)."""
    fallback_reason = None
    if preferred in ("auto", "torch"):
        try:
            return TorchBackend(model_dir)
        except Exception as e:
            if preferred == "torch":
                raise
            fallback_reason = f"{type(e).__name__}: {e}"
    backend = NumpyBackend(model_dir)
    backend.fallback_reason = fallback_reason
    return backend


class IntentModel:
    """Turns raw logits into the same fields the ML service returns (+ entropy)."""

    def __init__(self, backend):
        self.backend = backend
        self.id2label = backend.id2label
        self.latencies_ms: list[float] = []

    def predict(self, text: str, k: int = 3) -> dict[str, Any]:
        t0 = time.perf_counter()
        z = self.backend.logits(text)
        self.latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        p = np.exp(z - z.max())
        p /= p.sum()
        order = np.argsort(-p)
        probs_by_label = {self.id2label[int(j)]: float(p[j]) for j in order}
        return {
            "intent": self.id2label[int(order[0])],
            "confidence": float(p[order[0]]),
            "margin": float(p[order[0]] - p[order[1]]),
            "top_k": [[self.id2label[int(j)], round(float(p[j]), 4)] for j in order[:k]],
            "entropy": float(-(p * np.log(p + 1e-12)).sum()),
            "probs_by_label": probs_by_label,
            "score_kind": "uncalibrated_softmax",
        }


def parity(model_dir: Path, texts: list[str], tol: float = 1e-3) -> dict[str, Any]:
    """Compare numpy vs torch logits; requires torch to be installed."""
    a, b = NumpyBackend(model_dir), TorchBackend(model_dir)
    diffs, flips = [], 0
    for t in texts:
        za, zb = a.logits(t), b.logits(t)
        diffs.append(float(np.max(np.abs(za - zb))))
        flips += int(np.argmax(za) != np.argmax(zb))
    return {"n": len(texts), "max_abs_logit_diff": max(diffs), "argmax_flips": flips, "ok": max(diffs) <= tol and flips == 0}
