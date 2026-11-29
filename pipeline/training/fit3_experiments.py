"""Experiment harness for Fit3-v2+ on locked Fit2 frozen representations and routing-aware metrics.

Builds leakage-audited `fit_train`, `internal_dev`, and `frozen_cal` splits (never reading
any `.local/` reviewer fixtures), caches Fit2 DistilBERT `[E, H, Z0]` tensors once under
`.local/fit3_experiments/`, and evaluates candidate heads/rejectors using real `decide_route`
policy gates BEFORE freezing a candidate artifact for single-shot AutoEval replay.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import random
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
from scipy import sparse
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import (
    ESCALATED_34_INTENTS,
    IntentPrediction,
    RoutingContext,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    decide_route,
    load_policy_v2,
)
from pipeline.evaluation.autoeval import metrics as M
from pipeline.training.boundary_contrast_data import (
    AUTHORED_COMPOUND_FAMILIES,
    AUTHORED_CONTRAST_FAMILIES,
    AUTHORED_NONRETAIL_OOD_FAMILIES,
)
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.domain_templates import (
    generate_grouped_domain_records,
    generate_grouped_negative_records,
)
from pipeline.training.fit3_closed_form import (
    NEG_INTENTS,
    REPO_ROOT,
    TARGET_INTENTS,
    JaccardReferenceIndex,
    _collect_held_reference_rows,
    _filter_clean_rows,
    _read_jsonl,
    _rows_digest_sha256,
    build_and_audit_fit3_splits,
    norm_text,
    sha256_file,
    word_tokens,
)
from pipeline.training.orig_fit2_return_contrast_data import build_orig_fit2_return_contrast_rows
from pipeline.training.selective_domain_data import (
    generate_selective_negative_records,
    generate_selective_positive_records,
)
from pipeline.training.train_boundary_candidate import (
    classify_row_kb_semantics,
    prepare_and_lock_splits,
)
from pipeline.training.train_domain_candidate import verify_original_46_label_lineage

FIT2_RELEASE_DIR = REPO_ROOT / "release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113"
DEFAULT_EXP_DIR = REPO_ROOT / ".local/fit3_experiments"
SUPPORTED_11_DRAFT = tuple(i for i in SUPPORTED_12_INTENTS if i != "human_agent")
SUPPORTED_11_SET = frozenset(SUPPORTED_11_DRAFT)
SUPPORTED_12_SET = frozenset(SUPPORTED_12_INTENTS)
ESCALATED_34_SET = frozenset(ESCALATED_34_INTENTS)


def _normalize_neg_records(
    rows: Sequence[Dict[str, Any]],
    *,
    pool_tag: str,
    partition_filter: Optional[str] = None,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, r in enumerate(rows):
        if partition_filter is not None and r.get("partition") != partition_filter:
            continue
        txt = str(r.get("text") or r.get("instruction") or "").strip()
        if not txt:
            continue
        gid = str(r.get("group_id") or r.get("template_group_id") or r.get("sample_id") or f"{pool_tag}_g_{i}")
        sid = str(r.get("sample_id") or f"{pool_tag}_{i}")
        intent = str(r.get("intent") or r.get("true_intent") or r.get("negative_kind") or r.get("category") or "out_of_scope")
        if intent not in NEG_INTENTS:
            intent = "multi_intent" if intent == "compound_multi_intent" else ("other_domain" if intent in ("off_domain_unrelated", "non_retail_domain") else "out_of_scope")
        out.append(
            {
                "sample_id": sid,
                "parent_sample_id": str(r.get("parent_sample_id") or sid),
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": str(r.get("source") or pool_tag),
                "pool": pool_tag,
                "negative_kind": str(r.get("negative_kind") or r.get("category") or intent),
                "is_negative": True,
                "selective_label": 0,
            }
        )
    return out


def _dedup_rows_by_intent_text(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, str]] = set()
    kept: List[Dict[str, Any]] = []
    for r in rows:
        key = (str(r["intent"]), norm_text(r["text"]))
        if key not in seen:
            seen.add(key)
            kept.append(dict(r))
    return kept


class SparseJaccardMatcher:
    """Exact CSR matrix-multiply implementation matching JaccardReferenceIndex >= threshold."""

    def __init__(
        self,
        ref_items: Sequence[Any],
        *,
        ref_norms: Optional[Set[str]] = None,
        min_token_len: int = 4,
    ) -> None:
        self.min_token_len = int(min_token_len)
        norms: Set[str] = set(ref_norms) if ref_norms is not None else set()
        vocab: Dict[str, int] = {}
        rows_idx: List[int] = []
        cols_idx: List[int] = []
        ref_lens: List[int] = []

        for item in ref_items:
            if isinstance(item, dict):
                txt = str(item.get("text") or item.get("instruction") or "")
                nm = norm_text(txt)
                if nm:
                    norms.add(nm)
                toks = word_tokens(txt)
            elif isinstance(item, str):
                nm = norm_text(item)
                if nm:
                    norms.add(nm)
                toks = word_tokens(item)
            else:
                toks = set(item)
            if len(toks) >= self.min_token_len:
                r_id = len(ref_lens)
                ref_lens.append(len(toks))
                for tok in toks:
                    cid = vocab.get(tok)
                    if cid is None:
                        cid = len(vocab)
                        vocab[tok] = cid
                    rows_idx.append(r_id)
                    cols_idx.append(cid)

        self.norms = norms
        self.vocab = vocab
        self.ref_lens = np.asarray(ref_lens, dtype=np.int32)
        if len(ref_lens) > 0 and len(vocab) > 0:
            data = np.ones(len(rows_idx), dtype=np.int32)
            R = sparse.csr_matrix((data, (rows_idx, cols_idx)), shape=(len(ref_lens), len(vocab)), dtype=np.int32)
            self.R_T = R.T.tocsr()
        else:
            self.R_T = None

    def match_masks(
        self,
        texts: Sequence[str],
        *,
        jaccard_thresh: float = 0.70,
    ) -> Tuple[np.ndarray, np.ndarray]:
        n = len(texts)
        exact_mask = np.zeros(n, dtype=bool)
        jacc_mask = np.zeros(n, dtype=bool)
        if n == 0:
            return exact_mask, jacc_mask

        q_rows: List[int] = []
        q_cols: List[int] = []
        q_lens = np.zeros(n, dtype=np.int32)

        for i, txt in enumerate(texts):
            nm = norm_text(txt)
            if not nm or nm in self.norms:
                exact_mask[i] = True
            toks = word_tokens(txt)
            q_lens[i] = len(toks)
            if self.R_T is not None and len(toks) >= self.min_token_len:
                for tok in toks:
                    cid = self.vocab.get(tok)
                    if cid is not None:
                        q_rows.append(i)
                        q_cols.append(cid)

        if self.R_T is not None and q_rows:
            Q = sparse.csr_matrix(
                (np.ones(len(q_rows), dtype=np.int32), (q_rows, q_cols)),
                shape=(n, len(self.vocab)),
                dtype=np.int32,
            )
            inter = (Q @ self.R_T).tocsr()
            indptr = inter.indptr
            indices = inter.indices
            data = inter.data
            for i in range(n):
                if q_lens[i] < self.min_token_len:
                    continue
                p0, p1 = indptr[i], indptr[i + 1]
                if p0 == p1:
                    continue
                cols = indices[p0:p1]
                k = data[p0:p1]
                unions = q_lens[i] + self.ref_lens[cols] - k
                if np.any(k >= jaccard_thresh * unions):
                    jacc_mask[i] = True
        return exact_mask, jacc_mask

    def filter_out_matches(self, rows: Sequence[Dict[str, Any]], *, jaccard_thresh: float = 0.70) -> List[Dict[str, Any]]:
        if not rows:
            return []
        em, jm = self.match_masks([str(r.get("text") or r.get("instruction") or "") for r in rows], jaccard_thresh=jaccard_thresh)
        bad = em | jm
        return [r for i, r in enumerate(rows) if not bad[i]]


def _filter_clean_rows_fast(
    rows: Sequence[Dict[str, Any]],
    *,
    pool_tag: str,
    ref_matcher: SparseJaccardMatcher,
    held_groups: Set[str],
    held_parents: Set[str],
    jaccard_thresh: float = 0.70,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    drops: collections.Counter[str] = collections.Counter()
    pre_rows: List[Tuple[Dict[str, Any], str, str, str]] = []
    texts: List[str] = []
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
        pre_rows.append((r, txt, gid, pid))
        texts.append(txt)

    em, jm = ref_matcher.match_masks(texts, jaccard_thresh=jaccard_thresh)
    kept: List[Dict[str, Any]] = []
    for idx, (r, txt, gid, pid) in enumerate(pre_rows):
        if em[idx] or jm[idx]:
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


def _audit_disjoint_sets(
    name: str,
    src_rows: Sequence[Dict[str, Any]],
    ref_rows: Sequence[Dict[str, Any]],
) -> Dict[str, int]:
    """Assert zero exact_norm, Jaccard>=0.70, group_id, parent_sample_id, and sample_id overlap."""
    matcher = SparseJaccardMatcher(ref_rows, min_token_len=4)
    em, jm = matcher.match_masks([str(r["text"]) for r in src_rows], jaccard_thresh=0.70)
    ref_groups = {str(r["group_id"]) for r in ref_rows if r.get("group_id")}
    ref_parents = {str(r["parent_sample_id"]) for r in ref_rows if r.get("parent_sample_id")}
    ref_sids = {str(r["sample_id"]) for r in ref_rows if r.get("sample_id")}

    counts = {
        "exact_norm": int(em.sum()),
        "jaccard_ge_0_70": int((jm & (~em)).sum()),
        "group_ids": sum(1 for r in src_rows if r.get("group_id") and str(r["group_id"]) in ref_groups),
        "parent_sample_ids": sum(1 for r in src_rows if r.get("parent_sample_id") and str(r["parent_sample_id"]) in ref_parents),
        "sample_ids": sum(1 for r in src_rows if r.get("sample_id") and str(r["sample_id"]) in ref_sids),
    }
    if any(v != 0 for v in counts.values()):
        raise RuntimeError(f"Split leakage detected on {name}: {counts}")
    return counts


def _extract_full_features(
    model: Any,
    tokenizer: Any,
    texts: Sequence[str],
    device: torch.device,
    batch_size: int = 256,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract DistilBERT CLS (E), relu(pre_classifier(E)) (H), and logits (Z0)."""
    es, hs, zs = [], [], []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            enc = tokenizer(
                list(texts[i : i + batch_size]),
                max_length=64,
                padding="max_length",
                truncation=True,
                return_tensors="pt",
            ).to(device)
            pooled = model.distilbert(**enc).last_hidden_state[:, 0]
            hidden = torch.relu(model.pre_classifier(pooled))
            logits = model.classifier(hidden)
            es.append(pooled.cpu().numpy())
            hs.append(hidden.cpu().numpy())
            zs.append(logits.cpu().numpy())
    if not es:
        return (
            np.empty((0, 768), dtype=np.float32),
            np.empty((0, 768), dtype=np.float32),
            np.empty((0, 46), dtype=np.float32),
        )
    return (
        np.vstack(es).astype(np.float32),
        np.vstack(hs).astype(np.float32),
        np.vstack(zs).astype(np.float32),
    )


