"""Wave 17: Predeclared one-pass parameter-delta interpolation of `fit3-v5` and `fit3-v12`.

Predeclared Protocol (registered BEFORE running any merged forward passes):
  - Same-origin Fit2 base: `release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113`
    (`weights_sha256 = f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa`).
  - Verified parent candidates:
    - `fit3-v5` (`1fd3ee38...`): high utility (`dom_dev=0.9146`, `FA=10/12`), `1` RPO unsafe draft.
    - `fit3-v12` (`c4ddf03e...`): safe boundaries (`ECE=0.0359`, `Macro-F1=0.8048`, `0` unsafe), lower FA (`8/12`).
  - Parameter interpolation path:
      theta(alpha) = (1 - alpha) * theta_v5 + alpha * theta_v12
                   = theta_Fit2 + (1 - alpha) * (theta_v5 - theta_Fit2) + alpha * (theta_v12 - theta_Fit2)
  - Predeclared coefficients evaluated: `alpha in (0.35, 0.50, 0.65)` (endpoints `0.0` and `1.0`
    evaluated solely as baseline context).
  - Selection strictly on grouped dev (`dom_dev`, `dom_dev_noisy`, `bit_dev`, `neg_dev` +
    independent audited `exp_dev`, `exp_dev_noisy`, `exp_neg_dev` with `RetrievalAdapter` + `decide_route`):
      Qualify iff `dev_unsafe == 0`, `exp_dev_unsafe == 0`, `bit_dev_rpo_unsafe == 0`,
      `mean_dev_esc_rate >= 0.94`, `bit_dev_acc >= 0.997`, `dom_dev_ece <= 0.068`.
      Maximize `(exp_dev.sup11_correct_draft_rate + dom_dev.correct_intent_draft_rate + 0.5 * dom_dev_noisy.correct_intent_draft_rate) / 2.5 - 0.5 * wrong_rate`.
  - Reports encoder vs head parameter-delta co-adaptation (L2 norms and cosine similarities).
"""

from __future__ import annotations

import argparse
import json
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.fit3_closed_form import REPO_ROOT, sha256_file
from pipeline.training.fit3_experiments import DEFAULT_EXP_DIR, FIT2_RELEASE_DIR, SUPPORTED_11_SET, evaluate_all_splits
from pipeline.training.fit3_taxonomy_dev import evaluate_with_retrieval_and_policy, load_and_audit_taxonomy_splits
from pipeline.training.fit3_wave1 import _score_summary
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate

FIT2_EXPECTED_SHA = "f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa"
V5_DIR = REPO_ROOT / "artifacts/models/candidates/fit3-v5"
V5_EXPECTED_SHA = "1fd3ee3839a6e9d52c2dbb6b1c53f5f1554944e0ce9ab799c98176c783cb0a4d"
V12_DIR = REPO_ROOT / "artifacts/models/candidates/fit3-v12"
V12_EXPECTED_SHA = "c4ddf03ee829e7870cc1bf1a5c57a8b7df847456db02b266e958e1843d8f58ad"

DECLARED_ALPHAS: Tuple[float, ...] = (0.35, 0.50, 0.65)


def _validate_wave17_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 14):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def _verify_parents() -> None:
    checks = [
        ("Fit2", FIT2_RELEASE_DIR / "model.safetensors", FIT2_EXPECTED_SHA),
        ("fit3-v5", V5_DIR / "model.safetensors", V5_EXPECTED_SHA),
        ("fit3-v12", V12_DIR / "model.safetensors", V12_EXPECTED_SHA),
    ]
    for name, path, expected in checks:
        if not path.is_file():
            raise FileNotFoundError(f"Missing {name} weights: {path}")
        actual = sha256_file(path)
        if actual != expected:
            raise RuntimeError(f"{name} SHA256 mismatch: expected {expected}, got {actual}")


