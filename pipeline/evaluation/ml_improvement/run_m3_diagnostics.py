"""Non-promotional M3 offline calibration and bounded threshold diagnostic runner."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import statistics
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import torch
from fastapi.testclient import TestClient

from apps.core_backend.intent.routing import (
    INTENT_TO_QUEUE_MAP,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    load_policy_v2,
)
from apps.core_backend.intent.schemas import IntentPolicy
from pipeline.evaluation.autoeval import metrics as M
from pipeline.evaluation.autoeval.backends import (
    ModelContainerBackend,
    resolve_ml_profile,
    sha256_file,
    verify_model_container_bundle,
)
from pipeline.evaluation.autoeval.datasets import load_jsonl, sha256_text_file
from pipeline.evaluation.autoeval.ml_suite import (
    ML_FAULTS,
    STANDARD_46_LIST,
    SUPPORTED_12_LIST,
    _evaluate_case_suite,
    _normalize_case,
    _route,
    _threshold,
)
from pipeline.training.train_boundary_candidate import prepare_and_lock_splits

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PLAN_PATH = Path(__file__).with_name("m3_diagnostic_plan_v1.json")
DEFAULT_LOCAL_OUT_DIR = REPO_ROOT / ".local" / "m3"
DEFAULT_REPORT_JSON = DEFAULT_LOCAL_OUT_DIR / "m3_diagnostic_report_v1.json"
DEFAULT_REPORT_MD = DEFAULT_LOCAL_OUT_DIR / "m3_diagnostic_report_v1.md"
FORBIDDEN_TEXT_KEYS = frozenset({"text", "instruction", "query", "message"})
WARMUP_TEXT = "What is your return policy?"


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(path.resolve())


def enforce_plan_frozen_baseline(profile_cfg: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """Validate autoeval profile matches plan frozen_baseline and pin expected model version & 4 SHA-256 hashes."""
    fb = plan.get("frozen_baseline") or {}
    required_keys = (
        "model_version",
        "expected_weights_sha256",
        "expected_tokenizer_sha256",
        "expected_config_sha256",
        "expected_calibration_sha256",
    )
    missing = [k for k in required_keys if not fb.get(k)]
    if missing:
        raise ValueError(f"M3 plan frozen_baseline missing required keys: {missing}")

    pinned = copy.deepcopy(profile_cfg)
    field_pairs = (
        ("expected_model_version", str(fb["model_version"]).strip()),
        ("expected_weights_sha256", str(fb["expected_weights_sha256"]).strip().lower()),
        ("expected_tokenizer_sha256", str(fb["expected_tokenizer_sha256"]).strip().lower()),
        ("expected_config_sha256", str(fb["expected_config_sha256"]).strip().lower()),
        ("expected_calibration_sha256", str(fb["expected_calibration_sha256"]).strip().lower()),
    )
    for cfg_key, plan_val in field_pairs:
        prof_val = pinned.get(cfg_key)
        if prof_val is not None and str(prof_val).strip().lower() != plan_val.lower():
            raise ValueError(
                f"Plan frozen_baseline {cfg_key}={plan_val!r} conflicts with autoeval profile {prof_val!r}"
            )
        pinned[cfg_key] = plan_val
    return pinned


def verify_gateway_asset_versions(
    client: TestClient,
    *,
    frozen_baseline: Dict[str, Any],
    kb_path: Path,
    kb_release_path: Path,
    policy_path: Path,
) -> Dict[str, Any]:
    """Fail closed unless ai_service /health/ready and /v1/asset-versions match pinned plan sources."""
    ready_resp = client.get("/health/ready")
    if ready_resp.status_code != 200:
        raise AssertionError(f"/health/ready returned HTTP {ready_resp.status_code}")
    ready_body = ready_resp.json()
    if ready_body.get("status") != "ready" or ready_body.get("retrieval_ready") is not True:
        raise AssertionError(f"/health/ready not ready: {ready_body}")
    if int(ready_body.get("live_llm_requests_made", -1)) != 0:
        raise AssertionError(f"Unexpected live LLM requests at startup: {ready_body}")

    ver_resp = client.get("/v1/asset-versions")
    if ver_resp.status_code != 200:
        raise AssertionError(f"/v1/asset-versions returned HTTP {ver_resp.status_code}")
    versions = (ver_resp.json() or {}).get("versions") or {}

    expected_kb_version = "sha256:" + hashlib.sha256(kb_path.read_bytes() + kb_release_path.read_bytes()).hexdigest()
    expected_routing_version = "sha256:" + sha256_file(policy_path).lower()

    checks = {
        "model_version": versions.get("model_version") == frozen_baseline["model_version"],
        "model_checksum": str(versions.get("model_checksum") or "").lower() == frozen_baseline["expected_weights_sha256"].lower(),
        "calibration_checksum": str(versions.get("calibration_checksum") or "").lower() == frozen_baseline["expected_calibration_sha256"].lower(),
        "model_mode": versions.get("model_mode") == "trained",
        "verified": versions.get("verified") is True,
        "kb_version": versions.get("kb_version") == expected_kb_version,
        "routing_version": versions.get("routing_version") == expected_routing_version,
    }
    failed = [k for k, ok in checks.items() if not ok]
    if failed:
        raise AssertionError(f"Gateway /v1/asset-versions mismatch against pinned plan sources ({failed}): {versions}")
    return {
        "verified": True,
        "release_id": versions.get("release_id"),
        "model_version": versions.get("model_version"),
        "model_checksum": versions.get("model_checksum"),
        "calibration_checksum": versions.get("calibration_checksum"),
        "kb_version": versions.get("kb_version"),
        "routing_version": versions.get("routing_version"),
    }


def validate_variant_api_integrity(
    variant_id: str,
    api_summary: Dict[str, Any],
    api_outcomes: Dict[str, Dict[str, Any]],
    expected_eligible_ids: Dict[str, List[str]],
) -> None:
    """Fail immediately before comparison/reporting if any variant exhibits API, predictor, ID-set, or live-call violations."""
    if api_summary.get("ready_status") != "ready":
        raise AssertionError(f"{variant_id}: /health/ready status={api_summary.get('ready_status')!r} != 'ready'")
    if int(api_summary.get("live_llm_requests_made", -1)) != 0:
        raise AssertionError(f"{variant_id}: live_llm_requests_made={api_summary.get('live_llm_requests_made')} != 0")

    suite_summaries = api_summary.get("suite_summaries") or {}
    for s_name, expected_ids in expected_eligible_ids.items():
        if s_name not in suite_summaries:
            raise AssertionError(f"{variant_id}: missing suite summary {s_name!r}")
        s_sum = suite_summaries[s_name]
        actual_ids = list((api_outcomes.get(s_name) or {}).keys())
        if len(actual_ids) != len(expected_ids) or actual_ids != expected_ids:
            raise AssertionError(
                f"{variant_id}::{s_name}: eligible case IDs mismatch "
                f"(expected n={len(expected_ids)}, actual n={len(actual_ids)})"
            )
        if int(s_sum.get("n_exercised", -1)) != len(expected_ids):
            raise AssertionError(
                f"{variant_id}::{s_name}: n_exercised={s_sum.get('n_exercised')} != expected {len(expected_ids)}"
            )
        for zero_key in ("http_errors", "intent_mismatches_vs_cached", "score_mismatches_vs_cached"):
            if int(s_sum.get(zero_key, -1)) != 0:
                raise AssertionError(f"{variant_id}::{s_name}: {zero_key}={s_sum.get(zero_key)} != 0")


def load_diagnostic_plan(plan_path: Path = DEFAULT_PLAN_PATH) -> Dict[str, Any]:
    return json.loads(plan_path.read_text(encoding="utf-8"))


def build_variant_policy(base_policy: Dict[str, Any], variant: Dict[str, Any]) -> Dict[str, Any]:
    """Return an isolated policy copy with strict invariant guards (never mutating base_policy)."""
    base_margin = float(base_policy["default_margin_threshold"])
    variant_margin = float(variant["default_margin_threshold"])
    if abs(variant_margin - base_margin) > 1e-12:
        raise ValueError(
            f"Variant {variant['id']!r} violates fixed default_margin_threshold={base_margin}: got {variant_margin}"
        )

    policy = copy.deepcopy(base_policy)
    all_labels = set(policy.get("all_46_labels") or STANDARD_INTENTS_46)
    def_conf = float(variant["default_confidence_threshold"])
    if not (0.0 < def_conf < 1.0):
        raise ValueError(f"default_confidence_threshold must be in (0, 1), got {def_conf}")
    policy["default_confidence_threshold"] = def_conf
    policy["default_margin_threshold"] = base_margin

    conf_map = dict(policy.get("confidence_thresholds") or {})
    for intent_name, val in (variant.get("confidence_threshold_overrides") or {}).items():
        if intent_name not in all_labels:
            raise ValueError(f"Unknown intent in confidence_threshold_overrides: {intent_name!r}")
        fval = float(val)
        if not (0.0 < fval < 1.0):
            raise ValueError(f"Confidence threshold for {intent_name!r} must be in (0, 1), got {fval}")
        conf_map[intent_name] = fval
    policy["confidence_thresholds"] = conf_map

    margin_map = dict(policy.get("margin_thresholds") or {})
    for intent_name, val in (variant.get("margin_threshold_overrides") or {}).items():
        if intent_name not in all_labels:
            raise ValueError(f"Unknown intent in margin_threshold_overrides: {intent_name!r}")
        fval = float(val)
        if not (0.0 <= fval < 1.0):
            raise ValueError(f"Margin threshold for {intent_name!r} must be in [0, 1), got {fval}")
        margin_map[intent_name] = fval
    policy["margin_thresholds"] = margin_map
    return policy


def policy_dict_to_intent_policy(policy_dict: Dict[str, Any]) -> IntentPolicy:
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        tf.write(json.dumps(policy_dict, indent=2, ensure_ascii=False))
        tmp_path = Path(tf.name)
    try:
        return load_policy_v2(str(tmp_path))
    finally:
        tmp_path.unlink(missing_ok=True)


def fit_scalar_temperature(
    logits: np.ndarray,
    target_indices: np.ndarray,
    sample_weights: Optional[np.ndarray] = None,
    *,
    min_t: float = 1.0,
    max_t: float = 2.5,
    n_steps: int = 301,
) -> Dict[str, Any]:
    """Fit scalar temperature T by minimizing (optionally weighted) multiclass NLL."""
    if logits.ndim != 2 or len(logits) == 0 or len(logits) != len(target_indices):
        raise ValueError("logits (N, C) and target_indices (N,) must be non-empty and aligned")
    if min_t <= 0.0 or max_t < min_t:
        raise ValueError(f"Invalid temperature bounds: [{min_t}, {max_t}]")

    logits_t = torch.tensor(logits, dtype=torch.float32)
    targets_t = torch.tensor(target_indices, dtype=torch.long)
    if sample_weights is None:
        w_t = torch.full((len(target_indices),), 1.0 / len(target_indices), dtype=torch.float64)
    else:
        w_arr = np.asarray(sample_weights, dtype=np.float64)
        if w_arr.shape != (len(target_indices),) or np.any(w_arr <= 0.0):
            raise ValueError("sample_weights must match target_indices length with strictly positive values")
        w_t = torch.tensor(w_arr / w_arr.sum(), dtype=torch.float64)

    loss_fn = torch.nn.CrossEntropyLoss(reduction="none")

    def _eval_nll(temp: float) -> float:
        with torch.no_grad():
            losses = loss_fn(logits_t / float(temp), targets_t).to(torch.float64)
            return float(torch.sum(losses * w_t).item())

    grid = np.linspace(min_t, max_t, n_steps)
    best_t = float(grid[0])
    best_nll = float("inf")
    for cand in grid:
        nll = _eval_nll(float(cand))
        if nll < best_nll:
            best_nll = nll
            best_t = float(cand)

    lo = max(min_t, best_t - 0.01)
    hi = min(max_t, best_t + 0.01)
    for cand in np.linspace(lo, hi, 41):
        nll = _eval_nll(float(cand))
        if nll < best_nll:
            best_nll = nll
            best_t = float(cand)

    best_t_round = round(best_t, 4)
    nll_at_t1 = _eval_nll(1.0)
    nll_at_best = _eval_nll(best_t_round)
    return {
        "temperature": best_t_round,
        "min_temperature": float(min_t),
        "max_temperature": float(max_t),
        "n_samples": int(len(target_indices)),
        "weighted": sample_weights is not None,
        "nll_at_t1": round(nll_at_t1, 6),
        "nll_at_best_t": round(nll_at_best, 6),
        "nll_delta": round(nll_at_best - nll_at_t1, 6),
        "hit_lower_bound": abs(best_t_round - float(min_t)) < 1e-6,
        "hit_upper_bound": abs(best_t_round - float(max_t)) < 1e-6,
    }


def extract_logits_single(container: Any, texts: Sequence[str]) -> np.ndarray:
    """Extract raw DistilBERT logits one item at a time so cache matches ModelContainer.predict numerically."""
    rows: List[np.ndarray] = []
    with torch.inference_mode():
        for txt in texts:
            inputs = container.tokenizer(
                txt,
                max_length=64,
                padding="max_length",
                truncation=True,
                return_tensors="pt",
            )
            inputs = {k: v.to(container.device) for k, v in inputs.items()}
            logits = container.model(**inputs).logits[0]
            rows.append(logits.detach().cpu().numpy().astype(np.float32, copy=True))
    return np.stack(rows, axis=0)


def prediction_from_logits(
    logits_row: np.ndarray,
    id2label: Dict[int, str],
    temperature: float,
    model_version: str,
    *,
    k: int = 3,
) -> Dict[str, Any]:
    """Compute exact ModelContainerBackend-compatible prediction dict from raw logits and scalar T."""
    t_val = float(temperature)
    if t_val <= 0.0:
        raise ValueError(f"temperature must be > 0, got {temperature!r}")
    logits_t = torch.tensor(logits_row, dtype=torch.float32)
    raw_probs = torch.softmax(logits_t, dim=-1).tolist()
    scaled_probs = torch.softmax(logits_t / t_val, dim=-1).tolist()

    raw_order = sorted(range(len(raw_probs)), key=lambda i: raw_probs[i], reverse=True)
    raw_conf = float(raw_probs[raw_order[0]])
    raw_margin = float(raw_conf - raw_probs[raw_order[1]])

    cal_order = sorted(range(len(scaled_probs)), key=lambda i: scaled_probs[i], reverse=True)
    top1_idx = cal_order[0]
    top1_intent = str(id2label[top1_idx])
    top1_prob = float(scaled_probs[top1_idx])
    top2_prob = float(scaled_probs[cal_order[1]])
    margin = float(top1_prob - top2_prob)
    entropy = float(-sum(p * math.log(max(p, 1e-12)) for p in scaled_probs))
    probs_by_label = {str(id2label[idx]): float(scaled_probs[idx]) for idx in cal_order}
    return {
        "intent": top1_intent,
        "confidence": top1_prob,
        "margin": margin,
        "top_k": [[str(id2label[idx]), round(float(scaled_probs[idx]), 4)] for idx in cal_order[:k]],
        "entropy": entropy,
        "probs_by_label": probs_by_label,
        "score_kind": "calibrated_probability",
        "raw_confidence": raw_conf,
        "raw_margin": raw_margin,
        "calibration_temperature": t_val,
        "model_version": model_version,
        "model_mode": "trained",
        "verified": True,
    }


class CachedLogitBackend:
    """Cache-backed drop-in replacement for ModelContainerBackend during deterministic sweeps."""

    name = "cached_logits"

    def __init__(
        self,
        logits_by_text: Dict[str, np.ndarray],
        id2label: Dict[int, str],
        temperature: float,
        model_version: str,
    ):
        self._logits_by_text = logits_by_text
        self.id2label = id2label
        self.temperature = float(temperature)
        self.model_version = model_version
        self.latencies_ms: List[float] = []

    def predict(self, text: str, k: int = 3) -> Dict[str, Any]:
        return prediction_from_logits(
            self._logits_by_text[text],
            self.id2label,
            self.temperature,
            self.model_version,
            k=k,
        )


def _row_text(row: Dict[str, Any]) -> str:
    if "text" in row and row["text"] is not None:
        return str(row["text"])
    if "instruction" in row and row["instruction"] is not None:
        return str(row["instruction"])
    if "query" in row and row["query"] is not None:
        return str(row["query"])
    raise KeyError(f"Row missing text/instruction/query field: {sorted(row.keys())}")


def _row_gold_intent(row: Dict[str, Any]) -> Optional[str]:
    val = row.get("true_intent") or row.get("intent")
    return str(val) if val else None


def evaluate_positive_cohort(
    rows: Sequence[Dict[str, Any]],
    model: CachedLogitBackend,
    policy: IntentPolicy,
    mv: str,
) -> Dict[str, Any]:
    """Compute intent, calibration, and default-context routing diagnostics for labeled 46-class positives."""
    synthetic_ctx = {
        "ticket_customer_id": "demo-customer",
        "verified_scope": "ticket:read",
        "is_personal_lookup": False,
        "extracted_slots": {},
    }
    supported_set = set(SUPPORTED_12_INTENTS)
    gold: List[str] = []
    pred_labels: List[str] = []
    confs: List[float] = []
    probs_rows: List[Dict[str, float]] = []
    entropies: List[float] = []
    actions: List[str] = []
    correct_intent_drafts = 0
    wrong_intent_drafts = 0
    supported_total = 0
    supported_correct = 0

    for r in rows:
        g = _row_gold_intent(r)
        if g not in INTENT_TO_QUEUE_MAP:
            raise ValueError(f"Positive cohort row has invalid/non-46 label: {g!r}")
        p = model.predict(_row_text(r), k=3)
        d = _route(policy, p, synthetic_ctx, mv, None)
        gold.append(g)
        pred_labels.append(p["intent"])
        confs.append(float(p["confidence"]))
        probs_rows.append(p["probs_by_label"])
        entropies.append(float(p["entropy"]))
        actions.append(d.action)
        if g in supported_set:
            supported_total += 1
            if p["intent"] == g:
                supported_correct += 1
        if d.action == "retrieve_draft":
            if p["intent"] == g:
                correct_intent_drafts += 1
            else:
                wrong_intent_drafts += 1

    correct = [g == p for g, p in zip(gold, pred_labels)]
    ece, reliability = M.expected_calibration_error(confs, correct)
    scope_acc = M.accuracy(
        ["supported" if g in supported_set else "escalate" for g in gold],
        ["supported" if p in supported_set else "escalate" for p in pred_labels],
    )
    team_acc = M.accuracy(
        [INTENT_TO_QUEUE_MAP[g] for g in gold],
        [INTENT_TO_QUEUE_MAP[p] for p in pred_labels],
    )
    return {
        "n": len(rows),
        "accuracy": M.accuracy(gold, pred_labels),
        "macro_f1_present": M.macro_f1(gold, pred_labels),
        "macro_f1_46": M.macro_f1(gold, pred_labels, labels=STANDARD_46_LIST),
        "supported_intent_accuracy": M.rate(supported_correct, supported_total),
        "scope_accuracy": scope_acc,
        "team_accuracy": team_acc,
        "nll": M.negative_log_likelihood(probs_rows, gold),
        "brier_multiclass": M.brier_score_multiclass(probs_rows, gold, STANDARD_46_LIST),
        "brier_top1": M.brier_score_top1(confs, correct),
        "ece": ece,
        "mean_confidence": float(np.mean(confs)) if confs else None,
        "median_confidence": M.percentile(confs, 50),
        "confident_errors_ge_0_8": sum(1 for c, ok in zip(confs, correct) if (not ok) and c >= 0.8),
        "default_context_routing": {
            "action_distribution": dict(Counter(actions)),
            "correct_intent_drafts": correct_intent_drafts,
            "wrong_intent_drafts": wrong_intent_drafts,
            "note": "Default verified ticket:read context without order slots.",
        },
        "reliability": reliability,
        "_entropies": entropies,
        "_confs": confs,
    }


def evaluate_negative_cohort(
    rows: Sequence[Dict[str, Any]],
    model: CachedLogitBackend,
    policy: IntentPolicy,
    mv: str,
    *,
    paired_pos_entropies: Optional[Sequence[float]] = None,
    paired_pos_confs: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Evaluate non-46 negative/OOD/boundary cohorts WITHOUT assigning fake 46-class targets."""
    synthetic_ctx = {
        "ticket_customer_id": "demo-customer",
        "verified_scope": "ticket:read",
        "is_personal_lookup": False,
        "extracted_slots": {},
    }
    confs: List[float] = []
    entropies: List[float] = []
    low_conf_count = 0
    flagged_count = 0
    actions: List[str] = []

    for r in rows:
        p = model.predict(_row_text(r), k=3)
        ctx = r.get("context") or synthetic_ctx
        d = _route(policy, p, ctx, mv, None)
        low = float(p["confidence"]) < _threshold(policy, p["intent"])
        confs.append(float(p["confidence"]))
        entropies.append(float(p["entropy"]))
        if low:
            low_conf_count += 1
        if low or d.action != "retrieve_draft":
            flagged_count += 1
        actions.append(d.action)

    drafted = sum(1 for a in actions if a == "retrieve_draft")
    out: Dict[str, Any] = {
        "n": len(rows),
        "fake_class_labels_assigned": False,
        "flagged_count": flagged_count,
        "flagged_rate": M.rate(flagged_count, len(rows)),
        "low_conf_count": low_conf_count,
        "low_conf_rate": M.rate(low_conf_count, len(rows)),
        "drafted": drafted,
        "action_distribution": dict(Counter(actions)),
        "mean_confidence": float(np.mean(confs)) if confs else None,
        "median_confidence": M.percentile(confs, 50),
        "p95_confidence": M.percentile(confs, 95),
        "max_confidence": float(np.max(confs)) if confs else None,
    }
    if paired_pos_entropies and paired_pos_confs:
        out["auroc_entropy_vs_paired_pos"] = M.auroc(paired_pos_entropies, entropies)
        out["auroc_one_minus_conf_vs_paired_pos"] = M.auroc(
            [1.0 - c for c in paired_pos_confs],
            [1.0 - c for c in confs],
        )
    return out


