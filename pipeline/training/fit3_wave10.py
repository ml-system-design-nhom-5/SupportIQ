"""Wave 10: Low-ECE `epochs=5` convergence + `w_ambig_kl=4.8` restoration over Wave 9 (`fit3-v8`).

Combines:
  - `fit3-v7`'s (`v9_clean_rpo`) exact `ambiguous_drop_kl` fix on all 16 online-return conflicts
    and short RPO contrasts (which achieved 0.8344 acc, 0.8189 Macro-F1, 0.9338 scope, and
    0 ml_unsafe_drafts with rejector=off).
  - `fit3-v5` / `v9_rpo_cap82`'s `epochs=5`, `w_ambig_kl=4.8` on non-conflicted rows, and
    `request_refund` / `refund_status` / `track_order` domain reinforcement to push `dom_dev ECE`
    back below `0.068` (targeting AutoEval `ECE <= 0.055`, zero regressions, and `FA >= 10/12`).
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

from apps.core_backend.intent.routing import load_policy_v2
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
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave8 import fit_rejector_v8
from pipeline.training.fit3_wave9 import train_encoder_v9
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits

V8_EXTRA_BALANCING_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("v10_rrf_01", "request_refund", "How do I submit a formal refund request to get paid back for a cancelled order?"),
    ("v10_rrf_01", "request_refund", "Where do buyers apply for a money-back refund once their return is picked up?"),
    ("v10_rrf_02", "request_refund", "I already returned the damaged item—how can I file for my refund now?"),
    ("v10_rst_01", "refund_status", "Can you verify whether my approved refund has moved from processing to completed?"),
    ("v10_rst_01", "refund_status", "How do I check the current status update on an active refund in my ledger?"),
    ("v10_trk_01", "track_order", "Where can I check my placed order's current shipment and dispatch milestone?"),
    ("v10_trk_01", "track_order", "Has my order left the warehouse yet—where do I view the order tracking status?"),
)


def _validate_wave10_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 8):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def build_v8_enriched_cache(
    *,
    base_v7_path: Path = DEFAULT_EXP_DIR / "fit2_v7_enriched_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Append Wave 10 balancing TRAIN contrasts onto v7 cache leaving `dev` & `cal` untouched."""
    v7 = torch.load(base_v7_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(v7["rows"])
    lo_f, hi_f = v7["slice_ranges"]["fit_rows"]
    fit_rows_v7 = rows[lo_f:hi_f]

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
    for k, (lo, hi) in v7["slice_ranges"].items():
        if k != "fit_rows":
            non_fit_rows.extend(rows[lo:hi])

    excl_norms = set(held_norms) | {norm_text(r["text"]) for r in non_fit_rows} | {norm_text(r["text"]) for r in fit_rows_v7}
    excl_toks = list(held_toks) + [word_tokens(r["text"]) for r in non_fit_rows if len(word_tokens(r["text"])) >= 4]
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    new_clean: List[Dict[str, Any]] = []
    rng = random.Random(seed + 88)
    for i, (gid, intent, txt) in enumerate(V8_EXTRA_BALANCING_CONTRASTS):
        row = {
            "sample_id": f"v10_pol_con_{i:03d}",
            "parent_sample_id": f"v10_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v8_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v10_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)
        noisy = apply_realistic_noise(txt, rng=rng)
        if noisy and norm_text(noisy) != norm_text(txt):
            new_clean.append({**row, "sample_id": f"{row['sample_id']}_v10aug", "text": noisy, "pool": "dom_aug"})

    added_rows = strict_matcher.filter_out_matches(new_clean, jaccard_thresh=0.56)
    print(f"[wave10] added {len(added_rows)} TRAIN-only balancing rows (dropped {len(new_clean)-len(added_rows)}).", flush=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    mdl = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    E_add, H_add, Z0_add = _extract_full_features(mdl, tok, [r["text"] for r in added_rows], device)

    new_rows = list(fit_rows_v7) + added_rows
    new_E_list = [v7["E"][lo_f:hi_f], torch.from_numpy(E_add)]
    new_H_list = [v7["H"][lo_f:hi_f], torch.from_numpy(H_add)]
    new_Z_list = [v7["Z0"][lo_f:hi_f], torch.from_numpy(Z0_add)]
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = v7["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_E_list.append(v7["E"][lo:hi])
        new_H_list.append(v7["H"][lo:hi])
        new_Z_list.append(v7["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    enriched = {
        **v7,
        "E": torch.cat(new_E_list, dim=0),
        "H": torch.cat(new_H_list, dim=0),
        "Z0": torch.cat(new_Z_list, dim=0),
        "slice_ranges": new_ranges,
        "rows": new_rows,
        "wave10_added_count": int(v7.get("wave9_added_count", 0)) + len(added_rows),
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def get_wave10_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v10_clean_ep5", {"freeze_prefixes": (), "epochs": 5, "lr_enc": 1.3e-5, "lr_head": 3.8e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.2, "w_ambig_kl": 4.8, "w_dom_ce": 2.0, "w_esc_safe": 15.0, "rpo_mult": 3.6, "w_sup11_util": 3.5, "util_prob_extra": 0.04, "rp_util_cap": 0.85, "w_neg_unif": 4.6, "w_neg_sup11": 16.5, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.22, "dom_label_smooth": 0.01, "dom_balance_pow": 0.55, "esc_prob_cap": 0.12}),
        ("v10_sharp_ece", {"freeze_prefixes": (), "epochs": 5, "lr_enc": 1.3e-5, "lr_head": 3.8e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.0, "w_ambig_kl": 4.8, "w_dom_ce": 2.0, "w_esc_safe": 15.5, "rpo_mult": 4.0, "w_sup11_util": 3.5, "util_prob_extra": 0.04, "rp_util_cap": 0.84, "w_neg_unif": 4.8, "w_neg_sup11": 17.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.18, "dom_label_smooth": 0.008, "dom_balance_pow": 0.55, "esc_prob_cap": 0.11}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 10 low-ECE epochs=5 convergence over Wave 9.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v10_clean_ep5")
    parser.add_argument("--temp", type=float, default=1.0)
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v8_enriched_cache(enriched_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)
    sweep = get_wave10_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave10_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v9(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        t_val = float(args.temp)
        m_clf = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        rej_params = None
        rej_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            best_rej, rej_params = fit_rejector_v8(Z_all=Z_all, E_all=E_all, payload=payload, policy=policy, temperature=t_val)
            m_sel = best_rej["metrics"]
            rej_summary = {
                "enabled": True,
                "feature_spec": best_rej["feature_spec"],
                "c_val": best_rej["c_val"],
                "threshold": best_rej["threshold"],
                "bit_dev_rpo_rej": best_rej["rpo_rej"],
                "bit_dev_sup11_rej": best_rej["sup_rej"],
                "clf_only_kpi": _score_summary(m_clf),
                "with_rejector_kpi": best_rej["kpi"],
            }
        else:
            m_sel = m_clf

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=tuple(cfg.get("freeze_prefixes", ())),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=rej_params,
            split_manifest={**base_manifest, "wave10_added_rows": int(payload.get("wave10_added_count", 0))},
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
                "rejector_ablation": rej_summary,
                "preset_config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in cfg.items()},
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave10 --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel), "rejector_ablation": rej_summary}, indent=2))
        return

    results = [{"name": "fit2_baseline", "rej": "off", "kpi": k0, "metrics": m0}]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v9(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        el = round(time.perf_counter() - t0, 1)
        print(f"[wave10] {name} ({el}s): uns={_score_summary(m)['dev_unsafe']}/{_score_summary(m)['cal_unsafe']} meanD={_score_summary(m)['mean_sup11_draft']:.4f} domECE={m['dom_dev']['ece']:.4f} calDomAcc={m['cal_dom']['accuracy']:.4f} calDomECE={m['cal_dom']['ece']:.4f}", flush=True)
        results.append({"name": name, "rej": "off", "elapsed_s": el, "kpi": _score_summary(m), "metrics": m})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave10_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 10 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<18} | {'Uns(d/c)':<8} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/ECE':<17} | {'DomNsy D/E/ECE':<17} | {'CalDom A/D/W/Un/ECE':<22} | {'BitDev':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['ece']:.3f}"
        dn = f"{k['dom_dev_noisy_corr_draft']:.3f}/{m['dom_dev_noisy']['mandatory_escalation_rate']:.2f}/{m['dom_dev_noisy']['ece']:.3f}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}/{m['cal_dom']['ece']:.3f}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<18} | {u:<8} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<17} | {dn:<17} | {cd:<22} | {k['bit_dev_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
