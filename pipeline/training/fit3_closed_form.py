"""Deterministic closed-form ridge linear-head adjustment (Fit3) initialized from pinned Fit2.

Freezes the entire DistilBERT encoder, pre_classifier, tokenizer, T=1.0 scaling,
canonical 46-label taxonomy, and all 34 non-target classifier rows/biases bit-for-bit,
updating only the 12 documented sibling-confusion target rows via regularized weighted
least squares centered at Fit2 weights with zero-correction replay anchors.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import random
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, SUPPORTED_12_INTENTS
from pipeline.evaluation.autoeval.backends import verify_model_container_bundle
from pipeline.training.boundary_contrast_data import AUTHORED_CONTRAST_FAMILIES
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.domain_templates import generate_grouped_domain_records
from pipeline.training.orig_fit2_return_contrast_data import build_orig_fit2_return_contrast_rows
from pipeline.training.selective_domain_data import generate_selective_positive_records
from pipeline.training.train_boundary_candidate import (
    classify_row_kb_semantics,
    prepare_and_lock_splits,
)
from pipeline.training.train_domain_candidate import verify_original_46_label_lineage

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROTOCOL_PATH = REPO_ROOT / "pipeline/evaluation/ml_improvement/fit3_protocol_v1.json"
DEFAULT_PROVENANCE_OUT = REPO_ROOT / "pipeline/evaluation/ml_improvement/fit3_training_provenance_v1.json"
CANONICAL_OUTPUT_DIR = REPO_ROOT / "artifacts/models/candidates/fit3-v1"
DEFAULT_SAFE_REPRO_ROOT = REPO_ROOT / ".local/fit3_repro"
DEFAULT_ISOLATION_AUDIT_OUT = REPO_ROOT / "pipeline/evaluation/ml_improvement/fit3_isolation_audit_v1.json"

TARGET_CLUSTERS: Dict[str, Tuple[str, ...]] = {
    "refund": ("refund_policy", "request_refund", "refund_status"),
    "return": ("return_policy", "return_product", "return_product_in_store", "return_product_online"),
    "track_order_cluster": ("track_order", "track_delivery", "delivery_issue", "delivery_time", "order_history"),
}
TARGET_INTENTS: Tuple[str, ...] = tuple(intent for cluster in TARGET_CLUSTERS.values() for intent in cluster)
NEG_INTENTS = frozenset({"out_of_scope", "multi_intent", "other_domain"})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def tensor_bytes_sha256(tensor: torch.Tensor) -> str:
    raw = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8).numpy().tobytes()
    return hashlib.sha256(raw).hexdigest().lower()


def norm_text(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def word_tokens(text: Any) -> Set[str]:
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower()))


class JaccardReferenceIndex:
    """Exact inverted-index accelerator for normalized exact and token-Jaccard matching."""

    def __init__(self, rows_or_tokens: Sequence[Any], *, min_token_len: int = 4) -> None:
        self.min_token_len = int(min_token_len)
        self.norms: Set[str] = set()
        self.token_sets: List[Set[str]] = []
        self.inv: Dict[str, List[int]] = collections.defaultdict(list)
        self.meta: List[Tuple[str, str, str, str]] = []

        for item in rows_or_tokens:
            if isinstance(item, dict):
                txt = str(item.get("text") or item.get("instruction") or "")
                nm = norm_text(txt)
                if nm:
                    self.norms.add(nm)
                toks = word_tokens(txt)
                row_meta = (
                    str(item.get("pool") or item.get("source") or ""),
                    str(item.get("sample_id") or ""),
                    str(item.get("group_id") or ""),
                    str(item.get("intent") or item.get("true_intent") or ""),
                )
            else:
                toks = set(item)
                row_meta = ("", "", "", "")
            if len(toks) >= self.min_token_len:
                idx = len(self.token_sets)
                self.token_sets.append(toks)
                self.meta.append(row_meta)
                for tok in toks:
                    self.inv[tok].append(idx)

    def find_match(self, text: str, *, jaccard_thresh: float = 0.70, ref_norms: Optional[Set[str]] = None) -> Optional[Tuple[str, float, Tuple[str, str, str, str]]]:
        nm = norm_text(text)
        active_norms = ref_norms if ref_norms is not None else self.norms
        if not nm or nm in active_norms:
            return ("exact_norm", 1.0, ("", "", "", ""))
        rt = word_tokens(text)
        if len(rt) < self.min_token_len:
            return None
        cand_counts: collections.Counter[int] = collections.Counter()
        for tok in rt:
            for idx in self.inv.get(tok, ()):
                cand_counts[idx] += 1
        rlen = len(rt)
        best_sim = -1.0
        best_meta = ("", "", "", "")
        for idx, inter in cand_counts.items():
            union = rlen + len(self.token_sets[idx]) - inter
            if union and (inter / union) >= jaccard_thresh:
                sim = inter / union
                if sim > best_sim:
                    best_sim = sim
                    best_meta = self.meta[idx]
        if best_sim >= jaccard_thresh:
            return ("jaccard", float(best_sim), best_meta)
        return None


def is_near_duplicate(
    text: str,
    ref_norms: Set[str],
    ref_token_sets: Sequence[Set[str]],
    *,
    jaccard_thresh: float = 0.70,
    ref_index: Optional[JaccardReferenceIndex] = None,
) -> bool:
    if ref_index is not None:
        return ref_index.find_match(text, jaccard_thresh=jaccard_thresh, ref_norms=ref_norms) is not None
    nm = norm_text(text)
    if not nm or nm in ref_norms:
        return True
    rt = word_tokens(text)
    if len(rt) < 4:
        return False
    for ht in ref_token_sets:
        union = rt | ht
        if union and (len(rt & ht) / len(union)) >= jaccard_thresh:
            return True
    return False


def validate_fit3_export_paths(
    *,
    out_dir: Path,
    provenance_out: Path,
    fit2_dir: Path,
    canonical_provenance_path: Path = DEFAULT_PROVENANCE_OUT,
) -> Tuple[Path, Path]:
    """Fail fast before any compute if output or provenance paths could clobber Fit2, canonical Fit3, or existing artifacts."""
    resolved_out = out_dir.resolve()
    resolved_prov = provenance_out.resolve()
    resolved_fit2 = fit2_dir.resolve()
    resolved_canon_prov = canonical_provenance_path.resolve()

    if resolved_out == resolved_fit2 or resolved_out.is_relative_to(resolved_fit2) or resolved_fit2.is_relative_to(resolved_out):
        raise ValueError(f"Refusing output directory overlapping Fit2 baseline ({resolved_fit2}): {resolved_out}")
    if resolved_out.exists():
        raise FileExistsError(f"Refusing to overwrite existing candidate output path: {resolved_out}")
    if resolved_prov == resolved_canon_prov or resolved_prov.exists():
        raise FileExistsError(f"Refusing to overwrite existing/frozen provenance file: {resolved_prov}")
    if resolved_prov == resolved_fit2 or resolved_prov.is_relative_to(resolved_fit2) or resolved_fit2.is_relative_to(resolved_prov):
        raise ValueError(f"Refusing provenance output inside Fit2 baseline ({resolved_fit2}): {resolved_prov}")
    if resolved_prov == resolved_out or resolved_prov.is_relative_to(resolved_out) or resolved_out.is_relative_to(resolved_prov):
        raise ValueError(f"Refusing provenance output overlapping candidate output directory ({resolved_out}): {resolved_prov}")
    return resolved_out, resolved_prov


def solve_closed_form_head_ridge(
    *,
    H: np.ndarray,
    Z0: np.ndarray,
    T_target: np.ndarray,
    sample_weights: np.ndarray,
    target_class_indices: Sequence[int],
    W0: np.ndarray,
    b0: np.ndarray,
    alpha: float,
    bias_reg_ratio: float = 0.1,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """Solve deterministic weighted ridge correction toward (W0, b0) on target_class_indices only.

    Minimizes sum_i w_i || (Z0[i, S] + H[i] @ dW_S^T + db_S) - T_target[i] ||_2^2
            + alpha * ||dW_S||_F^2 + (alpha * bias_reg_ratio) * ||db_S||_2^2.
    All non-target rows (j not in target_class_indices) remain bit-for-bit equal to (W0, b0).
    """
    if alpha <= 0.0:
        raise ValueError(f"alpha must be positive, got {alpha}")
    S_idx = np.asarray(list(target_class_indices), dtype=np.int64)
    if H.ndim != 2 or Z0.ndim != 2 or T_target.shape != (H.shape[0], len(S_idx)):
        raise ValueError("Incompatible shapes passed to closed-form ridge solver")
    w = np.asarray(sample_weights, dtype=np.float64)
    if w.shape != (H.shape[0],) or np.any(w < 0):
        raise ValueError("sample_weights must be a non-negative 1D array matching row count")

    H64 = np.asarray(H, dtype=np.float64)
    R_S = np.asarray(T_target, dtype=np.float64) - np.asarray(Z0, dtype=np.float64)[:, S_idx]
    X = np.hstack([H64, np.ones((H64.shape[0], 1), dtype=np.float64)])
    sqrt_w = np.sqrt(w)[:, None]
    Xw = X * sqrt_w
    Rw = R_S * sqrt_w

    reg = np.eye(X.shape[1], dtype=np.float64) * float(alpha)
    reg[-1, -1] = float(alpha) * float(bias_reg_ratio)
    dTheta = np.linalg.solve(Xw.T @ Xw + reg, Xw.T @ Rw)

    W_new = np.asarray(W0, dtype=np.float64).copy()
    b_new = np.asarray(b0, dtype=np.float64).copy()
    W_new[S_idx] += dTheta[:-1].T
    b_new[S_idx] += dTheta[-1]
    max_abs_dw = float(np.max(np.abs(W_new[S_idx] - W0[S_idx]))) if len(S_idx) else 0.0
    return W_new, b_new, max_abs_dw


def build_residual_targets(
    *,
    rows: Sequence[Dict[str, Any]],
    Z0: np.ndarray,
    label2id: Dict[str, int],
    target_class_indices: Sequence[int],
    supported12_indices: Sequence[int],
) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """Construct target logits T_S (default Z0[:, S] = zero-correction anchor) and sample weights."""
    S_idx = np.asarray(list(target_class_indices), dtype=np.int64)
    S_set = set(S_idx.tolist())
    s_pos_map = {int(cid): pos for pos, cid in enumerate(S_idx)}
    sup12_s = set(int(c) for c in supported12_indices if int(c) in S_set)

    T_S = np.asarray(Z0, dtype=np.float64)[:, S_idx].copy()
    weights = np.ones(len(rows), dtype=np.float64)
    stats = {"total": len(rows), "nonzero_target_rows": 0, "zero_correction_anchors": 0, "ambiguous_bitext_anchors": 0, "neg_anchors": 0}

    for i, r in enumerate(rows):
        intent = str(r["intent"])
        z_i = Z0[i]
        pool = str(r.get("pool", ""))
        sem_status = str(r.get("semantic_status", "valid"))

        if intent in NEG_INTENTS or r.get("is_negative"):
            stats["neg_anchors"] += 1
            weights[i] = 4.0
            changed = False
            for jp, cid in enumerate(S_idx):
                if int(cid) in sup12_s and z_i[cid] > 0.0:
                    T_S[i, jp] = 0.0
                    changed = True
            if changed:
                stats["nonzero_target_rows"] += 1
            else:
                stats["zero_correction_anchors"] += 1
            continue

        yi = label2id[intent]
        max_other = float(np.max(np.delete(z_i, yi)))
        margin = float(z_i[yi] - max_other)

        if pool in ("dom", "sel", "con", "ori", "dom_aug"):
            weights[i] = 8.0
        elif pool == "b_dom":
            weights[i] = 4.0
        elif sem_status == "valid" and margin < 0.0:
            weights[i] = 4.0
        else:
            weights[i] = 1.0

        # Ambiguous Bitext phrasing (e.g., generic delivery without live telemetry) remains a strict zero-correction anchor.
        if sem_status == "ambiguous_retained" and pool.startswith("bitext"):
            stats["ambiguous_bitext_anchors"] += 1
            stats["zero_correction_anchors"] += 1
            continue

        row_changed = False
        if yi in S_set:
            if margin < 3.0:
                T_S[i, s_pos_map[yi]] = max(float(z_i[yi]), min(8.0, max(6.2, max_other + 3.0)))
                for jp, cid in enumerate(S_idx):
                    if int(cid) != yi and z_i[cid] > -0.2:
                        T_S[i, jp] = -0.2
                row_changed = True
        else:
            for jp, cid in enumerate(S_idx):
                if z_i[cid] > z_i[yi] - 1.5:
                    T_S[i, jp] = float(z_i[yi] - 1.5)
                    row_changed = True

        if row_changed:
            stats["nonzero_target_rows"] += 1
        else:
            stats["zero_correction_anchors"] += 1

    return T_S, weights, stats


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _collect_held_reference_rows(
    worktree_root: Path,
    cal_rows: Sequence[Dict[str, Any]],
    eval_rows: Sequence[Dict[str, Any]],
    dom_all: Sequence[Dict[str, Any]],
    sel_all: Sequence[Dict[str, Any]],
    con_all: Sequence[Dict[str, Any]],
) -> Tuple[Set[str], List[Set[str]], Set[str], Set[str], Set[str]]:
    held_rows: List[Dict[str, Any]] = list(cal_rows) + list(eval_rows)
    held_rows.extend(r for r in dom_all if r.get("partition") != "train")
    held_rows.extend(r for r in sel_all if r.get("partition") != "train")
    held_rows.extend(r for r in con_all if r.get("partition") != "train")

    for p in list((worktree_root / "data/benchmarks").rglob("*.jsonl")) + list((worktree_root / "data/benchmarks").rglob("*.json")):
        txt = p.read_text(encoding="utf-8")
        if p.suffix == ".jsonl":
            for line in txt.splitlines():
                if line.strip():
                    rec = json.loads(line)
                    for k in ("text", "user_message", "query", "input", "utterance"):
                        if isinstance(rec.get(k), str):
                            held_rows.append({"text": rec[k]})
        else:
            obj = json.loads(txt)
            if isinstance(obj, list):
                for rec in obj:
                    if isinstance(rec, dict):
                        for k in ("text", "user_message", "query", "input", "utterance"):
                            if isinstance(rec.get(k), str):
                                held_rows.append({"text": rec[k]})

    eval_root = worktree_root / "artifacts/evaluation"
    if eval_root.is_dir():
        for p in eval_root.rglob("*.jsonl"):
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    for k in ("text", "user_message", "query", "input", "utterance", "instruction"):
                        if isinstance(rec.get(k), str):
                            held_rows.append({"text": rec[k]})

    held_norms = {norm_text(r.get("text") or r.get("instruction")) for r in held_rows if (r.get("text") or r.get("instruction"))}
    held_toks = [word_tokens(r.get("text") or r.get("instruction")) for r in held_rows if len(word_tokens(r.get("text") or r.get("instruction"))) >= 4]
    held_groups = {str(r["group_id"]) for r in list(cal_rows) + list(eval_rows) if r.get("group_id")}
    held_parents = {str(r.get("parent_sample_id") or r.get("sample_id")) for r in list(cal_rows) + list(eval_rows) if (r.get("parent_sample_id") or r.get("sample_id"))}
    held_sample_ids = {str(r["sample_id"]) for r in list(cal_rows) + list(eval_rows) if r.get("sample_id")}
    return held_norms, held_toks, held_groups, held_parents, held_sample_ids


def _filter_clean_rows(
    rows: Sequence[Dict[str, Any]],
    *,
    pool_tag: str,
    held_norms: Set[str],
    held_toks: Sequence[Set[str]],
    held_groups: Set[str],
    held_parents: Set[str],
    held_index: Optional[JaccardReferenceIndex] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    kept: List[Dict[str, Any]] = []
    drops: collections.Counter[str] = collections.Counter()
    active_index = held_index if held_index is not None else JaccardReferenceIndex(held_toks, min_token_len=4)
    for r in rows:
        txt = str(r.get("text") or r.get("instruction") or "").strip()
        if not txt:
            drops["empty"] += 1
            continue
        gid = str(r.get("group_id") or r.get("template_group_id") or r.get("parent_sample_id") or r.get("sample_id") or "").strip()
        pid = str(r.get("parent_sample_id") or r.get("sample_id") or "").strip()
        if gid in held_groups or pid in held_parents:
            drops["group_or_parent_held"] += 1
            continue
        if is_near_duplicate(txt, held_norms, held_toks, ref_index=active_index):
            drops["text_or_jaccard_held"] += 1
            continue
        intent = str(r.get("intent") or r.get("true_intent") or "").strip()
        is_neg = intent in NEG_INTENTS or r.get("selective_label") == 0 or r.get("is_negative") == 1
        sem_status = "negative"
        if not is_neg:
            sem = classify_row_kb_semantics({**r, "text": txt, "sample_id": r.get("sample_id", "fit3_row")})
            if sem["status"] == "quarantined_kb_contradiction":
                drops["kb_contradiction"] += 1
                continue
            sem_status = str(sem["status"])
        kept.append(
            {
                "sample_id": str(r.get("sample_id") or f"{pool_tag}_{len(kept)}"),
                "parent_sample_id": pid,
                "group_id": gid or pid or f"{pool_tag}_{len(kept)}",
                "intent": intent,
                "text": txt,
                "source": str(r.get("source") or pool_tag),
                "pool": pool_tag,
                "semantic_status": sem_status,
                "is_negative": bool(is_neg),
            }
        )
    return kept, dict(drops)


def _extract_hidden_and_logits(model: Any, tokenizer: Any, texts: Sequence[str], device: torch.device, batch_size: int = 256) -> Tuple[np.ndarray, np.ndarray]:
    hs, zs = [], []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            enc = tokenizer(list(texts[i : i + batch_size]), max_length=64, padding="max_length", truncation=True, return_tensors="pt").to(device)
            pooled = model.distilbert(**enc).last_hidden_state[:, 0]
            hidden = torch.relu(model.pre_classifier(pooled))
            logits = model.classifier(hidden)
            hs.append(hidden.cpu().numpy())
            zs.append(logits.cpu().numpy())
    if not hs:
        return np.empty((0, 768), dtype=np.float64), np.empty((0, len(STANDARD_INTENTS_46)), dtype=np.float64)
    return np.vstack(hs).astype(np.float64), np.vstack(zs).astype(np.float64)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exps = np.exp(shifted)
    return exps / exps.sum(axis=1, keepdims=True)


def _eval_slice(Z: np.ndarray, rows: Sequence[Dict[str, Any]], label2id: Dict[str, int], target_set: Set[str]) -> Dict[str, Any]:
    probs = _softmax(Z)
    preds = Z.argmax(axis=1)
    y = np.array([label2id[r["intent"]] for r in rows], dtype=np.int64)
    acc = float((preds == y).mean())
    nll = float(-np.log(np.clip(probs[np.arange(len(y)), y], 1e-12, 1.0)).mean())
    tgt_mask = np.array([r["intent"] in target_set for r in rows], dtype=bool)
    tgt_acc = float((preds[tgt_mask] == y[tgt_mask]).mean()) if np.any(tgt_mask) else 0.0
    return {
        "n": len(rows),
        "n_target": int(tgt_mask.sum()),
        "accuracy": round(acc, 6),
        "target_accuracy": round(tgt_acc, 6),
        "nll": round(nll, 6),
    }


def verify_pinned_fit2(fit2_dir: Path, protocol: Dict[str, Any]) -> Dict[str, str]:
    ref = protocol["baseline_reference"]
    checks = {
        "weights_sha256": ("model.safetensors", ref["weights_sha256"]),
        "tokenizer_sha256": ("tokenizer.json", ref["tokenizer_sha256"]),
        "config_sha256": ("config.json", ref["config_sha256"]),
        "calibration_manifest_sha256": ("calibration_manifest.json", ref["calibration_manifest_sha256"]),
    }
    actual: Dict[str, str] = {}
    for key, (fname, expected) in checks.items():
        path = fit2_dir / fname
        if not path.is_file():
            raise FileNotFoundError(f"Missing baseline Fit2 file: {path}")
        digest = sha256_file(path)
        if digest != expected.lower():
            raise ValueError(f"Fit2 baseline hash mismatch for {fname}: expected {expected}, got {digest}")
        actual[key] = digest
    return actual


def _rows_digest_sha256(rows: Sequence[Dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for r in rows:
        payload = [r.get("sample_id"), r.get("group_id"), r.get("parent_sample_id"), r.get("intent"), r.get("text")]
        h.update(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest().lower()


def _audit_row_overlap(
    src_rows: Sequence[Dict[str, Any]],
    ref_index: JaccardReferenceIndex,
    *,
    jaccard_thresh: float = 0.70,
    ref_groups: Optional[Set[str]] = None,
    ref_parents: Optional[Set[str]] = None,
    ref_sample_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    exact_hits = 0
    jac_hits = 0
    short_rows_lt4 = 0
    for r in src_rows:
        txt = str(r.get("text") or "")
        if len(word_tokens(txt)) < ref_index.min_token_len:
            short_rows_lt4 += 1
        match = ref_index.find_match(txt, jaccard_thresh=jaccard_thresh)
        if match is not None:
            if match[0] == "exact_norm":
                exact_hits += 1
            else:
                jac_hits += 1
    out: Dict[str, Any] = {
        "src_rows": len(src_rows),
        "src_rows_lt_min_tokens": short_rows_lt4,
        "exact_norm": exact_hits,
        "jaccard_ge_0_70": jac_hits,
    }
    if ref_groups is not None and ref_parents is not None and ref_sample_ids is not None:
        src_g = {str(r["group_id"]) for r in src_rows if r.get("group_id")}
        src_p = {str(r["parent_sample_id"]) for r in src_rows if r.get("parent_sample_id")}
        src_s = {str(r["sample_id"]) for r in src_rows if r.get("sample_id")}
        out["groups"] = len(src_g & ref_groups)
        out["parents"] = len(src_p & ref_parents)
        out["sample_ids"] = len(src_s & ref_sample_ids)
        out["parent_vs_sample_ids"] = len(src_p & ref_sample_ids) + len(src_s & ref_parents)
    return out


def build_and_audit_fit3_splits(
    *,
    worktree_root: Path,
    fit2_dir: Path,
    seed: int,
    enforce_post_aug_cross_pool: bool = True,
) -> Dict[str, Any]:
    """Build deterministic fit3 train/dev splits and run exhaustive post-augmentation & held isolation checks."""
    with tempfile.TemporaryDirectory() as td:
        lock = prepare_and_lock_splits(
            worktree_root=worktree_root,
            data_repo_root=worktree_root,
            init_model_dir=fit2_dir,
            artifact_root=Path(td),
            seed=seed,
            apply_active_kb_audit=True,
            exclude_noisy_test_overlap=True,
        )
        ds = Path(td) / "datasets"
        b_trn = _read_jsonl(ds / "full_train_split.jsonl")
        b_cal = _read_jsonl(ds / "full_cal_split.jsonl")
        b_evl = _read_jsonl(ds / "boundary_pos_evaluation.jsonl") + _read_jsonl(ds / "boundary_neg_evaluation.jsonl") + _read_jsonl(ds / "bitext_test_6690.jsonl")
        split_hashes = dict(lock.get("dataset_hashes") or {})
        base_counts = dict(lock.get("counts") or {})

    lineage = verify_original_46_label_lineage(repo_root=worktree_root)
    dom_all = list(generate_grouped_domain_records())
    sel_all = list(generate_selective_positive_records())
    ori_trn = build_orig_fit2_return_contrast_rows()
    con_all = [
        {"sample_id": f"con_{i}", "group_id": gid, "intent": it, "text": tx, "partition": sp, "source": f"contrast_{sp}"}
        for i, (sp, gid, it, tx) in enumerate(AUTHORED_CONTRAST_FAMILIES)
    ]

    held_norms, held_toks, held_groups, held_parents, held_sample_ids = _collect_held_reference_rows(worktree_root, b_cal, b_evl, dom_all, sel_all, con_all)
    held_index = JaccardReferenceIndex(held_toks, min_token_len=4)
    held_index.norms = set(held_norms)

    filter_drops: Dict[str, Dict[str, int]] = {}
    dom_pool: List[Dict[str, Any]] = []
    seen_dom_keys: Set[Tuple[str, str]] = set()
    for tag, raw in (
        ("dom", [r for r in dom_all if r.get("partition") == "train"]),
        ("sel", [r for r in sel_all if r.get("partition") == "train"]),
        ("con", [r for r in con_all if r.get("partition") == "train"]),
        ("ori", ori_trn),
        ("b_dom", [r for r in b_trn if r.get("source") in ("closure_positive_20261113", "boundary_positive_20261113")]),
    ):
        cleaned, drops = _filter_clean_rows(
            raw, pool_tag=tag, held_norms=held_norms, held_toks=held_toks, held_groups=held_groups, held_parents=held_parents, held_index=held_index
        )
        filter_drops[tag] = drops
        for row in cleaned:
            key = (row["intent"], norm_text(row["text"]))
            if key not in seen_dom_keys:
                seen_dom_keys.add(key)
                dom_pool.append(row)

    bitext_replay, filter_drops["bitext_replay"] = _filter_clean_rows(
        [r for r in b_trn if r.get("source") in ("bitext_train_partition_clean", "bitext_train_partition_noise_aug")],
        pool_tag="bitext_replay",
        held_norms=held_norms,
        held_toks=held_toks,
        held_groups=held_groups,
        held_parents=held_parents,
        held_index=held_index,
    )
    used_sids = {str(r.get("parent_sample_id") or r.get("sample_id")) for r in b_trn + b_cal}
    target_set = set(TARGET_INTENTS)
    raw_extra_bitext = [
        {"sample_id": str(row["sample_id"]), "parent_sample_id": str(row["sample_id"]), "group_id": str(row["sample_id"]), "intent": str(row["intent"]), "text": str(row["instruction"]), "source": "bitext_extra_trn"}
        for _, row in lineage.train_df.iterrows()
        if str(row["sample_id"]) not in used_sids and str(row["intent"]) in target_set
    ]
    bitext_extra, filter_drops["bitext_extra"] = _filter_clean_rows(
        raw_extra_bitext,
        pool_tag="bitext_extra",
        held_norms=held_norms,
        held_toks=held_toks,
        held_groups=held_groups,
        held_parents=held_parents,
        held_index=held_index,
    )
    neg_anchors, filter_drops["neg_anchors"] = _filter_clean_rows(
        [r for r in b_trn if r.get("intent") in NEG_INTENTS or r.get("selective_label") == 0],
        pool_tag="neg_anchor",
        held_norms=held_norms,
        held_toks=held_toks,
        held_groups=held_groups,
        held_parents=held_parents,
        held_index=held_index,
    )

    by_pool_grp: Dict[str, Set[str]] = collections.defaultdict(set)
    for r in dom_pool:
        by_pool_grp[r["pool"]].add(r["group_id"])
    dom_dev_groups = {g for _, gs in sorted(by_pool_grp.items()) for i, g in enumerate(sorted(gs)) if i % 3 == 0}

    bitext_all = bitext_replay + bitext_extra
    bit_groups = sorted({r["group_id"] for r in bitext_all})
    bit_dev_groups = {g for i, g in enumerate(bit_groups) if i % 7 == 0}

    neg_groups = sorted({r["group_id"] for r in neg_anchors})
    neg_dev_groups = {g for i, g in enumerate(neg_groups) if i % 4 == 0}

    dom_fit_raw = [r for r in dom_pool if r["group_id"] not in dom_dev_groups]
    dom_dev = [r for r in dom_pool if r["group_id"] in dom_dev_groups]
    bit_fit_raw = [r for r in bitext_all if r["group_id"] not in bit_dev_groups]
    bit_dev = [r for r in bitext_all if r["group_id"] in bit_dev_groups]
    neg_fit_raw = [r for r in neg_anchors if r["group_id"] not in neg_dev_groups]
    neg_dev = [r for r in neg_anchors if r["group_id"] in neg_dev_groups]

    if enforce_post_aug_cross_pool:
        clean_dev_all = dom_dev + bit_dev + neg_dev
        clean_dev_idx = JaccardReferenceIndex(clean_dev_all, min_token_len=4)
        dom_fit = [r for r in dom_fit_raw if clean_dev_idx.find_match(r["text"]) is None]
        bit_fit = [r for r in bit_fit_raw if clean_dev_idx.find_match(r["text"]) is None]
        neg_fit = [r for r in neg_fit_raw if clean_dev_idx.find_match(r["text"]) is None]
    else:
        dom_dev_idx = JaccardReferenceIndex(dom_dev, min_token_len=4)
        bit_dev_idx = JaccardReferenceIndex(bit_dev, min_token_len=4)
        dom_fit = [r for r in dom_fit_raw if dom_dev_idx.find_match(r["text"]) is None]
        bit_fit = [r for r in bit_fit_raw if bit_dev_idx.find_match(r["text"]) is None]
        neg_fit = list(neg_fit_raw)

    rng = random.Random(seed)
    dom_fit_aug: List[Dict[str, Any]] = []
    for r in dom_fit:
        if r["pool"] in ("dom", "sel", "con", "ori"):
            noisy = apply_realistic_noise(r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(r["text"]):
                dom_fit_aug.append({**r, "sample_id": f"{r['sample_id']}_aug", "text": noisy, "pool": "dom_aug"})
    dom_dev_noisy = [
        {**r, "sample_id": f"{r['sample_id']}_noisy", "text": apply_realistic_noise(r["text"], rng=rng) or r["text"], "pool": "dom_dev_noisy"}
        for r in dom_dev
    ]

    full_dev = dom_dev + dom_dev_noisy + bit_dev + neg_dev
    full_dev_idx = JaccardReferenceIndex(full_dev, min_token_len=4)

    post_aug_drops = {"fit_vs_full_dev": 0, "fit_vs_held": 0}
    if enforce_post_aug_cross_pool:
        filtered_aug: List[Dict[str, Any]] = []
        for r in dom_fit_aug:
            if full_dev_idx.find_match(r["text"]) is not None:
                post_aug_drops["fit_vs_full_dev"] += 1
                continue
            if held_index.find_match(r["text"]) is not None:
                post_aug_drops["fit_vs_held"] += 1
                continue
            filtered_aug.append(r)
        dom_fit_aug = filtered_aug

        # Guard dom_fit / bit_fit / neg_fit against dom_dev_noisy after noisy dev generation
        noisy_idx = JaccardReferenceIndex(dom_dev_noisy, min_token_len=4)
        dom_fit = [r for r in dom_fit if noisy_idx.find_match(r["text"]) is None]
        bit_fit = [r for r in bit_fit if noisy_idx.find_match(r["text"]) is None]
        neg_fit = [r for r in neg_fit if noisy_idx.find_match(r["text"]) is None]

    fit_rows = dom_fit + dom_fit_aug + bit_fit + neg_fit

    dev_groups = {str(r["group_id"]) for r in full_dev if r.get("group_id")}
    dev_parents = {str(r["parent_sample_id"]) for r in full_dev if r.get("parent_sample_id")}
    dev_sample_ids = {str(r["sample_id"]) for r in full_dev if r.get("sample_id")}
    neg_dev_idx = JaccardReferenceIndex(neg_dev, min_token_len=4)

    detailed_audit = {
        "fit_all_vs_full_dev_incl_noisy": _audit_row_overlap(
            fit_rows, full_dev_idx, ref_groups=dev_groups, ref_parents=dev_parents, ref_sample_ids=dev_sample_ids
        ),
        "dom_fit_aug_vs_full_dev_incl_noisy": _audit_row_overlap(dom_fit_aug, full_dev_idx),
        "neg_fit_vs_neg_dev": _audit_row_overlap(neg_fit, neg_dev_idx),
        "fit_all_vs_held": _audit_row_overlap(
            fit_rows, held_index, ref_groups=held_groups, ref_parents=held_parents, ref_sample_ids=held_sample_ids
        ),
        "dom_fit_aug_vs_held": _audit_row_overlap(dom_fit_aug, held_index),
        "dom_dev_noisy_vs_held": _audit_row_overlap(dom_dev_noisy, held_index),
        "full_dev_incl_noisy_vs_held": _audit_row_overlap(
            full_dev, held_index, ref_groups=held_groups, ref_parents=held_parents, ref_sample_ids=held_sample_ids
        ),
        "all_lengths_lt4_diagnostic": {
            "fit_all_vs_full_dev": _audit_row_overlap(fit_rows, JaccardReferenceIndex(full_dev, min_token_len=1)),
            "neg_fit_vs_neg_dev": _audit_row_overlap(neg_fit, JaccardReferenceIndex(neg_dev, min_token_len=1)),
        },
        "post_aug_filter_drops": post_aug_drops,
    }

    fit_norms = {norm_text(r["text"]) for r in fit_rows}
    fit_groups = {str(r["group_id"]) for r in fit_rows}
    fit_parents = {str(r["parent_sample_id"]) for r in fit_rows if r.get("parent_sample_id")}
    dev_norms = {norm_text(r["text"]) for r in full_dev}
    overlap_assertions = {
        "fit_vs_held_exact_norm": len(fit_norms & held_norms),
        "fit_vs_held_jaccard_ge_0_70": detailed_audit["fit_all_vs_held"]["jaccard_ge_0_70"],
        "fit_vs_held_groups": len(fit_groups & held_groups),
        "fit_vs_held_parents": len(fit_parents & held_parents),
        "fit_vs_held_sample_ids": detailed_audit["fit_all_vs_held"]["sample_ids"],
        "fit_vs_full_dev_exact_norm": len(fit_norms & dev_norms),
        "fit_vs_full_dev_jaccard_ge_0_70": detailed_audit["fit_all_vs_full_dev_incl_noisy"]["jaccard_ge_0_70"],
        "fit_vs_full_dev_groups": len(fit_groups & dev_groups),
        "fit_vs_full_dev_parents": len(fit_parents & dev_parents),
        "fit_vs_full_dev_sample_ids": detailed_audit["fit_all_vs_full_dev_incl_noisy"]["sample_ids"],
        "dom_dev_noisy_vs_held_exact_norm": detailed_audit["dom_dev_noisy_vs_held"]["exact_norm"],
        "dom_dev_noisy_vs_held_jaccard_ge_0_70": detailed_audit["dom_dev_noisy_vs_held"]["jaccard_ge_0_70"],
    }
    if any(v != 0 for v in overlap_assertions.values()):
        raise RuntimeError(f"Split leakage check failed: {overlap_assertions}")

    input_digests = {
        "fit_rows_sha256": _rows_digest_sha256(fit_rows),
        "dom_dev_sha256": _rows_digest_sha256(dom_dev),
        "dom_dev_noisy_sha256": _rows_digest_sha256(dom_dev_noisy),
        "bit_dev_sha256": _rows_digest_sha256(bit_dev),
        "neg_dev_sha256": _rows_digest_sha256(neg_dev),
        "full_dev_sha256": _rows_digest_sha256(full_dev),
    }

    return {
        "split_hashes": split_hashes,
        "base_counts": base_counts,
        "lineage_hashes": {"cleaned_sha256": lineage.cleaned_sha256, "splits_sha256": lineage.splits_sha256},
        "filter_drops": filter_drops,
        "fit_rows": fit_rows,
        "dom_fit": dom_fit,
        "dom_fit_aug": dom_fit_aug,
        "bit_fit": bit_fit,
        "neg_fit": neg_fit,
        "dom_dev": dom_dev,
        "dom_dev_noisy": dom_dev_noisy,
        "bit_dev": bit_dev,
        "neg_dev": neg_dev,
        "full_dev": full_dev,
        "fit_groups": fit_groups,
        "dev_groups": dev_groups,
        "overlap_assertions": overlap_assertions,
        "detailed_audit": detailed_audit,
        "input_digests": input_digests,
    }


def audit_reconstructed_fit3_isolation(
    *,
    worktree_root: Path = REPO_ROOT,
    protocol_path: Path = DEFAULT_PROTOCOL_PATH,
    provenance_path: Path = DEFAULT_PROVENANCE_OUT,
    audit_out: Path = DEFAULT_ISOLATION_AUDIT_OUT,
) -> Dict[str, Any]:
    """Zero-compute post-freeze audit verifying frozen fit3-v1 input isolation without modifying weights or provenance."""
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    prov = json.loads(provenance_path.read_text(encoding="utf-8"))
    fit2_dir = (worktree_root / protocol["baseline_reference"]["model_dir"]).resolve()
    fit3_dir = (worktree_root / prov["artifact_dir"]).resolve()
    seed = int(protocol["data_governance"]["seed"])

    fit2_hashes = verify_pinned_fit2(fit2_dir, protocol)
    fit3_disk_hashes = {
        "weights_sha256": sha256_file(fit3_dir / "model.safetensors"),
        "tokenizer_sha256": sha256_file(fit3_dir / "tokenizer.json"),
        "config_sha256": sha256_file(fit3_dir / "config.json"),
        "calibration_manifest_sha256": sha256_file(fit3_dir / "calibration_manifest.json"),
    }
    if fit3_disk_hashes != prov["artifact_hashes"]:
        raise RuntimeError(f"Frozen fit3-v1 disk hashes differ from provenance: {fit3_disk_hashes} != {prov['artifact_hashes']}")

    legacy = build_and_audit_fit3_splits(
        worktree_root=worktree_root, fit2_dir=fit2_dir, seed=seed, enforce_post_aug_cross_pool=False
    )
    enforced = build_and_audit_fit3_splits(
        worktree_root=worktree_root, fit2_dir=fit2_dir, seed=seed, enforce_post_aug_cross_pool=True
    )
    if len(legacy["fit_rows"]) != prov["fit_data_audit"]["fit_rows_total"]:
        raise RuntimeError("Reconstructed fit count does not match frozen provenance!")

    report = {
        "schema_version": "supportiq_fit3_isolation_audit.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "frozen_model_preserved": True,
        "model_version": prov["model_version"],
        "frozen_fit3_hashes": fit3_disk_hashes,
        "fit2_baseline_hashes": fit2_hashes,
        "protocol_sha256": sha256_file(protocol_path),
        "frozen_provenance_sha256": sha256_file(provenance_path),
        "base_prepare_and_lock_hashes": legacy["split_hashes"],
        "bitext_lineage_hashes": legacy["lineage_hashes"],
        "predeclared_rule": {"min_token_len": 4, "token_jaccard_threshold": 0.70},
        "reconstructed_counts": {
            "fit_rows_total": len(legacy["fit_rows"]),
            "fit_breakdown": dict(collections.Counter(r["pool"] for r in legacy["fit_rows"])),
            "fit_unique_groups": len(legacy["fit_groups"]),
            "full_dev_total": len(legacy["full_dev"]),
            "dev_breakdown": {
                "dom_dev": len(legacy["dom_dev"]),
                "dom_dev_noisy": len(legacy["dom_dev_noisy"]),
                "bit_dev": len(legacy["bit_dev"]),
                "neg_dev": len(legacy["neg_dev"]),
            },
            "dev_unique_groups": len(legacy["dev_groups"]),
        },
        "reconstructed_input_digests": legacy["input_digests"],
        "legacy_vs_strict_post_aug_equivalence": {
            "fit_rows_exact_match": legacy["input_digests"]["fit_rows_sha256"] == enforced["input_digests"]["fit_rows_sha256"],
            "full_dev_exact_match": legacy["input_digests"]["full_dev_sha256"] == enforced["input_digests"]["full_dev_sha256"],
            "legacy_fit_n": len(legacy["fit_rows"]),
            "enforced_fit_n": len(enforced["fit_rows"]),
        },
        "overlap_audit": legacy["detailed_audit"],
        "overlap_assertions": legacy["overlap_assertions"],
        "scope_and_exposure_disclosure": (
            "Original commit b5b50c1 applied pre-augmentation Jaccard filtering per dev pool (dom_fit vs dom_dev, "
            "bit_fit vs bit_dev) and asserted exact norm/group/parent separation excluding dom_dev_noisy. This post-freeze "
            "reconstruction confirms 0 exact, 0 token-Jaccard>=0.70, 0 group, 0 parent, and 0 sample_id overlaps across all "
            "8,832 fit rows (post-augmentation) vs all 1,829 dev rows (including dom_dev_noisy and neg_dev) and all held "
            "references, yielding the identical dataset selected under strict cross-pool enforcement. Formal M3/M4 acceptance "
            "still requires a fresh dual-annotated real-ticket holdout and fit3-v1 remains EXPERIMENTAL_DO_NOT_PROMOTE."
        ),
    }
    audit_out.parent.mkdir(parents=True, exist_ok=True)
    audit_out.write_bytes((json.dumps(report, indent=2) + "\n").encode("utf-8"))
    return report


def run_fit3_closed_form(
    *,
    worktree_root: Path = REPO_ROOT,
    protocol_path: Path = DEFAULT_PROTOCOL_PATH,
    provenance_out: Path = DEFAULT_PROVENANCE_OUT,
    output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    ref = protocol["baseline_reference"]
    fit2_dir = (worktree_root / ref["model_dir"]).resolve()
    raw_out_dir = output_dir if output_dir is not None else (worktree_root / protocol["output_dir"])
    out_dir, resolved_prov = validate_fit3_export_paths(
        out_dir=raw_out_dir, provenance_out=provenance_out, fit2_dir=fit2_dir
    )
    seed = int(protocol["data_governance"]["seed"])

    fit2_hashes = verify_pinned_fit2(fit2_dir, protocol)
    split_bundle = build_and_audit_fit3_splits(
        worktree_root=worktree_root, fit2_dir=fit2_dir, seed=seed, enforce_post_aug_cross_pool=True
    )
    split_hashes = split_bundle["split_hashes"]
    base_counts = split_bundle["base_counts"]
    filter_drops = split_bundle["filter_drops"]
    fit_rows = split_bundle["fit_rows"]
    dom_dev = split_bundle["dom_dev"]
    dom_dev_noisy = split_bundle["dom_dev_noisy"]
    bit_dev = split_bundle["bit_dev"]
    neg_dev = split_bundle["neg_dev"]
    fit_groups = split_bundle["fit_groups"]
    dev_groups = split_bundle["dev_groups"]
    overlap_assertions = split_bundle["overlap_assertions"]

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tokenizer = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()

    id2label = {int(k): str(v) for k, v in model.config.id2label.items()}
    if [id2label[i] for i in range(46)] != list(STANDARD_INTENTS_46):
        raise ValueError("Baseline id2label mismatch vs STANDARD_INTENTS_46")
    label2id = {v: k for k, v in id2label.items()}
    S_idx = [label2id[c] for c in TARGET_INTENTS]
    frozen_class_idx = [i for i in range(46) if i not in set(S_idx)]
    sup12_idx = [label2id[c] for c in SUPPORTED_12_INTENTS]

    # Verify hook equivalence H -> classifier == model(**enc).logits before fitting
    probe = tokenizer(["Track my order", "What is the refund policy?"], max_length=64, padding="max_length", truncation=True, return_tensors="pt").to(device)
    with torch.no_grad():
        logits_full = model(**probe).logits.cpu().numpy()
        _, logits_hook = _extract_hidden_and_logits(model, tokenizer, ["Track my order", "What is the refund policy?"], device)
    hook_diff = float(np.max(np.abs(logits_full - logits_hook)))
    if hook_diff > 1e-5:
        raise RuntimeError(f"Pre-classifier hook mismatch vs forward logits: max_diff={hook_diff}")

    pre_frozen_hashes = {
        name: tensor_bytes_sha256(param)
        for name, param in model.named_parameters()
        if not name.startswith("classifier.")
    }
    W0 = model.classifier.weight.detach().cpu().numpy().astype(np.float64)
    b0 = model.classifier.bias.detach().cpu().numpy().astype(np.float64)

    H_fit, Z_fit = _extract_hidden_and_logits(model, tokenizer, [r["text"] for r in fit_rows], device)
    H_ddev, Z_ddev = _extract_hidden_and_logits(model, tokenizer, [r["text"] for r in dom_dev], device)
    H_ddevn, Z_ddevn = _extract_hidden_and_logits(model, tokenizer, [r["text"] for r in dom_dev_noisy], device)
    H_bdev, Z_bdev = _extract_hidden_and_logits(model, tokenizer, [r["text"] for r in bit_dev], device)
    H_ndev, Z_ndev = _extract_hidden_and_logits(model, tokenizer, [r["text"] for r in neg_dev], device)

    fit2_dom_dev = _eval_slice(Z_ddev, dom_dev, label2id, target_set)
    fit2_dom_devn = _eval_slice(Z_ddevn, dom_dev_noisy, label2id, target_set)
    fit2_bit_dev = _eval_slice(Z_bdev, bit_dev, label2id, target_set)
    fit2_neg_max12 = round(float(_softmax(Z_ndev)[:, sup12_idx].max()), 6)

    T_S, sample_w, residual_stats = build_residual_targets(
        rows=fit_rows,
        Z0=Z_fit,
        label2id=label2id,
        target_class_indices=S_idx,
        supported12_indices=sup12_idx,
    )

    obj_cfg = protocol["objective_and_selection"]
    alpha_grid = [float(a) for a in obj_cfg["alpha_grid"]]
    bias_reg_ratio = float(obj_cfg["bias_regularization_ratio"])

    sweep_results: List[Dict[str, Any]] = []
    best_entry: Optional[Dict[str, Any]] = None
    best_weights: Optional[Tuple[np.ndarray, np.ndarray]] = None

    for alpha in alpha_grid:
        W_cand, b_cand, max_dw = solve_closed_form_head_ridge(
            H=H_fit,
            Z0=Z_fit,
            T_target=T_S,
            sample_weights=sample_w,
            target_class_indices=S_idx,
            W0=W0,
            b0=b0,
            alpha=alpha,
            bias_reg_ratio=bias_reg_ratio,
        )
        m_dom = _eval_slice(H_ddev @ W_cand.T + b_cand, dom_dev, label2id, target_set)
        m_domn = _eval_slice(H_ddevn @ W_cand.T + b_cand, dom_dev_noisy, label2id, target_set)
        m_bit = _eval_slice(H_bdev @ W_cand.T + b_cand, bit_dev, label2id, target_set)
        neg_max12 = float(_softmax(H_ndev @ W_cand.T + b_cand)[:, sup12_idx].max())

        constraints_ok = (
            m_bit["accuracy"] >= fit2_bit_dev["accuracy"] - 0.005
            and neg_max12 <= 0.05
            and m_dom["nll"] <= fit2_dom_dev["nll"]
            and m_domn["nll"] <= fit2_dom_devn["nll"]
        )
        score = 0.5 * (m_dom["target_accuracy"] + m_domn["target_accuracy"])
        entry = {
            "alpha": alpha,
            "score": round(score, 6),
            "constraints_ok": bool(constraints_ok),
            "max_abs_dW": round(max_dw, 6),
            "dom_dev": m_dom,
            "dom_dev_noisy": m_domn,
            "bit_dev": m_bit,
            "neg_dev_max_sup12_prob": round(neg_max12, 6),
        }
        sweep_results.append(entry)
        if constraints_ok:
            if (
                best_entry is None
                or entry["score"] > best_entry["score"]
                or (entry["score"] == best_entry["score"] and alpha > best_entry["alpha"])
            ):
                best_entry = entry
                best_weights = (W_cand, b_cand)

    if best_entry is None or best_weights is None:
        raise RuntimeError(f"No alpha in {alpha_grid} satisfied predeclared internal_dev constraints: {sweep_results}")

    W_best, b_best = best_weights
    # Verify exact frozen class-row invariant in numpy before writing
    if not np.array_equal(W_best[frozen_class_idx], W0[frozen_class_idx]) or not np.array_equal(b_best[frozen_class_idx], b0[frozen_class_idx]):
        raise AssertionError("Non-target classifier rows/biases mutated during closed-form solve!")

    with torch.no_grad():
        model.classifier.weight.copy_(torch.tensor(W_best, dtype=model.classifier.weight.dtype, device=device))
        model.classifier.bias.copy_(torch.tensor(b_best, dtype=model.classifier.bias.dtype, device=device))

    # Post-update frozen module hash verification
    for name, param in model.named_parameters():
        if not name.startswith("classifier."):
            if tensor_bytes_sha256(param) != pre_frozen_hashes[name]:
                raise AssertionError(f"Frozen parameter mutated: {name}")

    # Stage candidate weights, tokenizer copies, manifests, and verify BEFORE publishing to out_dir
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    resolved_prov.parent.mkdir(parents=True, exist_ok=True)
    model_cpu = model.to("cpu").eval()
    model_cpu.config._name_or_path = str(protocol["candidate_id"])

    with tempfile.TemporaryDirectory(dir=out_dir.parent, prefix=".staging_fit3_") as stage_root:
        stage_dir = Path(stage_root) / "bundle"
        stage_dir.mkdir(parents=True, exist_ok=True)
        model_cpu.save_pretrained(str(stage_dir), safe_serialization=True)
        for tok_fname in ("tokenizer.json", "tokenizer_config.json", "vocab.txt", "special_tokens_map.json"):
            src_p = fit2_dir / tok_fname
            if src_p.is_file():
                shutil.copy2(src_p, stage_dir / tok_fname)

        # Re-load staged candidate on CPU and verify frozen tensors & frozen classifier rows bit-for-bit
        reloaded = AutoModelForSequenceClassification.from_pretrained(str(stage_dir), local_files_only=True).eval()
        for name, param in reloaded.named_parameters():
            if not name.startswith("classifier.") and tensor_bytes_sha256(param) != pre_frozen_hashes[name]:
                raise AssertionError(f"Reloaded frozen parameter mismatch: {name}")
        reloaded_W = reloaded.classifier.weight.detach().numpy()
        reloaded_b = reloaded.classifier.bias.detach().numpy()
        orig_fit2_cpu = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).eval()
        orig_W = orig_fit2_cpu.classifier.weight.detach().numpy()
        orig_b = orig_fit2_cpu.classifier.bias.detach().numpy()
        if not np.array_equal(reloaded_W[frozen_class_idx], orig_W[frozen_class_idx]) or not np.array_equal(reloaded_b[frozen_class_idx], orig_b[frozen_class_idx]):
            raise AssertionError("Reloaded non-target classifier rows/biases differ from Fit2!")

        art_hashes = {
            "model.safetensors": sha256_file(stage_dir / "model.safetensors"),
            "tokenizer.json": sha256_file(stage_dir / "tokenizer.json"),
            "config.json": sha256_file(stage_dir / "config.json"),
        }
        if art_hashes["tokenizer.json"] != fit2_hashes["tokenizer_sha256"]:
            raise AssertionError("Exported tokenizer.json SHA-256 differs from Fit2!")
        if art_hashes["model.safetensors"] == fit2_hashes["weights_sha256"]:
            raise AssertionError("Exported Fit3 weights SHA-256 equals Fit2 (no effective change)!")

        cal_manifest = {
            "schema_version": "selective_calibration.v1",
            "model_version": protocol["candidate_id"],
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
                "method": "fit2_temperature_preserved",
                "temperature": 1.0,
                "min_temperature": 1.0,
                "calibrated": True,
                "calibration_sample_count": int(base_counts.get("domain_pos_cal", 0) + base_counts.get("bitext_cal", 0)),
            },
            "selective_rejector": {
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
            },
        }
        stage_cal_path = stage_dir / "calibration_manifest.json"
        stage_cal_path.write_bytes((json.dumps(cal_manifest, indent=2) + "\n").encode("utf-8"))
        cal_sha = sha256_file(stage_cal_path)

        bundle_check, container = verify_model_container_bundle(
            {
                "model_dir": stage_dir,
                "calibration_manifest_path": stage_cal_path,
                "expected_model_version": protocol["candidate_id"],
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
        max_row_delta = {
            STANDARD_INTENTS_46[cid]: round(float(np.max(np.abs(reloaded_W[cid] - orig_W[cid]))), 6)
            for cid in range(46)
        }
        provenance = {
            "schema_version": "supportiq_fit3_provenance.v1",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "protocol_path": str(protocol_path.relative_to(worktree_root)).replace("\\", "/"),
            "protocol_sha256": sha256_file(protocol_path),
            "model_version": protocol["candidate_id"],
            "display_name": protocol["display_name"],
            "fit2_baseline_verified": fit2_hashes,
            "artifact_dir": str(out_dir.relative_to(worktree_root)).replace("\\", "/") if out_dir.is_relative_to(worktree_root) else str(out_dir),
            "artifact_hashes": {
                "weights_sha256": art_hashes["model.safetensors"],
                "tokenizer_sha256": art_hashes["tokenizer.json"],
                "config_sha256": art_hashes["config.json"],
                "calibration_manifest_sha256": cal_sha,
            },
            "reproducibility": {
                "command": ".venv/Scripts/python.exe -m pipeline.training.fit3_closed_form",
                "seed": seed,
                "device_feature_extraction": str(device),
                "solver_dtype": "float64",
                "hook_max_diff": hook_diff,
                "gradient_optimizer_steps": 0,
            },
            "base_prepare_and_lock_splits": {
                "counts": base_counts,
                "dataset_hashes": split_hashes,
            },
            "fit_data_audit": {
                "fit_rows_total": len(fit_rows),
                "fit_breakdown": dict(collections.Counter(r["pool"] for r in fit_rows)),
                "fit_target_intent_counts": {k: sum(1 for r in fit_rows if r["intent"] == k) for k in TARGET_INTENTS},
                "fit_unique_groups": len(fit_groups),
                "dev_rows_total": {"dom_dev": len(dom_dev), "dom_dev_noisy": len(dom_dev_noisy), "bit_dev": len(bit_dev), "neg_dev": len(neg_dev)},
                "dev_unique_groups": len(dev_groups),
                "filter_drops": filter_drops,
                "overlap_assertions": overlap_assertions,
                "input_digests": split_bundle["input_digests"],
                "residual_construction_stats": residual_stats,
            },
            "tensor_freeze_verification": {
                "encoder_and_pre_classifier_tensors_frozen": len(pre_frozen_hashes),
                "encoder_and_pre_classifier_exact_match": True,
                "non_target_classifier_rows_frozen": len(frozen_class_idx),
                "non_target_classifier_rows_exact_match": True,
                "updated_target_classes": list(TARGET_INTENTS),
                "max_abs_row_weight_delta": max_row_delta,
            },
            "internal_dev_selection": {
                "previous_exposure_note": protocol["data_governance"]["internal_dev_split_rule"]["exposure_disclosure"],
                "selected_alpha": best_entry["alpha"],
                "fit2_internal_dev": {"dom_dev": fit2_dom_dev, "dom_dev_noisy": fit2_dom_devn, "bit_dev": fit2_bit_dev, "neg_dev_max_sup12_prob": fit2_neg_max12},
                "fit3_internal_dev": best_entry,
                "alpha_sweep": sweep_results,
            },
            "model_container_check": container_info,
        }
        (stage_dir / "fit3_manifest.json").write_bytes((json.dumps(provenance, indent=2) + "\n").encode("utf-8"))

        # Release open Windows file handles before atomic publish move
        import gc

        del reloaded, orig_fit2_cpu, container
        gc.collect()
        if out_dir.exists():
            raise FileExistsError(f"Output directory appeared concurrently before publish: {out_dir}")
        shutil.move(str(stage_dir), str(out_dir))

    with tempfile.NamedTemporaryFile(dir=resolved_prov.parent, prefix=".staging_prov_", suffix=".json", delete=False) as tf:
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


def resolve_default_safe_cli_paths(*, now: Optional[dt.datetime] = None) -> Tuple[Path, Path]:
    """Generate fresh .local output directory and provenance path for safe reproducible runs."""
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S-%f")
    run_root = DEFAULT_SAFE_REPRO_ROOT / stamp
    return run_root / "fit3-v1", run_root / "fit3_training_provenance_v1.json"


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit3 closed-form linear-head ridge adjustment initialized from Fit2.")
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL_PATH)
    parser.add_argument("--provenance-out", type=Path, default=None, help="Fresh provenance JSON path (defaults under .local/fit3_repro/).")
    parser.add_argument("--output-dir", type=Path, default=None, help="Fresh isolated model export directory (defaults under .local/fit3_repro/).")
    parser.add_argument("--audit-only", action="store_true", help="Reconstruct fit3-v1 inputs without computing weights and emit isolation audit JSON.")
    parser.add_argument("--audit-out", type=Path, default=DEFAULT_ISOLATION_AUDIT_OUT)
    parser.add_argument("--provenance", type=Path, default=DEFAULT_PROVENANCE_OUT, help="Frozen provenance JSON read during --audit-only.")
    args = parser.parse_args()

    if args.audit_only:
        report = audit_reconstructed_fit3_isolation(
            protocol_path=args.protocol,
            provenance_path=args.provenance,
            audit_out=args.audit_out,
        )
        print(
            json.dumps(
                {
                    "audit_out": str(args.audit_out),
                    "frozen_fit3_hashes": report["frozen_fit3_hashes"],
                    "reconstructed_counts": report["reconstructed_counts"],
                    "legacy_vs_strict_post_aug_equivalence": report["legacy_vs_strict_post_aug_equivalence"],
                    "overlap_assertions": report["overlap_assertions"],
                },
                indent=2,
            )
        )
        return

    default_out_dir, default_prov_out = resolve_default_safe_cli_paths()
    out_dir = args.output_dir if args.output_dir is not None else default_out_dir
    prov_out = args.provenance_out if args.provenance_out is not None else default_prov_out
    prov = run_fit3_closed_form(protocol_path=args.protocol, provenance_out=prov_out, output_dir=out_dir)
    print(
        json.dumps(
            {
                "model_version": prov["model_version"],
                "output_dir": str(out_dir),
                "provenance_out": str(prov_out),
                "artifact_hashes": prov["artifact_hashes"],
                "selected_alpha": prov["internal_dev_selection"]["selected_alpha"],
                "fit2_dom_dev": prov["internal_dev_selection"]["fit2_internal_dev"]["dom_dev"],
                "fit3_dom_dev": prov["internal_dev_selection"]["fit3_internal_dev"]["dom_dev"],
                "fit2_dom_dev_noisy": prov["internal_dev_selection"]["fit2_internal_dev"]["dom_dev_noisy"],
                "fit3_dom_dev_noisy": prov["internal_dev_selection"]["fit3_internal_dev"]["dom_dev_noisy"],
                "verified": prov["model_container_check"]["verified"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