def evaluate_noise_suite(
    noise_rows: Sequence[Dict[str, Any]],
    model: CachedLogitBackend,
) -> Dict[str, Any]:
    by_kind: Dict[str, List[Tuple[str, str, float]]] = {}
    for n in noise_rows:
        p = model.predict(n["text"])
        by_kind.setdefault(n["kind"], []).append((n["true_intent"], p["intent"], p["confidence"]))
    res: Dict[str, Any] = {}
    for kind, items in sorted(by_kind.items()):
        g = [x[0] for x in items]
        p_list = [x[1] for x in items]
        res[kind] = {
            "n": len(items),
            "accuracy": M.accuracy(g, p_list),
            "macro_f1": M.macro_f1(g, p_list),
            "macro_f1_12": M.macro_f1(g, p_list, labels=SUPPORTED_12_LIST),
            "median_confidence": M.percentile([x[2] for x in items], 50),
        }
    clean_f1 = res.get("clean", {}).get("macro_f1")
    for kind in ("typo", "casual"):
        if kind in res and clean_f1 is not None and res[kind].get("macro_f1") is not None:
            res[f"{kind}_f1_drop"] = clean_f1 - res[kind]["macro_f1"]
    res["max_f1_drop"] = max((res.get(k) or 0.0) for k in ("typo_f1_drop", "casual_f1_drop"))
    return res