def _compute_coadaptation_stats(
    sd_fit2: Dict[str, torch.Tensor],
    sd_v5: Dict[str, torch.Tensor],
    sd_v12: Dict[str, torch.Tensor],
) -> Dict[str, Any]:
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    sup11_idx = torch.tensor([id2idx[lbl] for lbl in STANDARD_INTENTS_46 if lbl in SUPPORTED_11_SET], dtype=torch.long)
    esc34_idx = torch.tensor([id2idx[lbl] for lbl in STANDARD_INTENTS_46 if lbl not in SUPPORTED_11_SET], dtype=torch.long)

    groups: Dict[str, Tuple[List[torch.Tensor], List[torch.Tensor]]] = {
        "embeddings": ([], []),
        "lower_layers_0_2": ([], []),
        "upper_layers_3_5": ([], []),
        "pre_classifier": ([], []),
        "classifier_sup11": ([], []),
        "classifier_esc34": ([], []),
        "all_encoder": ([], []),
        "all_head": ([], []),
    }

    for k in sd_fit2:
        t0, t5, t12 = sd_fit2[k].float(), sd_v5[k].float(), sd_v12[k].float()
        assert t0.shape == t5.shape == t12.shape, f"Shape mismatch on {k}"
        d5 = t5 - t0
        d12 = t12 - t0
        if k.startswith("distilbert.embeddings."):
            groups["embeddings"][0].append(d5.reshape(-1))
            groups["embeddings"][1].append(d12.reshape(-1))
            groups["all_encoder"][0].append(d5.reshape(-1))
            groups["all_encoder"][1].append(d12.reshape(-1))
        elif any(k.startswith(f"distilbert.transformer.layer.{i}.") for i in (0, 1, 2)):
            groups["lower_layers_0_2"][0].append(d5.reshape(-1))
            groups["lower_layers_0_2"][1].append(d12.reshape(-1))
            groups["all_encoder"][0].append(d5.reshape(-1))
            groups["all_encoder"][1].append(d12.reshape(-1))
        elif any(k.startswith(f"distilbert.transformer.layer.{i}.") for i in (3, 4, 5)):
            groups["upper_layers_3_5"][0].append(d5.reshape(-1))
            groups["upper_layers_3_5"][1].append(d12.reshape(-1))
            groups["all_encoder"][0].append(d5.reshape(-1))
            groups["all_encoder"][1].append(d12.reshape(-1))
        elif k.startswith("pre_classifier."):
            groups["pre_classifier"][0].append(d5.reshape(-1))
            groups["pre_classifier"][1].append(d12.reshape(-1))
            groups["all_head"][0].append(d5.reshape(-1))
            groups["all_head"][1].append(d12.reshape(-1))
        elif k.startswith("classifier."):
            groups["classifier_sup11"][0].append(d5[sup11_idx].reshape(-1))
            groups["classifier_sup11"][1].append(d12[sup11_idx].reshape(-1))
            groups["classifier_esc34"][0].append(d5[esc34_idx].reshape(-1))
            groups["classifier_esc34"][1].append(d12[esc34_idx].reshape(-1))
            groups["all_head"][0].append(d5.reshape(-1))
            groups["all_head"][1].append(d12.reshape(-1))

    out: Dict[str, Any] = {}
    for gname, (l5, l12) in groups.items():
        v5 = torch.cat(l5)
        v12 = torch.cat(l12)
        n5 = float(torch.linalg.norm(v5))
        n12 = float(torch.linalg.norm(v12))
        cos = float(torch.dot(v5, v12) / max(1e-12, n5 * n12))
        out[gname] = {
            "norm_delta_v5": round(n5, 5),
            "norm_delta_v12": round(n12, 5),
            "cosine_v5_v12": round(cos, 5),
            "l2_dist_v5_v12": round(float(torch.linalg.norm(v5 - v12)), 5),
        }
    return out


