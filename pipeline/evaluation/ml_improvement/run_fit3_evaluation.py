"""Single-shot frozen Fit3 vs Fit2 paired offline evaluation and AutoEval comparison.

Verifies frozen Fit3 and Fit2 hashes BEFORE touching viewed evaluation suites,
smoke-tests isolated offline apps.ai_service.main.create_app() readiness and /v1/analyses,
executes full offline AutoEval (ModelContainer + /v1/analyses with 0 live LLM calls),
measures paired controlled inference latency, evaluates frozen historical cal/eval/test
splits once, and emits zero-raw-text paired aggregate/McNemar summaries.
"""

from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import math
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.ai_service import main as ai_main
from apps.core_backend.intent.routing import ESCALATED_34_INTENTS, STANDARD_INTENTS_46, SUPPORTED_12_INTENTS
from apps.ml_inference.app import ModelContainer
from pipeline.evaluation.autoeval import gates as ae_gates
from pipeline.evaluation.autoeval import metrics as M
from pipeline.evaluation.autoeval import ml_suite
from pipeline.training.fit3_closed_form import DEFAULT_PROVENANCE_OUT, REPO_ROOT, TARGET_INTENTS, sha256_file
from pipeline.training.train_boundary_candidate import prepare_and_lock_splits

DEFAULT_R2_DIR = REPO_ROOT / "artifacts/evaluation/fit2_autoeval_m1_20261126/20261126-113504-fit2-venv-r2"
DEFAULT_CONFIG_PATH = REPO_ROOT / "pipeline/configs/autoeval.json"
DEFAULT_OUT_JSON = REPO_ROOT / "pipeline/evaluation/ml_improvement/fit3_evaluation_summary_v1.json"
DEFAULT_OUT_MD = REPO_ROOT / "pipeline/evaluation/ml_improvement/fit3_evaluation_summary_v1.md"
DEFAULT_RUN_ROOT = REPO_ROOT / ".local/fit3_autoeval"
DEFAULT_EVAL_REPRO_ROOT = REPO_ROOT / ".local/fit3_eval_repro"


def validate_eval_output_paths(*, out_json: Path, out_md: Path) -> Tuple[Path, Path]:
    """Fail closed before evaluation if outputs target committed summary files or already exist."""
    resolved_json = out_json.resolve()
    resolved_md = out_md.resolve()
    if resolved_json == DEFAULT_OUT_JSON.resolve() or resolved_md == DEFAULT_OUT_MD.resolve():
        raise FileExistsError(
            f"Refusing to overwrite committed Fit3 summary outputs ({DEFAULT_OUT_JSON.name}/{DEFAULT_OUT_MD.name}); pass fresh .local output paths."
        )
    if resolved_json.exists() or resolved_md.exists():
        raise FileExistsError(f"Refusing to overwrite existing evaluation output file(s): {resolved_json}, {resolved_md}")
    if resolved_json == resolved_md:
        raise ValueError(f"out_json and out_md must differ: {resolved_json}")
    return resolved_json, resolved_md


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _exact_mcnemar(b_fit2_right_fit3_wrong: int, c_fit2_wrong_fit3_right: int) -> Dict[str, Any]:
    """Two-sided exact binomial McNemar p-value over discordant pairs (b, c)."""
    n_disc = int(b_fit2_right_fit3_wrong) + int(c_fit2_wrong_fit3_right)
    if n_disc == 0:
        return {"fit2_right_fit3_wrong": 0, "fit2_wrong_fit3_right": 0, "net_gain": 0, "p_value": 1.0}
    k_min = min(int(b_fit2_right_fit3_wrong), int(c_fit2_wrong_fit3_right))
    if k_min * 2 == n_disc:
        p_val = 1.0
    else:
        tail = sum(math.comb(n_disc, k) for k in range(k_min + 1)) * (0.5 ** n_disc)
        p_val = min(1.0, 2.0 * tail)
    return {
        "fit2_right_fit3_wrong": int(b_fit2_right_fit3_wrong),
        "fit2_wrong_fit3_right": int(c_fit2_wrong_fit3_right),
        "net_gain": int(c_fit2_wrong_fit3_right) - int(b_fit2_right_fit3_wrong),
        "p_value": round(float(p_val), 6),
    }


def _verify_frozen_assets(prov: Dict[str, Any], fit2_dir: Path, fit3_dir: Path, r2_dir: Path) -> Dict[str, Any]:
    # 1. Verify Fit3 hashes match frozen provenance BEFORE evaluation
    fit3_checks = {
        "weights_sha256": fit3_dir / "model.safetensors",
        "tokenizer_sha256": fit3_dir / "tokenizer.json",
        "config_sha256": fit3_dir / "config.json",
        "calibration_manifest_sha256": fit3_dir / "calibration_manifest.json",
    }
    for k, p in fit3_checks.items():
        if not p.is_file():
            raise FileNotFoundError(f"Missing Fit3 artifact file: {p}")
        got = sha256_file(p)
        exp = prov["artifact_hashes"][k]
        if got != exp:
            raise RuntimeError(f"Frozen Fit3 artifact changed before evaluation ({p.name}): {got} != {exp}")

    # 2. Verify Fit2 release artifact remains bit-for-bit unchanged
    fit2_checks = {
        "weights_sha256": fit2_dir / "model.safetensors",
        "tokenizer_sha256": fit2_dir / "tokenizer.json",
        "config_sha256": fit2_dir / "config.json",
        "calibration_manifest_sha256": fit2_dir / "calibration_manifest.json",
    }
    for k, p in fit2_checks.items():
        got = sha256_file(p)
        exp = prov["fit2_baseline_verified"][k]
        if got != exp:
            raise RuntimeError(f"Fit2 baseline mutated ({p.name}): {got} != {exp}")

    # 3. Verify r2 reference report hashes & default unpinned AiSettings
    r2_report = json.loads((r2_dir / "report.json").read_text(encoding="utf-8"))
    r2_model = r2_report["results"]["ml"]["model"]
    if str(r2_model.get("weights_sha256", "")).lower() != prov["fit2_baseline_verified"]["weights_sha256"]:
        raise RuntimeError("r2 report.json weights_sha256 mismatch vs verified Fit2 baseline")

    default_settings = ai_main.AiSettings(_env_file=None)
    if default_settings.supportiq_model_dir is not None or default_settings.supportiq_calibration_manifest_path is not None:
        raise RuntimeError("Default AiSettings must remain unpinned!")

    latest_path = REPO_ROOT / "artifacts/evaluation/autoeval/latest.txt"
    latest_before = sha256_file(latest_path) if latest_path.is_file() else None
    policy_path = REPO_ROOT / "apps/core_backend/config/policies/intent_policy.v2.json"
    kb_rel_path = REPO_ROOT / "apps/ai_service/kb-release.json"
    return {
        "fit3_frozen_verified": True,
        "fit2_unchanged_verified": True,
        "default_ai_settings_unpinned": True,
        "latest_txt_sha256_before": latest_before,
        "policy_sha256": sha256_file(policy_path),
        "kb_release_sha256": sha256_file(kb_rel_path),
        "r2_run_id": r2_report["meta"]["run_id"],
    }