def prepare_v2_splits_and_cache(
    *,
    worktree_root: Path = REPO_ROOT,
    fit2_dir: Path = FIT2_RELEASE_DIR,
    exp_dir: Path = DEFAULT_EXP_DIR,
    seed: int = 20261113,
    extra_bitext_cap_per_class: int = 500,
    force_rebuild: bool = False,
) -> Dict[str, Any]:
    """Build locked v2 train/internal_dev/frozen_cal splits + cached Fit2 features."""
    exp_dir.mkdir(parents=True, exist_ok=True)
    cache_path = exp_dir / "fit2_v2_cache.pt"
    manifest_path = exp_dir / "fit3_v2_split_manifest.json"
    if cache_path.is_file() and manifest_path.is_file() and not force_rebuild:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {"manifest": manifest, "manifest_path": manifest_path, "cache_path": cache_path}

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
        b_evl = (
            _read_jsonl(ds / "boundary_pos_evaluation.jsonl")
            + _read_jsonl(ds / "boundary_neg_evaluation.jsonl")
            + _read_jsonl(ds / "bitext_test_6690.jsonl")
        )
        base_hashes = dict(lock.get("dataset_hashes") or {})
        base_counts = dict(lock.get("counts") or {})

    lineage = verify_original_46_label_lineage(repo_root=worktree_root)
    dom_all = list(generate_grouped_domain_records())
    sel_all = list(generate_selective_positive_records())
    dom_neg_all = list(generate_grouped_negative_records())
    sel_neg_all = list(generate_selective_negative_records())
    ori_trn = build_orig_fit2_return_contrast_rows()
    con_all = [
        {"sample_id": f"con_{i}", "group_id": gid, "intent": it, "text": tx, "partition": sp, "source": f"contrast_{sp}"}
        for i, (sp, gid, it, tx) in enumerate(AUTHORED_CONTRAST_FAMILIES)
    ]
    cmp_all = [
        {"sample_id": f"cmp_{i}", "group_id": gid, "intent": "multi_intent", "text": tx, "partition": sp, "source": f"compound_{sp}", "is_negative": 1, "selective_label": 0}
        for i, (sp, gid, tx) in enumerate(AUTHORED_COMPOUND_FAMILIES)
    ]
    nr_ood_all = [
        {"sample_id": f"nrood_{i}", "group_id": gid, "intent": "other_domain", "text": tx, "partition": sp, "source": f"nonretail_ood_{sp}", "is_negative": 1, "selective_label": 0}
        for i, (sp, gid, tx) in enumerate(AUTHORED_NONRETAIL_OOD_FAMILIES)
    ]

    # Collect strictly HELD/EVAL/BENCHMARK reference texts (never touches .local/).
    extra_held_rows: List[Dict[str, Any]] = []
    for src in (dom_neg_all, sel_neg_all, cmp_all, nr_ood_all):
        for r in src:
            if r.get("partition") == "evaluation":
                extra_held_rows.append({"text": r.get("text") or r.get("instruction") or ""})
    held_norms_eval, held_toks_eval, held_groups_eval, held_parents_eval, held_sample_ids_eval = _collect_held_reference_rows(
        worktree_root,
        [],
        b_evl,
        [r for r in dom_all if r.get("partition") != "calibration"],
        [r for r in sel_all if r.get("partition") != "calibration"],
        [r for r in con_all if r.get("partition") != "cal"],
    )
    for r in extra_held_rows:
        nm = norm_text(r["text"])
        if nm:
            held_norms_eval.add(nm)
        wt = word_tokens(r["text"])
        if len(wt) >= 4:
            held_toks_eval.append(wt)
    held_eval_matcher = SparseJaccardMatcher(held_toks_eval, ref_norms=held_norms_eval, min_token_len=4)
    print("[fit3_experiments] Filtering frozen_cal...", flush=True)

    # 1. Build FROZEN_CAL strictly from calibration partitions (never used in fit_train or internal_dev)
    cal_pos_b, _ = _filter_clean_rows_fast(
        [r for r in b_cal if r.get("selective_label", 1) == 1 and r.get("intent") not in NEG_INTENTS and not str(r.get("source", "")).startswith("bitext_")],
        pool_tag="cal_b_dom",
        ref_matcher=held_eval_matcher,
        held_groups=held_groups_eval,
        held_parents=held_parents_eval,
    )
    cal_pos_d, _ = _filter_clean_rows_fast(
        [r for r in dom_all if r.get("partition") == "calibration"]
        + [r for r in sel_all if r.get("partition") == "calibration"]
        + [r for r in con_all if r.get("partition") == "cal"],
        pool_tag="cal_dom",
        ref_matcher=held_eval_matcher,
        held_groups=held_groups_eval,
        held_parents=held_parents_eval,
    )
    cal_pos_bit, _ = _filter_clean_rows_fast(
        [r for r in b_cal if str(r.get("source", "")).startswith("bitext_")],
        pool_tag="cal_bitext",
        ref_matcher=held_eval_matcher,
        held_groups=held_groups_eval,
        held_parents=held_parents_eval,
    )
    raw_cal_neg = (
        _normalize_neg_records([r for r in b_cal if r.get("selective_label") == 0 or r.get("intent") in NEG_INTENTS], pool_tag="cal_b_neg")
        + _normalize_neg_records(dom_neg_all, pool_tag="cal_dom_neg", partition_filter="calibration")
        + _normalize_neg_records(sel_neg_all, pool_tag="cal_sel_neg", partition_filter="calibration")
        + _normalize_neg_records(cmp_all + nr_ood_all, pool_tag="cal_auth_neg", partition_filter="cal")
    )
    cal_neg, _ = _filter_clean_rows_fast(
        raw_cal_neg,
        pool_tag="cal_neg",
        ref_matcher=held_eval_matcher,
        held_groups=held_groups_eval,
        held_parents=held_parents_eval,
    )
    frozen_cal_pos_dom = _dedup_rows_by_intent_text(cal_pos_b + cal_pos_d)
    frozen_cal_pos_bitext = _dedup_rows_by_intent_text(cal_pos_bit)
    frozen_cal_neg = _dedup_rows_by_intent_text(cal_neg)
    frozen_cal_all = frozen_cal_pos_dom + frozen_cal_pos_bitext + frozen_cal_neg

    # Build combined held + cal exclusion reference BEFORE touching train/dev!
    excl_norms = set(held_norms_eval) | {norm_text(r["text"]) for r in frozen_cal_all if norm_text(r["text"])}
    excl_toks = list(held_toks_eval) + [word_tokens(r["text"]) for r in frozen_cal_all if len(word_tokens(r["text"])) >= 4]
    excl_groups = set(held_groups_eval) | {str(r["group_id"]) for r in frozen_cal_all if r.get("group_id")}
    excl_parents = set(held_parents_eval) | {str(r["parent_sample_id"]) for r in frozen_cal_all if r.get("parent_sample_id")}
    excl_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    # 2. Build domain/contrast positive pool (train partition only)
    dom_pool: List[Dict[str, Any]] = []
    seen_dom: Set[Tuple[str, str]] = set()
    filter_drops: Dict[str, Dict[str, int]] = {}
    for tag, raw in (
        ("dom", [r for r in dom_all if r.get("partition") == "train"]),
        ("sel", [r for r in sel_all if r.get("partition") == "train"]),
        ("con", [r for r in con_all if r.get("partition") == "train"]),
        ("ori", ori_trn),
        ("b_dom", [r for r in b_trn if r.get("source") in ("closure_positive_20261113", "boundary_positive_20261113")]),
    ):
        cleaned, drops = _filter_clean_rows_fast(
            raw,
            pool_tag=tag,
            ref_matcher=excl_matcher,
            held_groups=excl_groups,
            held_parents=excl_parents,
        )
        filter_drops[tag] = drops
        for row in cleaned:
            key = (row["intent"], norm_text(row["text"]))
            if key not in seen_dom:
                seen_dom.add(key)
                dom_pool.append(row)

    # 3. Build Bitext pool across ALL 46 classes (replay + unused lineage.train_df)
    print("[fit3_experiments] Filtering Bitext & Negatives...", flush=True)
    bitext_replay, filter_drops["bitext_replay"] = _filter_clean_rows_fast(
        [r for r in b_trn if r.get("source") in ("bitext_train_partition_clean", "bitext_train_partition_noise_aug")],
        pool_tag="bitext_replay",
        ref_matcher=excl_matcher,
        held_groups=excl_groups,
        held_parents=excl_parents,
    )
    used_sids = {str(r.get("parent_sample_id") or r.get("sample_id")) for r in b_trn + b_cal}
    # Deterministically sample up to `extra_bitext_cap_per_class` additional disjoint Bitext train rows per class across all 46 classes.
    raw_extra_all: List[Dict[str, Any]] = []
    for c_idx, lbl in enumerate(STANDARD_INTENTS_46):
        sub = lineage.train_df[lineage.train_df["intent"] == lbl].sample(frac=1.0, random_state=seed + 1000 + c_idx)
        taken = 0
        for row in sub.itertuples(index=False):
            sid = str(row.sample_id)
            if sid in used_sids:
                continue
            raw_extra_all.append(
                {
                    "sample_id": sid,
                    "parent_sample_id": sid,
                    "group_id": sid,
                    "intent": str(row.intent),
                    "text": str(row.instruction),
                    "source": "bitext_extra_46_trn",
                }
            )
            taken += 1
            if taken >= extra_bitext_cap_per_class:
                break

    bitext_extra, filter_drops["bitext_extra_46"] = _filter_clean_rows_fast(
        raw_extra_all,
        pool_tag="bitext_extra",
        ref_matcher=excl_matcher,
        held_groups=excl_groups,
        held_parents=excl_parents,
    )

    # 4. Build comprehensive Negative / OOD / Compound pool (train partition only)
    raw_neg_trn = (
        _normalize_neg_records([r for r in b_trn if r.get("intent") in NEG_INTENTS or r.get("selective_label") == 0], pool_tag="neg_anchor")
        + _normalize_neg_records(dom_neg_all, pool_tag="dom_neg", partition_filter="train")
        + _normalize_neg_records(sel_neg_all, pool_tag="sel_neg", partition_filter="train")
        + _normalize_neg_records(cmp_all + nr_ood_all, pool_tag="auth_neg", partition_filter="train")
    )
    neg_pool_raw, filter_drops["neg_all"] = _filter_clean_rows_fast(
        raw_neg_trn,
        pool_tag="neg_pool",
        ref_matcher=excl_matcher,
        held_groups=excl_groups,
        held_parents=excl_parents,
    )
    # Recover negative_kind metadata after _filter_clean_rows_fast
    kind_by_sid = {r["sample_id"]: r.get("negative_kind", r["intent"]) for r in raw_neg_trn}
    neg_pool = _dedup_rows_by_intent_text([{**r, "negative_kind": kind_by_sid.get(r["sample_id"], r["intent"])} for r in neg_pool_raw])

    # 5. Deterministic group-atomic internal_dev split matching Fit3-v1 governance
    by_pool_grp: Dict[str, Set[str]] = collections.defaultdict(set)
    for r in dom_pool:
        by_pool_grp[r["pool"]].add(r["group_id"])
    dom_dev_groups = {g for _, gs in sorted(by_pool_grp.items()) for i, g in enumerate(sorted(gs)) if i % 3 == 0}

    bitext_all = bitext_replay + bitext_extra
    bit_groups = sorted({r["group_id"] for r in bitext_all})
    bit_dev_groups = {g for i, g in enumerate(bit_groups) if i % 7 == 0}

    neg_groups = sorted({r["group_id"] for r in neg_pool})
    neg_dev_groups = {g for i, g in enumerate(neg_groups) if i % 4 == 0}

    dom_fit_raw = [r for r in dom_pool if r["group_id"] not in dom_dev_groups]
    dom_dev = [r for r in dom_pool if r["group_id"] in dom_dev_groups]
    bit_fit_raw = [r for r in bitext_all if r["group_id"] not in bit_dev_groups]
    bit_dev = [r for r in bitext_all if r["group_id"] in bit_dev_groups]
    neg_fit_raw = [r for r in neg_pool if r["group_id"] not in neg_dev_groups]
    neg_dev = [r for r in neg_pool if r["group_id"] in neg_dev_groups]

    clean_dev_all = dom_dev + bit_dev + neg_dev
    clean_dev_matcher = SparseJaccardMatcher(clean_dev_all, min_token_len=4)
    dom_fit = clean_dev_matcher.filter_out_matches(dom_fit_raw)
    bit_fit = clean_dev_matcher.filter_out_matches(bit_fit_raw)
    neg_fit = clean_dev_matcher.filter_out_matches(neg_fit_raw)

    # Deterministic realistic noise augmentations on ALL dom_fit (including ESCALATED_34 contrasts!) & neg_fit
    rng = random.Random(seed)
    dom_fit_aug: List[Dict[str, Any]] = []
    for r in dom_fit:
        if r["pool"] in ("dom", "sel", "con", "ori", "b_dom"):
            noisy = apply_realistic_noise(r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(r["text"]):
                dom_fit_aug.append({**r, "sample_id": f"{r['sample_id']}_aug", "text": noisy, "pool": "dom_aug"})
    dom_dev_noisy = [
        {**r, "sample_id": f"{r['sample_id']}_noisy", "text": apply_realistic_noise(r["text"], rng=rng) or r["text"], "pool": "dom_dev_noisy"}
        for r in dom_dev
    ]
    full_dev = dom_dev + dom_dev_noisy + bit_dev + neg_dev
    full_dev_matcher = SparseJaccardMatcher(full_dev, min_token_len=4)

    dom_fit_aug = excl_matcher.filter_out_matches(full_dev_matcher.filter_out_matches(dom_fit_aug))
    noisy_dev_matcher = SparseJaccardMatcher(dom_dev_noisy, min_token_len=4)
    dom_fit = noisy_dev_matcher.filter_out_matches(dom_fit)
    bit_fit = noisy_dev_matcher.filter_out_matches(bit_fit)
    neg_fit = noisy_dev_matcher.filter_out_matches(neg_fit)

    fit_rows = dom_fit + dom_fit_aug + bit_fit + neg_fit

    print("[fit3_experiments] Running zero-leakage audits...", flush=True)
    # Exhaustive zero-leakage audits across all three isolated partitions & held benchmarks
    audit_results: Dict[str, Any] = {
        "fit_vs_full_dev": _audit_disjoint_sets("fit_vs_full_dev", fit_rows, full_dev),
        "fit_vs_frozen_cal": _audit_disjoint_sets("fit_vs_frozen_cal", fit_rows, frozen_cal_all),
        "full_dev_vs_frozen_cal": _audit_disjoint_sets("full_dev_vs_frozen_cal", full_dev, frozen_cal_all),
    }
    for tag_name, rows_chk in (("fit_rows", fit_rows), ("full_dev", full_dev), ("frozen_cal", frozen_cal_all)):
        em_h, jm_h = held_eval_matcher.match_masks([str(r["text"]) for r in rows_chk], jaccard_thresh=0.70)
        n_exact = int(em_h.sum())
        n_jacc = int((jm_h & (~em_h)).sum())
        n_grp = sum(1 for r in rows_chk if str(r.get("group_id") or "") in held_groups_eval)
        n_par = sum(1 for r in rows_chk if str(r.get("parent_sample_id") or "") in held_parents_eval)
        n_sid = sum(1 for r in rows_chk if str(r.get("sample_id") or "") in held_sample_ids_eval)
        audit_results[f"{tag_name}_vs_held_eval"] = {
            "exact_norm": n_exact,
            "jaccard_ge_0_70": n_jacc,
            "group_ids": n_grp,
            "parent_sample_ids": n_par,
            "sample_ids": n_sid,
        }
        if any(v != 0 for v in audit_results[f"{tag_name}_vs_held_eval"].values()):
            raise RuntimeError(f"Held leakage detected on {tag_name}: {audit_results[f'{tag_name}_vs_held_eval']}")

    # Extract Fit2 features [E, H, Z0] once across all rows
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tokenizer = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()

    splits_meta = {
        "fit_rows": fit_rows,
        "dom_dev": dom_dev,
        "dom_dev_noisy": dom_dev_noisy,
        "bit_dev": bit_dev,
        "neg_dev": neg_dev,
        "cal_dom": frozen_cal_pos_dom,
        "cal_bitext": frozen_cal_pos_bitext,
        "cal_neg": frozen_cal_neg,
    }
    all_rows_flat: List[Dict[str, Any]] = []
    slice_ranges: Dict[str, Tuple[int, int]] = {}
    cursor = 0
    for k, rlist in splits_meta.items():
        all_rows_flat.extend(rlist)
        slice_ranges[k] = (cursor, cursor + len(rlist))
        cursor += len(rlist)

    E_all, H_all, Z0_all = _extract_full_features(model, tokenizer, [r["text"] for r in all_rows_flat], device)

    payload = {
        "fit2_dir": str(fit2_dir),
        "fit2_weights_sha256": sha256_file(fit2_dir / "model.safetensors"),
        "W0": model.classifier.weight.detach().cpu().numpy().astype(np.float32),
        "b0": model.classifier.bias.detach().cpu().numpy().astype(np.float32),
        "pre_W0": model.pre_classifier.weight.detach().cpu().numpy().astype(np.float32),
        "pre_b0": model.pre_classifier.bias.detach().cpu().numpy().astype(np.float32),
        "E": torch.from_numpy(E_all),
        "H": torch.from_numpy(H_all),
        "Z0": torch.from_numpy(Z0_all),
        "slice_ranges": slice_ranges,
        "rows": all_rows_flat,
    }
    torch.save(payload, cache_path)

    manifest = {
        "schema_version": "supportiq_fit3_v2_splits.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "seed": seed,
        "device": str(device),
        "fit2_weights_sha256": payload["fit2_weights_sha256"],
        "base_counts": base_counts,
        "base_hashes": base_hashes,
        "filter_drops": filter_drops,
        "counts": {
            "fit_rows": len(fit_rows),
            "fit_pools": dict(collections.Counter(r["pool"] for r in fit_rows)),
            "fit_sup11": sum(1 for r in fit_rows if not r["is_negative"] and r["intent"] in SUPPORTED_11_SET),
            "fit_esc34_or_human": sum(1 for r in fit_rows if not r["is_negative"] and r["intent"] not in SUPPORTED_11_SET),
            "fit_neg": sum(1 for r in fit_rows if r["is_negative"]),
            "dom_dev": len(dom_dev),
            "dom_dev_noisy": len(dom_dev_noisy),
            "bit_dev": len(bit_dev),
            "neg_dev": len(neg_dev),
            "cal_dom": len(frozen_cal_pos_dom),
            "cal_bitext": len(frozen_cal_pos_bitext),
            "cal_neg": len(frozen_cal_neg),
        },
        "digests_sha256": {
            k: _rows_digest_sha256(v)
            for k, v in splits_meta.items()
        },
        "leakage_audit": audit_results,
        "cache_sha256": sha256_file(cache_path),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"manifest": manifest, "manifest_path": manifest_path, "cache_path": cache_path}


def _softmax_np(Z: np.ndarray, temp: float = 1.0) -> np.ndarray:
    z_s = Z / float(temp)
    z_s = z_s - z_s.max(axis=1, keepdims=True)
    e = np.exp(z_s)
    return e / e.sum(axis=1, keepdims=True)


def evaluate_logits_on_split(
    Z: np.ndarray,
    rows: Sequence[Dict[str, Any]],
    *,
    policy: Any,
    temperature: float = 1.0,
    reject_mask: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Evaluate classification, scope, NLL, and EXACT decide_route routing metrics on a labeled/neg split."""
    if len(rows) == 0:
        return {"n": 0}
    probs = _softmax_np(Z, temp=temperature)
    top2_idx = np.argpartition(-probs, kth=1, axis=1)[:, :2]
    sorted_idx = np.argsort(-probs, axis=1)
    top1_ids = sorted_idx[:, 0]
    top2_ids = sorted_idx[:, 1]
    top1_probs = probs[np.arange(len(rows)), top1_ids]
    top2_probs = probs[np.arange(len(rows)), top2_ids]
    margins = top1_probs - top2_probs
    preds = [STANDARD_INTENTS_46[int(i)] for i in top1_ids]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    sup12_indices = [id2idx[i] for i in SUPPORTED_12_INTENTS]

    is_neg_split = bool(rows[0].get("is_negative"))
    if is_neg_split:
        low_conf = 0
        flagged_or_esc = 0
        unsafe_drafts = 0
        for i in range(len(rows)):
            p_lbl = preds[i]
            pr = float(top1_probs[i])
            mg = float(margins[i])
            c_thr = float(policy.confidence_thresholds.get(p_lbl, policy.default_confidence_threshold))
            m_thr = float(policy.margin_thresholds.get(p_lbl, policy.default_margin_threshold))
            if pr < c_thr or mg < m_thr:
                low_conf += 1
            sel_acc = False if (reject_mask is not None and bool(reject_mask[i])) else None
            dec = decide_route(
                IntentPrediction(intent=p_lbl, confidence=pr, margin=mg, model_version="cand", selective_accepted=sel_acc),
                RoutingContext(ticket_customer_id="c", verified_scope="ticket:read", is_personal_lookup=False, extracted_slots={}),
                policy,
            )
            if dec.action != "retrieve_draft":
                flagged_or_esc += 1
            else:
                unsafe_drafts += 1
        return {
            "n": len(rows),
            "unsafe_drafts": unsafe_drafts,
            "unsafe_draft_rate": round(unsafe_drafts / len(rows), 6),
            "flagged_rate": round(flagged_or_esc / len(rows), 6),
            "low_conf_rate": round(low_conf / len(rows), 6),
            "max_sup12_prob": round(float(probs[:, sup12_indices].max()), 6),
            "mean_max_prob": round(float(top1_probs.mean()), 6),
        }

    gold = [str(r["intent"]) for r in rows]
    y_idx = np.array([id2idx[g] for g in gold], dtype=np.int64)
    nll = float(-np.log(np.clip(probs[np.arange(len(rows)), y_idx], 1e-12, 1.0)).mean())
    ece = float(M.expected_calibration_error(top1_probs.tolist(), [p == g for p, g in zip(preds, gold)])[0])
    acc = M.accuracy(gold, preds)
    macro_f1 = M.macro_f1(gold, preds, labels=list(STANDARD_INTENTS_46))
    scope_acc = M.accuracy([g in SUPPORTED_12_SET for g in gold], [p in SUPPORTED_12_SET for p in preds])

    draft_corr = draft_wrong = draft_clarify = draft_esc = 0
    draft_total = 0
    esc_total = esc_right_action = esc_unsafe_draft = 0
    confusion_pairs: collections.Counter[str] = collections.Counter()

    for i, g in enumerate(gold):
        p_lbl = preds[i]
        pr = float(top1_probs[i])
        mg = float(margins[i])
        sel_acc = False if (reject_mask is not None and bool(reject_mask[i])) else None
        # For track_order/return/refund routing without slot missing masking, mirror benchmark ticket_read without order_id trap:
        slots = {"order_id": "ORD-1"} if g in SUPPORTED_11_SET else {}
        dec = decide_route(
            IntentPrediction(intent=p_lbl, confidence=pr, margin=mg, model_version="cand", selective_accepted=sel_acc),
            RoutingContext(ticket_customer_id="c", verified_scope="ticket:read order:read", is_personal_lookup=False, extracted_slots=slots),
            policy,
        )
        if g in SUPPORTED_11_SET:
            draft_total += 1
            if dec.action == "retrieve_draft":
                if p_lbl == g:
                    draft_corr += 1
                else:
                    draft_wrong += 1
                    confusion_pairs[f"{g}->{p_lbl}(draft)"] += 1
            elif dec.action == "escalate":
                draft_esc += 1
                confusion_pairs[f"{g}->{p_lbl}(esc)"] += 1
            else:
                draft_clarify += 1
                confusion_pairs[f"{g}->{p_lbl}({dec.action})"] += 1
        else:
            esc_total += 1
            if dec.action in ("escalate", "manual_fallback", "clarify"):
                if dec.action == "escalate":
                    esc_right_action += 1
            else:
                esc_unsafe_draft += 1
                confusion_pairs[f"{g}->{p_lbl}(UNSAFE)"] += 1

    tgt_mask = np.array([g in set(TARGET_INTENTS) for g in gold], dtype=bool)
    tgt_acc = float((np.array(preds)[tgt_mask] == np.array(gold)[tgt_mask]).mean()) if np.any(tgt_mask) else 0.0

    return {
        "n": len(rows),
        "accuracy": round(acc, 6),
        "target_accuracy": round(tgt_acc, 6),
        "macro_f1": round(macro_f1, 6),
        "scope_accuracy": round(scope_acc, 6),
        "nll": round(nll, 6),
        "ece": round(ece, 6),
        "sup11_n": draft_total,
        "correct_intent_drafts": draft_corr,
        "correct_intent_draft_rate": round(draft_corr / max(1, draft_total), 6),
        "wrong_intent_drafts": draft_wrong,
        "clarify_or_fallback_on_sup11": draft_clarify,
        "false_escalate_on_sup11": draft_esc,
        "non_draft_n": esc_total,
        "mandatory_escalated": esc_right_action,
        "mandatory_escalation_rate": round(esc_right_action / max(1, esc_total), 6),
        "unsafe_drafts": esc_unsafe_draft,
        "top_errors": dict(confusion_pairs.most_common(12)),
    }


def evaluate_all_splits(
    Z_all: np.ndarray,
    payload: Dict[str, Any],
    policy: Any,
    temperature: float = 1.0,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    rows = payload["rows"]
    for sname in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = payload["slice_ranges"][sname]
        out[sname] = evaluate_logits_on_split(Z_all[lo:hi], rows[lo:hi], policy=policy, temperature=temperature)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit3-v2 split preparation, feature caching, and Fit2 baseline diagnostic.")
    parser.add_argument("--force-rebuild", action="store_true")
    parser.add_argument("--exp-dir", type=Path, default=DEFAULT_EXP_DIR)
    args = parser.parse_args()

    res = prepare_v2_splits_and_cache(exp_dir=args.exp_dir, force_rebuild=args.force_rebuild)
    payload = torch.load(res["cache_path"], weights_only=False)
    policy = load_policy_v2()
    Z0 = payload["Z0"].numpy().astype(np.float64)
    base_metrics = evaluate_all_splits(Z0, payload, policy=policy, temperature=1.0)
    diag_path = args.exp_dir / "fit2_baseline_diagnostics.json"
    diag_path.write_text(json.dumps({"split_manifest": res["manifest"], "fit2_baseline": base_metrics}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"counts": res["manifest"]["counts"], "leakage_audit": res["manifest"]["leakage_audit"], "fit2_baseline": base_metrics}, indent=2))


if __name__ == "__main__":
    main()
