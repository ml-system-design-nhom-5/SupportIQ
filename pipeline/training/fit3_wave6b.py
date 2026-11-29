"""Wave 6b fast Pareto sweet-spot search between enc_v6_kl5 (0/0 unsafe) and enc_all_kl4 (+10pp draft)."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, Dict

import numpy as np
import torch
from transformers import AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.fit3_experiments import DEFAULT_EXP_DIR, FIT2_RELEASE_DIR, evaluate_all_splits
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave6_enc import train_encoder_v6


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 6b sweet-spot Pareto check and export.")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="enc_v6_sweet1")
    args = parser.parse_args()

    payload = torch.load(DEFAULT_EXP_DIR / "fit2_v4_enriched_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])

    sweep = [
        ("enc_v6_sweet1", {"freeze_prefixes": (), "epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 16, "w_bit_ce": 1.0, "w_bit_kl": 4.5, "w_ambig_kl": 5.0, "w_dom_ce": 1.9, "w_esc_safe": 14.0, "w_sup11_util": 3.2, "util_prob_extra": 0.04, "w_neg_unif": 5.5, "w_neg_sup11": 18.0, "w_mix_safe": 2.0, "w_anchor_l2": 0.12, "w_norm_bias": 0.35, "dom_label_smooth": 0.02}),
        ("enc_v6_sweet2", {"freeze_prefixes": (), "epochs": 5, "lr_enc": 1.3e-5, "lr_head": 3.8e-5, "b_bit": 64, "b_dom": 16, "b_neg": 16, "w_bit_ce": 1.0, "w_bit_kl": 4.2, "w_ambig_kl": 5.0, "w_dom_ce": 2.0, "w_esc_safe": 15.0, "w_sup11_util": 3.8, "util_prob_extra": 0.05, "w_neg_unif": 5.5, "w_neg_sup11": 18.0, "w_mix_safe": 1.5, "w_anchor_l2": 0.10, "w_norm_bias": 0.25, "dom_label_smooth": 0.02}),
        ("enc_v6_sweet3", {"freeze_prefixes": (), "epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 16, "w_bit_ce": 1.0, "w_bit_kl": 5.0, "w_ambig_kl": 5.0, "w_dom_ce": 1.8, "w_esc_safe": 14.0, "w_sup11_util": 2.8, "util_prob_extra": 0.04, "w_neg_unif": 6.0, "w_neg_sup11": 20.0, "w_mix_safe": 3.0, "w_anchor_l2": 0.12, "w_norm_bias": 0.60, "dom_label_smooth": 0.02}),
    ]

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v6(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        m_sel = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        out_dir = Path(__file__).resolve().parents[2] / "artifacts/models/candidates" / cand_id
        prov_out = Path(__file__).resolve().parents[2] / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=(),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=1.0,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=None,
            split_manifest={**base_manifest, "wave6_added_rows": int(payload.get("wave6_added_count", 0))},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": 1.0,
                "previous_exposure_note": "internal_dev comes from training-lineage groups (disjoint from fit_rows & frozen_cal & held); frozen_cal holds untouched calibration cohorts (n=700).",
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": k0,
                "fit3_kpi": _score_summary(m_sel),
                "rejector_ablation": {"enabled": False},
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave6b --freeze {cand_id} --preset {name}",
        )
        print(json.dumps({"frozen": cand_id, "temp": 1.0, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = [{"name": "fit2_baseline", "kpi": k0, "metrics": m0}]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v6(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        results.append({"name": name, "elapsed_s": round(time.perf_counter() - t0, 1), "cfg": cfg, "kpi": _score_summary(m), "metrics": m})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave6b_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 6B PARETO SWEET-SPOT (T=1.0, NO REJECTOR, NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<16} | {'Uns(d/c)':<8} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'DomNsy D/E/U':<14} | {'CalDom A/D/W/Un/ECE':<22} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        dn = f"{k['dom_dev_noisy_corr_draft']:.3f}/{m['dom_dev_noisy']['mandatory_escalation_rate']:.2f}/{m['dom_dev_noisy']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}/{m['cal_dom']['ece']:.3f}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<16} | {u:<8} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {dn:<14} | {cd:<22} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