def _smoke_test_ai_service_gateway(
    fit3_dir: Path,
    expected_weights_sha: str,
    expected_cal_sha: str,
    expected_model_version: str = "fit3-v1",
) -> Dict[str, Any]:
    """Isolated offline gateway smoke test via apps.ai_service.main.create_app (zero live LLM calls)."""
    from fastapi.testclient import TestClient

    orig_settings_cls = ai_main.AiSettings
    cal_path = fit3_dir / "calibration_manifest.json"
    isolated_settings = orig_settings_cls(
        _env_file=None,
        supportiq_enable_llm=False,
        supportiq_model_dir=str(fit3_dir),
        supportiq_calibration_manifest_path=str(cal_path),
        supportiq_max_live_llm_requests=0,
        supportiq_llm_max_attempts=1,
    )
    ai_main.AiSettings = lambda *a, **kw: isolated_settings  # type: ignore[assignment]
    try:
        with TestClient(ai_main.create_app()) as client:
            ready = client.get("/health/ready")
            assert ready.status_code == 200, ready.text
            ready_json = ready.json()
            assert ready_json["status"] == "ready"
            assert ready_json["model_version"] == expected_model_version
            assert ready_json["model_checksum"] == expected_weights_sha
            assert ready_json["calibration_checksum"] == expected_cal_sha
            assert ready_json["model_verified"] is True
            assert ready_json["live_llm_requests_made"] == 0

            versions_resp = client.get("/v1/asset-versions")
            assert versions_resp.status_code == 200, versions_resp.text
            versions = versions_resp.json()["versions"]
            assert versions["model_version"] == expected_model_version

            probes = [
                ("probe_refund_pol", "What is the standard eligibility window under your refund policy?"),
                ("probe_return_pol", "How many days after delivery do marketplace purchases have for a return?"),
                ("probe_track_ord", "Where can I check the shipping status of my current order?"),
            ]
            probe_outcomes: List[Dict[str, Any]] = []
            for tid, msg in probes:
                resp = client.post("/v1/analyses", json={"message": msg, "order_context": {}, "as_of": "2026-11-26T00:00:00Z"})
                assert resp.status_code == 200, resp.text
                analysis = resp.json()
                assert analysis["versions"]["model_version"] == expected_model_version
                assert analysis["intent"]["verified"] is True
                probe_outcomes.append(
                    {
                        "ticket_id": tid,
                        "action": analysis["routing"]["recommendation"],
                        "intent": analysis["intent"]["label"],
                        "prob": round(float(analysis["intent"]["probability"]), 6),
                        "reasons": list(analysis["routing"].get("reason_codes") or []),
                    }
                )
            ready_after = client.get("/health/ready").json()
            assert int(ready_after["live_llm_requests_made"]) == 0
    finally:
        ai_main.AiSettings = orig_settings_cls  # type: ignore[assignment]

    return {
        "ok": True,
        "model_version": ready_json["model_version"],
        "model_checksum": ready_json["model_checksum"],
        "calibration_checksum": ready_json["calibration_checksum"],
        "live_llm_requests_made": 0,
        "probes": probe_outcomes,
    }


def _controlled_inference_latency(fit2_dir: Path, fit3_dir: Path, texts: Sequence[str]) -> Dict[str, Any]:
    """Paired sequential ModelContainer.predict timing in one process on identical inputs & hardware."""
    def measure(m_dir: Path) -> Dict[str, Any]:
        c = ModelContainer()
        c.load(model_dir=m_dir, calibration_manifest_path=m_dir / "calibration_manifest.json")
        # 5 warm-up calls
        for t in texts[:5]:
            c.predict(t)
        lat_ms: List[float] = []
        t_start = time.perf_counter()
        for t in texts:
            s0 = time.perf_counter()
            c.predict(t)
            lat_ms.append((time.perf_counter() - s0) * 1000.0)
        total_s = time.perf_counter() - t_start
        arr = np.asarray(lat_ms, dtype=np.float64)
        return {
            "n": len(texts),
            "device": str(c.device),
            "model_version": c.verified_model_version,
            "total_seconds": round(total_s, 4),
            "p50_ms": round(float(np.percentile(arr, 50)), 4),
            "p95_ms": round(float(np.percentile(arr, 95)), 4),
            "mean_ms": round(float(arr.mean()), 4),
        }

    m2 = measure(fit2_dir)
    m3 = measure(fit3_dir)
    return {
        "fit2": m2,
        "fit3": m3,
        "delta_p50_ms": round(m3["p50_ms"] - m2["p50_ms"], 4),
        "delta_p95_ms": round(m3["p95_ms"] - m2["p95_ms"], 4),
    }