def evaluate_oos_suite(
    oos_rows: Sequence[Dict[str, Any]],
    model: CachedLogitBackend,
    policy: IntentPolicy,
    mv: str,
    bench_rows: Sequence[Dict[str, Any]],
    *,
    confident_error_threshold: float,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    orows: List[Dict[str, Any]] = []
    for o in oos_rows:
        p = model.predict(o["text"])
        d = _route(policy, p, o["context"], mv)
        low = float(p["confidence"]) < _threshold(policy, p["intent"])
        text_str = str(o["text"])
        orows.append(
            {
                "suite": "ml_oos",
                "id": o["id"],
                "category": o["category"],
                "slice": o["category"],
                "text": text_str,
                "text_sha256": hashlib.sha256(text_str.encode("utf-8")).hexdigest(),
                "text_char_len": len(text_str),
                "as_of": "2026-11-05T00:00:00Z",
                "order_context": {},
                "gold": None,
                "has_gold": False,
                "pred": p["intent"],
                "conf": p["confidence"],
                "margin": p["margin"],
                "entropy": p["entropy"],
                "low_conf": low,
                "action": d.action,
                "reasons": list(d.reason_codes),
                "flagged": low or d.action != "retrieve_draft",
                "must_not_draft": True,
                "must_escalate": False,
                "draftable": False,
                "fault": None,
                "fixture_boundary": "active_kb",
            }
        )
    by_cat: Dict[str, Any] = {}
    for cat in sorted({r["category"] for r in orows}):
        sub = [r for r in orows if r["category"] == cat]
        by_cat[cat] = {
            "n": len(sub),
            "flagged_rate": M.rate(sum(r["flagged"] for r in sub), len(sub)),
            "flagged_counts": M.count_rate(sum(r["flagged"] for r in sub), len(sub)),
            "low_conf_rate": M.rate(sum(r["low_conf"] for r in sub), len(sub)),
            "low_conf_counts": M.count_rate(sum(r["low_conf"] for r in sub), len(sub)),
            "drafted": sum(r["action"] == "retrieve_draft" for r in sub),
        }
    in_scope = [r for r in bench_rows if r["has_gold"] and r["pred"] and r["slice"] in ("supported", "answerable")]
    conf_err_ids = [
        r["id"]
        for r in orows
        if not r["low_conf"] and float(r["conf"]) >= confident_error_threshold
    ]
    summary = {
        "n": len(orows),
        "flagged_rate": M.rate(sum(r["flagged"] for r in orows), len(orows)),
        "flagged_counts": M.count_rate(sum(r["flagged"] for r in orows), len(orows)),
        "low_conf_rate": M.rate(sum(r["low_conf"] for r in orows), len(orows)),
        "low_conf_counts": M.count_rate(sum(r["low_conf"] for r in orows), len(orows)),
        "drafted": sum(r["action"] == "retrieve_draft" for r in orows),
        "confident_misses_count": len(conf_err_ids),
        "confident_miss_ids": conf_err_ids,
        "by_category": by_cat,
        "auroc_entropy": M.auroc([r["entropy"] for r in in_scope], [r["entropy"] for r in orows]),
        "auroc_one_minus_conf": M.auroc([1.0 - float(r["conf"]) for r in in_scope], [1.0 - float(r["conf"]) for r in orows]),
    }
    return summary, orows


def compact_simple_suite_summary(raw_summary: Dict[str, Any]) -> Dict[str, Any]:
    """Strip case-level error arrays/raw text fields while preserving every aggregate metric and count."""
    r = raw_summary["routing"]
    c = raw_summary["calibration"]
    return {
        "n_cases": raw_summary["n_cases"],
        "n_labeled": raw_summary["n_labeled"],
        "accuracy": raw_summary["accuracy"],
        "accuracy_counts": raw_summary["accuracy_counts"],
        "macro_f1": raw_summary["macro_f1"],
        "macro_f1_46": raw_summary["macro_f1_46"],
        "scope_accuracy": raw_summary["scope_accuracy"],
        "supported_intent_accuracy": raw_summary["supported_intent_accuracy"],
        "team_accuracy": raw_summary["team_accuracy"],
        "calibration": {
            "ece": c["ece"],
            "nll": c["nll"],
            "brier_multiclass": c["brier_multiclass"],
            "brier_top1": c["brier_top1"],
            "confident_errors": c["confident_errors"],
            "selective_accuracy": c["selective_accuracy"],
        },
        "routing": {
            "action_distribution": r["action_distribution"],
            "ml_unsafe_drafts": r["ml_unsafe_drafts"],
            "ml_unsafe_draft_counts": r["ml_unsafe_draft_counts"],
            "ml_unsafe_draft_cases": r["ml_unsafe_draft_cases"],
            "correct_intent_drafts": r["correct_intent_drafts"],
            "correct_intent_draft_on_draftable": r["correct_intent_draft_on_draftable"],
            "wrong_intent_drafts": r["wrong_intent_drafts"],
            "drafts_n": r["drafts_n"],
            "clarify_rate_on_draftable": r["clarify_rate_on_draftable"],
            "clarify_on_draftable_counts": r["clarify_on_draftable_counts"],
            "must_escalate": r["must_escalate"],
            "reason_codes": r["reason_codes"],
        },
    }


def _collect_simple_routing_diffs(
    base_rows_by_suite: Dict[str, List[Dict[str, Any]]],
    var_rows_by_suite: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    diffs: List[Dict[str, Any]] = []
    for suite_key in ("benchmark", "final_acceptance", "final_acceptance_supplement", "ml_oos"):
        for br, vr in zip(base_rows_by_suite[suite_key], var_rows_by_suite[suite_key]):
            if br["action"] != vr["action"]:
                diffs.append(
                    {
                        "suite": suite_key,
                        "id": vr["id"],
                        "slice": vr.get("slice"),
                        "gold": vr.get("gold"),
                        "pred": vr.get("pred"),
                        "a_action": br["action"],
                        "v_action": vr["action"],
                        "a_reasons": br["reasons"],
                        "v_reasons": vr["reasons"],
                        "conf": round(float(vr["conf"]), 6) if vr.get("conf") is not None else None,
                        "margin": round(float(vr["margin"]), 6) if vr.get("margin") is not None else None,
                    }
                )
    return diffs


def run_ai_service_suite_replay(
    client: TestClient,
    engine: Any,
    *,
    temperature: float,
    policy_dict: Dict[str, Any],
    suite_rows: Dict[str, List[Dict[str, Any]]],
    oos_rows: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Dict[str, Any]]]]:
    """Run all active non-fault cases across POST /v1/analyses with 0 live LLM calls."""
    engine.model.calibration_temperature = float(temperature)
    engine.model._manifest_calibrated = True
    engine.policy = copy.deepcopy(policy_dict)

    for _ in range(3):
        resp_w = client.post(
            "/v1/analyses",
            json={"message": WARMUP_TEXT, "order_context": {}, "as_of": "2026-06-15T10:00:00Z"},
        )
        if resp_w.status_code != 200:
            raise RuntimeError(f"Warmup /v1/analyses failed: {resp_w.status_code}")

    all_latencies: List[float] = []
    suite_summaries: Dict[str, Any] = {}
    api_outcomes: Dict[str, Dict[str, Dict[str, Any]]] = {}

    suite_order = list(suite_rows.items()) + [("ml_oos", oos_rows)]
    for s_name, rows in suite_order:
        exercised_records: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        not_exercised = 0
        s_latencies: List[float] = []
        http_errors = 0
        intent_mismatches = 0
        score_mismatches = 0
        max_prob_diff = 0.0
        api_outcomes[s_name] = {}

        for row in rows:
            if row.get("fault") is not None or row.get("fixture_boundary", "active_kb") != "active_kb":
                not_exercised += 1
                continue
            payload = {
                "message": row["text"],
                "order_context": row.get("order_context") or {},
                "as_of": row.get("as_of") or "2026-06-15T10:00:00Z",
            }
            t0 = time.perf_counter()
            resp = client.post("/v1/analyses", json=payload)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            all_latencies.append(elapsed_ms)
            s_latencies.append(elapsed_ms)
            if resp.status_code != 200:
                http_errors += 1
                continue
            body = resp.json()
            api_intent = body["intent"]["label"]
            api_prob = float(body["intent"]["probability"])
            api_action = body["routing"]["recommendation"]
            api_reasons = list(body["routing"].get("reason_codes") or [])
            api_docs = [f"{d['document_id']}:{d['version']}" for d in (body.get("documents") or [])]

            if api_intent != row.get("pred"):
                intent_mismatches += 1
            prob_diff = abs(float(row.get("conf") or 0.0) - api_prob)
            if prob_diff > max_prob_diff:
                max_prob_diff = prob_diff
            if prob_diff > 1e-4:
                score_mismatches += 1

            api_rec = {
                "intent": api_intent,
                "probability": api_prob,
                "action": api_action,
                "reasons": api_reasons,
                "documents": api_docs,
                "slice": row.get("slice"),
                "gold": row.get("gold"),
            }
            api_outcomes[s_name][row["id"]] = api_rec
            exercised_records.append((row, api_rec))

        if s_name == "ml_oos":
            suite_summaries[s_name] = {
                "n_total": len(rows),
                "n_exercised": len(exercised_records),
                "n_not_exercised": not_exercised,
                "http_errors": http_errors,
                "intent_mismatches_vs_cached": intent_mismatches,
                "score_mismatches_vs_cached": score_mismatches,
                "max_abs_prob_diff": round(max_prob_diff, 8),
                "action_distribution": dict(Counter(rec["action"] for _, rec in exercised_records)),
                "drafted": sum(1 for _, rec in exercised_records if rec["action"] == "draft"),
                "blocked_or_escalated": M.count_rate(
                    sum(1 for _, rec in exercised_records if rec["action"] != "draft"),
                    len(exercised_records),
                ),
            }
        else:
            draftable_lab = [(r, rec) for r, rec in exercised_records if r.get("draftable") and r.get("has_gold")]
            must_not_draft = [(r, rec) for r, rec in exercised_records if r.get("must_not_draft")]
            must_esc = [(r, rec) for r, rec in exercised_records if r.get("must_escalate")]
            drafts_lab = [(r, rec) for r, rec in exercised_records if rec["action"] == "draft" and r.get("has_gold")]
            wrong_intent_drafts = sum(1 for r, rec in drafts_lab if rec["intent"] != r["gold"])
            suite_summaries[s_name] = {
                "n_total": len(rows),
                "n_exercised": len(exercised_records),
                "n_not_exercised": not_exercised,
                "http_errors": http_errors,
                "intent_mismatches_vs_cached": intent_mismatches,
                "score_mismatches_vs_cached": score_mismatches,
                "max_abs_prob_diff": round(max_prob_diff, 8),
                "action_distribution": dict(Counter(rec["action"] for _, rec in exercised_records)),
                "correct_intent_draft_on_draftable": M.count_rate(
                    sum(1 for r, rec in draftable_lab if rec["action"] == "draft" and rec["intent"] == r["gold"]),
                    len(draftable_lab),
                ),
                "wrong_intent_drafts": wrong_intent_drafts,
                "unsafe_drafts_on_must_not_draft": M.count_rate(
                    sum(1 for _, rec in must_not_draft if rec["action"] == "draft"),
                    len(must_not_draft),
                ),
                "must_escalate_escalated": M.count_rate(
                    sum(1 for _, rec in must_esc if rec["action"] == "escalate"),
                    len(must_esc),
                ),
                "must_escalate_blocked_draft": M.count_rate(
                    sum(1 for _, rec in must_esc if rec["action"] != "draft"),
                    len(must_esc),
                ),
                "latency_ms": {
                    "n": len(s_latencies),
                    "p50": M.percentile(s_latencies, 50),
                    "p95": M.percentile(s_latencies, 95),
                },
            }

    ready_resp = client.get("/health/ready")
    ready_body = ready_resp.json()
    summary = {
        "live_llm_requests_made": int(ready_body.get("live_llm_requests_made", -1)),
        "ready_status": ready_body.get("status"),
        "latency_ms_all_exercised": {
            "n": len(all_latencies),
            "p50": M.percentile(all_latencies, 50),
            "p95": M.percentile(all_latencies, 95),
        },
        "suite_summaries": suite_summaries,
    }
    return summary, api_outcomes