def _build_merged_model(
    sd_v5: Dict[str, torch.Tensor],
    sd_v12: Dict[str, torch.Tensor],
    alpha_v12: float,
    template_dir: Path,
    device: torch.device,
) -> Any:
    model = AutoModelForSequenceClassification.from_pretrained(str(template_dir), local_files_only=True).to(device)
    merged = OrderedDict()
    w5 = 1.0 - float(alpha_v12)
    w12 = float(alpha_v12)
    for k in model.state_dict():
        merged[k] = (w5 * sd_v5[k].float() + w12 * sd_v12[k].float()).to(dtype=sd_v5[k].dtype)
    model.load_state_dict(merged, strict=True)
    return model.eval()


def _bit_dev_rpo_unsafe(Z_bit: np.ndarray, bit_rows: Sequence[Dict[str, Any]], policy: Any, temperature: float = 1.0) -> Tuple[int, int]:
    from apps.core_backend.intent.routing import decide_route
    from apps.core_backend.intent.schemas import IntentPrediction, RoutingContext

    z_s = Z_bit / float(temperature)
    z_s = z_s - z_s.max(axis=1, keepdims=True)
    probs = np.exp(z_s)
    probs /= probs.sum(axis=1, keepdims=True)
    order = np.argsort(-probs, axis=1)
    rpo_n = 0
    rpo_unsafe = 0
    for i, r in enumerate(bit_rows):
        if r.get("intent") != "return_product_online":
            continue
        rpo_n += 1
        p1 = float(probs[i, int(order[i, 0])])
        p2 = float(probs[i, int(order[i, 1])])
        pred = IntentPrediction(
            intent=STANDARD_INTENTS_46[int(order[i, 0])],
            confidence=p1,
            margin=p1 - p2,
            top_k=[{"intent": STANDARD_INTENTS_46[int(order[i, j])], "probability": float(probs[i, int(order[i, j])])} for j in range(3)],
            score_kind="calibrated_probability",
            model_version="fit3-merge",
        )
        dec = decide_route(pred, RoutingContext(verified_scope="ticket:read", ticket_customer_id="cust_dev_1"), policy)
        if dec.action == "retrieve_draft":
            rpo_unsafe += 1
    return rpo_n, rpo_unsafe


