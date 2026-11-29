"""Wave 16: Sharpen `fit3-v9` (`epochs=4`, `fit2_v8_enriched_cache.pt`) for higher draft yield at <=0.058 ECE.

`fit3-v9` (`CANDIDATE_READY_FOR_M2_HOLDOUT`) already passes ALL 13 AutoEval gates with 0 regressions
(`ECE=0.0578`, `ml_unsafe_drafts=0`, `oos=0.988/0.950`, `API bench=70/88`, `esc=59/60`) and predicted BOTH
`final-case-04` (`request_refund`) and `final-case-07` (`track_order`) with the correct intent, missing
drafting only slightly on confidence margin due to `dom_label_smooth=0.015`, `w_bit_kl=4.4`, and
`w_norm_bias=0.20`. Wave 16 relaxes those three confidence clamps at `epochs=4` (`0` cache rebuild) while
testing `lr_enc=1.2e-5` vs `1.35e-5` (`fit3-v8` bridge).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
from transformers import AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.fit3_closed_form import REPO_ROOT
from pipeline.training.fit3_experiments import DEFAULT_EXP_DIR, FIT2_RELEASE_DIR, evaluate_all_splits
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave11 import _combined_dom_ece, train_encoder_v11


def _validate_wave16_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 13):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def get_wave16_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v16_v9_sharp_clean", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.6e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 3.9, "w_ambig_kl": 4.8, "w_dom_ce": 2.0, "w_brier": 0.0, "w_esc_safe": 14.0, "rpo_mult": 3.0, "w_sup11_util": 3.8, "util_prob_extra": 0.055, "rp_util_cap": 0.88, "w_neg_unif": 4.5, "w_neg_sup11": 16.0, "w_mix_neg": 2.0, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.12, "dom_label_smooth": 0.008, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.135}),
        ("v16_ep4_lr135_bal", {"epochs": 4, "lr_enc": 1.35e-5, "lr_head": 3.8e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.0, "w_ambig_kl": 4.8, "w_dom_ce": 2.0, "w_brier": 0.0, "w_esc_safe": 14.5, "rpo_mult": 3.2, "w_sup11_util": 3.7, "util_prob_extra": 0.05, "rp_util_cap": 0.87, "w_neg_unif": 4.5, "w_neg_sup11": 16.0, "w_mix_neg": 2.0, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.15, "dom_label_smooth": 0.009, "dom_balance_pow": 0.52, "non_target_floor": 18, "esc_prob_cap": 0.13}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 16 sharpened fit3-v9 epochs=4 sweep.")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v16_v9_sharp_clean")
    parser.add_argument("--temp", type=float, default=1.0)
    args = parser.parse_args()

    payload = torch.load(DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])
    id2idx = {l: i for i, l in enumerate(STANDARD_INTENTS_46)}

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)
    sweep = get_wave16_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave16_out_path(out_dir)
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
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "rejector_ablation": {"enabled": False},
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave16 --freeze {cand_id} --preset {name} --temp {t_val}",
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
        print(f"[wave16] {name} ({el}s): uns={k['dev_unsafe']}/{k['cal_unsafe']} meanD={k['mean_sup11_draft']:.4f} meanE={k['mean_esc_rate']:.4f} domECE={m['dom_dev']['ece']:.4f} combECE={cece:.4f} calAcc={m['cal_dom']['accuracy']:.4f} calDraft={m['cal_dom']['correct_intent_draft_rate']:.4f} calECE={m['cal_dom']['ece']:.4f} negLC={k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}", flush=True)
        results.append({"name": name, "combECE": cece, "elapsed_s": el, "kpi": k, "metrics": m})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave16_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