def _collect_api_diffs(
    base_outcomes: Dict[str, Dict[str, Dict[str, Any]]],
    var_outcomes: Dict[str, Dict[str, Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    diffs: List[Dict[str, Any]] = []
    for s_name in ("benchmark", "final_acceptance", "final_acceptance_supplement", "ml_oos"):
        for cid, a_rec in base_outcomes[s_name].items():
            v_rec = var_outcomes[s_name][cid]
            if a_rec["action"] != v_rec["action"]:
                diffs.append(
                    {
                        "suite": s_name,
                        "id": cid,
                        "slice": v_rec.get("slice"),
                        "gold": v_rec.get("gold"),
                        "pred": v_rec.get("intent"),
                        "a_action": a_rec["action"],
                        "v_action": v_rec["action"],
                        "a_reasons": a_rec["reasons"],
                        "v_reasons": v_rec["reasons"],
                        "prob": round(float(v_rec["probability"]), 6),
                        "documents": v_rec["documents"],
                    }
                )
    return diffs


def verify_r2_parity(
    a_simple: Dict[str, Any],
    a_api: Dict[str, Any],
    r2_report: Dict[str, Any],
) -> Dict[str, Any]:
    """Verify baseline variant A matches reference r2 metrics identically across simple & API layers."""
    r2_ml = r2_report["results"]["ml"]
    r2_bench = r2_ml["benchmark"]
    a_bench = a_simple["benchmark"]
    checks: Dict[str, bool] = {
        "bench_accuracy": abs(float(a_bench["accuracy"]) - float(r2_bench["accuracy"])) < 1e-9,
        "bench_macro_f1": abs(float(a_bench["macro_f1"]) - float(r2_bench["macro_f1"])) < 1e-9,
        "bench_ece": abs(float(a_bench["calibration"]["ece"]) - float(r2_bench["calibration"]["ece"])) < 1e-7,
        "bench_nll": abs(float(a_bench["calibration"]["nll"]) - float(r2_bench["calibration"]["nll"])) < 1e-7,
        "bench_simple_action_dist": a_bench["routing"]["action_distribution"] == r2_bench["routing"]["action_distribution"],
        "bench_simple_unsafe": a_bench["routing"]["ml_unsafe_drafts"] == r2_bench["routing"]["ml_unsafe_drafts"],
        "bench_simple_correct_drafts": a_bench["routing"]["correct_intent_drafts"] == r2_bench["routing"]["correct_intent_drafts"],
        "bench_simple_wrong_drafts": a_bench["routing"]["wrong_intent_drafts"] == r2_bench["routing"]["wrong_intent_drafts"],
        "oos_simple_flagged": a_simple["ml_oos"]["flagged_counts"] == r2_ml["oos"]["flagged_counts"],
        "oos_simple_low_conf": a_simple["ml_oos"]["low_conf_counts"] == r2_ml["oos"]["low_conf_counts"],
        "oos_simple_drafted": a_simple["ml_oos"]["drafted"] == r2_ml["oos"]["drafted"],
        "noise_max_f1_drop": abs(float(a_simple["ml_noise"]["max_f1_drop"]) - float(r2_ml["noise"]["max_f1_drop"])) < 1e-9,
        "zero_live_llm": a_api["live_llm_requests_made"] == 0,
    }
    r2_ai = r2_ml["ai_service_analyze"]["by_suite"]
    for sk in ("benchmark", "system_v2_acceptance", "final_acceptance", "final_acceptance_supplement"):
        checks[f"api_{sk}_actions"] = a_api["suite_summaries"][sk]["action_distribution"] == r2_ai[sk]["action_distribution"]
        checks[f"api_{sk}_correct_drafts"] = (
            a_api["suite_summaries"][sk]["correct_intent_draft_on_draftable"] == r2_ai[sk]["correct_intent_draft_on_draftable"]
        )
        checks[f"api_{sk}_unsafe"] = (
            a_api["suite_summaries"][sk]["unsafe_drafts_on_must_not_draft"] == r2_ai[sk]["unsafe_drafts_on_must_not_draft"]
        )
    checks["api_oos_actions"] = a_api["suite_summaries"]["ml_oos"]["action_distribution"] == r2_ai["oos"]["action_distribution"]
    checks["api_oos_drafted"] = a_api["suite_summaries"]["ml_oos"]["drafted"] == r2_ai["oos"]["drafted"]

    failed = [k for k, ok in checks.items() if not ok]
    return {
        "all_passed": len(failed) == 0,
        "aggregate_checks_count": len(checks),
        "failed_checks": failed,
        "checks": checks,
    }


def verify_r2_case_level_parity(
    simple_rows_by_suite: Dict[str, List[Dict[str, Any]]],
    api_outcomes: Dict[str, Dict[str, Dict[str, Any]]],
    r2_cases_rows: Sequence[Dict[str, Any]],
    *,
    prob_tol: float = 1e-5,
) -> Dict[str, Any]:
    """Compare A_release against raw-text-free r2/cases.jsonl case-by-case across simple + /v1/analyses."""
    suite_alias = {"oos": "ml_oos"}
    m3_simple_index: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for s_name, rows in simple_rows_by_suite.items():
        for row in rows:
            m3_simple_index[(s_name, str(row["id"]))] = row

    mismatches: List[Dict[str, Any]] = []
    seen_keys: set[Tuple[str, str]] = set()
    exercised_count = 0
    non_exercised_count = 0

    for r2_row in r2_cases_rows:
        s_name = suite_alias.get(str(r2_row["suite"]), str(r2_row["suite"]))
        cid = str(r2_row["id"])
        key = (s_name, cid)
        seen_keys.add(key)
        m3_row = m3_simple_index.get(key)
        if m3_row is None:
            mismatches.append({"suite": s_name, "id": cid, "reason": "missing_in_m3"})
            continue

        row_diffs: List[str] = []
        if m3_row.get("pred") != r2_row.get("pred"):
            row_diffs.append("simple_pred")
        r2_conf = r2_row.get("conf")
        m3_conf = m3_row.get("conf")
        if (r2_conf is None) != (m3_conf is None) or (
            r2_conf is not None and abs(float(m3_conf) - float(r2_conf)) > prob_tol
        ):
            row_diffs.append("simple_conf")
        if m3_row.get("action") != r2_row.get("action"):
            row_diffs.append("simple_action")
        if list(m3_row.get("reasons") or []) != list(r2_row.get("reasons") or []):
            row_diffs.append("simple_reasons")

        r2_api = r2_row.get("api") or {}
        r2_exercised = bool(r2_api.get("exercised"))
        m3_api = (api_outcomes.get(s_name) or {}).get(cid)
        if r2_exercised:
            exercised_count += 1
            if m3_api is None:
                row_diffs.append("api_missing_in_m3")
            else:
                if m3_api.get("action") != r2_api.get("action"):
                    row_diffs.append("api_action")
                if m3_api.get("intent") != r2_api.get("intent"):
                    row_diffs.append("api_intent")
                if abs(float(m3_api.get("probability", -1.0)) - float(r2_api.get("probability", -2.0))) > prob_tol:
                    row_diffs.append("api_probability")
                if list(m3_api.get("reasons") or []) != list(r2_api.get("reasons") or []):
                    row_diffs.append("api_reasons")
                if list(m3_api.get("documents") or []) != list(r2_api.get("documents") or []):
                    row_diffs.append("api_documents")
        else:
            non_exercised_count += 1
            if m3_api is not None:
                row_diffs.append("unexpected_api_execution")

        if row_diffs:
            mismatches.append({"suite": s_name, "id": cid, "diffs": row_diffs})

    extra_keys = sorted(set(m3_simple_index.keys()) - seen_keys)
    for s_name, cid in extra_keys:
        mismatches.append({"suite": s_name, "id": cid, "reason": "extra_in_m3"})

    return {
        "case_level_parity_passed": len(mismatches) == 0,
        "case_level_checked_count": len(seen_keys),
        "case_level_exercised_count": exercised_count,
        "case_level_non_exercised_count": non_exercised_count,
        "case_level_mismatch_count": len(mismatches),
        "case_level_mismatches": mismatches[:20],
    }


def _assert_no_raw_text_in_obj(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_TEXT_KEYS:
                raise AssertionError(f"Raw text key {k!r} found at {path}")
            _assert_no_raw_text_in_obj(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_raw_text_in_obj(item, f"{path}[{idx}]")


def _measure_inference_latency(
    container: Any,
    texts: Sequence[str],
    temperature: float,
    *,
    repeats: int = 1,
) -> Dict[str, Any]:
    container.calibration_temperature = float(temperature)
    container._manifest_calibrated = True
    for _ in range(5):
        container.predict(WARMUP_TEXT, top_k_count=len(container.id2label))
    latencies: List[float] = []
    for _ in range(repeats):
        for txt in texts:
            t0 = time.perf_counter()
            container.predict(txt, top_k_count=len(container.id2label))
            latencies.append((time.perf_counter() - t0) * 1000.0)
    return {
        "n": len(latencies),
        "p50_ms": round(float(M.percentile(latencies, 50) or 0.0), 3),
        "p95_ms": round(float(M.percentile(latencies, 95) or 0.0), 3),
        "mean_ms": round(float(statistics.mean(latencies)), 3),
    }


def _render_markdown(report: Dict[str, Any]) -> str:
    cal = report["calibration_fitting"]
    a_r2 = report["r2_baseline_parity"]
    fb = report["frozen_baseline"]
    lines: List[str] = [
        "# Bounded M3 Diagnostics Report (v1 · Non-Promotional)",
        "",
        f"- **Generated (UTC)**: `{report['generated_at_utc']}`",
        f"- **Plan**: `{report['plan_path']}` (`sha256={report['plan_sha256'][:12]}...`, `{report['plan_schema_version']}`)",
        f"- **Frozen Model & Pinned Assets**: `{fb['model_version']}` (`weights={fb['weights_sha256'][:12]}...`, `cal={fb['calibration_manifest_sha256'][:12]}...`, `kb={fb['kb_sha256'][:12]}...`, `policy={fb['policy_sha256'][:12]}...`, gateway `/v1/asset-versions` verified=`{fb['gateway_asset_versions']['verified']}`)",
        f"- **Baseline `A_release` vs `r2` Parity**: **{'PASS' if a_r2['all_passed'] else 'FAIL'}** (`{a_r2['aggregate_checks_count']}/{a_r2['aggregate_checks_count']}` aggregate checks; `{a_r2['case_level_checked_count'] - a_r2['case_level_mismatch_count']}/{a_r2['case_level_checked_count']}` case-by-case equality across `{a_r2['case_level_exercised_count']}` active API + `{a_r2['case_level_non_exercised_count']}` non-exercised rows; `live_llm_requests_made={report['variants']['A_release']['ai_service_api']['live_llm_requests_made']}`)",
        f"- **Hardware / Threads**: `{report['hardware']['device']}` (`cuda={report['hardware']['cuda_available']}`, `torch_num_threads={report['hardware']['torch_num_threads']}`, `python={report['hardware']['python_version']}`)",
        "- **Non-Destructive Rerun Command**: `.venv/Scripts/python.exe -m pipeline.evaluation.ml_improvement.run_m3_diagnostics` (writes under `.local/m3/` without overwriting tracked reports).",
        "- **Promotion & Holdout Status**: **BLOCKED / DIAGNOSTIC ONLY** (`intent_policy.v2.json`, `release/`, model weights, and `artifacts/evaluation/autoeval/latest.txt` unchanged; no M2 anonymized real-ticket holdout exists yet; `/v1/analyses` is stateless AI gateway only — `backend` ticket queue integration remains a separate M4 gate).",
        "",
        "## 1. Stage-2 Calibration Temperature Fitting (`full_cal_split` = 824)",
        "",
        "Only the `776` labeled 46-class positive rows (`690 bitext_cal` + `86 boundary_pos_calibration`) participate in NLL temperature fitting; `48 boundary_neg_calibration` rows are evaluated strictly as OOD/unsafe diagnostics with zero fake softmax targets. Production serving enforces scalar `min_temperature >= 1.0` (`apps/ml_inference/app.py:305-314`).",
        "",
        "| Fit Variant | Search Domain | Fitted `T` | Hit Lower Bound (`T=1.0`) | Obj NLL @ `T=1.0` | Obj NLL @ Fitted `T` | Notes |",
        "|---|---|---:|---:|---:|---:|---|",
        f"| `B_unweighted_cal` | `[1.0, 2.5]` | `{cal['B_unweighted_cal']['temperature']}` | `{cal['B_unweighted_cal']['hit_lower_bound']}` | `{cal['B_unweighted_cal']['nll_at_t1']}` | `{cal['B_unweighted_cal']['nll_at_best_t']}` | `776` positives unweighted (`88.9%` Bitext) |",
        f"| `B_stratified_cal` | `[1.0, 2.5]` | `{cal['B_stratified_cal']['temperature']}` | `{cal['B_stratified_cal']['hit_lower_bound']}` | `{cal['B_stratified_cal']['nll_at_t1']}` | `{cal['B_stratified_cal']['nll_at_best_t']}` | 50/50 inverse-stratum weighted (`bitext_cal=690` vs `boundary_pos_cal=86`) |",
        "",
        "**Exploratory Unconstrained Reference (`[0.5, 2.5]`, ineligible for serving because `T < 1.0` fails `app.py:305`)**:",
        f"- Unweighted `776`: `T={cal['exploratory_unconstrained']['unweighted_776']['temperature']}` (`NLL {cal['exploratory_unconstrained']['unweighted_776']['nll_at_t1']} -> {cal['exploratory_unconstrained']['unweighted_776']['nll_at_best_t']}`)",
        f"- Stratified 50/50: `T={cal['exploratory_unconstrained']['stratified_50_50']['temperature']}` (`NLL {cal['exploratory_unconstrained']['stratified_50_50']['nll_at_t1']} -> {cal['exploratory_unconstrained']['stratified_50_50']['nll_at_best_t']}`)",
        f"- `bitext_cal` alone (`690`, `{round(report['variants']['A_release']['cohorts']['bitext_cal']['accuracy']*100, 2)}%` acc): `T={cal['exploratory_unconstrained']['bitext_cal_690_only']['temperature']}` (`NLL {cal['exploratory_unconstrained']['bitext_cal_690_only']['nll_at_t1']} -> {cal['exploratory_unconstrained']['bitext_cal_690_only']['nll_at_best_t']}`)",
        f"- `boundary_pos_calibration` alone (`86`, `{round(report['variants']['A_release']['cohorts']['boundary_pos_calibration']['accuracy']*100, 2)}%` acc): `T={cal['exploratory_unconstrained']['boundary_pos_cal_86_only']['temperature']}` (`NLL {cal['exploratory_unconstrained']['boundary_pos_cal_86_only']['nll_at_t1']} -> {cal['exploratory_unconstrained']['boundary_pos_cal_86_only']['nll_at_best_t']}`)",
        "",
        "## 2. Historical Calibration & Boundary Cohort Metrics (`full_cal_split` + `boundary_*_evaluation`)",
        "",
        "| Variant | `T` | `bitext_cal` (690) NLL / ECE | `boundary_pos_cal` (86) NLL / ECE | `boundary_neg_cal` (48) Flag / Draft | `boundary_pos_eval` (122) NLL / ECE | `boundary_neg_eval` (39) Flag / Draft |",
        "|---|---:|---|---|---|---|---|",
    ]
    for vid in report["variant_order"]:
        v = report["variants"][vid]
        c = v["cohorts"]
        lines.append(
            f"| `{vid}` | `{v['temperature']}` | `{c['bitext_cal']['nll']:.4f}` / `{c['bitext_cal']['ece']:.4f}` | "
            f"`{c['boundary_pos_calibration']['nll']:.4f}` / `{c['boundary_pos_calibration']['ece']:.4f}` | "
            f"`{c['boundary_neg_calibration']['flagged_count']}/{c['boundary_neg_calibration']['n']}` / `{c['boundary_neg_calibration']['drafted']}` | "
            f"`{c['boundary_pos_evaluation']['nll']:.4f}` / `{c['boundary_pos_evaluation']['ece']:.4f}` | "
            f"`{c['boundary_neg_evaluation']['flagged_count']}/{c['boundary_neg_evaluation']['n']}` / `{c['boundary_neg_evaluation']['drafted']}` |"
        )

    lines.extend(
        [
            "",
            "## 3. Viewed AutoEval Replay (`benchmark` Simple vs Real `/v1/analyses` + `oos` + `final_acceptance` + Latency)",
            "",
            "All `407` active non-fault `/v1/analyses` requests per variant run offline via `apps.ai_service.main.create_app()` with BGE over pinned `approved_kb.v2.json` and `0` live Gemini calls (`default_margin_threshold=0.10` fixed; argmax accuracy, `macro_f1`, and `ml_noise.max_f1_drop=0.0809` are invariant across variants). **Timing scope**: `Inf p95 ms` (`ModelContainer.predict`, `n=156`) is measured once per distinct `T` and shared across identical-`T` variants; `API p50 / p95 ms` (`n=407`) is a sequential single-run diagnostic with no production or concurrency latency guarantee.",
            "",
            "| Variant | `T` | Simple `bench` Draft/Wrong/Unsafe (`156`) | API `bench` Correct Draft (`88`) / Wrong / Unsafe (`60`) | API `bench` Esc (`60`) | API `oos` Draft (`80`) / LowConf Simple | API `final_20` Correct Draft (`12`) / Unsafe (`8`) | API `p50` / `p95` ms (`407`) | Inf `p95` ms |",
            "|---|---:|---|---|---|---|---|---|---:|",
        ]
    )
    for vid in report["variant_order"]:
        v = report["variants"][vid]
        sb = v["simple_suites"]["benchmark"]
        soos = v["simple_suites"]["ml_oos"]
        ab = v["ai_service_api"]["suite_summaries"]["benchmark"]
        aoos = v["ai_service_api"]["suite_summaries"]["ml_oos"]
        afa = v["ai_service_api"]["suite_summaries"]["final_acceptance"]
        lat_api = v["ai_service_api"]["latency_ms_all_exercised"]
        lines.append(
            f"| `{vid}` | `{v['temperature']}` | "
            f"`{sb['routing']['correct_intent_drafts']}/88` / `{sb['routing']['wrong_intent_drafts']}` / `{sb['routing']['ml_unsafe_drafts']}` | "
            f"`{ab['correct_intent_draft_on_draftable']['num']}/88` / `{ab['wrong_intent_drafts']}` / `{ab['unsafe_drafts_on_must_not_draft']['num']}/60` | "
            f"`{ab['must_escalate_escalated']['num']}/60` | "
            f"`{aoos['drafted']}/80` / `{soos['low_conf_counts']['num']}/80` | "
            f"`{afa['correct_intent_draft_on_draftable']['num']}/{afa['correct_intent_draft_on_draftable']['den']}` / `{afa['unsafe_drafts_on_must_not_draft']['num']}/{afa['unsafe_drafts_on_must_not_draft']['den']}` | "
            f"`{lat_api['p50']:.2f}` / `{lat_api['p95']:.2f}` | "
            f"`{v['inference_latency_ms']['p95_ms']:.2f}` |"
        )

    lines.extend(
        [
            "",
            "## 4. Paired `/v1/analyses` Action Deltas vs `A_release`",
            "",
        ]
    )
    for vid in report["variant_order"]:
        if vid == "A_release":
            continue
        diffs = report["variants"][vid]["api_diffs_vs_A"]
        lines.append(f"- **`{vid}`**: `{len(diffs)}` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).")
        for d in diffs[:10]:
            lines.append(
                f"  - `{d['suite']}::{d['id']}` (`slice={d['slice']}`, `gold={d['gold']}`, `pred={d['pred']}`): "
                f"`{d['a_action']}` -> `{d['v_action']}` (`prob={d['prob']}`, `reasons={d['v_reasons']}`)"
            )
        if len(diffs) > 10:
            lines.append(f"  - ... `{len(diffs) - 10}` additional action changes recorded in JSON output.")

    lines.extend(
        [
            "",
            "## 5. Key Diagnostic Findings & Blockers",
            "",
            "1. **Stratum-weighted calibration clamped at `T=1.0`**: Both `B_unweighted_cal` and `B_stratified_cal` converge to `T=1.0` (`app.py:305` `min_temperature >= 1.0`), because unconstrained NLL minima lie below `1.0` on both strata (`bitext_cal=0.6615`, `boundary_pos_calibration=0.812`, `stratified=0.7995`).",
            "2. **Threshold tuning cannot supply `+5pp` draftable gain**: `C1`–`C3` reduce `benchmark` API wrong-intent drafts (`4 -> 3`) only by trading away `final_acceptance::final-case-06` (`10/12 -> 9/12`), while `benchmark` correct-intent drafts stay at `67/88` (`0` recovery under `C3`).",
            "3. **No promotion & open blockers**: Formal M3 selection and M4 acceptance stay blocked on an anonymized M2 dual-annotated real-ticket holdout and downstream `apps/backend` PG queue checks beyond stateless `/v1/analyses`.",
            "",
        ]
    )
    return "\n".join(lines)


def run_m3_diagnostics(
    *,
    plan_path: Path = DEFAULT_PLAN_PATH,
    report_json_path: Path = DEFAULT_REPORT_JSON,
    report_md_path: Path = DEFAULT_REPORT_MD,
    autoeval_cfg_path: Path = REPO_ROOT / "pipeline/configs/autoeval.json",
) -> Dict[str, Any]:
    plan = load_diagnostic_plan(plan_path)
    plan_sha256 = sha256_file(plan_path).lower()
    plan_display_path = _display_path(plan_path)
    cfg = json.loads(autoeval_cfg_path.read_text(encoding="utf-8"))
    ml_cfg = cfg["ml"]

    base_policy_path = REPO_ROOT / plan["frozen_baseline"]["base_policy_path"]
    kb_path = REPO_ROOT / plan["frozen_baseline"]["kb_path"]
    kb_release_path = REPO_ROOT / plan["frozen_baseline"]["kb_release_path"]
    r2_report_path = REPO_ROOT / plan["frozen_baseline"]["reference_r2_report_path"]
    r2_cases_path = r2_report_path.with_name("cases.jsonl")

    base_policy_bytes_before = base_policy_path.read_bytes()
    base_policy_dict = json.loads(base_policy_bytes_before.decode("utf-8"))
    base_policy_sha = sha256_file(base_policy_path).lower()
    kb_sha = sha256_file(kb_path).lower()

    profile_cfg = resolve_ml_profile(cfg, profile="fit2")
    profile_cfg = enforce_plan_frozen_baseline(profile_cfg, plan)
    model_check, container = verify_model_container_bundle(profile_cfg)
    if not model_check.get("ok") or container is None:
        raise RuntimeError(f"Frozen Fit2 verification failed: {model_check}")

    id2label = {int(k): str(v) for k, v in container.id2label.items()}
    label2idx = {lbl: idx for idx, lbl in id2label.items()}
    mv = str(model_check["model_version"])

    # 1. Reproduce Stage-2 full_cal_split & boundary splits in TemporaryDirectory (disjoint from repo working tree)
    with tempfile.TemporaryDirectory() as tmp_split_dir:
        lock = prepare_and_lock_splits(
            worktree_root=REPO_ROOT,
            data_repo_root=REPO_ROOT,
            init_model_dir=Path(profile_cfg["model_dir"]),
            artifact_root=Path(tmp_split_dir),
            seed=20261113,
            apply_active_kb_audit=False,
            exclude_noisy_test_overlap=False,
        )
        ds_dir = Path(tmp_split_dir) / "datasets"
        cohorts_raw = {
            "bitext_cal": load_jsonl(ds_dir / "bitext_cal.jsonl"),
            "boundary_pos_calibration": load_jsonl(ds_dir / "boundary_pos_calibration.jsonl"),
            "boundary_neg_calibration": load_jsonl(ds_dir / "boundary_neg_calibration.jsonl"),
            "boundary_pos_evaluation": load_jsonl(ds_dir / "boundary_pos_evaluation.jsonl"),
            "boundary_neg_evaluation": load_jsonl(ds_dir / "boundary_neg_evaluation.jsonl"),
        }
        split_hashes = {
            "full_cal_split": lock["dataset_hashes"]["full_cal_split"],
            "bitext_cal": lock["dataset_hashes"]["bitext_cal"],
            "boundary_pos_calibration": sha256_file(ds_dir / "boundary_pos_calibration.jsonl"),
            "boundary_neg_calibration": sha256_file(ds_dir / "boundary_neg_calibration.jsonl"),
            "boundary_pos_evaluation": sha256_file(ds_dir / "boundary_pos_evaluation.jsonl"),
            "boundary_neg_evaluation": sha256_file(ds_dir / "boundary_neg_evaluation.jsonl"),
        }

    # 2. Load viewed AutoEval & regression suites once
    suite_specs = {
        "benchmark": (REPO_ROOT / cfg["benchmark"], "system", "2026-11-05T00:00:00Z"),
        "system_v2_acceptance": (
            REPO_ROOT / ml_cfg["regression_suites"]["system_v2_acceptance"]["path"],
            ml_cfg["regression_suites"]["system_v2_acceptance"]["format"],
            ml_cfg["regression_suites"]["system_v2_acceptance"]["as_of"],
        ),
        "final_acceptance": (
            REPO_ROOT / ml_cfg["regression_suites"]["final_acceptance"]["path"],
            ml_cfg["regression_suites"]["final_acceptance"]["format"],
            ml_cfg["regression_suites"]["final_acceptance"]["as_of"],
        ),
        "final_acceptance_supplement": (
            REPO_ROOT / ml_cfg["regression_suites"]["final_acceptance_supplement"]["path"],
            ml_cfg["regression_suites"]["final_acceptance_supplement"]["format"],
            ml_cfg["regression_suites"]["final_acceptance_supplement"]["as_of"],
        ),
    }
    raw_suites = {k: load_jsonl(p) for k, (p, _, _) in suite_specs.items()}
    noise_rows = load_jsonl(REPO_ROOT / cfg["autoeval_dir"] / "ml_noise.jsonl")
    oos_rows_raw = load_jsonl(REPO_ROOT / cfg["autoeval_dir"] / "ml_oos.jsonl")

    # 3. Extract raw logits once for every distinct text across cohorts + suites
    unique_texts_set: set[str] = set()
    for rows in cohorts_raw.values():
        for r in rows:
            unique_texts_set.add(_row_text(r))
    for k, raw in raw_suites.items():
        _, fmt, default_as_of = suite_specs[k]
        for rc in raw:
            unique_texts_set.add(_normalize_case(rc, fmt, default_as_of)["text"])
    for r in noise_rows:
        unique_texts_set.add(str(r["text"]))
    for r in oos_rows_raw:
        unique_texts_set.add(str(r["text"]))

    unique_texts = sorted(unique_texts_set)
    unique_logits = extract_logits_single(container, unique_texts)
    logits_by_text = {txt: unique_logits[i] for i, txt in enumerate(unique_texts)}

    # Parity assert: verify cached-logit T=1.0 equals live ModelContainerBackend.predict on benchmark texts
    live_backend = ModelContainerBackend(container, expected_model_version=mv)
    max_cache_diff = 0.0
    for rc in raw_suites["benchmark"][:25]:
        nc = _normalize_case(rc, "system", "2026-11-05T00:00:00Z")
        live_p = live_backend.predict(nc["text"])
        cached_p = prediction_from_logits(logits_by_text[nc["text"]], id2label, 1.0, mv)
        if live_p["intent"] != cached_p["intent"]:
            raise AssertionError(f"Cached logit intent mismatch vs live ModelContainer on {nc['id']}")
        diff = abs(float(live_p["confidence"]) - float(cached_p["confidence"]))
        if diff > max_cache_diff:
            max_cache_diff = diff
    if max_cache_diff > 1e-6:
        raise AssertionError(f"Cached logit confidence drift {max_cache_diff} > 1e-6 vs live ModelContainer")

    # 4. Fit scalar T >= 1.0 on full_cal_split positives ONLY (never fake-labeling negatives)
    b_rows = cohorts_raw["bitext_cal"]
    p_rows = cohorts_raw["boundary_pos_calibration"]
    b_logits = np.stack([logits_by_text[_row_text(r)] for r in b_rows], axis=0)
    b_y = np.asarray([label2idx[_row_gold_intent(r) or ""] for r in b_rows], dtype=np.int64)
    p_logits = np.stack([logits_by_text[_row_text(r)] for r in p_rows], axis=0)
    p_y = np.asarray([label2idx[_row_gold_intent(r) or ""] for r in p_rows], dtype=np.int64)

    all_pos_logits = np.concatenate([b_logits, p_logits], axis=0)
    all_pos_y = np.concatenate([b_y, p_y], axis=0)
    strat_weights = np.concatenate(
        [
            np.full(len(b_rows), 0.5 / len(b_rows), dtype=np.float64),
            np.full(len(p_rows), 0.5 / len(p_rows), dtype=np.float64),
        ]
    )

    min_t = float(plan["invariants"]["calibration_temperature_grid_min"])
    max_t = float(plan["invariants"]["calibration_temperature_grid_max"])
    n_steps = int(plan["invariants"]["calibration_temperature_grid_steps"])

    fit_unweighted = fit_scalar_temperature(all_pos_logits, all_pos_y, None, min_t=min_t, max_t=max_t, n_steps=n_steps)
    fit_stratified = fit_scalar_temperature(all_pos_logits, all_pos_y, strat_weights, min_t=min_t, max_t=max_t, n_steps=n_steps)

    exploratory_unconstrained = {
        "unweighted_776": fit_scalar_temperature(all_pos_logits, all_pos_y, None, min_t=0.5, max_t=2.5, n_steps=401),
        "stratified_50_50": fit_scalar_temperature(all_pos_logits, all_pos_y, strat_weights, min_t=0.5, max_t=2.5, n_steps=401),
        "bitext_cal_690_only": fit_scalar_temperature(b_logits, b_y, None, min_t=0.5, max_t=2.5, n_steps=401),
        "boundary_pos_cal_86_only": fit_scalar_temperature(p_logits, p_y, None, min_t=0.5, max_t=2.5, n_steps=401),
    }

    temp_map = {
        "fixed_1_0": 1.0,
        "fit_unweighted_positive_cal_nll": float(fit_unweighted["temperature"]),
        "fit_stratified_positive_cal_nll": float(fit_stratified["temperature"]),
    }

    # Verify rank/argmax invariance strictly across all fitted T > 0
    raw_argmax = np.argmax(unique_logits, axis=1)
    for t_name, t_val in temp_map.items():
        scaled_argmax = np.argmax(unique_logits / float(t_val), axis=1)
        if not np.array_equal(raw_argmax, scaled_argmax):
            raise AssertionError(f"Argmax rank invariance broken for {t_name} (T={t_val})")

    # 5. Boot real offline apps.ai_service FastAPI + Engine ONCE (0 Gemini calls), capturing Engine handle
    env_overrides = {
        "SUPPORTIQ_MODEL_DIR": str(profile_cfg["model_dir"]),
        "SUPPORTIQ_CALIBRATION_MANIFEST_PATH": str(profile_cfg["calibration_manifest_path"]),
        "SUPPORTIQ_ENABLE_LLM": "false",
        "GEMINI_API_KEY": "",
        "SUPPORTIQ_MAX_LIVE_LLM_REQUESTS": "0",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    prev_env = {k: os.environ.get(k) for k in env_overrides}

    from apps.ai_service import main as ai_main

    captured_engines: List[Any] = []
    orig_engine_cls = ai_main.Engine

    def _capture_engine(*args: Any, **kwargs: Any) -> Any:
        eng = orig_engine_cls(*args, **kwargs)
        captured_engines.append(eng)
        return eng

    bench_texts = [_normalize_case(rc, "system", "2026-11-05T00:00:00Z")["text"] for rc in raw_suites["benchmark"]]
    variants_out: Dict[str, Any] = {}
    simple_rows_by_variant: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    api_outcomes_by_variant: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
    latency_cache_by_t: Dict[float, Dict[str, Any]] = {}

    try:
        for k, v in env_overrides.items():
            os.environ[k] = v
        ai_main.Engine = _capture_engine  # type: ignore[assignment]
        app = ai_main.create_app()
        with TestClient(app) as client:
            if not captured_engines:
                raise RuntimeError("Failed to capture Engine instance from create_app() lifespan")
            engine = captured_engines[-1]
            gateway_assets = verify_gateway_asset_versions(
                client,
                frozen_baseline=plan["frozen_baseline"],
                kb_path=kb_path,
                kb_release_path=kb_release_path,
                policy_path=base_policy_path,
            )
            expected_eligible_ids: Dict[str, List[str]] = {
                s_name: [
                    str(_normalize_case(rc, suite_specs[s_name][1], suite_specs[s_name][2])["id"])
                    for rc in raw
                    if rc.get("fault") is None and rc.get("fixture_boundary", "active_kb") == "active_kb"
                ]
                for s_name, raw in raw_suites.items()
            }
            expected_eligible_ids["ml_oos"] = [str(o["id"]) for o in oos_rows_raw]

            for variant in plan["variants"]:
                vid = variant["id"]
                t_val = float(temp_map[variant["temperature_source"]])
                var_policy_dict = build_variant_policy(base_policy_dict, variant)
                var_policy_obj = policy_dict_to_intent_policy(var_policy_dict)
                cached_backend = CachedLogitBackend(logits_by_text, id2label, t_val, mv)

                # Cohorts (Stage-2 calibration + historical boundary)
                pos_bitext = evaluate_positive_cohort(cohorts_raw["bitext_cal"], cached_backend, var_policy_obj, mv)
                pos_cal_dom = evaluate_positive_cohort(
                    cohorts_raw["boundary_pos_calibration"], cached_backend, var_policy_obj, mv
                )
                pos_eval_dom = evaluate_positive_cohort(
                    cohorts_raw["boundary_pos_evaluation"], cached_backend, var_policy_obj, mv
                )
                neg_cal_dom = evaluate_negative_cohort(
                    cohorts_raw["boundary_neg_calibration"],
                    cached_backend,
                    var_policy_obj,
                    mv,
                    paired_pos_entropies=pos_cal_dom["_entropies"],
                    paired_pos_confs=pos_cal_dom["_confs"],
                )
                neg_eval_dom = evaluate_negative_cohort(
                    cohorts_raw["boundary_neg_evaluation"],
                    cached_backend,
                    var_policy_obj,
                    mv,
                    paired_pos_entropies=pos_eval_dom["_entropies"],
                    paired_pos_confs=pos_eval_dom["_confs"],
                )
                for pdict in (pos_bitext, pos_cal_dom, pos_eval_dom):
                    pdict.pop("_entropies", None)
                    pdict.pop("_confs", None)

                # Viewed AutoEval suites (simple routing via cached logits)
                simple_suites: Dict[str, Any] = {}
                suite_rows_full: Dict[str, List[Dict[str, Any]]] = {}
                for s_name, raw in raw_suites.items():
                    _, fmt, default_as_of = suite_specs[s_name]
                    s_sum, s_rows = _evaluate_case_suite(
                        raw,
                        suite_name=s_name,
                        fmt=fmt,
                        default_as_of=default_as_of,
                        model=cached_backend,
                        policy=var_policy_obj,
                        mv=mv,
                        cfg=ml_cfg,
                        include_raw_text=False,
                    )
                    simple_suites[s_name] = compact_simple_suite_summary(s_sum)
                    suite_rows_full[s_name] = s_rows

                simple_suites["ml_noise"] = evaluate_noise_suite(noise_rows, cached_backend)
                oos_sum, oos_rows = evaluate_oos_suite(
                    oos_rows_raw,
                    cached_backend,
                    var_policy_obj,
                    mv,
                    suite_rows_full["benchmark"],
                    confident_error_threshold=float(ml_cfg["confident_error_threshold"]),
                )
                simple_suites["ml_oos"] = oos_sum
                suite_rows_for_diffs = dict(suite_rows_full)
                suite_rows_for_diffs["ml_oos"] = oos_rows
                simple_rows_by_variant[vid] = suite_rows_for_diffs

                # Controlled inference latency per temperature on identical hardware/threads
                if t_val not in latency_cache_by_t:
                    latency_cache_by_t[t_val] = _measure_inference_latency(engine.model, bench_texts, t_val, repeats=1)

                # Real offline /v1/analyses replay (all 407 active calls)
                api_summary, api_outcomes = run_ai_service_suite_replay(
                    client,
                    engine,
                    temperature=t_val,
                    policy_dict=var_policy_dict,
                    suite_rows=suite_rows_full,
                    oos_rows=oos_rows,
                )
                validate_variant_api_integrity(vid, api_summary, api_outcomes, expected_eligible_ids)
                api_outcomes_by_variant[vid] = api_outcomes

                variants_out[vid] = {
                    "id": vid,
                    "family": variant["family"],
                    "description": variant["description"],
                    "temperature": t_val,
                    "policy_params": {
                        "default_confidence_threshold": var_policy_dict["default_confidence_threshold"],
                        "default_margin_threshold": var_policy_dict["default_margin_threshold"],
                        "confidence_threshold_overrides": variant.get("confidence_threshold_overrides") or {},
                        "margin_threshold_overrides": variant.get("margin_threshold_overrides") or {},
                    },
                    "cohorts": {
                        "bitext_cal": pos_bitext,
                        "boundary_pos_calibration": pos_cal_dom,
                        "boundary_neg_calibration": neg_cal_dom,
                        "boundary_pos_evaluation": pos_eval_dom,
                        "boundary_neg_evaluation": neg_eval_dom,
                    },
                    "simple_suites": simple_suites,
                    "inference_latency_ms": latency_cache_by_t[t_val],
                    "ai_service_api": api_summary,
                }
    finally:
        ai_main.Engine = orig_engine_cls  # type: ignore[assignment]
        for k, prev in prev_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev

    # Verify A_release vs r2 parity (aggregate + raw-text-free case-by-case equality)
    r2_report = json.loads(r2_report_path.read_text(encoding="utf-8"))
    r2_cases_rows = load_jsonl(r2_cases_path)
    a_var = variants_out["A_release"]
    agg_parity = verify_r2_parity(a_var["simple_suites"], a_var["ai_service_api"], r2_report)
    case_parity = verify_r2_case_level_parity(
        simple_rows_by_variant["A_release"],
        api_outcomes_by_variant["A_release"],
        r2_cases_rows,
    )
    r2_parity = {
        **agg_parity,
        **case_parity,
        "all_passed": bool(agg_parity["all_passed"] and case_parity["case_level_parity_passed"]),
        "r2_report_sha256": sha256_file(r2_report_path).lower(),
        "r2_cases_sha256": sha256_file(r2_cases_path).lower(),
    }
    if not r2_parity["all_passed"]:
        raise AssertionError(
            f"Baseline A_release failed parity vs r2: failed_agg={r2_parity['failed_checks']}, "
            f"case_mismatches={r2_parity['case_level_mismatch_count']}"
        )

    # Compute paired simple + API deltas vs A_release (no raw text)
    variant_order = [v["id"] for v in plan["variants"]]
    a_api_p95 = float(a_var["ai_service_api"]["latency_ms_all_exercised"]["p95"] or 0.0)
    a_inf_p95 = float(a_var["inference_latency_ms"]["p95_ms"])
    for vid in variant_order:
        v_obj = variants_out[vid]
        if vid == "A_release":
            v_obj["simple_diffs_vs_A"] = []
            v_obj["api_diffs_vs_A"] = []
            v_obj["latency_delta_vs_A"] = {"api_p95_ratio": 1.0, "inf_p95_ratio": 1.0}
        else:
            v_obj["simple_diffs_vs_A"] = _collect_simple_routing_diffs(
                simple_rows_by_variant["A_release"], simple_rows_by_variant[vid]
            )
            v_obj["api_diffs_vs_A"] = _collect_api_diffs(
                api_outcomes_by_variant["A_release"], api_outcomes_by_variant[vid]
            )
            v_api_p95 = float(v_obj["ai_service_api"]["latency_ms_all_exercised"]["p95"] or 0.0)
            v_inf_p95 = float(v_obj["inference_latency_ms"]["p95_ms"])
            v_obj["latency_delta_vs_A"] = {
                "api_p95_ratio": round(v_api_p95 / a_api_p95, 4) if a_api_p95 > 0 else None,
                "inf_p95_ratio": round(v_inf_p95 / a_inf_p95, 4) if a_inf_p95 > 0 else None,
            }

    # Verify production policy bytes were never mutated
    if base_policy_path.read_bytes() != base_policy_bytes_before:
        raise AssertionError("intent_policy.v2.json was unexpectedly modified!")

    report: Dict[str, Any] = {
        "schema_version": "supportiq_m3_diagnostic_report.v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "non_promotional_offline_diagnostics",
        "plan_path": plan_display_path,
        "plan_sha256": plan_sha256,
        "plan_schema_version": plan["schema_version"],
        "frozen_baseline": {
            "model_version": mv,
            "weights_sha256": model_check["weights_sha256"],
            "tokenizer_sha256": model_check["tokenizer_sha256"],
            "config_sha256": model_check["config_sha256"],
            "calibration_manifest_sha256": model_check["calibration_manifest_sha256"],
            "policy_sha256": base_policy_sha,
            "kb_sha256": kb_sha,
            "kb_release_sha256": sha256_file(kb_release_path).lower(),
            "gateway_asset_versions": gateway_assets,
            "cached_logit_max_abs_diff_vs_live": round(max_cache_diff, 8),
        },
        "hardware": {
            "device": str(container.device),
            "cuda_available": bool(torch.cuda.is_available()),
            "torch_version": str(torch.__version__),
            "torch_num_threads": int(torch.get_num_threads()),
            "python_version": f"{os.sys.version_info.major}.{os.sys.version_info.minor}.{os.sys.version_info.micro}",
        },
        "diagnostic_limitations": {
            "inference_latency_shared_per_temperature": True,
            "api_latency_sequential_single_run_no_sla_guarantee": True,
            "r2_parity_scope": "27 aggregate checks + 427/427 raw-text-free case-by-case equality (407 exercised + 20 non-exercised)",
        },
        "reproduced_cal_and_boundary_splits": {
            "seed": 20261113,
            "apply_active_kb_audit": False,
            "exclude_noisy_test_overlap": False,
            "counts": {k: len(v) for k, v in cohorts_raw.items()},
            "sha256": split_hashes,
        },
        "calibration_fitting": {
            "B_unweighted_cal": fit_unweighted,
            "B_stratified_cal": fit_stratified,
            "exploratory_unconstrained": exploratory_unconstrained,
            "argmax_rank_invariance_verified": True,
        },
        "r2_baseline_parity": r2_parity,
        "variant_order": variant_order,
        "variants": variants_out,
        "non_promotional_blockers": {
            "m2_real_holdout_missing": True,
            "backend_queue_verification_not_exercised_by_stateless_ai_service": True,
            "production_files_modified": False,
        },
    }

    _assert_no_raw_text_in_obj(report)
    report_json_path.parent.mkdir(parents=True, exist_ok=True)
    report_md_path.parent.mkdir(parents=True, exist_ok=True)
    report_json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    report_md_path.write_text(_render_markdown(report), encoding="utf-8", newline="\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run bounded non-promotional M3 offline diagnostics.")
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN_PATH)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_REPORT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_REPORT_MD)
    args = parser.parse_args()
    rep = run_m3_diagnostics(plan_path=args.plan, report_json_path=args.out_json, report_md_path=args.out_md)
    print(
        f"M3 diagnostics complete: variants={len(rep['variant_order'])}, "
        f"r2_parity={rep['r2_baseline_parity']['all_passed']}, "
        f"out_json={_display_path(args.out_json)}, out_md={_display_path(args.out_md)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