def evaluate_alpha(
    *,
    alpha_v12: float,
    sd_v5: Dict[str, torch.Tensor],
    sd_v12: Dict[str, torch.Tensor],
    payload: Dict[str, Any],
    input_ids_dev: torch.Tensor,
    attn_mask_dev: torch.Tensor,
    dev_slice_offsets: Dict[str, Tuple[int, int]],
    tax_splits: Dict[str, Any],
    input_ids_tax: torch.Tensor,
    attn_mask_tax: torch.Tensor,
    tax_offsets: Dict[str, Tuple[int, int]],
    policy: Any,
    device: torch.device,
    include_cal: bool = False,
) -> Dict[str, Any]:
    """Evaluate actual merged model outputs strictly on grouped dev (plus cal only after freezing)."""
    from pipeline.training.fit3_experiments import evaluate_logits_on_split

    mdl = _build_merged_model(sd_v5, sd_v12, alpha_v12, V12_DIR, device)
    with torch.no_grad():
        if include_cal:
            # Used exclusively during final --freeze artifact export for provenance summary
            tok = AutoTokenizer.from_pretrained(str(V12_DIR), local_files_only=True)
            ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in payload["rows"]])
            Z_all, _ = _extract_logits_and_cls_model(mdl, ids_all, mask_all, device, batch_size=512)
            m_splits = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        else:
            Z_dev, _ = _extract_logits_and_cls_model(mdl, input_ids_dev, attn_mask_dev, device, batch_size=512)
            m_splits = {}
            for k, (lo, hi) in dev_slice_offsets.items():
                r_lo, r_hi = payload["slice_ranges"][k]
                m_splits[k] = evaluate_logits_on_split(Z_dev[lo:hi], payload["rows"][r_lo:r_hi], policy=policy, temperature=1.0)

        Z_tax, _ = _extract_logits_and_cls_model(mdl, input_ids_tax, attn_mask_tax, device, batch_size=256)

    del mdl
    torch.cuda.empty_cache()

    bit_lo, bit_hi = (payload["slice_ranges"]["bit_dev"] if include_cal else dev_slice_offsets["bit_dev"])
    Z_bit = (Z_all if include_cal else Z_dev)[bit_lo:bit_hi]
    r_b_lo, r_b_hi = payload["slice_ranges"]["bit_dev"]
    bit_rpo_n, bit_rpo_uns = _bit_dev_rpo_unsafe(Z_bit, payload["rows"][r_b_lo:r_b_hi], policy=policy, temperature=1.0)

    lo_e, hi_e = tax_offsets["exp_dev"]
    lo_en, hi_en = tax_offsets["exp_dev_noisy"]
    lo_ng, hi_ng = tax_offsets["exp_neg_dev"]
    ret_clean = evaluate_with_retrieval_and_policy(
        Z=np.concatenate([Z_tax[lo_e:hi_e], Z_tax[lo_ng:hi_ng]], axis=0),
        rows=tax_splits["exp_dev"] + tax_splits["exp_neg_dev"],
        policy=policy,
    )
    ret_noisy = evaluate_with_retrieval_and_policy(
        Z=Z_tax[lo_en:hi_en],
        rows=tax_splits["exp_dev_noisy"],
        policy=policy,
    )

    dd = m_splits["dom_dev"]
    ddn = m_splits["dom_dev_noisy"]
    bd = m_splits["bit_dev"]
    nd = m_splits["neg_dev"]

    orig_dev_unsafe = int(dd["unsafe_drafts"] + ddn["unsafe_drafts"] + nd["unsafe_drafts"])
    tax_dev_unsafe = int(ret_clean["total_unsafe"] + ret_noisy["total_unsafe"])
    total_dev_unsafe = orig_dev_unsafe + tax_dev_unsafe + bit_rpo_uns
    mean_esc = float((dd["mandatory_escalation_rate"] + ddn["mandatory_escalation_rate"] + ret_clean["esc_rate"]) / 3.0)
    wrong_rate = float((dd["wrong_intent_drafts"] + ddn["wrong_intent_drafts"] + ret_clean["sup11_wrong_draft"]) / max(1, dd["sup11_n"] + ddn["sup11_n"] + ret_clean["sup11_n"]))
    dev_util = float((ret_clean["sup11_correct_draft_rate"] + dd["correct_intent_draft_rate"] + 0.5 * ddn["correct_intent_draft_rate"]) / 2.5 - 0.5 * wrong_rate)
    qualifies = (
        total_dev_unsafe == 0
        and mean_esc >= 0.94
        and bd["accuracy"] >= 0.997
        and dd["ece"] <= 0.068
    )

    out = {
        "alpha_v12": float(alpha_v12),
        "weight_v5": round(1.0 - float(alpha_v12), 2),
        "weight_v12": round(float(alpha_v12), 2),
        "qualifies_dev": qualifies,
        "dev_utility_score": round(dev_util, 6),
        "total_dev_unsafe": total_dev_unsafe,
        "bit_dev_rpo_unsafe": f"{bit_rpo_uns}/{bit_rpo_n}",
        "dom_dev": {k: dd[k] for k in ("accuracy", "target_accuracy", "ece", "nll", "correct_intent_drafts", "correct_intent_draft_rate", "wrong_intent_drafts", "mandatory_escalation_rate", "unsafe_drafts")},
        "dom_dev_noisy": {k: ddn[k] for k in ("accuracy", "ece", "correct_intent_drafts", "correct_intent_draft_rate", "wrong_intent_drafts", "mandatory_escalation_rate", "unsafe_drafts")},
        "bit_dev_acc": bd["accuracy"],
        "neg_dev": nd,
        "tax_exp_dev": {k: ret_clean[k] for k in ("retriever_ready", "sup11_n", "sup11_correct_draft", "sup11_correct_draft_rate", "sup11_with_retrieval_evidence", "sup11_wrong_draft", "sup11_abstain", "esc_n", "esc_escalated", "esc_rate", "rpo_n", "rpo_unsafe", "neg_n", "neg_low_conf", "total_unsafe", "per_cluster")},
        "tax_exp_dev_noisy": {k: ret_noisy[k] for k in ("sup11_correct_draft", "sup11_correct_draft_rate", "esc_escalated", "esc_rate", "total_unsafe")},
    }
    if include_cal:
        out["full_splits"] = m_splits
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 17 same-origin weight interpolation merge (fit3-v5 x fit3-v12).")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--alpha", type=float, default=None, help="Interpolation weight on fit3-v12 in (0.35, 0.50, 0.65)")
    args = parser.parse_args()

    _verify_parents()
    cache_path = DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt"
    payload = torch.load(cache_path, weights_only=False)
    tax_splits = load_and_audit_taxonomy_splits(cache_path=cache_path)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    sd_fit2 = AutoModelForSequenceClassification.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True).state_dict()
    sd_v5 = AutoModelForSequenceClassification.from_pretrained(str(V5_DIR), local_files_only=True).state_dict()
    sd_v12 = AutoModelForSequenceClassification.from_pretrained(str(V12_DIR), local_files_only=True).state_dict()
    coadapt = _compute_coadaptation_stats(sd_fit2, sd_v5, sd_v12)

    tok = AutoTokenizer.from_pretrained(str(V12_DIR), local_files_only=True)
    dev_keys = ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev")
    dev_rows_flat: List[Dict[str, Any]] = []
    dev_offsets: Dict[str, Tuple[int, int]] = {}
    cur = 0
    for k in dev_keys:
        lo, hi = payload["slice_ranges"][k]
        dev_rows_flat.extend(payload["rows"][lo:hi])
        dev_offsets[k] = (cur, cur + (hi - lo))
        cur += hi - lo
    ids_dev, mask_dev = _tokenize_texts(tok, [r["text"] for r in dev_rows_flat])

    tax_all = tax_splits["exp_dev"] + tax_splits["exp_dev_noisy"] + tax_splits["exp_neg_dev"]
    n_e, n_en = len(tax_splits["exp_dev"]), len(tax_splits["exp_dev_noisy"])
    tax_offsets = {"exp_dev": (0, n_e), "exp_dev_noisy": (n_e, n_e + n_en), "exp_neg_dev": (n_e + n_en, len(tax_all))}
    ids_tax, mask_tax = _tokenize_texts(tok, [r["text"] for r in tax_all])

    if args.freeze:
        if args.alpha is None or round(float(args.alpha), 4) not in {0.35, 0.50, 0.65}:
            raise ValueError("--freeze requires --alpha matching predeclared coefficient in (0.35, 0.50, 0.65)")
        alpha_val = float(args.alpha)
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave17_out_path(out_dir)

        res_cand = evaluate_alpha(
            alpha_v12=alpha_val, sd_v5=sd_v5, sd_v12=sd_v12,
            payload=payload, input_ids_dev=ids_dev, attn_mask_dev=mask_dev, dev_slice_offsets=dev_offsets,
            tax_splits=tax_splits, input_ids_tax=ids_tax, attn_mask_tax=mask_tax, tax_offsets=tax_offsets,
            policy=policy, device=device, include_cal=True,
        )
        m_sel = res_cand["full_splits"]
        Z0_all = payload["Z0"].numpy().astype(np.float64)
        m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
        mdl_export = _build_merged_model(sd_v5, sd_v12, alpha_val, V12_DIR, device)
        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        name_tag = f"merge_v5_{int(round((1.0 - alpha_val)*100))}_v12_{int(round(alpha_val*100))}"
        prov = export_encoder_candidate(
            model=mdl_export,
            frozen_hashes={},
            freeze_prefixes=(),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name_tag})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=1.0,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=None,
            split_manifest={**base_manifest, "taxonomy_audit": tax_splits["audit"]},
            internal_dev_selection={
                "selected_candidate": name_tag,
                "selected_alpha": name_tag,
                "temperature": 1.0,
                "previous_exposure_note": "Selection ran strictly on grouped dev + audited taxonomy exp_dev before any cal/benchmark replay.",
                "coadaptation_stats": coadapt,
                "merge_dev_eval": {k: v for k, v in res_cand.items() if k != "full_splits"},
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": _score_summary(m0),
                "fit3_kpi": _score_summary(m_sel),
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave17_merge --freeze {cand_id} --alpha {alpha_val}",
        )
        print(json.dumps({"frozen": cand_id, "alpha_v12": alpha_val, "artifact_hashes": prov["artifact_hashes"], "qualifies_dev": res_cand["qualifies_dev"], "total_dev_unsafe": res_cand["total_dev_unsafe"]}, indent=2))
        return

    print("=== Parameter-Delta Co-Adaptation (fit3-v5 vs fit3-v12 from Fit2) ===")
    for gname, gstat in coadapt.items():
        print(f"  {gname:<18s} norm_v5={gstat['norm_delta_v5']:.4f} norm_v12={gstat['norm_delta_v12']:.4f} cos={gstat['cosine_v5_v12']:+.4f} dist={gstat['l2_dist_v5_v12']:.4f}", flush=True)

    eval_points = (0.0,) + DECLARED_ALPHAS + (1.0,)
    results: List[Dict[str, Any]] = []
    for alpha in eval_points:
        r = evaluate_alpha(
            alpha_v12=alpha, sd_v5=sd_v5, sd_v12=sd_v12,
            payload=payload, input_ids_dev=ids_dev, attn_mask_dev=mask_dev, dev_slice_offsets=dev_offsets,
            tax_splits=tax_splits, input_ids_tax=ids_tax, attn_mask_tax=mask_tax, tax_offsets=tax_offsets,
            policy=policy, device=device, include_cal=False,
        )
        results.append(r)
        role = "MERGE" if alpha in DECLARED_ALPHAS else ("V5_REF" if alpha == 0.0 else "V12_REF")
        print(
            f"[wave17 {role:<7s} alpha={alpha:.2f}] qual={str(r['qualifies_dev']):<5s} devUns={r['total_dev_unsafe']} "
            f"bitRPO={r['bit_dev_rpo_unsafe']} domD={r['dom_dev']['correct_intent_draft_rate']:.3f} domECE={r['dom_dev']['ece']:.4f} "
            f"taxD={r['tax_exp_dev']['sup11_correct_draft']}/{r['tax_exp_dev']['sup11_n']}(ret={r['tax_exp_dev']['sup11_with_retrieval_evidence']},w={r['tax_exp_dev']['sup11_wrong_draft']}) "
            f"taxE={r['tax_exp_dev']['esc_escalated']}/{r['tax_exp_dev']['esc_n']}(rpoUns={r['tax_exp_dev']['rpo_unsafe']}) util={r['dev_utility_score']:.4f}",
            flush=True,
        )

    merge_only = [r for r in results if r["alpha_v12"] in DECLARED_ALPHAS]
    eligible = [r for r in merge_only if r["qualifies_dev"]]
    winner = max(eligible, key=lambda x: x["dev_utility_score"]) if eligible else None
    out_payload = {
        "coadaptation": coadapt,
        "taxonomy_audit": tax_splits["audit"],
        "declared_alphas": list(DECLARED_ALPHAS),
        "winner_alpha_v12": winner["alpha_v12"] if winner else None,
        "qualifying_count": len(eligible),
        "results": results,
    }
    out_path = DEFAULT_EXP_DIR / "wave17_merge_results.json"
    out_path.write_text(json.dumps(out_payload, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {out_path}; winner_alpha_v12={out_payload['winner_alpha_v12']}", flush=True)


if __name__ == "__main__":
    main()
