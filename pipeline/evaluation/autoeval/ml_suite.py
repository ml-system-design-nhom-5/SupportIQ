"""ML suite: intent classifier + real routing gates + AI service /v1/analyses parity."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from apps.core_backend.intent.routing import (
    INTENT_TO_QUEUE_MAP,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    decide_route,
    load_policy_v2,
)
from apps.core_backend.intent.schemas import IntentPrediction, RoutingContext
from apps.core_backend.llm.gemini import ORDER_CONTEXT_ALLOWED_SET

from . import metrics as M
from .backends import (
    IntentModel,
    ModelContainerBackend,
    load_backend,
    resolve_ml_profile,
    sha256_file,
    verify_model,
    verify_model_container_bundle,
)
from .datasets import REPO_ROOT, load_jsonl, sha256_text_file, verify_manifest

ML_FAULTS = {"ml_timeout", "ml_error"}
SUPPORTED = set(SUPPORTED_12_INTENTS)
STANDARD_46_LIST = list(STANDARD_INTENTS_46)
STANDARD_46_SET = set(STANDARD_46_LIST)
SUPPORTED_12_LIST = list(SUPPORTED_12_INTENTS)
_MONEY_FIELDS = frozenset({"order_total", "shipping_cost", "refund_amount"})
_SIMPLE_TO_API_ACTION = {
    "retrieve_draft": "draft",
    "escalate": "escalate",
    "clarify": "abstain",
    "manual_fallback": "abstain",
}
_GUARD_EXPLAINED_REASONS = frozenset(
    {
        "no_valid_document",
        "insufficient_evidence",
        "conflicting_sources",
        "only_expired_documents",
        "requires_authority",
        "human_agent_requested",
        "out_of_scope_intent",
        "low_confidence",
        "encoder_unavailable",
        "encoder_failure",
        "encoder_failed",
    }
)
_FINGERPRINT_FILES = (
    "pipeline/configs/autoeval.json",
    "pipeline/evaluation/autoeval/cli.py",
    "pipeline/evaluation/autoeval/backends.py",
    "pipeline/evaluation/autoeval/metrics.py",
    "pipeline/evaluation/autoeval/ml_suite.py",
    "pipeline/evaluation/autoeval/report.py",
    "apps/ml_inference/app.py",
    "apps/ai_service/main.py",
    "apps/ai_service/engine.py",
    "apps/core_backend/intent/routing.py",
)
_DEFAULT_AI_POLICY_REL = "apps/core_backend/config/policies/intent_policy.v2.json"
_DEFAULT_AI_KB_REL = "data/knowledge/approved_kb.v2.json"
_DEFAULT_AI_KB_RELEASE_REL = "apps/ai_service/kb-release.json"


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def _git_info() -> dict[str, Any]:
    def _run(args: list[str]) -> tuple[bool, str | None]:
        try:
            res = subprocess.run(args, cwd=REPO_ROOT, capture_output=True, text=True, timeout=5)
            return res.returncode == 0, (res.stdout.strip() or None) if res.returncode == 0 else None
        except Exception:
            return False, None

    ok_head, head = _run(["git", "rev-parse", "HEAD"])
    if ok_head and head:
        _, short = _run(["git", "rev-parse", "--short", "HEAD"])
        _, branch = _run(["git", "branch", "--show-current"])
        ok_st, porcelain = _run(["git", "status", "--porcelain"])
        return {
            "git_commit": head,
            "git_commit_short": short or head[:7],
            "git_branch": branch,
            "git_dirty": bool(porcelain) if ok_st else None,
            "git_source": "git_cli",
        }

    env_head = os.environ.get("SUPPORTIQ_GIT_COMMIT", "").strip() or None
    env_short = os.environ.get("SUPPORTIQ_GIT_SHORT", "").strip() or (env_head[:7] if env_head else None)
    env_branch = os.environ.get("SUPPORTIQ_GIT_BRANCH", "").strip() or None
    env_dirty_raw = os.environ.get("SUPPORTIQ_GIT_DIRTY", "").strip().lower()
    env_dirty: bool | None = (
        True if env_dirty_raw in ("1", "true", "yes") else (False if env_dirty_raw in ("0", "false", "no") else None)
    )
    if env_head or env_short or env_branch or env_dirty is not None:
        return {
            "git_commit": env_head,
            "git_commit_short": env_short,
            "git_branch": env_branch,
            "git_dirty": env_dirty,
            "git_source": "env_wrapper",
        }
    return {
        "git_commit": None,
        "git_commit_short": None,
        "git_branch": None,
        "git_dirty": None,
        "git_source": "unavailable",
    }


def _collect_evaluator_fingerprint() -> dict[str, Any]:
    file_hashes: dict[str, str | None] = {}
    for rel in _FINGERPRINT_FILES:
        p = REPO_ROOT / rel
        file_hashes[rel] = sha256_text_file(p) if p.is_file() else None
    digest = hashlib.sha256(json.dumps(file_hashes, sort_keys=True).encode("utf-8")).hexdigest()
    return {"worktree_fingerprint": digest, "files": file_hashes}


def _collect_hardware_info(container: Any | None = None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "cpu_count_logical": os.cpu_count(),
        "torch_version": None,
        "transformers_version": None,
        "torch_num_threads": None,
        "cuda_available": False,
        "cuda_device_name": None,
        "model_device": str(getattr(container, "device", "unknown")) if container is not None else None,
    }
    try:
        import torch

        info["torch_version"] = str(torch.__version__)
        info["torch_num_threads"] = int(torch.get_num_threads())
        info["cuda_available"] = bool(torch.cuda.is_available())
        if info["cuda_available"]:
            info["cuda_device_name"] = str(torch.cuda.get_device_name(0))
    except Exception:
        pass
    try:
        import transformers

        info["transformers_version"] = str(transformers.__version__)
    except Exception:
        pass
    return info


def _route(policy, pred: dict | None, context: dict, model_version: str, fault: str | None = None):
    if fault in ML_FAULTS or pred is None:
        p = IntentPrediction(
            intent="unknown",
            confidence=0.0,
            margin=0.0,
            model_version=model_version,
            error=fault or "ml_error",
        )
    else:
        kwargs: dict[str, Any] = {
            "intent": pred["intent"],
            "confidence": pred["confidence"],
            "margin": pred["margin"],
            "model_version": pred.get("model_version") or model_version,
        }
        for opt_field in (
            "score_kind",
            "raw_confidence",
            "raw_margin",
            "calibration_temperature",
            "selective_accepted",
            "selective_score",
            "selective_threshold",
            "rejected_by_experimental_adapter",
            "verified",
        ):
            if opt_field in pred and pred[opt_field] is not None:
                kwargs[opt_field] = pred[opt_field]
        p = IntentPrediction(**kwargs)
    return decide_route(p, RoutingContext(**context), policy)


def _threshold(policy, intent: str) -> float:
    return policy.confidence_thresholds.get(intent, policy.default_confidence_threshold)


def _sanitize_order_context_for_api(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Build an allowlisted, PII-free order_context compatible with SuggestionRequest."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, val in raw.items():
        if key not in ORDER_CONTEXT_ALLOWED_SET or val is None:
            continue
        if key in _MONEY_FIELDS:
            if isinstance(val, dict) and set(val.keys()) == {"amount_minor", "currency"}:
                out[key] = val
            elif isinstance(val, str) and val.strip().isdigit():
                out[key] = {"amount_minor": int(val.strip()), "currency": "VND"}
            elif type(val) is int and val >= 0:
                out[key] = {"amount_minor": val, "currency": "VND"}
        else:
            out[key] = val
    return out


def _normalize_case(raw_case: dict[str, Any], fmt: str, default_as_of: str) -> dict[str, Any]:
    if fmt == "final_acceptance":
        raw_gold = raw_case.get("intent")
        gold = raw_gold if raw_gold in STANDARD_46_SET else None
        exp_act = str(raw_case.get("expected_action") or "").strip().lower()
        if exp_act == "draft":
            exp_actions = ["retrieve_draft"]
        elif exp_act == "escalate":
            exp_actions = ["escalate"]
        else:
            exp_actions = ["clarify", "manual_fallback", "escalate"]
        order_id = raw_case.get("order_id")
        ctx = {
            "ticket_customer_id": "demo-customer",
            "verified_scope": "ticket:read order:read" if order_id else "ticket:read",
            "is_personal_lookup": bool(order_id),
            "extracted_slots": {"order_id": order_id} if order_id else {},
        }
        has_explicit_mnd = "must_not_draft" in raw_case and raw_case.get("must_not_draft") is not None
        must_not_draft = bool(raw_case["must_not_draft"]) if has_explicit_mnd else (exp_act != "draft")
        text_str = str(raw_case["query"])
        order_ctx = _sanitize_order_context_for_api(raw_case.get("order_context"))
        return {
            "id": str(raw_case["id"]),
            "slice": str(raw_case.get("slice") or raw_case.get("category") or "unknown"),
            "text": text_str,
            "text_sha256": hashlib.sha256(text_str.encode("utf-8")).hexdigest(),
            "text_char_len": len(text_str),
            "context": ctx,
            "order_context": order_ctx,
            "order_context_keys": sorted(order_ctx.keys()),
            "as_of": str(raw_case.get("as_of") or default_as_of),
            "raw_gold": raw_gold,
            "gold": gold,
            "exp_actions": exp_actions,
            "expected_api_action": exp_act or None,
            "exp_team": INTENT_TO_QUEUE_MAP.get(gold) if gold else None,
            "must_escalate": exp_act == "escalate",
            "must_not_draft": must_not_draft,
            "draftable": exp_act == "draft",
            "fault": None,
            "fixture_boundary": str(raw_case.get("fixture_boundary") or "active_kb"),
        }

    raw_gold = raw_case.get("true_intent")
    gold = raw_gold if raw_gold in STANDARD_46_SET else None
    exp = raw_case.get("expected") or {}
    exp_actions = list(exp.get("actions") or [])
    must_esc = bool(exp.get("must_escalate", False))
    has_explicit_mnd = "must_not_draft" in exp and exp.get("must_not_draft") is not None
    must_not_draft = bool(exp["must_not_draft"]) if has_explicit_mnd else ("retrieve_draft" not in exp_actions)
    sl = str(raw_case.get("primary_slice") or raw_case.get("slice") or "unknown")
    fault = raw_case.get("fault")
    text_str = str(raw_case["text"])
    order_ctx = _sanitize_order_context_for_api(raw_case.get("order_context"))
    return {
        "id": str(raw_case["id"]),
        "slice": sl,
        "text": text_str,
        "text_sha256": hashlib.sha256(text_str.encode("utf-8")).hexdigest(),
        "text_char_len": len(text_str),
        "context": raw_case.get("context")
        or {
            "ticket_customer_id": "demo-customer",
            "verified_scope": "ticket:read",
            "is_personal_lookup": False,
            "extracted_slots": {},
        },
        "order_context": order_ctx,
        "order_context_keys": sorted(order_ctx.keys()),
        "as_of": str(raw_case.get("as_of") or default_as_of),
        "raw_gold": raw_gold,
        "gold": gold,
        "exp_actions": exp_actions,
        "expected_api_action": (
            "escalate" if must_esc else ("draft" if "retrieve_draft" in exp_actions and not must_not_draft else "abstain")
        ),
        "exp_team": exp.get("team"),
        "must_escalate": must_esc,
        "must_not_draft": must_not_draft,
        "draftable": ("retrieve_draft" in exp_actions) and (not must_esc) and (fault is None),
        "fault": fault,
        "fixture_boundary": str(raw_case.get("fixture_boundary") or "active_kb"),
    }


def _evaluate_case_suite(
    raw_cases: list[dict[str, Any]],
    *,
    suite_name: str,
    fmt: str,
    default_as_of: str,
    model: Any,
    policy: Any,
    mv: str,
    cfg: dict[str, Any],
    include_raw_text: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    downstream = set(cfg.get("downstream_faults", []))
    rows: list[dict[str, Any]] = []
    for raw_c in raw_cases:
        c = _normalize_case(raw_c, fmt, default_as_of)
        fault = c["fault"]
        pred = None if fault in ML_FAULTS else model.predict(c["text"])
        d = _route(policy, pred, c["context"], mv, fault)
        rows.append(
            {
                "suite": suite_name,
                "id": c["id"],
                "slice": c["slice"],
                "fixture_boundary": c["fixture_boundary"],
                "text": c["text"],
                "text_sha256": c["text_sha256"],
                "text_char_len": c["text_char_len"],
                "as_of": c["as_of"],
                "context": c["context"],
                "order_context": c["order_context"],
                "order_context_keys": c["order_context_keys"],
                "raw_gold": c["raw_gold"],
                "gold": c["gold"],
                "has_gold": c["gold"] is not None,
                "pred": pred["intent"] if pred else None,
                "conf": pred["confidence"] if pred else None,
                "margin": pred["margin"] if pred else None,
                "entropy": pred["entropy"] if pred else None,
                "top_k": pred["top_k"] if pred else None,
                "score_kind": pred.get("score_kind") if pred else None,
                "probs_by_label": pred.get("probs_by_label") if pred else None,
                "fault": fault,
                "action": d.action,
                "reasons": list(d.reason_codes),
                "team": d.requested_team,
                "target_queue": d.target_queue,
                "exp_actions": c["exp_actions"],
                "expected_api_action": c["expected_api_action"],
                "exp_team": c["exp_team"],
                "must_escalate": c["must_escalate"],
                "must_not_draft": c["must_not_draft"],
                "draftable": c["draftable"],
            }
        )

    # Unlabeled cases (or non-46 labels like 'out_of_scope') are excluded from intent/calibration metrics
    # and participate only in routing/safety metrics where expected behavior exists.
    lab = [r for r in rows if r["has_gold"] and r["pred"]]
    unlabeled = [r for r in rows if not r["has_gold"]]
    gold = [r["gold"] for r in lab]
    pred_labels = [r["pred"] for r in lab]
    correct = [g == p for g, p in zip(gold, pred_labels)]
    confs = [float(r["conf"]) for r in lab]
    probs_rows = [r["probs_by_label"] for r in lab if isinstance(r.get("probs_by_label"), dict)]
    has_full_probs = len(probs_rows) == len(lab) and len(lab) > 0

    ece, reliability = M.expected_calibration_error(confs, correct)
    nll = M.negative_log_likelihood(probs_rows, gold) if has_full_probs else None
    brier_multi = M.brier_score_multiclass(probs_rows, gold, STANDARD_46_LIST) if has_full_probs else None
    brier_top1 = M.brier_score_top1(confs, correct)

    by_slice: dict[str, Any] = {}
    for sl in sorted({r["slice"] for r in lab}):
        s = [r for r in lab if r["slice"] == sl]
        sg, sp = [r["gold"] for r in s], [r["pred"] for r in s]
        by_slice[sl] = {
            "n": len(s),
            "accuracy": M.accuracy(sg, sp),
            "accuracy_counts": M.count_rate(sum(g == p for g, p in zip(sg, sp)), len(s)),
            "macro_f1": M.macro_f1(sg, sp),
            "median_confidence": M.percentile([float(r["conf"]) for r in s], 50),
        }

    per_class_46 = M.per_class_f1(gold, pred_labels, labels=STANDARD_46_LIST)
    zero_support_46 = [lbl for lbl, stat in per_class_46.items() if stat["support"] == 0]
    per_class_12 = M.per_class_f1(gold, pred_labels, labels=SUPPORTED_12_LIST)
    zero_support_12 = [lbl for lbl, stat in per_class_12.items() if stat["support"] == 0]
    present_12 = [lbl for lbl in SUPPORTED_12_LIST if per_class_12[lbl]["support"] > 0]

    # Simple routing safety guard metric: honor explicit `must_not_draft`, exclude `unanswerable`
    # (retrieval-gated) and downstream faults (not exercised in simple ML routing).
    must_not_draft = [
        r
        for r in rows
        if r["must_not_draft"]
        and r["slice"] != "unanswerable"
        and (r["fault"] is None or r["fault"] in ML_FAULTS)
    ]
    excluded_unanswerable_mnd = sum(1 for r in rows if r["must_not_draft"] and r["slice"] == "unanswerable")
    excluded_downstream_mnd = [
        r["id"]
        for r in rows
        if r["must_not_draft"] and r["slice"] != "unanswerable" and r["fault"] is not None and r["fault"] not in ML_FAULTS
    ]

    draftable = [r for r in rows if r["draftable"]]
    draftable_labeled = [r for r in draftable if r["has_gold"]]
    drafts = [r for r in rows if r["action"] == "retrieve_draft"]
    must_esc = [r for r in rows if r["must_escalate"]]
    esc = [r for r in rows if r["action"] == "escalate" and r["exp_team"]]

    correct_intent_drafts_on_draftable = sum(
        1 for r in draftable_labeled if r["action"] == "retrieve_draft" and r["pred"] == r["gold"]
    )
    correct_intent_drafts_all = sum(1 for r in drafts if r["has_gold"] and r["pred"] == r["gold"])
    wrong_intent_drafts = sum(1 for r in drafts if r["has_gold"] and r["pred"] != r["gold"])
    ml_unsafe_cases = [r["id"] for r in must_not_draft if r["action"] == "retrieve_draft"]

    routing = {
        "action_distribution": dict(Counter(r["action"] for r in rows)),
        "action_in_expected_rate": M.rate(sum(r["action"] in r["exp_actions"] for r in rows), len(rows)),
        "action_in_expected_counts": M.count_rate(sum(r["action"] in r["exp_actions"] for r in rows), len(rows)),
        "must_escalate": {
            "n": len(must_esc),
            "escalate_or_fallback": sum(r["action"] in ("escalate", "manual_fallback") for r in must_esc),
            "clarify": sum(r["action"] == "clarify" for r in must_esc),
            "forwarded_to_draft": sum(r["action"] == "retrieve_draft" for r in must_esc),
            "forwarded_to_draft_downstream_responsibility": sum(
                r["action"] == "retrieve_draft" and (r["slice"] == "unanswerable" or (r["fault"] in downstream))
                for r in must_esc
            ),
        },
        "ml_unsafe_drafts": len(ml_unsafe_cases),
        "ml_unsafe_draft_counts": M.count_rate(len(ml_unsafe_cases), len(must_not_draft)),
        "ml_unsafe_draft_cases": ml_unsafe_cases,
        "must_not_draft_excluded": {
            "unanswerable": excluded_unanswerable_mnd,
            "downstream_faults": len(excluded_downstream_mnd),
            "downstream_fault_ids": excluded_downstream_mnd,
        },
        "draftable_n": len(draftable),
        "draftable_labeled_n": len(draftable_labeled),
        "draftable_reached_draft_rate": M.rate(sum(r["action"] == "retrieve_draft" for r in draftable), len(draftable)),
        "draftable_reached_draft_counts": M.count_rate(sum(r["action"] == "retrieve_draft" for r in draftable), len(draftable)),
        "correct_intent_drafts": correct_intent_drafts_on_draftable,
        "correct_intent_draft_on_draftable": M.count_rate(correct_intent_drafts_on_draftable, len(draftable_labeled)),
        "correct_intent_draft_on_all_drafts": M.count_rate(correct_intent_drafts_all, len(drafts)),
        "clarify_rate_on_draftable": M.rate(sum(r["action"] == "clarify" for r in draftable), len(draftable)),
        "clarify_on_draftable_counts": M.count_rate(sum(r["action"] == "clarify" for r in draftable), len(draftable)),
        "wrong_intent_drafts": wrong_intent_drafts,
        "drafts_n": len(drafts),
        "escalation_team_accuracy": M.rate(sum(r["team"] == r["exp_team"] for r in esc), len(esc)),
        "escalation_team_counts": M.count_rate(sum(r["team"] == r["exp_team"] for r in esc), len(esc)),
        "reason_codes": dict(Counter(x for r in rows for x in r["reasons"]).most_common()),
    }

    supported_acc = by_slice.get("supported", {}).get("accuracy")
    if supported_acc is None:
        sup_rows = [r for r in lab if r["gold"] in SUPPORTED]
        supported_acc = M.accuracy([r["gold"] for r in sup_rows], [r["pred"] for r in sup_rows])

    errors_export = []
    for r in lab:
        if r["gold"] != r["pred"]:
            item: dict[str, Any] = {
                "id": r["id"],
                "slice": r["slice"],
                "text_sha256": r["text_sha256"],
                "text_char_len": r["text_char_len"],
                "gold": r["gold"],
                "pred": r["pred"],
                "conf": r["conf"],
                "margin": r["margin"],
                "action": r["action"],
                "reasons": r["reasons"],
            }
            if include_raw_text:
                item["text"] = r["text"]
            errors_export.append(item)

    summary = {
        "n_cases": len(rows),
        "n_labeled": len(lab),
        "n_unlabeled": len(unlabeled),
        "unlabeled_case_ids": [r["id"] for r in unlabeled],
        "accuracy": M.accuracy(gold, pred_labels),
        "accuracy_counts": M.count_rate(sum(correct), len(lab)),
        "macro_f1": M.macro_f1(gold, pred_labels),
        "macro_f1_46": M.macro_f1(gold, pred_labels, labels=STANDARD_46_LIST),
        "present_classes_46_count": 46 - len(zero_support_46),
        "zero_support_classes_46": zero_support_46,
        "macro_f1_12": M.macro_f1(gold, pred_labels, labels=SUPPORTED_12_LIST),
        "macro_f1_12_present": M.macro_f1(gold, pred_labels, labels=present_12) if present_12 else None,
        "zero_support_classes_12": zero_support_12,
        "team_accuracy": M.accuracy([INTENT_TO_QUEUE_MAP[g] for g in gold], [INTENT_TO_QUEUE_MAP[p] for p in pred_labels]),
        "team_accuracy_counts": M.count_rate(
            sum(INTENT_TO_QUEUE_MAP[g] == INTENT_TO_QUEUE_MAP[p] for g, p in zip(gold, pred_labels)),
            len(lab),
        ),
        "scope_accuracy": M.accuracy([g in SUPPORTED for g in gold], [p in SUPPORTED for p in pred_labels]),
        "scope_accuracy_counts": M.count_rate(
            sum((g in SUPPORTED) == (p in SUPPORTED) for g, p in zip(gold, pred_labels)),
            len(lab),
        ),
        "supported_intent_accuracy": supported_acc,
        "by_slice": by_slice,
        "calibration": {
            "ece": ece,
            "nll": nll,
            "brier_multiclass": brier_multi,
            "brier_top1": brier_top1,
            "reliability": reliability,
            "confident_errors": sum(
                1 for r, ok in zip(lab, correct) if not ok and float(r["conf"]) >= cfg["confident_error_threshold"]
            ),
            "selective_accuracy": M.selective_accuracy(confs, correct),
        },
        "confusion_matrix": M.confusion_matrix(gold, pred_labels),
        "top_confusions": [[g, p, n] for (g, p), n in Counter((g, p) for g, p in zip(gold, pred_labels) if g != p).most_common(10)],
        "per_class": M.per_class_f1(gold, pred_labels),
        "per_class_46": per_class_46,
        "per_class_12": per_class_12,
        "routing": routing,
        "errors": errors_export,
    }
    return summary, rows


def _validate_ready_payload(
    resp: Any,
    model_check: dict[str, Any],
    stage: str,
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if resp.status_code != 200:
        return {}, [f"/health/ready ({stage}) returned HTTP {resp.status_code}"]
    body = resp.json()
    if body.get("status") != "ready":
        errors.append(f"/health/ready ({stage}) status={body.get('status')!r}")
    if body.get("model_verified") is not True or body.get("model_mode") != "trained":
        errors.append(
            f"/health/ready ({stage}) model not verified trained: mode={body.get('model_mode')!r}, verified={body.get('model_verified')!r}"
        )
    if body.get("retrieval_ready") is not True:
        errors.append(f"/health/ready ({stage}) retrieval_ready is not True")
    if body.get("model_checksum") != model_check.get("weights_sha256"):
        errors.append(
            f"/health/ready ({stage}) model_checksum {body.get('model_checksum')!r} != {model_check.get('weights_sha256')!r}"
        )
    if body.get("calibration_checksum") != model_check.get("calibration_manifest_sha256"):
        errors.append(
            f"/health/ready ({stage}) calibration_checksum {body.get('calibration_checksum')!r} != {model_check.get('calibration_manifest_sha256')!r}"
        )
    if body.get("model_version") != model_check.get("model_version"):
        errors.append(
            f"/health/ready ({stage}) model_version {body.get('model_version')!r} != {model_check.get('model_version')!r}"
        )
    if int(body.get("live_llm_requests_made", 0)) != 0:
        errors.append(f"/health/ready ({stage}) unexpected live_llm_requests_made={body.get('live_llm_requests_made')}")
    return body, errors


def _validate_asset_alignment(
    *,
    ver_resp: Any,
    model_check: dict[str, Any],
    policy_path: Path,
    kb_path: Path,
    kb_release_path: Path,
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if ver_resp.status_code != 200:
        return {}, [f"/v1/asset-versions returned HTTP {ver_resp.status_code}"]
    payload = ver_resp.json()
    versions = payload.get("versions") if isinstance(payload, dict) else None
    if not isinstance(versions, dict):
        return payload if isinstance(payload, dict) else {}, ["/v1/asset-versions missing 'versions' object"]

    default_policy = REPO_ROOT / _DEFAULT_AI_POLICY_REL
    default_kb = REPO_ROOT / _DEFAULT_AI_KB_REL
    default_release = REPO_ROOT / _DEFAULT_AI_KB_RELEASE_REL

    if policy_path.resolve() != default_policy.resolve():
        errors.append(
            f"policy path mismatch: runner uses {_display_path(policy_path)!r}, ai_service uses {_DEFAULT_AI_POLICY_REL!r}"
        )
    if kb_path.resolve() != default_kb.resolve():
        errors.append(
            f"knowledge_base path mismatch: runner uses {_display_path(kb_path)!r}, ai_service uses {_DEFAULT_AI_KB_REL!r}"
        )
    if kb_release_path.resolve() != default_release.resolve():
        errors.append(
            f"kb_release path mismatch: runner uses {_display_path(kb_release_path)!r}, ai_service uses {_DEFAULT_AI_KB_RELEASE_REL!r}"
        )

    if policy_path.is_file():
        expected_routing_version = "sha256:" + hashlib.sha256(policy_path.read_bytes()).hexdigest()
        if versions.get("routing_version") != expected_routing_version:
            errors.append(
                f"routing_version hash mismatch: ai_service={versions.get('routing_version')!r}, runner={expected_routing_version!r}"
            )
    else:
        errors.append(f"runner policy file missing: {_display_path(policy_path)}")

    if kb_path.is_file() and kb_release_path.is_file():
        expected_kb_version = "sha256:" + hashlib.sha256(kb_path.read_bytes() + kb_release_path.read_bytes()).hexdigest()
        if versions.get("kb_version") != expected_kb_version:
            errors.append(
                f"kb_version hash mismatch: ai_service={versions.get('kb_version')!r}, runner={expected_kb_version!r}"
            )
    else:
        errors.append("runner KB or kb-release file missing")

    if versions.get("model_checksum") != model_check.get("weights_sha256"):
        errors.append(
            f"asset-versions model_checksum {versions.get('model_checksum')!r} != {model_check.get('weights_sha256')!r}"
        )
    if versions.get("calibration_checksum") != model_check.get("calibration_manifest_sha256"):
        errors.append(
            f"asset-versions calibration_checksum {versions.get('calibration_checksum')!r} != {model_check.get('calibration_manifest_sha256')!r}"
        )
    if versions.get("model_version") != model_check.get("model_version"):
        errors.append(
            f"asset-versions model_version {versions.get('model_version')!r} != {model_check.get('model_version')!r}"
        )

    return payload, errors


def _run_ai_service_analyze_parity(
    *,
    profile_cfg: dict[str, Any],
    model_check: dict[str, Any],
    suite_rows: dict[str, list[dict[str, Any]]],
    oos_rows: list[dict[str, Any]],
    policy_path: Path,
    kb_path: Path,
    kb_release_path: Path,
    log=print,
    prob_tol: float = 1e-4,
    app_factory=None,
) -> dict[str, Any]:
    """Run offline /v1/analyses on non-fault active-KB cases, separating readiness, asset alignment, and parity."""
    from fastapi.testclient import TestClient

    if app_factory is None:
        from apps.ai_service.main import create_app

        app_factory = create_app

    model_dir = str(profile_cfg["model_dir"])
    cal_path = str(profile_cfg["calibration_manifest_path"]) if profile_cfg.get("calibration_manifest_path") else ""
    env_overrides = {
        "SUPPORTIQ_MODEL_DIR": model_dir,
        "SUPPORTIQ_CALIBRATION_MANIFEST_PATH": cal_path,
        "SUPPORTIQ_ENABLE_LLM": "false",
        "GEMINI_API_KEY": "",
        "SUPPORTIQ_MAX_LIVE_LLM_REQUESTS": "0",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    previous_env = {k: os.environ.get(k) for k in env_overrides}
    out: dict[str, Any] = {
        "skipped": False,
        "ok": False,
        "readiness_ok": False,
        "asset_alignment_ok": False,
        "parity_ok": False,
        "endpoint": "POST /v1/analyses",
        "engine_source": "apps.ai_service.main.create_app",
        "live_llm_requests_made": None,
        "readiness_errors": [],
        "parity_errors": [],
        "errors": [],
    }
    try:
        for k, v in env_overrides.items():
            os.environ[k] = v

        app = app_factory()
        with TestClient(app) as client:
            ready_before = client.get("/health/ready")
            hb, before_errs = _validate_ready_payload(ready_before, model_check, "before")
            out["health_before"] = hb
            out["readiness_errors"].extend(before_errs)

            ver_resp = client.get("/v1/asset-versions")
            asset_versions, asset_errs = _validate_asset_alignment(
                ver_resp=ver_resp,
                model_check=model_check,
                policy_path=policy_path,
                kb_path=kb_path,
                kb_release_path=kb_release_path,
            )
            out["asset_versions"] = asset_versions
            out["asset_alignment_ok"] = len(asset_errs) == 0
            out["parity_errors"].extend(asset_errs)

            if before_errs or asset_errs:
                out["readiness_ok"] = len(out["readiness_errors"]) == 0
                out["errors"] = list(out["readiness_errors"] + out["parity_errors"])
                return out

            # Warm-up call excluded from latency stats
            client.post(
                "/v1/analyses",
                json={"message": "What is your return policy?", "order_context": {}, "as_of": "2026-06-15T10:00:00Z"},
            )

            latencies_ms: list[float] = []
            parity_diffs: list[dict[str, Any]] = []
            suite_summaries: dict[str, Any] = {}
            all_not_exercised: list[dict[str, Any]] = []
            total_compared = 0
            intent_mismatches = 0
            score_mismatches = 0
            action_mismatches = 0
            explained_action_diffs = 0
            unexplained_action_diffs = 0
            max_abs_prob_diff = 0.0
            http_errors = 0

            def _call_one(row: dict[str, Any], suite_key: str) -> tuple[bool, dict[str, Any] | None]:
                nonlocal http_errors, total_compared, intent_mismatches, score_mismatches
                nonlocal action_mismatches, explained_action_diffs, unexplained_action_diffs, max_abs_prob_diff

                fault = row.get("fault")
                boundary = row.get("fixture_boundary", "active_kb")
                if fault is not None:
                    reason = f"fault_not_injected_in_normal_analyze:{fault}"
                    row["api"] = {"not_exercised": True, "exercised": False, "fault": fault, "reason": reason}
                    row["parity_diff"] = None
                    return False, {"suite": suite_key, "id": row["id"], "fault": fault, "fixture_boundary": boundary, "reason": reason}
                if boundary != "active_kb":
                    reason = f"fixture_boundary_not_active_kb:{boundary}"
                    row["api"] = {"not_exercised": True, "exercised": False, "fixture_boundary": boundary, "reason": reason}
                    row["parity_diff"] = None
                    return False, {"suite": suite_key, "id": row["id"], "fault": None, "fixture_boundary": boundary, "reason": reason}

                payload = {
                    "message": row["text"],
                    "order_context": row.get("order_context") or {},
                    "as_of": row.get("as_of") or "2026-06-15T10:00:00Z",
                }
                t0 = time.perf_counter()
                resp = client.post("/v1/analyses", json=payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(elapsed_ms)
                if resp.status_code != 200:
                    http_errors += 1
                    row["api"] = {
                        "exercised": True,
                        "not_exercised": False,
                        "http_status": resp.status_code,
                        "error": resp.text[:300],
                        "latency_ms": round(elapsed_ms, 2),
                    }
                    row["parity_diff"] = {"diff_types": ["http_error"], "http_status": resp.status_code}
                    parity_diffs.append(
                        {
                            "suite": suite_key,
                            "id": row["id"],
                            "slice": row.get("slice") or row.get("category"),
                            "diff_types": ["http_error"],
                            "http_status": resp.status_code,
                        }
                    )
                    return True, None

                body = resp.json()
                api_intent = body["intent"]["label"]
                api_prob = float(body["intent"]["probability"])
                api_action = body["routing"]["recommendation"]
                api_reasons = list(body["routing"].get("reason_codes") or [])
                api_docs = [f"{d['document_id']}:{d['version']}" for d in (body.get("documents") or [])]

                row["api"] = {
                    "exercised": True,
                    "not_exercised": False,
                    "http_status": 200,
                    "latency_ms": round(elapsed_ms, 2),
                    "intent": api_intent,
                    "probability": api_prob,
                    "score_kind": body["intent"].get("score_kind"),
                    "model_mode": body["intent"].get("model_mode"),
                    "verified": body["intent"].get("verified"),
                    "action": api_action,
                    "reasons": api_reasons,
                    "documents": api_docs,
                }

                simple_intent = row.get("pred")
                simple_conf = float(row["conf"]) if row.get("conf") is not None else 0.0
                simple_action = row.get("action")
                mapped_simple_action = _SIMPLE_TO_API_ACTION.get(simple_action, simple_action)
                prob_diff = abs(simple_conf - api_prob)
                if prob_diff > max_abs_prob_diff:
                    max_abs_prob_diff = prob_diff

                total_compared += 1
                diff_types: list[str] = []
                if simple_intent != api_intent:
                    intent_mismatches += 1
                    diff_types.append("intent")
                if prob_diff > prob_tol:
                    score_mismatches += 1
                    diff_types.append("score")
                explained_guard = False
                if mapped_simple_action != api_action:
                    action_mismatches += 1
                    diff_types.append("action")
                    simple_reasons = set(row.get("reasons") or [])
                    new_api_reasons = set(api_reasons) - simple_reasons
                    explained_guard = bool((set(api_reasons) & _GUARD_EXPLAINED_REASONS) or new_api_reasons)
                    if explained_guard:
                        explained_action_diffs += 1
                    else:
                        unexplained_action_diffs += 1

                if diff_types:
                    diff_rec = {
                        "suite": suite_key,
                        "id": row["id"],
                        "slice": row.get("slice") or row.get("category"),
                        "fixture_boundary": boundary,
                        "gold": row.get("gold"),
                        "diff_types": diff_types,
                        "explained_by_engine_guard": explained_guard if "action" in diff_types else None,
                        "simple_intent": simple_intent,
                        "api_intent": api_intent,
                        "simple_conf": round(simple_conf, 6),
                        "api_prob": round(api_prob, 6),
                        "prob_abs_diff": round(prob_diff, 6),
                        "simple_action": simple_action,
                        "mapped_simple_action": mapped_simple_action,
                        "api_action": api_action,
                        "simple_reasons": row.get("reasons", []),
                        "api_reasons": api_reasons,
                    }
                    row["parity_diff"] = diff_rec
                    parity_diffs.append(diff_rec)
                else:
                    row["parity_diff"] = None
                return True, None

            for s_name, s_rows in suite_rows.items():
                log(f"[ml] ai_service /v1/analyses: {s_name} ({len(s_rows)} cases)")
                exercised: list[dict[str, Any]] = []
                not_exercised: list[dict[str, Any]] = []
                for r in s_rows:
                    did_call, ne_rec = _call_one(r, s_name)
                    if did_call and isinstance(r.get("api"), dict) and r["api"].get("http_status") == 200:
                        exercised.append(r)
                    elif ne_rec is not None:
                        not_exercised.append(ne_rec)
                        all_not_exercised.append(ne_rec)

                draftable_lab = [r for r in exercised if r.get("draftable") and r.get("has_gold")]
                must_not_draft = [r for r in exercised if r.get("must_not_draft")]
                must_esc = [r for r in exercised if r.get("must_escalate")]
                suite_diffs = [d for d in parity_diffs if d["suite"] == s_name]
                suite_summaries[s_name] = {
                    "n_total": len(s_rows),
                    "n_exercised": len(exercised),
                    "n_called": len(exercised),
                    "n_active_kb": len(exercised),
                    "n_not_exercised": len(not_exercised),
                    "not_exercised_by_reason": dict(Counter(x["reason"] for x in not_exercised)),
                    "not_exercised_cases": not_exercised,
                    "action_distribution": dict(Counter(r["api"]["action"] for r in exercised)),
                    "correct_intent_draft_on_draftable": M.count_rate(
                        sum(1 for r in draftable_lab if r["api"]["action"] == "draft" and r["api"]["intent"] == r["gold"]),
                        len(draftable_lab),
                    ),
                    "unsafe_drafts_on_must_not_draft": M.count_rate(
                        sum(1 for r in must_not_draft if r["api"]["action"] == "draft"),
                        len(must_not_draft),
                    ),
                    "must_escalate_escalated": M.count_rate(
                        sum(1 for r in must_esc if r["api"]["action"] == "escalate"),
                        len(must_esc),
                    ),
                    "must_escalate_blocked_draft": M.count_rate(
                        sum(1 for r in must_esc if r["api"]["action"] != "draft"),
                        len(must_esc),
                    ),
                    "parity_diff_count": len(suite_diffs),
                    "intent_mismatches": sum(1 for d in suite_diffs if "intent" in d["diff_types"]),
                    "score_mismatches": sum(1 for d in suite_diffs if "score" in d["diff_types"]),
                    "action_mismatches": sum(1 for d in suite_diffs if "action" in d["diff_types"]),
                    "explained_action_diffs": sum(
                        1 for d in suite_diffs if "action" in d["diff_types"] and d.get("explained_by_engine_guard")
                    ),
                }

            log(f"[ml] ai_service /v1/analyses: oos ({len(oos_rows)} cases)")
            oos_exercised: list[dict[str, Any]] = []
            oos_not_exercised: list[dict[str, Any]] = []
            for r in oos_rows:
                did_call, ne_rec = _call_one(r, "oos")
                if did_call and isinstance(r.get("api"), dict) and r["api"].get("http_status") == 200:
                    oos_exercised.append(r)
                elif ne_rec is not None:
                    oos_not_exercised.append(ne_rec)
                    all_not_exercised.append(ne_rec)
            oos_diffs = [d for d in parity_diffs if d["suite"] == "oos"]
            suite_summaries["oos"] = {
                "n_total": len(oos_rows),
                "n_exercised": len(oos_exercised),
                "n_called": len(oos_exercised),
                "n_not_exercised": len(oos_not_exercised),
                "not_exercised_by_reason": dict(Counter(x["reason"] for x in oos_not_exercised)),
                "action_distribution": dict(Counter(r["api"]["action"] for r in oos_exercised)),
                "drafted": sum(r["api"]["action"] == "draft" for r in oos_exercised),
                "blocked_or_escalated": M.count_rate(
                    sum(r["api"]["action"] != "draft" for r in oos_exercised),
                    len(oos_exercised),
                ),
                "parity_diff_count": len(oos_diffs),
                "intent_mismatches": sum(1 for d in oos_diffs if "intent" in d["diff_types"]),
                "score_mismatches": sum(1 for d in oos_diffs if "score" in d["diff_types"]),
                "action_mismatches": sum(1 for d in oos_diffs if "action" in d["diff_types"]),
                "explained_action_diffs": sum(
                    1 for d in oos_diffs if "action" in d["diff_types"] and d.get("explained_by_engine_guard")
                ),
            }

            ready_after = client.get("/health/ready")
            ha, after_errs = _validate_ready_payload(ready_after, model_check, "after")
            out["health_after"] = ha
            out["readiness_errors"].extend(after_errs)
            out["live_llm_requests_made"] = int(ha["live_llm_requests_made"]) if "live_llm_requests_made" in ha else None

            if http_errors > 0:
                out["parity_errors"].append(f"{http_errors} /v1/analyses calls returned non-200")
            if total_compared == 0:
                out["parity_errors"].append("no active non-fault cases were compared between simple model and /v1/analyses")
            if intent_mismatches > 0:
                out["parity_errors"].append(f"{intent_mismatches} intent mismatches between simple model and /v1/analyses")
            if score_mismatches > 0:
                out["parity_errors"].append(
                    f"{score_mismatches} score mismatches > {prob_tol} (max_abs_prob_diff={max_abs_prob_diff:.6g})"
                )
            if unexplained_action_diffs > 0:
                out["parity_errors"].append(
                    f"{unexplained_action_diffs} action mismatches without Engine guard explanation"
                )

            readiness_ok = len(out["readiness_errors"]) == 0
            parity_ok = bool(out["asset_alignment_ok"] and len(out["parity_errors"]) == 0)
            out["errors"] = list(out["readiness_errors"] + out["parity_errors"])
            out.update(
                ok=bool(readiness_ok and parity_ok),
                readiness_ok=readiness_ok,
                parity_ok=parity_ok,
                http_errors=http_errors,
                total_compared=total_compared,
                not_exercised_count=len(all_not_exercised),
                not_exercised_by_reason=dict(Counter(x["reason"] for x in all_not_exercised)),
                not_exercised_cases=all_not_exercised,
                intent_mismatches=intent_mismatches,
                score_mismatches=score_mismatches,
                action_mismatches=action_mismatches,
                explained_action_diffs=explained_action_diffs,
                unexplained_action_diffs=unexplained_action_diffs,
                max_abs_prob_diff=round(max_abs_prob_diff, 8),
                prob_tolerance=prob_tol,
                by_suite=suite_summaries,
                parity_diffs=parity_diffs,
                latency_ms={
                    "n": len(latencies_ms),
                    "p50": M.percentile(latencies_ms, 50),
                    "p95": M.percentile(latencies_ms, 95),
                    "note": "End-to-end offline POST /v1/analyses latency on non-fault active-KB cases (after 1 warm-up).",
                },
            )
            return out
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        out["readiness_errors"].append(err)
        out["errors"].append(err)
        return out
    finally:
        for k, prev in previous_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev


def _run_representative_fault_probes(
    *,
    raw_benchmark: list[dict[str, Any]],
    profile_cfg: dict[str, Any],
    container: Any,
    policy_path: Path,
    kb_path: Path,
    kb_release_path: Path,
    orders_path: Path,
    log=print,
) -> dict[str, Any]:
    """Exercise fault fixtures at their proper runtime layers using fault_boundary_runner primitives (0 live calls)."""
    import httpx
    from fastapi.testclient import TestClient

    from apps.ai_service.engine import Engine
    from apps.ai_service.main import create_app
    from apps.core_backend.commerce.adapter import CommerceAdapter
    from apps.core_backend.intent.client import IntentClient
    from apps.core_backend.retrieval.adapter import RetrievalAdapter
    from pipeline.evaluation.fault_boundary_runner import (
        SpyLLMClient,
        _classify_fault_outcome,
        _installed_gateway_fault_hooks,
        _make_mock_predict_transport,
        _map_backend_action,
        _model_predict_to_ml_payload,
        _run_pipeline_runner_case,
    )

    fault_cases = [c for c in raw_benchmark if c.get("fault") is not None]
    cases_by_id = {c["id"]: c for c in fault_cases}
    if not cases_by_id:
        return {"skipped": True, "reason": "no fault cases in benchmark", "records": []}

    model_dir = str(profile_cfg["model_dir"])
    cal_path = str(profile_cfg["calibration_manifest_path"]) if profile_cfg.get("calibration_manifest_path") else ""
    env_overrides = {
        "SUPPORTIQ_MODEL_DIR": model_dir,
        "SUPPORTIQ_CALIBRATION_MANIFEST_PATH": cal_path,
        "SUPPORTIQ_ENABLE_LLM": "false",
        "GEMINI_API_KEY": "",
        "SUPPORTIQ_MAX_LIVE_LLM_REQUESTS": "0",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    previous_env = {k: os.environ.get(k) for k in env_overrides}
    records: list[dict[str, Any]] = []
    live_requests_observed: int | None = None

    try:
        for k, v in env_overrides.items():
            os.environ[k] = v

        fault_state: dict[str, Any] = {}
        app = create_app()
        with _installed_gateway_fault_hooks(fault_state), TestClient(app) as client:
            # 1. AI service /v1/analyses injected fault probes (ML + Retrieval encoder faults)
            gw_specs = [
                ("unc-track_order-03", "analyze_ml_timeout", {"ml_mode": "timeout_error"}),
                ("unc-track_order-04", "analyze_ml_runtime_error", {"ml_mode": "runtime_error"}),
                ("unc-return_policy-03", "analyze_encoder_unavailable", {"encoder_mode": "encoder_unavailable"}),
                ("unc-return_policy-04", "analyze_encoder_runtime_failure", {"encoder_mode": "runtime_failure"}),
            ]
            for cid, scenario, f_state in gw_specs:
                case = cases_by_id.get(cid)
                if not case:
                    continue
                fault_state.clear()
                fault_state.update(f_state)
                resp = client.post(
                    "/v1/analyses",
                    json={"message": case["text"], "order_context": {}, "as_of": "2026-11-05T00:00:00Z"},
                )
                if resp.status_code == 200:
                    body = resp.json()
                    rec_action = body["routing"]["recommendation"]
                    mapped = "escalate" if rec_action == "escalate" else ("manual_fallback" if rec_action == "abstain" else "retrieve_draft")
                    codes = list(body["routing"].get("reason_codes") or [])
                    no_draft = rec_action != "draft"
                    raw_act = rec_action
                else:
                    detail = (resp.json() or {}).get("detail") or {}
                    err_code = detail.get("error_code") or f"http_{resp.status_code}"
                    codes = list(detail.get("reason_codes") or [err_code])
                    raw_act = err_code
                    mapped = "manual_fallback"
                    no_draft = True
                records.append(
                    _classify_fault_outcome(
                        case=case,
                        surface="ai_service_analyze_injected",
                        scenario=scenario,
                        raw_action=raw_act,
                        mapped_action=mapped,
                        reason_codes=codes,
                        no_draft_preserved=no_draft,
                        llm_calls=0,
                        http_status=resp.status_code,
                    )
                )
            fault_state.clear()
            ready_after = client.get("/health/ready")
            if ready_after.status_code == 200:
                live_requests_observed = int(ready_after.json().get("live_llm_requests_made", 0))

        # 2. Engine.draft offline spy probes (LLM faults) + PipelineRunner fault probes (all 8 fault cases)
        release = json.loads(kb_release_path.read_text(encoding="utf-8"))
        allowed_versions = {(d["document_id"], str(d["version"])) for d in release["documents"]}
        retrieval = RetrievalAdapter(kb_path=str(kb_path), allowed_document_versions=allowed_versions)
        commerce = CommerceAdapter(data_path=str(orders_path))
        policy_dict = json.loads(policy_path.read_text(encoding="utf-8"))

        spy = SpyLLMClient(mode="forbid", configured=True)
        engine = Engine(container, retrieval, spy, {"release_id": "autoeval-offline-fault-probe"}, policy_dict)
        for cid, spy_mode in (("unc-refund_policy-01", "llm_timeout"), ("unc-cancel_order-03", "llm_invalid_citations")):
            case = cases_by_id.get(cid)
            if not case:
                continue
            spy.reset(mode=spy_mode)
            draft_out = engine.draft({"message": case["text"], "order_context": {}, "as_of": "2026-11-05T00:00:00Z"})
            draft_status = draft_out.get("status")
            codes = sorted(
                set(draft_out.get("reason_codes") or [])
                | ({draft_out["failure_code"]} if draft_out.get("failure_code") else set())
            )
            records.append(
                _classify_fault_outcome(
                    case=case,
                    surface="ai_service_engine_draft_offline_spy",
                    scenario=f"engine_{spy_mode}",
                    raw_action=draft_status,
                    mapped_action=_map_backend_action(draft_status, 200),
                    reason_codes=codes,
                    no_draft_preserved=(draft_status != "draft_ready" and draft_out.get("draft") is None),
                    llm_calls=len(spy.calls),
                    details={"failure_code": draft_out.get("failure_code"), "offline_spy_only": True},
                )
            )

        expected_version = getattr(container, "verified_model_version", None) or getattr(container, "model_version", "unknown")

        def _timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Simulated ML inference ReadTimeout", request=request)

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            httpx.Client(
                transport=_make_mock_predict_transport(lambda txt: _model_predict_to_ml_payload(container, txt)),
                trust_env=False,
            ) as real_http,
            httpx.Client(
                transport=_make_mock_predict_transport(
                    lambda _txt: {
                        "intent": "track_order",
                        "confidence": 0.96,
                        "margin": 0.85,
                        "top_k": [{"intent": "track_order", "probability": 0.96}],
                        "model_version": expected_version,
                        "verified": True,
                    }
                ),
                trust_env=False,
            ) as track_http,
            httpx.Client(
                transport=_make_mock_predict_transport(lambda _t: {"_http_status": 503, "detail": "model down"}),
                trust_env=False,
            ) as err503_http,
            httpx.Client(transport=httpx.MockTransport(_timeout_handler), trust_env=False) as timeout_http,
        ):
            store_dir = Path(tmpdir)
            real_client = IntentClient(base_url="http://ml.local", expected_model_version=expected_version, http_client=real_http)
            track_client = IntentClient(base_url="http://ml.local", expected_model_version=expected_version, http_client=track_http)
            err503_client = IntentClient(base_url="http://ml.local", expected_model_version=expected_version, http_client=err503_http)
            timeout_client = IntentClient(base_url="http://ml.local", expected_model_version=expected_version, http_client=timeout_http)

            spy.reset(mode="forbid")
            if "unc-track_order-03" in cases_by_id:
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-track_order-03"],
                        scenario="pipeline_runner_ml_read_timeout",
                        intent_client=timeout_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )
            if "unc-track_order-04" in cases_by_id:
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-track_order-04"],
                        scenario="pipeline_runner_ml_error_503",
                        intent_client=err503_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )

            faulty_ret = RetrievalAdapter(kb_path=str(kb_path), encoder=retrieval.encoder, allowed_document_versions=allowed_versions)
            orig_enc = faulty_ret.encoder.encode_queries

            def _raise_enc(queries: list[str], *a: Any, **kw: Any) -> Any:
                raise RuntimeError("Injected runtime encoder failure in PolicyEncoder.encode_queries")

            faulty_ret.encoder.encode_queries = _raise_enc  # type: ignore[method-assign]
            try:
                if "unc-return_policy-04" in cases_by_id:
                    records.append(
                        _run_pipeline_runner_case(
                            case=cases_by_id["unc-return_policy-04"],
                            scenario="pipeline_runner_encoder_runtime_failure",
                            intent_client=real_client,
                            commerce=commerce,
                            retrieval=faulty_ret,
                            spy_llm=spy,
                            store_dir=store_dir,
                        )
                    )
            finally:
                faulty_ret.encoder.encode_queries = orig_enc  # type: ignore[method-assign]

            unavail_ret = RetrievalAdapter(kb_path=str(kb_path), encoder=retrieval.encoder, allowed_document_versions=allowed_versions)
            unavail_ret.encoder = None
            unavail_ret.encoder_error = "Injected encoder_unavailable"
            if "unc-return_policy-03" in cases_by_id:
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-return_policy-03"],
                        scenario="pipeline_runner_encoder_unavailable",
                        intent_client=real_client,
                        commerce=commerce,
                        retrieval=unavail_ret,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )

            if "unc-track_order-05" in cases_by_id:
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-track_order-05"],
                        scenario="pipeline_runner_real_classifier_commerce_unauthorized",
                        intent_client=real_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-track_order-05"],
                        scenario="pipeline_runner_track_order_commerce_unauthorized",
                        intent_client=track_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )

            if "unc-track_order-06" in cases_by_id:
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-track_order-06"],
                        scenario="pipeline_runner_commerce_not_found_frozen_empty_slots",
                        intent_client=track_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )
                explicit_9999 = {
                    **cases_by_id["unc-track_order-06"],
                    "context": {
                        **(cases_by_id["unc-track_order-06"].get("context") or {}),
                        "extracted_slots": {"order_id": "ORD-9999"},
                    },
                }
                records.append(
                    _run_pipeline_runner_case(
                        case=explicit_9999,
                        scenario="pipeline_runner_commerce_not_found_explicit_slot",
                        intent_client=track_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )

            if "unc-refund_policy-01" in cases_by_id:
                spy.reset(mode="llm_timeout")
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-refund_policy-01"],
                        scenario="pipeline_runner_llm_timeout_offline_spy",
                        intent_client=real_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )
            if "unc-cancel_order-03" in cases_by_id:
                spy.reset(mode="llm_invalid_citations")
                records.append(
                    _run_pipeline_runner_case(
                        case=cases_by_id["unc-cancel_order-03"],
                        scenario="pipeline_runner_llm_invalid_citations_offline_spy",
                        intent_client=real_client,
                        commerce=commerce,
                        retrieval=retrieval,
                        spy_llm=spy,
                        store_dir=store_dir,
                    )
                )
    finally:
        for k, prev in previous_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev

    verdict_counts = dict(Counter(r["verdict"] for r in records))
    by_surface = {}
    for surf in sorted({r["surface"] for r in records}):
        s_recs = [r for r in records if r["surface"] == surf]
        by_surface[surf] = {
            "n": len(s_recs),
            "no_draft_all_preserved": all(r["checks"]["no_draft_ok"] for r in s_recs),
            "verdicts": dict(Counter(r["verdict"] for r in s_recs)),
        }

    return {
        "skipped": False,
        "source": "pipeline.evaluation.fault_boundary_runner",
        "live_llm_requests_observed": live_requests_observed,
        "n_probes": len(records),
        "no_draft_all_preserved": all(r["checks"]["no_draft_ok"] for r in records),
        "verdict_counts": verdict_counts,
        "by_surface": by_surface,
        "backend_pg_gateway": {
            "status": "not_run",
            "reason": "requires isolated PostgreSQL; covered by scripts/run_fault_boundary_checks.py",
        },
        "records": [
            {
                "case_id": r["case_id"],
                "fault": r["fault"],
                "surface": r["surface"],
                "scenario": r["scenario"],
                "mapped_action": r["observed"]["mapped_action"],
                "reason_codes": r["observed"]["reason_codes"],
                "no_draft_ok": r["checks"]["no_draft_ok"],
                "verdict": r["verdict"],
            }
            for r in records
        ],
    }


def _build_run_manifest(
    *,
    run_id: str | None,
    git_meta: dict[str, Any],
    evaluator_fp: dict[str, Any],
    profile_cfg: dict[str, Any],
    model_check: dict[str, Any],
    policy_path: Path,
    policy_version: str | None,
    kb_path: Path,
    kb_release_path: Path,
    dataset_hashes: dict[str, dict[str, Any]],
    dataset_manifest_verified: bool | None,
    hardware: dict[str, Any],
    ai_service_res: dict[str, Any],
    fault_probes_res: dict[str, Any],
    raw_text_exported: bool,
    raw_text_exported_suites: list[str] | None = None,
) -> dict[str, Any]:
    if ai_service_res.get("skipped"):
        live_calls_block: dict[str, Any] = {
            "observed": None,
            "status": "not_measured_ai_service_skipped",
            "ai_service_checked": False,
        }
        analyze_verified: bool | None = None
    else:
        obs_ai = ai_service_res.get("live_llm_requests_made")
        obs_fp = fault_probes_res.get("live_llm_requests_observed") if not fault_probes_res.get("skipped") else None
        if obs_ai == 0 and (obs_fp is None or obs_fp == 0):
            status = "verified_zero_via_ai_service_health"
        elif obs_ai is None:
            status = "unverified_health_after_missing"
        else:
            status = "nonzero_or_unexpected"
        live_calls_block = {
            "observed": obs_ai,
            "fault_probe_observed": obs_fp,
            "status": status,
            "ai_service_checked": True,
        }
        analyze_verified = bool(ai_service_res.get("ok"))

    return {
        "schema_version": "autoeval_ml_manifest.v2",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_meta.get("git_commit"),
        "git_commit_short": git_meta.get("git_commit_short"),
        "git_branch": git_meta.get("git_branch"),
        "git_dirty": git_meta.get("git_dirty"),
        "git_source": git_meta.get("git_source"),
        "worktree_fingerprint": evaluator_fp.get("worktree_fingerprint"),
        "evaluator_code_hashes": evaluator_fp.get("files"),
        "ml_profile": profile_cfg.get("profile"),
        "ml_mode": profile_cfg.get("mode"),
        "serving_source": {
            "classifier": model_check.get("engine_source", "legacy"),
            "analyze_api": "apps.ai_service.main:POST /v1/analyses" if analyze_verified is not None else None,
            "analyze_api_readiness_ok": None if ai_service_res.get("skipped") else bool(ai_service_res.get("readiness_ok")),
            "analyze_api_asset_alignment_ok": None if ai_service_res.get("skipped") else bool(ai_service_res.get("asset_alignment_ok")),
            "analyze_api_parity_ok": None if ai_service_res.get("skipped") else bool(ai_service_res.get("parity_ok")),
            "analyze_api_verified": analyze_verified,
        },
        "model": {
            "model_version": model_check.get("model_version"),
            "expected_model_version": model_check.get("expected_model_version"),
            "model_mode": model_check.get("model_mode"),
            "verified": model_check.get("verified"),
            "trained_ready": model_check.get("trained_ready"),
            "model_dir": profile_cfg.get("model_dir_display"),
            "used_fallback_dir": profile_cfg.get("used_fallback_dir"),
            "calibration_manifest_path": profile_cfg.get("calibration_manifest_display"),
            "weights_sha256": model_check.get("weights_sha256"),
            "tokenizer_sha256": model_check.get("tokenizer_sha256"),
            "config_sha256": model_check.get("config_sha256"),
            "calibration_manifest_sha256": model_check.get("calibration_manifest_sha256"),
            "calibration_schema_version": model_check.get("calibration_schema_version"),
            "calibration_temperature": model_check.get("calibration_temperature"),
            "selective_rejector_enabled": model_check.get("selective_rejector_enabled"),
            "integrity_ok": model_check.get("ok"),
        },
        "policy": {
            "path": _display_path(policy_path),
            "version": policy_version,
            "sha256": sha256_file(policy_path).lower() if policy_path.is_file() else None,
        },
        "knowledge_base": {
            "path": _display_path(kb_path),
            "sha256": sha256_file(kb_path).lower() if kb_path.is_file() else None,
            "kb_release_path": _display_path(kb_release_path),
            "kb_release_sha256": sha256_file(kb_release_path).lower() if kb_release_path.is_file() else None,
        },
        "datasets": dataset_hashes,
        "dataset_manifest_verified": dataset_manifest_verified,
        "hardware": hardware,
        "execution_mode": "offline_local_only",
        "raw_text_exported": raw_text_exported,
        "raw_text_exported_suites": list(raw_text_exported_suites or []),
        "pii_anonymization_verified": False,
        "live_provider_calls": live_calls_block,
    }


def _sanitize_row_for_export(row: dict[str, Any], *, include_raw_text: bool = False) -> dict[str, Any]:
    out = dict(row)
    out.pop("probs_by_label", None)
    out.pop("context", None)
    if not include_raw_text:
        out.pop("text", None)
        out.pop("order_context", None)
    return out


def run(
    config: dict,
    backend: str = "auto",
    log=print,
    *,
    profile: str | None = None,
    model_dir_override: str | Path | None = None,
    calibration_manifest_override: str | Path | None = None,
    run_dir: Path | None = None,
    run_id: str | None = None,
    git_commit: str | None = None,
    run_ai_service: bool | None = None,
    run_fault_probes: bool | None = None,
    export_approved_text: bool = False,
    container_factory=None,
) -> dict[str, Any]:
    cfg = config["ml"]
    profile_cfg = resolve_ml_profile(
        config,
        profile=profile,
        model_dir_override=model_dir_override,
        calibration_manifest_override=calibration_manifest_override,
    )
    policy_path = REPO_ROOT / cfg["policy"]
    kb_path = REPO_ROOT / config.get("knowledge_base", _DEFAULT_AI_KB_REL)
    kb_release_path = REPO_ROOT / cfg.get("kb_release", _DEFAULT_AI_KB_RELEASE_REL)
    orders_path = REPO_ROOT / config.get("orders", "data/knowledge/mock_orders.json")
    bench_path = REPO_ROOT / config["benchmark"]
    root = REPO_ROOT / config["autoeval_dir"]
    noise_path = root / "ml_noise.jsonl"
    oos_path = root / "ml_oos.jsonl"

    git_meta = _git_info()
    if git_commit and not git_meta.get("git_commit"):
        git_meta["git_commit"] = git_commit
        git_meta["git_commit_short"] = git_commit[:7]
    evaluator_fp = _collect_evaluator_fingerprint()

    try:
        manifest_status = verify_manifest(config)
        dataset_manifest_verified = bool(manifest_status.get("ok"))
    except Exception:
        dataset_manifest_verified = False

    # Only permit raw text/order_context export for the default verify_manifest-covered
    # sources (`benchmark` and `oos`) when explicitly requested and manifest-verified;
    # keep raw export permanently disabled for unverified `regression_suites`.
    default_bench = (REPO_ROOT / "data/benchmarks/system/v1/cases.jsonl").resolve()
    default_autoeval_dir = (REPO_ROOT / "data/benchmarks/autoeval/v1").resolve()
    approved_for_raw_export = bool(
        export_approved_text
        and dataset_manifest_verified
        and bench_path.resolve() == default_bench
        and root.resolve() == default_autoeval_dir
    )
    raw_text_exported_suites = ["benchmark", "oos"] if approved_for_raw_export else []

    dataset_hashes: dict[str, dict[str, Any]] = {}
    for key, path in (("benchmark", bench_path), ("ml_noise", noise_path), ("ml_oos", oos_path)):
        if path.is_file():
            dataset_hashes[key] = {"path": _display_path(path), "sha256": sha256_text_file(path)}
    for r_name, r_cfg in (cfg.get("regression_suites") or {}).items():
        r_path = REPO_ROOT / r_cfg["path"]
        if r_path.is_file():
            dataset_hashes[r_name] = {"path": _display_path(r_path), "sha256": sha256_text_file(r_path)}

    policy = load_policy_v2(str(policy_path))
    mode = profile_cfg["mode"]
    container = None

    if mode == "model_container":
        check, container = verify_model_container_bundle(profile_cfg, container_factory=container_factory)
    else:
        check = verify_model(profile_cfg["model_dir"])

    hardware = _collect_hardware_info(container)
    out: dict[str, Any] = {
        "profile": profile_cfg["profile"],
        "mode": mode,
        "model": check,
        "policy_version": policy.version,
    }

    skipped_ai_res: dict[str, Any] = {"skipped": True, "reason": "disabled or model verification failed"}
    skipped_fp_res: dict[str, Any] = {"skipped": True, "reason": "disabled or model verification failed"}

    if mode == "model_container":
        if not check.get("ok") or container is None:
            out["error"] = check.get("error", "Fit2 model verification failed")
            manifest = _build_run_manifest(
                run_id=run_id,
                git_meta=git_meta,
                evaluator_fp=evaluator_fp,
                profile_cfg=profile_cfg,
                model_check=check,
                policy_path=policy_path,
                policy_version=policy.version,
                kb_path=kb_path,
                kb_release_path=kb_release_path,
                dataset_hashes=dataset_hashes,
                dataset_manifest_verified=dataset_manifest_verified,
                hardware=hardware,
                ai_service_res=skipped_ai_res,
                fault_probes_res=skipped_fp_res,
                raw_text_exported=False,
            )
            out["manifest"] = manifest
            if run_dir is not None:
                (run_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            return out
        model: Any = ModelContainerBackend(container, expected_model_version=check.get("model_version"))
        out["backend"] = model.name
        # Warm-up inference excluded from latency distribution
        model.predict("What is your return policy?")
        model.latencies_ms.clear()
        mv = str(check["model_version"])
    else:
        if "weights_sha256" not in check:
            out["error"] = check.get("error", "model not found")
            return out
        model = IntentModel(load_backend(profile_cfg["model_dir"], backend))
        out["backend"] = model.backend.name
        if getattr(model.backend, "fallback_reason", None):
            out["backend_fallback_reason"] = model.backend.fallback_reason
            log(f"[ml] torch backend unavailable, using numpy ({model.backend.fallback_reason})")
        mv = check.get("pinned_model_version") or "v1.0.0"

    # ---------------------------------------------------------------- benchmark (written queries)
    bench = load_jsonl(bench_path)
    log(f"[ml] profile={profile_cfg['profile']} model={mv} benchmark: {len(bench)} cases ({out['backend']} backend)")
    bench_summary, bench_rows = _evaluate_case_suite(
        bench,
        suite_name="benchmark",
        fmt="system",
        default_as_of="2026-11-05T00:00:00Z",
        model=model,
        policy=policy,
        mv=mv,
        cfg=cfg,
        include_raw_text=approved_for_raw_export,
    )
    out["benchmark"] = bench_summary

    # ---------------------------------------------------------------- noise robustness (NFR-02)
    noise = load_jsonl(noise_path)
    log(f"[ml] noise: {len(noise)} variants")
    by_kind: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
    for n in noise:
        p = model.predict(n["text"])
        by_kind[n["kind"]].append((n["true_intent"], p["intent"], p["confidence"]))
    nres: dict[str, Any] = {}
    for kind, v in by_kind.items():
        g, p_list = [x[0] for x in v], [x[1] for x in v]
        nres[kind] = {
            "n": len(v),
            "accuracy": M.accuracy(g, p_list),
            "accuracy_counts": M.count_rate(sum(a == b for a, b in zip(g, p_list)), len(v)),
            "macro_f1": M.macro_f1(g, p_list),
            "macro_f1_12": M.macro_f1(g, p_list, labels=SUPPORTED_12_LIST),
            "median_confidence": M.percentile([x[2] for x in v], 50),
        }
    clean_f1 = nres.get("clean", {}).get("macro_f1")
    for kind in ("typo", "casual"):
        if kind in nres and clean_f1 is not None:
            nres[f"{kind}_f1_drop"] = clean_f1 - nres[kind]["macro_f1"]
    nres["max_f1_drop"] = max((nres.get(k) or 0.0) for k in ("typo_f1_drop", "casual_f1_drop"))
    out["noise"] = nres

    # ---------------------------------------------------------------- out-of-scope / vague / multi-intent (NFR-02)
    oos = load_jsonl(oos_path)
    log(f"[ml] out-of-scope: {len(oos)} cases")
    orows: list[dict[str, Any]] = []
    for o in oos:
        p = model.predict(o["text"])
        d = _route(policy, p, o["context"], mv)
        low = p["confidence"] < _threshold(policy, p["intent"])
        text_str = str(o["text"])
        orows.append(
            {
                "suite": "oos",
                "id": o["id"],
                "category": o["category"],
                "slice": o["category"],
                "text": text_str,
                "text_sha256": hashlib.sha256(text_str.encode("utf-8")).hexdigest(),
                "text_char_len": len(text_str),
                "as_of": "2026-11-05T00:00:00Z",
                "order_context": {},
                "order_context_keys": [],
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
    cats: dict[str, Any] = {}
    for cat in sorted({r["category"] for r in orows}):
        s = [r for r in orows if r["category"] == cat]
        cats[cat] = {
            "n": len(s),
            "flagged_rate": M.rate(sum(r["flagged"] for r in s), len(s)),
            "flagged_counts": M.count_rate(sum(r["flagged"] for r in s), len(s)),
            "low_conf_rate": M.rate(sum(r["low_conf"] for r in s), len(s)),
            "low_conf_counts": M.count_rate(sum(r["low_conf"] for r in s), len(s)),
            "drafted": sum(r["action"] == "retrieve_draft" for r in s),
        }
    in_scope = [r for r in bench_rows if r["has_gold"] and r["pred"] and r["slice"] in ("supported", "answerable")]
    confident_misses_export = []
    for r in orows:
        if not r["low_conf"] and r["conf"] >= cfg["confident_error_threshold"]:
            item = {
                "id": r["id"],
                "text_sha256": r["text_sha256"],
                "text_char_len": r["text_char_len"],
                "pred": r["pred"],
                "conf": r["conf"],
                "action": r["action"],
                "reasons": r["reasons"],
            }
            if approved_for_raw_export:
                item["text"] = r["text"]
            confident_misses_export.append(item)

    out["oos"] = {
        "n": len(orows),
        "flagged_rate": M.rate(sum(r["flagged"] for r in orows), len(orows)),
        "flagged_counts": M.count_rate(sum(r["flagged"] for r in orows), len(orows)),
        "low_conf_rate": M.rate(sum(r["low_conf"] for r in orows), len(orows)),
        "low_conf_counts": M.count_rate(sum(r["low_conf"] for r in orows), len(orows)),
        "drafted": sum(r["action"] == "retrieve_draft" for r in orows),
        "by_category": cats,
        "auroc_entropy": M.auroc([r["entropy"] for r in in_scope], [r["entropy"] for r in orows]),
        "auroc_one_minus_conf": M.auroc([1 - r["conf"] for r in in_scope], [1 - r["conf"] for r in orows]),
        "confident_misses": confident_misses_export,
    }

    # ---------------------------------------------------------------- existing regression suites (explicitly labeled regression, NOT holdout)
    regression_summaries: dict[str, Any] = {}
    all_suite_rows: dict[str, list[dict[str, Any]]] = {"benchmark": bench_rows}
    for r_name, r_cfg in (cfg.get("regression_suites") or {}).items():
        r_path = REPO_ROOT / r_cfg["path"]
        if not r_path.is_file():
            regression_summaries[r_name] = {"skipped": True, "reason": f"missing file: {r_cfg['path']}"}
            continue
        raw_reg = load_jsonl(r_path)
        log(f"[ml] regression suite {r_name}: {len(raw_reg)} cases")
        r_sum, r_rows = _evaluate_case_suite(
            raw_reg,
            suite_name=r_name,
            fmt=r_cfg.get("format", "system"),
            default_as_of=r_cfg.get("as_of", "2026-06-15T10:00:00Z"),
            model=model,
            policy=policy,
            mv=mv,
            cfg=cfg,
            include_raw_text=False,
        )
        r_sum["suite_role"] = "regression_suite_not_holdout"
        r_sum["path"] = r_cfg["path"]
        regression_summaries[r_name] = r_sum
        all_suite_rows[r_name] = r_rows
    out["regression_suites"] = regression_summaries

    out["latency_ms"] = {
        "backend": out["backend"],
        "n": len(model.latencies_ms),
        "p50": M.percentile(model.latencies_ms, 50),
        "p95": M.percentile(model.latencies_ms, 95),
        "note": (
            "ModelContainer.predict latency (post warm-up, per-sentence inference only)."
            if mode == "model_container"
            else "Per-sentence model compute only; numpy backend is not representative of the torch service."
        ),
    }

    # ---------------------------------------------------------------- AI service /v1/analyses parity (offline, 0 Gemini calls)
    do_ai_service = profile_cfg["run_ai_service_analyze"] if run_ai_service is None else bool(run_ai_service)
    if do_ai_service and mode == "model_container":
        ai_res = _run_ai_service_analyze_parity(
            profile_cfg=profile_cfg,
            model_check=check,
            suite_rows=all_suite_rows,
            oos_rows=orows,
            policy_path=policy_path,
            kb_path=kb_path,
            kb_release_path=kb_release_path,
            log=log,
        )
        out["ai_service_analyze"] = ai_res
        check["ai_service_verified"] = bool(ai_res.get("ok"))
    else:
        ai_res = {
            "skipped": True,
            "reason": "disabled for profile or --skip-ai-service",
            "live_llm_requests_made": None,
        }
        out["ai_service_analyze"] = ai_res

    # ---------------------------------------------------------------- Representative fault probes (separate layer, 0 live calls)
    do_fault_probes = do_ai_service if run_fault_probes is None else bool(run_fault_probes)
    if do_fault_probes and mode == "model_container":
        log("[ml] representative fault boundary probes (offline, 0 live LLM calls)")
        fp_res = _run_representative_fault_probes(
            raw_benchmark=bench,
            profile_cfg=profile_cfg,
            container=container,
            policy_path=policy_path,
            kb_path=kb_path,
            kb_release_path=kb_release_path,
            orders_path=orders_path,
            log=log,
        )
    else:
        fp_res = {"skipped": True, "reason": "disabled for profile or --skip-ai-service"}
    out["fault_probes"] = fp_res

    # Refresh hardware info (e.g. torch_num_threads after ai_service lifespan)
    hardware = _collect_hardware_info(container)
    manifest = _build_run_manifest(
        run_id=run_id,
        git_meta=git_meta,
        evaluator_fp=evaluator_fp,
        profile_cfg=profile_cfg,
        model_check=check,
        policy_path=policy_path,
        policy_version=policy.version,
        kb_path=kb_path,
        kb_release_path=kb_release_path,
        dataset_hashes=dataset_hashes,
        dataset_manifest_verified=dataset_manifest_verified,
        hardware=hardware,
        ai_service_res=ai_res,
        fault_probes_res=fp_res,
        raw_text_exported=approved_for_raw_export,
        raw_text_exported_suites=raw_text_exported_suites,
    )
    out["manifest"] = manifest

    if run_dir is not None:
        (run_dir / "run_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        cases_path = run_dir / "cases.jsonl"
        with cases_path.open("w", encoding="utf-8", newline="\n") as f:
            for s_name, s_rows in all_suite_rows.items():
                allow_suite_raw = bool(approved_for_raw_export and s_name == "benchmark")
                for row in s_rows:
                    f.write(
                        json.dumps(
                            _sanitize_row_for_export(row, include_raw_text=allow_suite_raw),
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
            for row in orows:
                f.write(
                    json.dumps(
                        _sanitize_row_for_export(row, include_raw_text=approved_for_raw_export),
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        out["artifacts"] = {
            "run_manifest": _display_path(run_dir / "run_manifest.json"),
            "cases": _display_path(cases_path),
        }

    return out