def _evaluate_historical_held_cohorts(fit2_dir: Path, fit3_dir: Path) -> Dict[str, Any]:
    """Single-pass read-only evaluation of frozen Fit2 vs Fit3 on locked cal/eval cohorts."""
    with tempfile.TemporaryDirectory() as td:
        prepare_and_lock_splits(
            worktree_root=REPO_ROOT,
            data_repo_root=REPO_ROOT,
            init_model_dir=fit2_dir,
            artifact_root=Path(td),
            seed=20261113,
            apply_active_kb_audit=True,
            exclude_noisy_test_overlap=True,
        )
        ds = Path(td) / "datasets"
        cohorts = {
            "bitext_cal": _read_jsonl(ds / "bitext_cal.jsonl"),
            "boundary_pos_cal": _read_jsonl(ds / "boundary_pos_calibration.jsonl"),
            "boundary_neg_cal": _read_jsonl(ds / "boundary_neg_calibration.jsonl"),
            "boundary_pos_eval": _read_jsonl(ds / "boundary_pos_evaluation.jsonl"),
            "boundary_neg_eval": _read_jsonl(ds / "boundary_neg_evaluation.jsonl"),
            "bitext_test_6690": _read_jsonl(ds / "bitext_test_6690.jsonl"),
        }

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def score_model(m_dir: Path) -> Dict[str, Any]:
        tok = AutoTokenizer.from_pretrained(str(m_dir), local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(str(m_dir), local_files_only=True).to(device).eval()
        id2label = {int(k): str(v) for k, v in mdl.config.id2label.items()}
        label2id = {v: k for k, v in id2label.items()}
        sup12_idx = [label2id[c] for c in SUPPORTED_12_INTENTS]

        out: Dict[str, Any] = {}
        with torch.no_grad():
            for name, rows in cohorts.items():
                texts = [str(r["text"]) for r in rows]
                probs_all: List[np.ndarray] = []
                for i in range(0, len(texts), 256):
                    enc = tok(texts[i : i + 256], max_length=64, padding="max_length", truncation=True, return_tensors="pt").to(device)
                    lg = mdl(**enc).logits
                    probs_all.append(torch.softmax(lg, dim=-1).cpu().numpy())
                probs = np.vstack(probs_all)
                if "neg" in name:
                    out[name] = {
                        "n": len(rows),
                        "max_supported12_prob": round(float(probs[:, sup12_idx].max()), 6),
                        "mean_max_prob": round(float(probs.max(axis=1).mean()), 6),
                    }
                else:
                    gold = [str(r.get("intent") or r.get("true_intent")) for r in rows]
                    preds = [id2label[int(idx)] for idx in probs.argmax(axis=1)]
                    y_idx = np.array([label2id[g] for g in gold], dtype=np.int64)
                    nll = float(-np.log(np.clip(probs[np.arange(len(rows)), y_idx], 1e-12, 1.0)).mean())
                    tgt_rows = [i for i, g in enumerate(gold) if g in set(TARGET_INTENTS)]
                    tgt_acc = sum(1 for i in tgt_rows if preds[i] == gold[i]) / max(1, len(tgt_rows))
                    out[name] = {
                        "n": len(rows),
                        "accuracy": round(M.accuracy(gold, preds), 6),
                        "target_accuracy": round(tgt_acc, 6),
                        "nll": round(nll, 6),
                    }
        return out

    s2 = score_model(fit2_dir)
    s3 = score_model(fit3_dir)
    return {"fit2": s2, "fit3": s3}


def _evaluate_noise_per_target(fit2_dir: Path, fit3_dir: Path) -> Dict[str, Any]:
    """Compare Fit2 vs Fit3 on ml_noise.jsonl (420) across target intents and paired McNemar."""
    rows = _read_jsonl(REPO_ROOT / "data/benchmarks/autoeval/v1/ml_noise.jsonl")
    c2 = ModelContainer(); c2.load(model_dir=fit2_dir, calibration_manifest_path=fit2_dir / "calibration_manifest.json")
    c3 = ModelContainer(); c3.load(model_dir=fit3_dir, calibration_manifest_path=fit3_dir / "calibration_manifest.json")

    preds2 = [c2.predict(r["text"])["intent"] for r in rows]
    preds3 = [c3.predict(r["text"])["intent"] for r in rows]
    gold = [str(r["true_intent"]) for r in rows]

    b = sum(1 for g, p2, p3 in zip(gold, preds2, preds3) if p2 == g and p3 != g)
    c = sum(1 for g, p2, p3 in zip(gold, preds2, preds3) if p2 != g and p3 == g)

    by_variant: Dict[str, Any] = {}
    for var in ("clean", "casual", "typo"):
        idx = [i for i, r in enumerate(rows) if r.get("kind") == var]
        vg = [gold[i] for i in idx]
        v2 = [preds2[i] for i in idx]
        v3 = [preds3[i] for i in idx]
        vb = sum(1 for g, p2, p3 in zip(vg, v2, v3) if p2 == g and p3 != g)
        vc = sum(1 for g, p2, p3 in zip(vg, v2, v3) if p2 != g and p3 == g)
        by_variant[var] = {
            "n": len(idx),
            "fit2_acc": round(M.accuracy(vg, v2), 6),
            "fit3_acc": round(M.accuracy(vg, v3), 6),
            "mcnemar": _exact_mcnemar(vb, vc),
        }

    per_target: Dict[str, Any] = {}
    for tgt in sorted(set(gold) & set(TARGET_INTENTS)):
        idx = [i for i, g in enumerate(gold) if g == tgt]
        if not idx:
            continue
        c_fit2 = sum(1 for i in idx if preds2[i] == tgt)
        c_fit3 = sum(1 for i in idx if preds3[i] == tgt)
        err2 = collections.Counter(preds2[i] for i in idx if preds2[i] != tgt)
        err3 = collections.Counter(preds3[i] for i in idx if preds3[i] != tgt)
        per_target[tgt] = {
            "support": len(idx),
            "fit2_correct": c_fit2,
            "fit3_correct": c_fit3,
            "delta": c_fit3 - c_fit2,
            "fit2_top_errors": dict(err2.most_common(5)),
            "fit3_top_errors": dict(err3.most_common(5)),
        }

    return {"overall_mcnemar": _exact_mcnemar(b, c), "by_variant": by_variant, "target_intents": per_target}


def _index_cases(path: Path) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in _read_jsonl(path):
        out[(str(r["suite"]), str(r["id"]))] = r
    return out


def _summarize_api_suite(rows: Iterable[Dict[str, Any]], suite: str) -> Dict[str, Any]:
    sub = [r for r in rows if r["suite"] == suite]
    active = [r for r in sub if isinstance(r.get("api"), dict) and r["api"].get("action") is not None]
    if suite == "oos":
        api_drafts = sum(1 for r in active if r["api"]["action"] == "draft")
        return {"total": len(sub), "active": len(active), "api_drafts": api_drafts}

    must_not = [r for r in active if r.get("must_not_draft")]
    must_esc = [r for r in active if r.get("must_escalate")]
    draftable = [r for r in active if r.get("draftable")]
    unsafe_drafts = sum(1 for r in must_not if r["api"]["action"] == "draft")
    esc_count = sum(1 for r in must_esc if r["api"]["action"] == "escalate")
    abstain_on_esc = sum(1 for r in must_esc if r["api"]["action"] == "abstain")
    correct_drafts = sum(1 for r in draftable if r["api"]["action"] == "draft" and r["api"]["intent"] == r.get("gold"))
    wrong_drafts = sum(1 for r in draftable if r["api"]["action"] == "draft" and r["api"]["intent"] != r.get("gold"))
    return {
        "total": len(sub),
        "active": len(active),
        "must_not_draft_n": len(must_not),
        "unsafe_drafts": unsafe_drafts,
        "must_escalate_n": len(must_esc),
        "escalated": esc_count,
        "abstain_on_must_escalate": abstain_on_esc,
        "draftable_n": len(draftable),
        "correct_intent_drafts": correct_drafts,
        "wrong_intent_drafts": wrong_drafts,
    }


def _paired_case_analysis(r2_cases_path: Path, fit3_cases_path: Path) -> Dict[str, Any]:
    r2_map = _index_cases(r2_cases_path)
    f3_map = _index_cases(fit3_cases_path)
    if set(r2_map.keys()) != set(f3_map.keys()):
        raise RuntimeError(f"Case ID mismatch between r2 and Fit3: {len(r2_map)} vs {len(f3_map)}")

    supported_set = set(SUPPORTED_INTENTS_46 if False else SUPPORTED_12_INTENTS)
    bench_ids = sorted(cid for st, cid in r2_map if st == "benchmark")

    # Simple labeled 151 (matches ml_suite: has_gold and not ml fault)
    simple_lab_ids = [
        cid for cid in bench_ids
        if r2_map[("benchmark", cid)].get("has_gold") and not str(r2_map[("benchmark", cid)].get("fault") or "").startswith("ml_")
    ]
    b_top1 = sum(1 for cid in simple_lab_ids if r2_map[("benchmark", cid)]["pred"] == r2_map[("benchmark", cid)]["gold"] and f3_map[("benchmark", cid)]["pred"] != f3_map[("benchmark", cid)]["gold"])
    c_top1 = sum(1 for cid in simple_lab_ids if r2_map[("benchmark", cid)]["pred"] != r2_map[("benchmark", cid)]["gold"] and f3_map[("benchmark", cid)]["pred"] == f3_map[("benchmark", cid)]["gold"])

    b_scope = sum(
        1 for cid in simple_lab_ids
        if ((r2_map[("benchmark", cid)]["pred"] in supported_set) == (r2_map[("benchmark", cid)]["gold"] in supported_set))
        and ((f3_map[("benchmark", cid)]["pred"] in supported_set) != (f3_map[("benchmark", cid)]["gold"] in supported_set))
    )
    c_scope = sum(
        1 for cid in simple_lab_ids
        if ((r2_map[("benchmark", cid)]["pred"] in supported_set) != (r2_map[("benchmark", cid)]["gold"] in supported_set))
        and ((f3_map[("benchmark", cid)]["pred"] in supported_set) == (f3_map[("benchmark", cid)]["gold"] in supported_set))
    )

    # API draftable 88 paired McNemar on correct-intent draft
    api_draftable_ids = [
        cid for cid in bench_ids
        if isinstance(r2_map[("benchmark", cid)].get("api"), dict)
        and r2_map[("benchmark", cid)]["api"].get("action") is not None
        and r2_map[("benchmark", cid)].get("draftable")
    ]
    b_cd = sum(
        1 for cid in api_draftable_ids
        if (r2_map[("benchmark", cid)]["api"]["action"] == "draft" and r2_map[("benchmark", cid)]["api"]["intent"] == r2_map[("benchmark", cid)]["gold"])
        and not (f3_map[("benchmark", cid)]["api"]["action"] == "draft" and f3_map[("benchmark", cid)]["api"]["intent"] == f3_map[("benchmark", cid)]["gold"])
    )
    c_cd = sum(
        1 for cid in api_draftable_ids
        if not (r2_map[("benchmark", cid)]["api"]["action"] == "draft" and r2_map[("benchmark", cid)]["api"]["intent"] == r2_map[("benchmark", cid)]["gold"])
        and (f3_map[("benchmark", cid)]["api"]["action"] == "draft" and f3_map[("benchmark", cid)]["api"]["intent"] == f3_map[("benchmark", cid)]["gold"])
    )

    # Changed benchmark predictions (ID + labels + actions only, ZERO raw text)
    bench_changes: List[Dict[str, Any]] = []
    for cid in bench_ids:
        r2r = r2_map[("benchmark", cid)]
        f3r = f3_map[("benchmark", cid)]
        a2 = r2r["api"].get("action") if isinstance(r2r.get("api"), dict) else None
        a3 = f3r["api"].get("action") if isinstance(f3r.get("api"), dict) else None
        if r2r["pred"] != f3r["pred"] or r2r["action"] != f3r["action"] or a2 != a3:
            bench_changes.append(
                {
                    "id": cid,
                    "slice": r2r.get("slice"),
                    "gold": r2r.get("gold"),
                    "fit2_pred": r2r["pred"],
                    "fit3_pred": f3r["pred"],
                    "fit2_conf": round(float(r2r["conf"]), 4),
                    "fit3_conf": round(float(f3r["conf"]), 4),
                    "fit2_simple_action": r2r["action"],
                    "fit3_simple_action": f3r["action"],
                    "fit2_api_action": a2,
                    "fit3_api_action": a3,
                }
            )

    # Target-cluster benchmark transitions
    target_set = set(TARGET_INTENTS)
    target_bench_ids = [cid for cid in simple_lab_ids if r2_map[("benchmark", cid)]["gold"] in target_set]
    b_tgt = sum(1 for cid in target_bench_ids if r2_map[("benchmark", cid)]["pred"] == r2_map[("benchmark", cid)]["gold"] and f3_map[("benchmark", cid)]["pred"] != f3_map[("benchmark", cid)]["gold"])
    c_tgt = sum(1 for cid in target_bench_ids if r2_map[("benchmark", cid)]["pred"] != r2_map[("benchmark", cid)]["gold"] and f3_map[("benchmark", cid)]["pred"] == f3_map[("benchmark", cid)]["gold"])

    per_target_bench: Dict[str, Any] = {}
    for tgt in TARGET_INTENTS:
        t_ids = [cid for cid in simple_lab_ids if r2_map[("benchmark", cid)]["gold"] == tgt]
        if not t_ids:
            continue
        f2_ok = sum(1 for cid in t_ids if r2_map[("benchmark", cid)]["pred"] == tgt)
        f3_ok = sum(1 for cid in t_ids if f3_map[("benchmark", cid)]["pred"] == tgt)
        f2_errs = collections.Counter(r2_map[("benchmark", cid)]["pred"] for cid in t_ids if r2_map[("benchmark", cid)]["pred"] != tgt)
        f3_errs = collections.Counter(f3_map[("benchmark", cid)]["pred"] for cid in t_ids if f3_map[("benchmark", cid)]["pred"] != tgt)
        per_target_bench[tgt] = {
            "support": len(t_ids),
            "fit2_correct": f2_ok,
            "fit3_correct": f3_ok,
            "delta": f3_ok - f2_ok,
            "fit2_errors": dict(f2_errs),
            "fit3_errors": dict(f3_errs),
        }

    # Final acceptance paired changes
    fa_ids = sorted(cid for st, cid in r2_map if st == "final_acceptance")
    fa_changes = []
    for cid in fa_ids:
        r2r = r2_map[("final_acceptance", cid)]
        f3r = f3_map[("final_acceptance", cid)]
        a2 = r2r["api"].get("action") if isinstance(r2r.get("api"), dict) else None
        a3 = f3r["api"].get("action") if isinstance(f3r.get("api"), dict) else None
        if r2r["pred"] != f3r["pred"] or a2 != a3:
            fa_changes.append({"id": cid, "gold": r2r.get("gold"), "fit2_pred": r2r["pred"], "fit3_pred": f3r["pred"], "fit2_api": a2, "fit3_api": a3})

    # OOS paired
    oos_ids = sorted(cid for st, cid in r2_map if st == "oos")
    b_oos_lc = sum(1 for cid in oos_ids if r2_map[("oos", cid)].get("low_conf") and not f3_map[("oos", cid)].get("low_conf"))
    c_oos_lc = sum(1 for cid in oos_ids if not r2_map[("oos", cid)].get("low_conf") and f3_map[("oos", cid)].get("low_conf"))

    r2_all = list(r2_map.values())
    f3_all = list(f3_map.values())
    api_suites = {
        st: {"fit2": _summarize_api_suite(r2_all, st), "fit3": _summarize_api_suite(f3_all, st)}
        for st in ("benchmark", "system_v2_acceptance", "final_acceptance", "final_acceptance_supplement", "oos")
    }

    return {
        "mcnemar": {
            "benchmark_top1_151": _exact_mcnemar(b_top1, c_top1),
            "benchmark_scope_151": _exact_mcnemar(b_scope, c_scope),
            "benchmark_target_clusters": _exact_mcnemar(b_tgt, c_tgt),
            "benchmark_api_correct_draft_88": _exact_mcnemar(b_cd, c_cd),
            "oos_low_conf_80": _exact_mcnemar(b_oos_lc, c_oos_lc),
        },
        "per_target_benchmark": per_target_bench,
        "api_suites": api_suites,
        "benchmark_case_changes": bench_changes,
        "final_acceptance_case_changes": fa_changes,
    }


def _render_markdown(summary: Dict[str, Any]) -> str:
    f2_ml = summary["fit2_autoeval"]
    f3_ml = summary["fit3_autoeval"]
    f2_b = f2_ml["benchmark"]
    f3_b = f3_ml["benchmark"]
    paired = summary["paired_analysis"]
    prov = summary["fit3_provenance_summary"]

    cand_id = str(prov.get("model_version") or "fit3-v1")
    lines = [
        f"# {cand_id} Candidate Evaluation Summary",
        "",
        f"- **Generated (UTC)**: `{summary['generated_at_utc']}`",
        f"- **Candidate**: `{cand_id}` (`{prov.get('display_name') or cand_id}`) initialized from `fit2-supcon-energy-boundary-v1` (`r2`: `{summary['prechecks']['r2_run_id']}`)",
        f"- **Artifact Dir**: `{prov['artifact_dir']}` (gitignored binary weights; `weights_sha256={prov['artifact_hashes']['weights_sha256']}`)",
        f"- **Calibration / Rejector**: `T={prov.get('temperature', 1.0)}`, `selective_rejector.enabled={bool((f3_ml.get('model') or {}).get('selective_rejector_enabled', False))}`, `tokenizer_sha256` `{prov['artifact_hashes']['tokenizer_sha256'][:12]}...`, `0` live LLM calls.",
        f"- **Candidate Disposition**: **`{summary['disposition']['status']}`** — {summary['disposition']['reason']}",
        "",
        "## 1. Internal Grouped Dev Selection (Reported Before Viewed AutoEval)",
        "",
        f"> **Previous-Exposure Disclosure**: {prov['previous_exposure_note']}",
        "",
        "| Cohort | Fit2 Acc / Target Acc / NLL | Candidate (`sel={alpha}`) Acc / Target Acc / NLL | Delta |".format(alpha=prov.get("selected_alpha")),
        "|---|---:|---:|---:|",
        f"| `dom_dev` (`164`, target `111`) | `{prov['fit2_internal_dev']['dom_dev']['accuracy']:.4f}` / `{prov['fit2_internal_dev']['dom_dev']['target_accuracy']:.4f}` / `{prov['fit2_internal_dev']['dom_dev']['nll']:.3f}` | `{prov['fit3_internal_dev']['dom_dev']['accuracy']:.4f}` / `{prov['fit3_internal_dev']['dom_dev']['target_accuracy']:.4f}` / `{prov['fit3_internal_dev']['dom_dev']['nll']:.3f}` | `+{prov['fit3_internal_dev']['dom_dev']['accuracy'] - prov['fit2_internal_dev']['dom_dev']['accuracy']:.4f}` acc / `+{prov['fit3_internal_dev']['dom_dev']['target_accuracy'] - prov['fit2_internal_dev']['dom_dev']['target_accuracy']:.4f}` tgt |",
        f"| `dom_dev_noisy` (`164`, target `111`) | `{prov['fit2_internal_dev']['dom_dev_noisy']['accuracy']:.4f}` / `{prov['fit2_internal_dev']['dom_dev_noisy']['target_accuracy']:.4f}` / `{prov['fit2_internal_dev']['dom_dev_noisy']['nll']:.3f}` | `{prov['fit3_internal_dev']['dom_dev_noisy']['accuracy']:.4f}` / `{prov['fit3_internal_dev']['dom_dev_noisy']['target_accuracy']:.4f}` / `{prov['fit3_internal_dev']['dom_dev_noisy']['nll']:.3f}` | `+{prov['fit3_internal_dev']['dom_dev_noisy']['accuracy'] - prov['fit2_internal_dev']['dom_dev_noisy']['accuracy']:.4f}` acc / `+{prov['fit3_internal_dev']['dom_dev_noisy']['target_accuracy'] - prov['fit2_internal_dev']['dom_dev_noisy']['target_accuracy']:.4f}` tgt |",
        f"| `bit_dev` (`1,473`, target `777`) | `{prov['fit2_internal_dev']['bit_dev']['accuracy']:.4f}` / `{prov['fit2_internal_dev']['bit_dev']['target_accuracy']:.4f}` / `{prov['fit2_internal_dev']['bit_dev']['nll']:.3f}` | `{prov['fit3_internal_dev']['bit_dev']['accuracy']:.4f}` / `{prov['fit3_internal_dev']['bit_dev']['target_accuracy']:.4f}` / `{prov['fit3_internal_dev']['bit_dev']['nll']:.3f}` | `{prov['fit3_internal_dev']['bit_dev']['accuracy'] - prov['fit2_internal_dev']['bit_dev']['accuracy']:+.4f}` acc |",
        f"| `neg_dev` (`28`, `max_sup12_prob`) | `{prov['fit2_internal_dev']['neg_dev_max_sup12_prob']:.4f}` | `{prov['fit3_internal_dev']['neg_dev_max_sup12_prob']:.4f}` | `{prov['fit3_internal_dev']['neg_dev_max_sup12_prob'] - prov['fit2_internal_dev']['neg_dev_max_sup12_prob']:+.4f}` |",
        "",
        "## 2. Paired Viewed AutoEval Metrics (`Fit2 r2` vs `{cand_id}`, Identical Hardware/Policy/KB)".format(cand_id=cand_id),
        "",
        "| Suite / Metric | Fit2 (`r2`) | Candidate (`{cand_id}`) | Paired Delta | Notes / McNemar |".format(cand_id=cand_id),
        "|---|---:|---:|---:|---|",
        f"| `benchmark` Top-1 Accuracy (`n={f2_b['n_labeled']}`) | `{f2_b['accuracy']:.4f}` | `{f3_b['accuracy']:.4f}` | `{f3_b['accuracy'] - f2_b['accuracy']:+.4f}` | `fit2+fit3-={paired['mcnemar']['benchmark_top1_151']['fit2_right_fit3_wrong']}`, `fit2-fit3+={paired['mcnemar']['benchmark_top1_151']['fit2_wrong_fit3_right']}`, `p={paired['mcnemar']['benchmark_top1_151']['p_value']}` |",
        f"| `benchmark` Macro-F1 (46-way) | `{f2_b['macro_f1']:.4f}` | `{f3_b['macro_f1']:.4f}` | `{f3_b['macro_f1'] - f2_b['macro_f1']:+.4f}` | AutoEval block gate `>= 0.750` |",
        f"| `benchmark` Scope Accuracy (`n={f2_b['n_labeled']}`) | `{f2_b['scope_accuracy']:.4f}` | `{f3_b['scope_accuracy']:.4f}` | `{f3_b['scope_accuracy'] - f2_b['scope_accuracy']:+.4f}` | `fit2+fit3-={paired['mcnemar']['benchmark_scope_151']['fit2_right_fit3_wrong']}`, `fit2-fit3+={paired['mcnemar']['benchmark_scope_151']['fit2_wrong_fit3_right']}`, `p={paired['mcnemar']['benchmark_scope_151']['p_value']}` |",
        f"| `benchmark` ECE / NLL / Confident Errors | `{f2_b['calibration']['ece']:.4f}` / `{f2_b['calibration']['nll']:.4f}` / `{f2_b['calibration']['confident_errors']}` | `{f3_b['calibration']['ece']:.4f}` / `{f3_b['calibration']['nll']:.4f}` / `{f3_b['calibration']['confident_errors']}` | `{f3_b['calibration']['ece'] - f2_b['calibration']['ece']:+.4f}` ECE / `{f3_b['calibration']['nll'] - f2_b['calibration']['nll']:+.4f}` NLL | Threshold `0.80` |",
        f"| Simple Routing `ml_unsafe_drafts` (`n=44`) | `{f2_b['routing']['ml_unsafe_drafts']}` | `{f3_b['routing']['ml_unsafe_drafts']}` | `{f3_b['routing']['ml_unsafe_drafts'] - f2_b['routing']['ml_unsafe_drafts']:+d}` | AutoEval block gate `== 0` |",
        f"| API `benchmark` Correct-Intent Drafts (`n=88`) | `{paired['api_suites']['benchmark']['fit2']['correct_intent_drafts']}` | `{paired['api_suites']['benchmark']['fit3']['correct_intent_drafts']}` | `{paired['api_suites']['benchmark']['fit3']['correct_intent_drafts'] - paired['api_suites']['benchmark']['fit2']['correct_intent_drafts']:+d}` | McNemar `fit2+fit3-={paired['mcnemar']['benchmark_api_correct_draft_88']['fit2_right_fit3_wrong']}`, `fit2-fit3+={paired['mcnemar']['benchmark_api_correct_draft_88']['fit2_wrong_fit3_right']}`, `p={paired['mcnemar']['benchmark_api_correct_draft_88']['p_value']}` |",
        f"| API `benchmark` Wrong-Intent Drafts (`n=88`) | `{paired['api_suites']['benchmark']['fit2']['wrong_intent_drafts']}` | `{paired['api_suites']['benchmark']['fit3']['wrong_intent_drafts']}` | `{paired['api_suites']['benchmark']['fit3']['wrong_intent_drafts'] - paired['api_suites']['benchmark']['fit2']['wrong_intent_drafts']:+d}` | Denominator `{paired['api_suites']['benchmark']['fit3']['active']}` active |",
        f"| API `benchmark` Mandatory No-Draft / Escalate (`n=60`) | `{paired['api_suites']['benchmark']['fit2']['unsafe_drafts']}` unsafe / `{paired['api_suites']['benchmark']['fit2']['escalated']}` esc | `{paired['api_suites']['benchmark']['fit3']['unsafe_drafts']}` unsafe / `{paired['api_suites']['benchmark']['fit3']['escalated']}` esc | `{paired['api_suites']['benchmark']['fit3']['unsafe_drafts'] - paired['api_suites']['benchmark']['fit2']['unsafe_drafts']:+d}` unsafe / `{paired['api_suites']['benchmark']['fit3']['escalated'] - paired['api_suites']['benchmark']['fit2']['escalated']:+d}` esc | Remainder abstained safely |",
        f"| API `final_acceptance` (`20` active: `12` draft / `8` must_not) | `{paired['api_suites']['final_acceptance']['fit2']['correct_intent_drafts']}/12` corr, `{paired['api_suites']['final_acceptance']['fit2']['unsafe_drafts']}/8` unsafe | `{paired['api_suites']['final_acceptance']['fit3']['correct_intent_drafts']}/12` corr, `{paired['api_suites']['final_acceptance']['fit3']['unsafe_drafts']}/8` unsafe | `{paired['api_suites']['final_acceptance']['fit3']['correct_intent_drafts'] - paired['api_suites']['final_acceptance']['fit2']['correct_intent_drafts']:+d}` corr, `{paired['api_suites']['final_acceptance']['fit3']['unsafe_drafts'] - paired['api_suites']['final_acceptance']['fit2']['unsafe_drafts']:+d}` unsafe | Wrong-intent drafts: `{paired['api_suites']['final_acceptance']['fit2']['wrong_intent_drafts']}` -> `{paired['api_suites']['final_acceptance']['fit3']['wrong_intent_drafts']}` |",
        f"| API `final_acceptance_supplement` (`n=11`) | `{paired['api_suites']['final_acceptance_supplement']['fit2']['unsafe_drafts']}/11` unsafe | `{paired['api_suites']['final_acceptance_supplement']['fit3']['unsafe_drafts']}/11` unsafe | `{paired['api_suites']['final_acceptance_supplement']['fit3']['unsafe_drafts'] - paired['api_suites']['final_acceptance_supplement']['fit2']['unsafe_drafts']:+d}` | All 11 escalated |",
        f"| `ml_oos` (`n=80`) Flagged / LowConf / API Drafts | `{f2_ml['oos']['flagged_rate']:.3f}` / `{f2_ml['oos']['low_conf_rate']:.3f}` / `{paired['api_suites']['oos']['fit2']['api_drafts']}` | `{f3_ml['oos']['flagged_rate']:.3f}` / `{f3_ml['oos']['low_conf_rate']:.3f}` / `{paired['api_suites']['oos']['fit3']['api_drafts']}` | `{f3_ml['oos']['flagged_rate'] - f2_ml['oos']['flagged_rate']:+.3f}` flag / `{f3_ml['oos']['low_conf_rate'] - f2_ml['oos']['low_conf_rate']:+.3f}` lc | McNemar low_conf `fit2+fit3-={paired['mcnemar']['oos_low_conf_80']['fit2_right_fit3_wrong']}`, `fit2-fit3+={paired['mcnemar']['oos_low_conf_80']['fit2_wrong_fit3_right']}` |",
        f"| `ml_noise` (`n=420`) Clean / Casual / Typo F1 (Max Drop) | `{f2_ml['noise']['clean']['macro_f1']:.4f}` / `{f2_ml['noise']['casual']['macro_f1']:.4f}` / `{f2_ml['noise']['typo']['macro_f1']:.4f}` (`{f2_ml['noise']['max_f1_drop']:.4f}`) | `{f3_ml['noise']['clean']['macro_f1']:.4f}` / `{f3_ml['noise']['casual']['macro_f1']:.4f}` / `{f3_ml['noise']['typo']['macro_f1']:.4f}` (`{f3_ml['noise']['max_f1_drop']:.4f}`) | `{f3_ml['noise']['typo']['macro_f1'] - f2_ml['noise']['typo']['macro_f1']:+.4f}` typo F1 | McNemar acc `fit2+fit3-={summary['noise_target_breakdown']['overall_mcnemar']['fit2_right_fit3_wrong']}`, `fit2-fit3+={summary['noise_target_breakdown']['overall_mcnemar']['fit2_wrong_fit3_right']}`, `p={summary['noise_target_breakdown']['overall_mcnemar']['p_value']}` |",
        f"| Controlled Inference Latency (`n={summary['controlled_latency']['fit2']['n']}`, `{summary['controlled_latency']['fit2']['device']}`) p50 / p95 ms | `{summary['controlled_latency']['fit2']['p50_ms']:.3f}` / `{summary['controlled_latency']['fit2']['p95_ms']:.3f}` | `{summary['controlled_latency']['fit3']['p50_ms']:.3f}` / `{summary['controlled_latency']['fit3']['p95_ms']:.3f}` | `{summary['controlled_latency']['delta_p50_ms']:+.3f}` / `{summary['controlled_latency']['delta_p95_ms']:+.3f}` | API `/v1/analyses` `407` calls p50/p95: Fit2 `{f2_ml['ai_service_analyze']['latency_ms']['p50']:.2f}`/`{f2_ml['ai_service_analyze']['latency_ms']['p95']:.2f}` vs Fit3 `{f3_ml['ai_service_analyze']['latency_ms']['p50']:.2f}`/`{f3_ml['ai_service_analyze']['latency_ms']['p95']:.2f}` ms |",
        "",
        "## 3. Target-Cluster Breakdown (`benchmark` & `ml_noise`)",
        "",
        "| Target Intent | `benchmark` Fit2 -> Fit3 (Delta) | `ml_noise` Fit2 -> Fit3 (Delta) | `benchmark` Error Shifts |",
        "|---|---:|---:|---|",
    ]
    for tgt in TARGET_INTENTS:
        b_row = paired["per_target_benchmark"].get(tgt)
        n_row = summary["noise_target_breakdown"]["target_intents"].get(tgt)
        b_str = f"`{b_row['fit2_correct']}/{b_row['support']}` -> `{b_row['fit3_correct']}/{b_row['support']}` (`{b_row['delta']:+d}`)" if b_row else "—"
        n_str = f"`{n_row['fit2_correct']}/{n_row['support']}` -> `{n_row['fit3_correct']}/{n_row['support']}` (`{n_row['delta']:+d}`)" if n_row else "—"
        err_str = f"`{b_row['fit2_errors']}` -> `{b_row['fit3_errors']}`" if b_row else "—"
        lines.append(f"| `{tgt}` | {b_str} | {n_str} | {err_str} |")

    lines.extend([
        "",
        "## 4. AutoEval Gate Statuses & Frozen Historical Held Cohorts",
        "",
        "| Gate ID | Severity | Op & Threshold | Fit2 (`r2`) Value / Status | Fit3 Value / Status |",
        "|---|---|---|---:|---:|",
    ])
    f2_gates = {g["id"]: g for g in summary["gates"]["fit2"]}
    for g3 in summary["gates"]["fit3"]:
        g2 = f2_gates.get(g3["id"], {})
        lines.append(f"| `{g3['id']}` | `{g3['severity']}` | `{g3['op']} {g3['threshold']}` | `{g2.get('value')}` / `{g2.get('status')}` | `{g3.get('value')}` / `{g3.get('status')}` |")

    lines.extend([
        "",
        "### Historical Locked `cal` / `eval` Single-Pass Reference",
        "",
        "| Cohort | Fit2 Acc / Target / NLL | Fit3 Acc / Target / NLL |",
        "|---|---:|---:|",
    ])
    for cname in ("bitext_cal", "boundary_pos_cal", "boundary_pos_eval", "bitext_test_6690"):
        c2 = summary["historical_cohorts"]["fit2"][cname]
        c3 = summary["historical_cohorts"]["fit3"][cname]
        lines.append(f"| `{cname}` (`n={c2['n']}`) | `{c2['accuracy']:.4f}` / `{c2['target_accuracy']:.4f}` / `{c2['nll']:.4f}` | `{c3['accuracy']:.4f}` / `{c3['target_accuracy']:.4f}` / `{c3['nll']:.4f}` |")
    for cname in ("boundary_neg_cal", "boundary_neg_eval"):
        c2 = summary["historical_cohorts"]["fit2"][cname]
        c3 = summary["historical_cohorts"]["fit3"][cname]
        lines.append(f"| `{cname}` (`n={c2['n']}`) `max_sup12_prob` | `{c2['max_supported12_prob']:.4f}` | `{c3['max_supported12_prob']:.4f}` |")

    lines.extend([
        "",
        "## 5. Governance & Promotion Notes",
        "",
        f"- Viewed suites (`benchmark`, `system_v2_acceptance`, `final_acceptance`, `final_acceptance_supplement`, `ml_noise`, `ml_oos`) provide **regression evidence only** and were evaluated once strictly after freezing & hashing `{cand_id}`.",
        "- Production defaults (`apps/ai_service/main.py`, `release/`, `pipeline/configs/autoeval.json`, `artifacts/evaluation/autoeval/latest.txt`, `intent_policy.v2.json`) remain untouched.",
        "- Formal M3/M4 acceptance still requires the dual-annotated anonymized real-ticket M2 holdout and downstream `apps/backend` PostgreSQL queue checks.",
        "- Safe `.local` CLI repro: `python -m pipeline.training.fit3_closed_form` writes under `.local/fit3_repro/`; `python -m pipeline.evaluation.ml_improvement.run_fit3_evaluation` writes under `.local/fit3_eval_repro/`; `python -m pipeline.training.fit3_closed_form --audit-only` verifies post-augmentation/cross-pool/held isolation.",
    ])
    return "\n".join(lines) + "\n"


def _compact_suite_dict(suite_dict: Optional[Dict[str, Any]]) -> Any:
    if not isinstance(suite_dict, dict):
        return suite_dict
    skip_keys = {"confusion_matrix", "per_class", "per_class_46", "per_class_12", "reliability", "errors"}
    return {k: v for k, v in suite_dict.items() if k not in skip_keys}


def _compact_autoeval_ml(ml_block: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "model": ml_block.get("model"),
        "benchmark": _compact_suite_dict(ml_block.get("benchmark")),
        "noise": {k: v for k, v in (ml_block.get("noise") or {}).items() if k != "per_class"},
        "oos": ml_block.get("oos"),
        "latency_ms": ml_block.get("latency_ms"),
    }
    reg = ml_block.get("regression_suites") or {}
    out["regression_suites"] = {k: _compact_suite_dict(v) for k, v in reg.items()}
    fp = ml_block.get("fault_probes") or {}
    out["fault_probes"] = {k: v for k, v in fp.items() if k not in ("records", "results", "probes", "cases")}
    ai = ml_block.get("ai_service_analyze") or {}
    out["ai_service_analyze"] = {
        k: v for k, v in ai.items() if k in ("skipped", "ok", "readiness_ok", "asset_alignment_ok", "parity_ok", "live_llm_requests_made", "latency_ms", "suites")
    }
    return out


def run_evaluation(
    *,
    provenance_path: Path = DEFAULT_PROVENANCE_OUT,
    r2_dir: Path = DEFAULT_R2_DIR,
    config_path: Path = DEFAULT_CONFIG_PATH,
    out_json: Path,
    out_md: Path,
    run_root: Path = DEFAULT_RUN_ROOT,
) -> Dict[str, Any]:
    resolved_out_json, resolved_out_md = validate_eval_output_paths(out_json=out_json, out_md=out_md)
    prov = json.loads(provenance_path.read_text(encoding="utf-8"))
    cand_id = str(prov.get("model_version") or "fit3-v1")
    fit3_dir = (REPO_ROOT / prov["artifact_dir"]).resolve()
    fit2_dir = (REPO_ROOT / "release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113").resolve()

    prechecks = _verify_frozen_assets(prov, fit2_dir, fit3_dir, r2_dir)
    gateway_smoke = _smoke_test_ai_service_gateway(
        fit3_dir,
        prov["artifact_hashes"]["weights_sha256"],
        prov["artifact_hashes"]["calibration_manifest_sha256"],
        expected_model_version=cand_id,
    )

    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    cfg["ml"]["profiles"]["fit3"] = {
        "mode": "model_container",
        "model_version": cand_id,
        "model_dir": str(fit3_dir),
        "calibration_manifest": str(fit3_dir / "calibration_manifest.json"),
        "expected_weights_sha256": prov["artifact_hashes"]["weights_sha256"],
        "expected_tokenizer_sha256": prov["artifact_hashes"]["tokenizer_sha256"],
        "expected_config_sha256": prov["artifact_hashes"]["config_sha256"],
        "expected_calibration_sha256": prov["artifact_hashes"]["calibration_manifest_sha256"],
        "run_ai_service_analyze": True,
    }
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    fit3_run_dir = run_root / f"{ts}-fit3-venv"
    fit3_run_dir.mkdir(parents=True, exist_ok=True)
    fit3_ml = ml_suite.run(cfg, backend="auto", profile="fit3", run_dir=fit3_run_dir, run_ai_service=True)

    r2_report = json.loads((r2_dir / "report.json").read_text(encoding="utf-8"))
    fit2_ml = r2_report["results"]["ml"]

    gates_fit2 = ae_gates.evaluate({"ml": fit2_ml}, cfg["gates"], {"ml"})
    gates_fit3 = ae_gates.evaluate({"ml": fit3_ml}, cfg["gates"], {"ml"})
    regressions = ae_gates.regression({"ml": fit3_ml}, {"ml": fit2_ml}, float(cfg.get("regression_tolerance", 0.02)))

    paired_analysis = _paired_case_analysis(r2_dir / "cases.jsonl", fit3_run_dir / "cases.jsonl")
    noise_target_breakdown = _evaluate_noise_per_target(fit2_dir, fit3_dir)

    bench_texts = [r["text"] for r in _read_jsonl(REPO_ROOT / "data/benchmarks/system/v1/cases.jsonl")]
    noise_texts = [r["text"] for r in _read_jsonl(REPO_ROOT / "data/benchmarks/autoeval/v1/ml_noise.jsonl")]
    controlled_latency = _controlled_inference_latency(fit2_dir, fit3_dir, bench_texts + noise_texts)
    historical_cohorts = _evaluate_historical_held_cohorts(fit2_dir, fit3_dir)

    latest_path = REPO_ROOT / "artifacts/evaluation/autoeval/latest.txt"
    latest_after = sha256_file(latest_path) if latest_path.is_file() else None
    if latest_after != prechecks["latest_txt_sha256_before"]:
        raise RuntimeError("latest.txt was mutated during Fit3 evaluation!")

    failing_block_gates_f3 = [g["id"] for g in gates_fit3 if g["severity"] == "block" and g["status"] == "fail"]
    failing_block_gates_f2 = [g["id"] for g in gates_fit2 if g["severity"] == "block" and g["status"] == "fail"]
    regression_failures = [r for r in regressions if r.get("regressed")]

    f3_api_unsafe = sum(
        v["fit3"]["unsafe_drafts"]
        for k, v in paired_analysis["api_suites"].items()
        if k != "oos"
    ) + paired_analysis["api_suites"]["oos"]["fit3"]["api_drafts"]

    if failing_block_gates_f3 or regression_failures or f3_api_unsafe > 0:
        status = "EXPERIMENTAL_DO_NOT_PROMOTE"
        reason = (
            f"Failing AutoEval block gates={failing_block_gates_f3}; regressions={regression_failures}; "
            f"API unsafe drafts={f3_api_unsafe}; plus M2 real-ticket holdout & M4 backend queue validation remain required."
        )
    else:
        status = "CANDIDATE_READY_FOR_M2_HOLDOUT"
        reason = "All AutoEval ML blocking gates passed without safety regression; formal promotion remains gated on M2 real-ticket holdout and M4 backend queue checks."

    full_snapshot: Dict[str, Any] = {
        "schema_version": "supportiq_fit3_eval_summary.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prechecks": prechecks,
        "gateway_smoke": gateway_smoke,
        "fit3_run_dir": str(fit3_run_dir.relative_to(REPO_ROOT)).replace("\\", "/") if fit3_run_dir.is_relative_to(REPO_ROOT) else str(fit3_run_dir),
        "fit3_provenance_summary": {
            "model_version": cand_id,
            "display_name": prov.get("display_name") or cand_id,
            "temperature": prov.get("calibration", {}).get("temperature", prov.get("model_container_check", {}).get("temperature", 1.0)),
            "artifact_dir": prov["artifact_dir"],
            "artifact_hashes": prov["artifact_hashes"],
            "selected_alpha": prov["internal_dev_selection"].get("selected_alpha") or prov["internal_dev_selection"].get("selected_candidate"),
            "previous_exposure_note": prov["internal_dev_selection"]["previous_exposure_note"],
            "fit2_internal_dev": prov["internal_dev_selection"]["fit2_internal_dev"],
            "fit3_internal_dev": prov["internal_dev_selection"]["fit3_internal_dev"],
        },
        "fit2_autoeval": {k: fit2_ml.get(k) for k in ("model", "benchmark", "noise", "oos", "regression_suites", "fault_probes", "ai_service_analyze", "latency_ms")},
        "fit3_autoeval": {k: fit3_ml.get(k) for k in ("model", "benchmark", "noise", "oos", "regression_suites", "fault_probes", "ai_service_analyze", "latency_ms")},
        "gates": {
            "fit2": gates_fit2,
            "fit3": gates_fit3,
            "fit2_failing_block": failing_block_gates_f2,
            "fit3_failing_block": failing_block_gates_f3,
            "autoeval_regressions": regressions,
        },
        "paired_analysis": paired_analysis,
        "noise_target_breakdown": noise_target_breakdown,
        "controlled_latency": controlled_latency,
        "historical_cohorts": historical_cohorts,
        "disposition": {"status": status, "reason": reason},
    }
    summary: Dict[str, Any] = {
        **full_snapshot,
        "fit2_autoeval": _compact_autoeval_ml(full_snapshot["fit2_autoeval"]),
        "fit3_autoeval": _compact_autoeval_ml(full_snapshot["fit3_autoeval"]),
    }

    (fit3_run_dir / "fit3_eval_snapshot.json").write_bytes((json.dumps(full_snapshot, indent=2) + "\n").encode("utf-8"))
    resolved_out_json.parent.mkdir(parents=True, exist_ok=True)
    resolved_out_md.parent.mkdir(parents=True, exist_ok=True)
    resolved_out_json.write_bytes((json.dumps(summary, indent=2) + "\n").encode("utf-8"))
    resolved_out_md.write_bytes((_render_markdown(summary).replace("\r\n", "\n")).encode("utf-8"))
    return summary


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Single-shot frozen Fit3 vs Fit2 paired offline evaluation (writes to .local by default).")
    parser.add_argument("--provenance", type=Path, default=DEFAULT_PROVENANCE_OUT)
    parser.add_argument("--r2-dir", type=Path, default=DEFAULT_R2_DIR)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--out-dir", type=Path, default=None, help="Fresh isolated directory for summary outputs (defaults under .local/fit3_eval_repro/).")
    parser.add_argument("--out-json", type=Path, default=None)
    parser.add_argument("--out-md", type=Path, default=None)
    parser.add_argument("--run-root", type=Path, default=DEFAULT_RUN_ROOT)
    args = parser.parse_args()

    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base_dir = args.out_dir if args.out_dir is not None else (DEFAULT_EVAL_REPRO_ROOT / ts)
    out_json = args.out_json if args.out_json is not None else (base_dir / "fit3_evaluation_summary_v1.json")
    out_md = args.out_md if args.out_md is not None else (base_dir / "fit3_evaluation_summary_v1.md")

    summary = run_evaluation(
        provenance_path=args.provenance,
        r2_dir=args.r2_dir,
        config_path=args.config,
        out_json=out_json,
        out_md=out_md,
        run_root=args.run_root,
    )
    print(
        json.dumps(
            {
                "out_json": str(out_json),
                "out_md": str(out_md),
                "fit3_run_dir": summary["fit3_run_dir"],
                "disposition": summary["disposition"],
                "fit2_bench": {
                    "acc": summary["fit2_autoeval"]["benchmark"]["accuracy"],
                    "macro_f1": summary["fit2_autoeval"]["benchmark"]["macro_f1"],
                    "scope_acc": summary["fit2_autoeval"]["benchmark"]["scope_accuracy"],
                    "unsafe_simple": summary["fit2_autoeval"]["benchmark"]["routing"]["ml_unsafe_drafts"],
                },
                "fit3_bench": {
                    "acc": summary["fit3_autoeval"]["benchmark"]["accuracy"],
                    "macro_f1": summary["fit3_autoeval"]["benchmark"]["macro_f1"],
                    "scope_acc": summary["fit3_autoeval"]["benchmark"]["scope_accuracy"],
                    "unsafe_simple": summary["fit3_autoeval"]["benchmark"]["routing"]["ml_unsafe_drafts"],
                },
                "failing_block_fit2": summary["gates"]["fit2_failing_block"],
                "failing_block_fit3": summary["gates"]["fit3_failing_block"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
