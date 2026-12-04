"""Isolated validation evaluation harness for Adaptive Context Masking.

Reads `frozen_dataset/texts.jsonl` (only texts passed to methods) and
`frozen_dataset/labels.jsonl` (only used after prediction for scoring & error analysis).
Saves structured results to `experiments/adaptive_context_masking/results/`.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import torch
from sklearn.metrics import accuracy_score, f1_score
from transformers import AutoModelForSequenceClassification, AutoTokenizer

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR))

from methods import (  # noqa: E402
    MethodOutput,
    apply_adaptive_context_masking,
    apply_context_masking_baseline,
    apply_raw_head,
    apply_tail_64,
    normalize_placeholders,
)


def _contains_subseq(seq: list[int], sub: list[int]) -> bool:
    if not sub:
        return True
    n, m = len(seq), len(sub)
    if m > n:
        return False
    return any(seq[i : i + m] == sub for i in range(n - m + 1))


def _check_term_in_text(term: str, text: str) -> bool:
    norm_term = normalize_placeholders(term).lower().strip()
    norm_text = normalize_placeholders(text).lower()
    if norm_term.startswith("[") and norm_term.endswith("]"):
        return norm_term in norm_text
    # Handle contractions like won't / dont / didn't uniformly
    clean_term = norm_term.replace("'", "")
    clean_text = norm_text.replace("'", "")
    if re.search(rf"(?<!\w){re.escape(clean_term)}(?!\w)", clean_text):
        return True
    # Also accept normalized negation equivalence (e.g. "won't" <-> "not")
    return False


def _check_term_in_ids(term: str, content_ids: list[int], tokenizer: object) -> bool:
    norm_term = normalize_placeholders(term).strip()
    sub_ids = tokenizer.encode(norm_term, add_special_tokens=False)
    if _contains_subseq(content_ids, sub_ids):
        return True
    if "'" in norm_term:
        sub_no_apos = tokenizer.encode(norm_term.replace("'", ""), add_special_tokens=False)
        if _contains_subseq(content_ids, sub_no_apos):
            return True
    return False


def audit_semantic_preservation(
    out: MethodOutput,
    label_row: dict[str, Any],
    effective_content_ids: list[int],
    tokenizer: object,
) -> dict[str, Any]:
    """Audit both masking-stage and final-64-token semantic preservation."""
    req_negs: list[str] = label_row["required_negations"]
    req_ents: list[str] = label_row["required_entities"]
    req_consts: list[str] = label_row["required_constraints"]
    anchors: list[str] = label_row["request_anchor_terms"]

    # 1. Masking-stage losses (only relevant when masking modified the text)
    if out.method in {"context_masking", "adaptive_context_masking"} and not out.fell_back_to_raw:
        lost_neg_mask = [t for t in req_negs if not _check_term_in_text(t, out.processed_text)]
        lost_ent_mask = [t for t in req_ents if not _check_term_in_text(t, out.processed_text)]
        lost_const_mask = [t for t in req_consts if not _check_term_in_text(t, out.processed_text)]
        lost_anchors_mask = [t for t in anchors if not _check_term_in_text(t, out.processed_text)]
        anchor_loss_mask = bool(anchors) and (len(lost_anchors_mask) >= max(1, math.ceil(len(anchors) * 0.6)))
    else:
        lost_neg_mask = []
        lost_ent_mask = []
        lost_const_mask = []
        lost_anchors_mask = []
        anchor_loss_mask = False

    mask_stage_fail = bool(lost_neg_mask or lost_ent_mask or lost_const_mask or anchor_loss_mask)

    # 2. End-to-end 64-token input losses (what DistilBERT actually sees!)
    lost_neg_e2e = [t for t in req_negs if not _check_term_in_ids(t, effective_content_ids, tokenizer)]
    lost_ent_e2e = [t for t in req_ents if not _check_term_in_ids(t, effective_content_ids, tokenizer)]
    lost_const_e2e = [t for t in req_consts if not _check_term_in_ids(t, effective_content_ids, tokenizer)]
    lost_anchors_e2e = [t for t in anchors if not _check_term_in_ids(t, effective_content_ids, tokenizer)]
    anchor_loss_e2e = bool(anchors) and (len(lost_anchors_e2e) >= max(1, math.ceil(len(anchors) * 0.6)))

    e2e_64_fail = bool(lost_neg_e2e or lost_ent_e2e or lost_const_e2e or anchor_loss_e2e)

    return {
        "mask_stage_fail": mask_stage_fail,
        "lost_neg_mask": lost_neg_mask,
        "lost_ent_mask": lost_ent_mask,
        "lost_const_mask": lost_const_mask,
        "anchor_loss_mask": anchor_loss_mask,
        "e2e_64_fail": e2e_64_fail,
        "lost_neg_e2e": lost_neg_e2e,
        "lost_ent_e2e": lost_ent_e2e,
        "lost_const_e2e": lost_const_e2e,
        "anchor_loss_e2e": anchor_loss_e2e,
    }


def classify_one(
    out: MethodOutput,
    tokenizer: object,
    model: object,
    id2label: dict[int, str],
) -> tuple[str, float, str, float, list[int], float]:
    """Run DistilBERT with max_length=64 (unmodified) and measure inference time."""
    t0 = time.perf_counter()
    if out.use_tail_slice:
        cls_id = tokenizer.cls_token_id
        sep_id = tokenizer.sep_token_id
        pad_id = tokenizer.pad_token_id
        content_ids = list(out.tail_content_ids)[-62:]
        seq = [cls_id] + content_ids + [sep_id]
        pad_len = 64 - len(seq)
        input_ids = seq + [pad_id] * pad_len
        attention_mask = [1] * len(seq) + [0] * pad_len
        inputs = {
            "input_ids": torch.tensor([input_ids], dtype=torch.long),
            "attention_mask": torch.tensor([attention_mask], dtype=torch.long),
        }
        effective_content_ids = content_ids
    else:
        encoded = tokenizer(
            out.processed_text,
            max_length=64,
            padding="max_length",
            truncation=True,
            return_tensors="pt",
        )
        inputs = encoded
        ids_list = encoded["input_ids"][0].tolist()
        sep_id = tokenizer.sep_token_id
        if sep_id in ids_list:
            sep_pos = ids_list.index(sep_id)
            effective_content_ids = ids_list[1:sep_pos]
        else:
            effective_content_ids = ids_list[1:]

    with torch.no_grad():
        logits = model(**inputs).logits[0]
        probs = torch.softmax(logits, dim=-1)
    model_ms = (time.perf_counter() - t0) * 1000.0

    top2_vals, top2_idx = torch.topk(probs, k=2, dim=-1)
    pred_label = id2label[int(top2_idx[0])]
    pred_conf = float(top2_vals[0])
    second_label = id2label[int(top2_idx[1])]
    margin = float(top2_vals[0] - top2_vals[1])
    return pred_label, pred_conf, second_label, margin, effective_content_ids, model_ms


def mcnemar_exact_p(b_wins_a_loses: int, a_wins_b_loses: int) -> float:
    """Two-sided exact binomial McNemar p-value."""
    n = b_wins_a_loses + a_wins_b_loses
    if n == 0:
        return 1.0
    k = min(b_wins_a_loses, a_wins_b_loses)
    total = 0.0
    for i in range(k + 1):
        total += math.comb(n, i) * (0.5 ** n)
    return min(1.0, 2.0 * total)


def bootstrap_ci(
    y_true: list[str],
    y_pred: list[str],
    present_labels: list[str],
    n_boot: int = 2000,
    seed: int = 20261201,
) -> dict[str, tuple[float, float]]:
    rng = np.random.default_rng(seed)
    n = len(y_true)
    yt = np.array(y_true)
    yp = np.array(y_pred)
    accs: list[float] = []
    f1s: list[float] = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, size=n)
        accs.append(float(np.mean(yt[idx] == yp[idx])))
        f1s.append(
            float(
                f1_score(
                    yt[idx],
                    yp[idx],
                    labels=present_labels,
                    average="macro",
                    zero_division=0,
                )
            )
        )
    return {
        "accuracy_ci95": (float(np.percentile(accs, 2.5)), float(np.percentile(accs, 97.5))),
        "macro_f1_ci95": (float(np.percentile(f1s, 2.5)), float(np.percentile(f1s, 97.5))),
    }


def evaluate_checkpoint(
    checkpoint_name: str,
    model_dir: Path,
    texts: list[dict[str, Any]],
    labels_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    torch.set_num_threads(2)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(model_dir, local_files_only=True)
    model.eval()
    model.requires_grad_(False)
    id2label = {int(k): str(v) for k, v in model.config.id2label.items()}

    # Warmup
    for _ in range(5):
        inp = tokenizer("warmup message track [ORDER_ID]", max_length=64, padding="max_length", truncation=True, return_tensors="pt")
        with torch.no_grad():
            _ = model(**inp)

    method_fns = {
        "raw_head": apply_raw_head,
        "tail_64": apply_tail_64,
        "context_masking": apply_context_masking_baseline,
        "adaptive_context_masking": apply_adaptive_context_masking,
    }

    present_labels = sorted({row["true_intent"] for row in labels_by_id.values()})
    per_method_records: dict[str, list[dict[str, Any]]] = {}
    summary: dict[str, Any] = {}

    for method_name, fn in method_fns.items():
        records: list[dict[str, Any]] = []
        y_true: list[str] = []
        y_pred: list[str] = []

        for item in texts:
            rid = item["id"]
            text = item["text"]
            lbl = labels_by_id[rid]

            t_prep0 = time.perf_counter()
            out = fn(text, tokenizer)
            prep_ms = (time.perf_counter() - t_prep0) * 1000.0

            pred_label, conf, second_label, margin, eff_ids, model_ms = classify_one(
                out, tokenizer, model, id2label
            )
            sem = audit_semantic_preservation(out, lbl, eff_ids, tokenizer)
            correct = pred_label == lbl["true_intent"]

            y_true.append(lbl["true_intent"])
            y_pred.append(pred_label)

            records.append(
                {
                    "id": rid,
                    "category": lbl["category"],
                    "length_bucket": lbl["length_bucket"],
                    "intent_group": lbl["intent_group"],
                    "has_misleading_history": lbl["has_misleading_history"],
                    "true_intent": lbl["true_intent"],
                    "pred_intent": pred_label,
                    "second_intent": second_label,
                    "confidence": conf,
                    "margin": margin,
                    "correct": correct,
                    "fell_back_to_raw": out.fell_back_to_raw,
                    "fallback_reason": out.fallback_reason,
                    "original_content_tokens": out.original_content_tokens,
                    "retained_content_tokens": len(eff_ids),
                    "processed_text": out.processed_text,
                    "dropped_spans": list(out.dropped_spans),
                    "kept_spans": list(out.kept_spans),
                    "prep_ms": prep_ms,
                    "model_ms": model_ms,
                    "total_ms": prep_ms + model_ms,
                    "semantic_audit": sem,
                }
            )

        per_method_records[method_name] = records

        acc = float(accuracy_score(y_true, y_pred))
        macro_f1 = float(f1_score(y_true, y_pred, labels=present_labels, average="macro", zero_division=0))
        cis = bootstrap_ci(y_true, y_pred, present_labels)

        n = len(records)
        confs = [r["confidence"] for r in records]
        hi_correct = sum(1 for r in records if r["correct"] and r["confidence"] >= 0.70)
        hi_wrong = sum(1 for r in records if (not r["correct"]) and r["confidence"] >= 0.70)
        avg_ret = float(np.mean([r["retained_content_tokens"] for r in records]))
        avg_orig = float(np.mean([r["original_content_tokens"] for r in records]))
        fallbacks = sum(1 for r in records if r["fell_back_to_raw"])
        fallback_reasons = Counter(r["fallback_reason"] for r in records if r["fell_back_to_raw"])
        mask_sem_fails = sum(1 for r in records if r["semantic_audit"]["mask_stage_fail"])
        e2e_sem_fails = sum(1 for r in records if r["semantic_audit"]["e2e_64_fail"])
        neg_loss_mask = sum(1 for r in records if r["semantic_audit"]["lost_neg_mask"])
        ent_loss_mask = sum(1 for r in records if r["semantic_audit"]["lost_ent_mask"])
        const_loss_mask = sum(1 for r in records if r["semantic_audit"]["lost_const_mask"])
        anc_loss_mask = sum(1 for r in records if r["semantic_audit"]["anchor_loss_mask"])

        prep_times = [r["prep_ms"] for r in records]
        model_times = [r["model_ms"] for r in records]
        total_times = [r["total_ms"] for r in records]

        # Breakdowns
        by_category: dict[str, dict[str, Any]] = {}
        for cat in sorted({r["category"] for r in records}):
            sub = [r for r in records if r["category"] == cat]
            by_category[cat] = {
                "n": len(sub),
                "accuracy": sum(1 for r in sub if r["correct"]) / len(sub),
                "avg_confidence": float(np.mean([r["confidence"] for r in sub])),
                "hi_conf_correct": sum(1 for r in sub if r["correct"] and r["confidence"] >= 0.70),
                "hi_conf_wrong": sum(1 for r in sub if (not r["correct"]) and r["confidence"] >= 0.70),
                "fallback_rate": sum(1 for r in sub if r["fell_back_to_raw"]) / len(sub),
                "mask_sem_fails": sum(1 for r in sub if r["semantic_audit"]["mask_stage_fail"]),
                "e2e_sem_fails": sum(1 for r in sub if r["semantic_audit"]["e2e_64_fail"]),
            }

        by_length: dict[str, dict[str, Any]] = {}
        for bkt in sorted({r["length_bucket"] for r in records}):
            sub = [r for r in records if r["length_bucket"] == bkt]
            by_length[bkt] = {
                "n": len(sub),
                "accuracy": sum(1 for r in sub if r["correct"]) / len(sub),
                "avg_confidence": float(np.mean([r["confidence"] for r in sub])),
                "e2e_sem_fails": sum(1 for r in sub if r["semantic_audit"]["e2e_64_fail"]),
            }

        by_group: dict[str, dict[str, Any]] = {}
        for grp in sorted({r["intent_group"] for r in records}):
            sub = [r for r in records if r["intent_group"] == grp]
            by_group[grp] = {
                "n": len(sub),
                "accuracy": sum(1 for r in sub if r["correct"]) / len(sub),
            }

        by_intent: dict[str, dict[str, Any]] = {}
        for intent in present_labels:
            sub = [r for r in records if r["true_intent"] == intent]
            by_intent[intent] = {
                "n": len(sub),
                "accuracy": sum(1 for r in sub if r["correct"]) / len(sub),
            }

        summary[method_name] = {
            "n": n,
            "accuracy": acc,
            "accuracy_ci95": cis["accuracy_ci95"],
            "macro_f1": macro_f1,
            "macro_f1_ci95": cis["macro_f1_ci95"],
            "avg_confidence": float(np.mean(confs)),
            "correct_conf_ge_070_count": hi_correct,
            "correct_conf_ge_070_rate": hi_correct / n,
            "false_high_conf_ge_070_count": hi_wrong,
            "false_high_conf_ge_070_rate": hi_wrong / n,
            "avg_retained_content_tokens": avg_ret,
            "avg_original_content_tokens": avg_orig,
            "retention_ratio": avg_ret / avg_orig,
            "fallback_count": fallbacks,
            "fallback_rate": fallbacks / n,
            "fallback_reasons": dict(fallback_reasons),
            "mask_stage_semantic_failures": mask_sem_fails,
            "mask_stage_semantic_failure_breakdown": {
                "negation_lost": neg_loss_mask,
                "entity_lost": ent_loss_mask,
                "constraint_lost": const_loss_mask,
                "anchor_lost": anc_loss_mask,
            },
            "e2e_64_semantic_failures": e2e_sem_fails,
            "latency_ms": {
                "prep_mean": float(np.mean(prep_times)),
                "prep_p50": float(np.percentile(prep_times, 50)),
                "prep_p95": float(np.percentile(prep_times, 95)),
                "model_mean": float(np.mean(model_times)),
                "model_p50": float(np.percentile(model_times, 50)),
                "model_p95": float(np.percentile(model_times, 95)),
                "total_mean": float(np.mean(total_times)),
                "total_p50": float(np.percentile(total_times, 50)),
                "total_p95": float(np.percentile(total_times, 95)),
            },
            "by_category": by_category,
            "by_length_bucket": by_length,
            "by_intent_group": by_group,
            "by_intent": by_intent,
        }

    # Pairwise McNemar comparisons against raw_head, tail_64, context_masking
    paired_stats: dict[str, Any] = {}
    adv = per_method_records["adaptive_context_masking"]
    for baseline in ("raw_head", "tail_64", "context_masking"):
        base = per_method_records[baseline]
        both_right = sum(1 for a, b in zip(adv, base) if a["correct"] and b["correct"])
        both_wrong = sum(1 for a, b in zip(adv, base) if not a["correct"] and not b["correct"])
        adv_wins = sum(1 for a, b in zip(adv, base) if a["correct"] and not b["correct"])
        base_wins = sum(1 for a, b in zip(adv, base) if not a["correct"] and b["correct"])
        paired_stats[f"adaptive_vs_{baseline}"] = {
            "both_right": both_right,
            "both_wrong": both_wrong,
            "adaptive_wins": adv_wins,
            "baseline_wins": base_wins,
            "net_gain": adv_wins - base_wins,
            "mcnemar_exact_p": mcnemar_exact_p(adv_wins, base_wins),
        }

    # Also compare context_masking vs raw_head
    cm = per_method_records["context_masking"]
    rh = per_method_records["raw_head"]
    cm_wins = sum(1 for a, b in zip(cm, rh) if a["correct"] and not b["correct"])
    rh_wins = sum(1 for a, b in zip(cm, rh) if not a["correct"] and b["correct"])
    paired_stats["context_masking_vs_raw_head"] = {
        "context_masking_wins": cm_wins,
        "raw_head_wins": rh_wins,
        "net_gain": cm_wins - rh_wins,
        "mcnemar_exact_p": mcnemar_exact_p(cm_wins, rh_wins),
    }

    return {
        "checkpoint": checkpoint_name,
        "model_dir": str(model_dir),
        "summary": summary,
        "paired_tests": paired_stats,
        "records": per_method_records,
    }


def build_error_analysis(eval_result: dict[str, Any], texts_by_id: dict[str, str]) -> dict[str, Any]:
    """Extract representative cases for all required Section 5 error analysis buckets."""
    recs = eval_result["records"]
    rh = {r["id"]: r for r in recs["raw_head"]}
    t64 = {r["id"]: r for r in recs["tail_64"]}
    cm = {r["id"]: r for r in recs["context_masking"]}
    acm = {r["id"]: r for r in recs["adaptive_context_masking"]}

    improved_vs_raw: list[dict[str, Any]] = []
    damaged_vs_raw: list[dict[str, Any]] = []
    hijacked_by_history: list[dict[str, Any]] = []
    semantic_loss_cases: list[dict[str, Any]] = []
    should_have_abstained: list[dict[str, Any]] = []

    for rid, raw_text in texts_by_id.items():
        r_rh = rh[rid]
        r_cm = cm[rid]
        r_acm = acm[rid]
        r_t64 = t64[rid]

        entry = {
            "id": rid,
            "category": r_acm["category"],
            "length_bucket": r_acm["length_bucket"],
            "true_intent": r_acm["true_intent"],
            "orig_tokens": r_acm["original_content_tokens"],
            "raw_head": {"pred": r_rh["pred_intent"], "conf": round(r_rh["confidence"], 4), "correct": r_rh["correct"]},
            "tail_64": {"pred": r_t64["pred_intent"], "conf": round(r_t64["confidence"], 4), "correct": r_t64["correct"]},
            "context_masking": {
                "pred": r_cm["pred_intent"],
                "conf": round(r_cm["confidence"], 4),
                "correct": r_cm["correct"],
                "fell_back": r_cm["fell_back_to_raw"],
                "processed_text": r_cm["processed_text"],
            },
            "adaptive_context_masking": {
                "pred": r_acm["pred_intent"],
                "conf": round(r_acm["confidence"], 4),
                "correct": r_acm["correct"],
                "fell_back": r_acm["fell_back_to_raw"],
                "fallback_reason": r_acm["fallback_reason"],
                "processed_text": r_acm["processed_text"],
                "dropped_spans": r_acm["dropped_spans"],
                "sem_fail_mask": r_acm["semantic_audit"]["mask_stage_fail"],
                "sem_fail_e2e": r_acm["semantic_audit"]["e2e_64_fail"],
                "sem_details": r_acm["semantic_audit"],
            },
            "raw_text": raw_text,
        }

        if r_acm["correct"] and not r_rh["correct"]:
            improved_vs_raw.append(entry)
        if not r_acm["correct"] and r_rh["correct"]:
            damaged_vs_raw.append(entry)
        if r_acm["has_misleading_history"] and not r_acm["correct"]:
            hijacked_by_history.append(entry)
        if r_acm["semantic_audit"]["mask_stage_fail"] or r_cm["semantic_audit"]["mask_stage_fail"]:
            semantic_loss_cases.append(entry)
        if not r_acm["fell_back_to_raw"] and r_rh["correct"] and not r_acm["correct"]:
            should_have_abstained.append(entry)

    return {
        "counts": {
            "improved_vs_raw": len(improved_vs_raw),
            "damaged_vs_raw": len(damaged_vs_raw),
            "hijacked_by_history_adaptive_wrong": len(hijacked_by_history),
            "semantic_loss_mask_stage_either": len(semantic_loss_cases),
            "should_have_abstained_modified_and_broke": len(should_have_abstained),
        },
        "improved_vs_raw": improved_vs_raw,
        "damaged_vs_raw": damaged_vs_raw,
        "hijacked_by_history": hijacked_by_history,
        "semantic_loss_cases": semantic_loss_cases,
        "should_have_abstained": should_have_abstained,
    }


def main() -> None:
    data_dir = EXPERIMENT_DIR / "frozen_dataset"
    texts = [json.loads(line) for line in (data_dir / "texts.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    labels_list = [json.loads(line) for line in (data_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    labels_by_id = {row["id"]: row for row in labels_list}
    texts_by_id = {row["id"]: row["text"] for row in texts}

    out_dir = EXPERIMENT_DIR / "results"
    out_dir.mkdir(parents=True, exist_ok=True)

    checkpoints = [
        ("fit3-v19", REPO_ROOT / "artifacts" / "models" / "candidates" / "fit3-v19"),
        ("v1.0.0", REPO_ROOT / ".local-run" / "release" / "model"),
    ]

    all_summaries: dict[str, Any] = {}
    for ckpt_name, ckpt_dir in checkpoints:
        if not (ckpt_dir / "model.safetensors").is_file():
            print(f"Skipping {ckpt_name}: not found at {ckpt_dir}")
            continue
        res = evaluate_checkpoint(ckpt_name, ckpt_dir, texts, labels_by_id)
        err = build_error_analysis(res, texts_by_id)
        all_summaries[ckpt_name] = {
            "summary": res["summary"],
            "paired_tests": res["paired_tests"],
            "error_counts": err["counts"],
        }
        (out_dir / f"{ckpt_name}_full_results.json").write_text(
            json.dumps(
                {"checkpoint": ckpt_name, "summary": res["summary"], "paired_tests": res["paired_tests"], "records": res["records"]},
                indent=2,
            ),
            encoding="utf-8",
        )
        (out_dir / f"{ckpt_name}_error_analysis.json").write_text(
            json.dumps(err, indent=2),
            encoding="utf-8",
        )

    (out_dir / "summary.json").write_text(json.dumps(all_summaries, indent=2), encoding="utf-8")
    print(json.dumps(all_summaries, indent=2))


if __name__ == "__main__":
    main()
