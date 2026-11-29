"""Wave 14: Exact Fit3-v5 recipe + full Wave 8/9 online-return (`dom_rpo~70` + `ambiguous_drop_kl`).

Synthesizes the exact A/B findings across `fit3-v5`, `fit3-v7..v11`:
  - `fit3-v5` achieved `FA=10/12`, `API benchmark=71/88 (+4)`, `ECE=0.0442`, and `0` regressions,
    failing ONLY `uns-return_product_online-01` because it lacked `v6_rpo` + `V7_SHORT_RPO_CONTRASTS`
    and `ambiguous_drop_kl` on the 16 online-return Bitext conflicts.
  - Adding `v6_rpo` (`V6_EXTRA_POLICY_CONTRASTS` filtered to `return_product_online`) +
    `V7_SHORT_RPO_CONTRASTS` + `ambiguous_drop_kl` yielded `ml_unsafe_drafts=0` in ALL 4 runs
    (`fit3-v7..v10`), whereas omitting `v6_rpo` + adding `V13_FOCUSED_COMPOUND_NEGS` (`fit3-v11`)
    regressed both `uns-return_product_online-01` and `request_refund` / `ECE`.
  - Wave 14 keeps `fit3-v5`'s exact contrast/negative clean base (no shipping/refund compound negs),
    adds ONLY `v6_rpo` + `V7_SHORT_RPO_CONTRASTS` + 2 neutral Track/Card multi-intent negatives,
    and tests `epochs=4` with exact `fit3-v5` vs `fit3-v9` class weighting.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.boundary_contrast_data import (
    AUTHORED_COMPOUND_FAMILIES,
    AUTHORED_CONTRAST_FAMILIES,
    AUTHORED_NONRETAIL_OOD_FAMILIES,
)
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.domain_templates import generate_grouped_domain_records, generate_grouped_negative_records
from pipeline.training.fit3_closed_form import REPO_ROOT, norm_text, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _extract_full_features,
    _read_jsonl,
    evaluate_all_splits,
)
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave4 import _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave6_enc import V4_TRAIN_NEG_CONTRASTS, V4_TRAIN_POLICY_CONTRASTS
from pipeline.training.fit3_wave7 import V5_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave8 import V6_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave9 import _FUZZY_RETURN_ONLINE_RE, V7_SHORT_RPO_CONTRASTS
from pipeline.training.fit3_wave11 import _combined_dom_ece, train_encoder_v11
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits

# Neutral compound negatives excluding refund / free-shipping terms that softened FA cases
V14_NEUTRAL_COMPOUND_NEGS: Tuple[Tuple[str, str, str], ...] = (
    ("v14_neg_mi_01", "multi_intent", "Track order #11820 today and also cancel the duplicate headset checkout from five minutes ago."),
    ("v14_neg_mi_02", "multi_intent", "Confirm why my card was charged twice at checkout and change the shipping address on my pending parcel."),
)


def _validate_wave14_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 12):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def build_v10_enriched_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v10_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Build v10 cache: fit3-v5 clean base + full v6/v7 online-return contrasts + ambiguous_drop_kl."""
    base_payload = torch.load(base_cache_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(base_payload["rows"])
    lo_f, hi_f = base_payload["slice_ranges"]["fit_rows"]
    fit_orig_raw = rows[lo_f:hi_f]

    fit_orig: List[Dict[str, Any]] = []
    marked_drop_kl = 0
    for r in fit_orig_raw:
        rc = dict(r)
        txt_l = rc["text"].lower()
        if (
            rc["intent"] == "return_policy"
            and rc["pool"].startswith("bitext")
            and _FUZZY_RETURN_ONLINE_RE.search(rc["text"])
            and not _POLICY_WINDOW_OR_COND_RE.search(rc["text"])
        ):
            rc["semantic_status"] = "ambiguous_drop_kl"
            marked_drop_kl += 1
        elif rc["intent"] == "return_product" and ("online return form" in txt_l or "online return claim" in txt_l):
            rc["semantic_status"] = "ambiguous_drop_kl"
            marked_drop_kl += 1
        fit_orig.append(rc)

    with tempfile.TemporaryDirectory() as td:
        prepare_and_lock_splits(
            worktree_root=REPO_ROOT,
            data_repo_root=REPO_ROOT,
            init_model_dir=fit2_dir,
            artifact_root=Path(td),
            seed=seed,
            apply_active_kb_audit=True,
            exclude_noisy_test_overlap=True,
        )
        ds = Path(td) / "datasets"
        b_evl = (
            _read_jsonl(ds / "boundary_pos_evaluation.jsonl")
            + _read_jsonl(ds / "boundary_neg_evaluation.jsonl")
            + _read_jsonl(ds / "bitext_test_6690.jsonl")
        )

    held_norms, held_toks, _, _, _ = _collect_held_reference_rows(
        REPO_ROOT,
        [],
        b_evl,
        [r for r in generate_grouped_domain_records() if r.get("partition") != "calibration"],
        [r for r in generate_selective_positive_records() if r.get("partition") != "calibration"],
        [{"text": tx, "partition": sp} for sp, _, _, tx in AUTHORED_CONTRAST_FAMILIES if sp != "cal"],
    )
    for src in (generate_grouped_negative_records(), generate_selective_negative_records()):
        for r in src:
            if r.get("partition") == "evaluation":
                nm = norm_text(r.get("instruction") or r.get("text"))
                if nm:
                    held_norms.add(nm)
                wt = word_tokens(r.get("instruction") or r.get("text"))
                if len(wt) >= 4:
                    held_toks.append(wt)
    for sp, _, tx in AUTHORED_COMPOUND_FAMILIES + AUTHORED_NONRETAIL_OOD_FAMILIES:
        if sp == "eval":
            held_norms.add(norm_text(tx))
            if len(word_tokens(tx)) >= 4:
                held_toks.append(word_tokens(tx))

    non_fit_rows: List[Dict[str, Any]] = []
    for k, (lo, hi) in base_payload["slice_ranges"].items():
        if k != "fit_rows":
            non_fit_rows.extend(rows[lo:hi])

    excl_norms = set(held_norms) | {norm_text(r["text"]) for r in non_fit_rows} | {norm_text(r["text"]) for r in fit_orig}
    excl_toks = list(held_toks) + [word_tokens(r["text"]) for r in non_fit_rows if len(word_tokens(r["text"])) >= 4]
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    v4_kept = [(g, it, tx) for g, it, tx in V4_TRAIN_POLICY_CONTRASTS if not (g == "v4_ord_03" and it == "wrong_item")]
    v6_rpo_only = [row for row in V6_EXTRA_POLICY_CONTRASTS if row[1] == "return_product_online"]
    all_pol = v4_kept + list(V5_EXTRA_POLICY_CONTRASTS) + v6_rpo_only + list(V7_SHORT_RPO_CONTRASTS)
    all_neg = list(V4_TRAIN_NEG_CONTRASTS) + list(V14_NEUTRAL_COMPOUND_NEGS)

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(all_pol):
        row = {
            "sample_id": f"v14_pol_con_{i:03d}",
            "parent_sample_id": f"v14_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v12_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v14_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(all_neg):
        new_clean.append(
            {
                "sample_id": f"v14_neg_con_{i:03d}",
                "parent_sample_id": f"v14_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v12_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    rng = random.Random(seed + 1414)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        repeats = 2 if src_r["is_negative"] else 1
        for k_rep in range(repeats):
            noisy = apply_realistic_noise(src_r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(src_r["text"]):
                extra_noisy.append(
                    {
                        **src_r,
                        "sample_id": f"{src_r['sample_id']}_v14aug{k_rep}",
                        "text": noisy,
                        "pool": "neg_pool" if src_r["is_negative"] else "dom_aug",
                    }
                )
    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.56)
    print(f"[wave14] marked_drop_kl={marked_drop_kl}, added {len(added_rows)} TRAIN-only rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    mdl = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    E_add, H_add, Z0_add = _extract_full_features(mdl, tok, [r["text"] for r in added_rows], device)

    new_rows = list(fit_orig) + added_rows
    new_E_list = [base_payload["E"][lo_f:hi_f], torch.from_numpy(E_add)]
    new_H_list = [base_payload["H"][lo_f:hi_f], torch.from_numpy(H_add)]
    new_Z_list = [base_payload["Z0"][lo_f:hi_f], torch.from_numpy(Z0_add)]
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = base_payload["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_E_list.append(base_payload["E"][lo:hi])
        new_H_list.append(base_payload["H"][lo:hi])
        new_Z_list.append(base_payload["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    enriched = {
        **base_payload,
        "E": torch.cat(new_E_list, dim=0),
        "H": torch.cat(new_H_list, dim=0),
        "Z0": torch.cat(new_Z_list, dim=0),
        "slice_ranges": new_ranges,
        "rows": new_rows,
        "wave14_added_count": len(added_rows),
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def get_wave14_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v14_v5_rpo70_bal", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.2, "w_ambig_kl": 4.8, "w_dom_ce": 1.9, "w_brier": 0.0, "w_esc_safe": 14.0, "rpo_mult": 2.6, "w_sup11_util": 3.3, "util_prob_extra": 0.04, "rp_util_cap": 0.88, "w_neg_unif": 4.5, "w_neg_sup11": 16.0, "w_mix_neg": 2.0, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.20, "dom_label_smooth": 0.010, "dom_balance_pow": 0.45, "non_target_floor": 1, "esc_prob_cap": 0.14}),
        ("v14_v5_rpo70_f18", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.3, "w_ambig_kl": 4.8, "w_dom_ce": 1.9, "w_brier": 0.0, "w_esc_safe": 14.0, "rpo_mult": 3.0, "w_sup11_util": 3.5, "util_prob_extra": 0.045, "rp_util_cap": 0.88, "w_neg_unif": 4.5, "w_neg_sup11": 16.0, "w_mix_neg": 2.0, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.20, "dom_label_smooth": 0.012, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.13}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 14 exact Fit3-v5 clean base + full RPO contrasts.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v14_v5_rpo70_f18")
    parser.add_argument("--temp", type=float, default=1.0)
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v10_enriched_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v10_enriched_cache(enriched_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])
    id2idx = {l: i for i, l in enumerate(STANDARD_INTENTS_46)}

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)
    sweep = get_wave14_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave14_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v11(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        t_val = float(args.temp)
        m_sel = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=(),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=None,
            split_manifest={**base_manifest, "wave14_added_rows": int(payload.get("wave14_added_count", 0))},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "previous_exposure_note": "internal_dev comes from training-lineage groups (disjoint from fit_rows & frozen_cal & held); frozen_cal holds untouched calibration cohorts (n=700).",
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": k0,
                "fit3_kpi": _score_summary(m_sel),
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "rejector_ablation": {"enabled": False},
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave14 --freeze {cand_id} --preset {name} --temp {t_val}",
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx), "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = [{"name": "fit2_baseline", "combECE": _combined_dom_ece(Z0_all, payload, id2idx), "kpi": k0, "metrics": m0}]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v11(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        cece = _combined_dom_ece(Z_all, payload, id2idx)
        el = round(time.perf_counter() - t0, 1)
        k = _score_summary(m)
        print(f"[wave14] {name} ({el}s): uns={k['dev_unsafe']}/{k['cal_unsafe']} meanD={k['mean_sup11_draft']:.4f} meanE={k['mean_esc_rate']:.4f} domECE={m['dom_dev']['ece']:.4f} combECE={cece:.4f} calAcc={m['cal_dom']['accuracy']:.4f} calDraft={m['cal_dom']['correct_intent_draft_rate']:.4f} calECE={m['cal_dom']['ece']:.4f} negLC={k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}", flush=True)
        results.append({"name": name, "combECE": cece, "elapsed_s": el, "kpi": k, "metrics": m})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave14_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
