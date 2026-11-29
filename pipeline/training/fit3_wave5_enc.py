"""Wave 5: Short KL-anchored top/full DistilBERT adaptation on v3 enriched TRAIN splits.

Tested strictly after closed-form (Fit3-v1 / cf46) and head-only (lin / mlp / fit3-v2)
proved inadequate for separating frozen [CLS] collisions (notably `return_product_online`
vs `return_product` without regressing `refund_policy`, `ECE`, or Bitext clean F1).

Uses precomputed Fit2 logits `Z0` from `fit2_v3_enriched_cache.pt` (zero extra teacher
passes), parameter L2 anchoring toward pinned Fit2, balanced Bitext/Domain/Negative
minibatches, explicit ESCALATED_34 safety barrier, SUPPORTED_11 utility hinge, NLL
temperature calibration on `frozen_cal`, and `selective_rejector` ablation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gc
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.evaluation.autoeval.backends import verify_model_container_bundle
from pipeline.training.fit3_closed_form import (
    DEFAULT_PROVENANCE_OUT,
    NEG_INTENTS,
    REPO_ROOT,
    sha256_file,
    tensor_bytes_sha256,
    validate_fit3_export_paths,
)
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    evaluate_all_splits,
)
from pipeline.training.fit3_freeze import verify_fit2_release_hashes
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave2 import run_rejector_ablation
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits


def _tokenize_texts(tokenizer: Any, texts: Sequence[str]) -> Tuple[torch.Tensor, torch.Tensor]:
    enc = tokenizer(
        list(texts),
        max_length=64,
        padding="max_length",
        truncation=True,
        return_tensors="pt",
    )
    return enc["input_ids"], enc["attention_mask"]


def _extract_logits_and_cls_model(
    model: Any,
    input_ids: torch.Tensor,
    attention_mask: torch.Tensor,
    device: torch.device,
    batch_size: int = 256,
) -> Tuple[np.ndarray, np.ndarray]:
    zs, es = [], []
    model.eval()
    with torch.no_grad():
        for i in range(0, len(input_ids), batch_size):
            ids = input_ids[i : i + batch_size].to(device)
            mask = attention_mask[i : i + batch_size].to(device)
            pooled = model.distilbert(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
            hid = F.relu(model.pre_classifier(pooled))
            lg = model.classifier(hid)
            es.append(pooled.cpu().numpy())
            zs.append(lg.cpu().numpy())
    return np.vstack(zs).astype(np.float64), np.vstack(es).astype(np.float64)


def train_encoder_candidate(
    *,
    payload: Dict[str, Any],
    input_ids_all: torch.Tensor,
    attn_mask_all: torch.Tensor,
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    cfg: Dict[str, Any],
    fit2_dir: Path,
    device: torch.device,
    seed: int = 20261113,
) -> Tuple[Any, Dict[str, str]]:
    """Short deterministic KL-anchored continuation from pinned Fit2."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device)
    freeze_prefixes: Tuple[str, ...] = tuple(cfg.get("freeze_prefixes", ()))
    ref_params: Dict[str, torch.Tensor] = {}
    frozen_hashes: Dict[str, str] = {}

    head_params: List[nn.Parameter] = []
    enc_params: List[nn.Parameter] = []
    for name, p in model.named_parameters():
        if any(name.startswith(pref) for pref in freeze_prefixes):
            p.requires_grad_(False)
            frozen_hashes[name] = tensor_bytes_sha256(p)
        else:
            p.requires_grad_(True)
            ref_params[name] = p.detach().clone()
            if name.startswith("classifier.") or name.startswith("pre_classifier."):
                head_params.append(p)
            else:
                enc_params.append(p)

    rows = payload["rows"]
    lo_f, hi_f = payload["slice_ranges"]["fit_rows"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}

    bit_idx: List[int] = []
    bit_valid_flag: List[bool] = []
    dom_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig = np.zeros(hi_f, dtype=bool)
    is_sup11 = np.zeros(hi_f, dtype=bool)
    z0_np = payload["Z0"][:hi_f].numpy()
    p0_all = torch.softmax(payload["Z0"][:hi_f], dim=-1)

    for i in range(lo_f, hi_f):
        r = rows[i]
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            neg_idx.append(i)
            continue
        yi = id2idx[str(r["intent"])]
        y_all[i] = yi
        pool = str(r.get("pool", ""))
        sem = str(r.get("semantic_status", "valid"))
        amb = (sem == "ambiguous_retained") and pool.startswith("bitext")
        is_ambig[i] = amb
        is_sup11[i] = (not amb) and (r["intent"] in SUPPORTED_11_SET)
        if pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug"):
            dom_idx.append(i)
        else:
            bit_idx.append(i)
            bit_valid_flag.append(not amb)

    bit_arr = np.asarray(bit_idx, dtype=np.int64)
    dom_arr = np.asarray(dom_idx, dtype=np.int64)
    neg_arr = np.asarray(neg_idx, dtype=np.int64)

    y_t_cpu = torch.tensor(y_all, dtype=torch.long)
    ambig_t_cpu = torch.tensor(is_ambig, dtype=torch.bool)
    sup11_row_cpu = torch.tensor(is_sup11, dtype=torch.bool)

    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    epochs = int(cfg.get("epochs", 4))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 16))
    b_neg = int(cfg.get("b_neg", 8))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 1.2e-5))
    lr_head = float(cfg.get("lr_head", 4e-5))
    param_groups = [{"params": head_params, "lr": lr_head}]
    if enc_params:
        param_groups.append({"params": enc_params, "lr": lr_enc})
    opt = torch.optim.AdamW(param_groups, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 3.0))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 4.0))
    w_dom_ce = float(cfg.get("w_dom_ce", 1.8))
    w_esc_safe = float(cfg.get("w_esc_safe", 10.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 2.8))
    w_neg_unif = float(cfg.get("w_neg_unif", 3.5))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 12.0))
    w_anchor_l2 = float(cfg.get("w_anchor_l2", 0.05))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.16))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.04))

    model.train()
    # Keep deterministic train mode (note DistilBERT has dropout=0.1; keep eval() dropout off on frozen stability OR normal train?)
    # Keeping dropout disabled (eval mode during continuation) matches fit3 deterministic feature consistency!
    model.eval()

    dom_ptr = 0
    neg_ptr = 0
    dom_perm = np_rng.permutation(dom_arr)
    neg_perm = np_rng.permutation(neg_arr)

    for _ep in range(epochs):
        bit_perm = np_rng.permutation(bit_arr)
        for s_i in range(steps_per_epoch):
            b_sel = bit_perm[s_i * b_bit : (s_i + 1) * b_bit]
            if dom_ptr + b_dom > len(dom_perm):
                dom_perm = np_rng.permutation(dom_arr)
                dom_ptr = 0
            d_sel = dom_perm[dom_ptr : dom_ptr + b_dom]
            dom_ptr += b_dom

            if neg_ptr + b_neg > len(neg_perm):
                neg_perm = np_rng.permutation(neg_arr)
                neg_ptr = 0
            n_sel = neg_perm[neg_ptr : neg_ptr + b_neg]
            neg_ptr += b_neg

            batch_idx = np.concatenate([b_sel, d_sel, n_sel])
            nb_b, nb_d, nb_n = len(b_sel), len(d_sel), len(n_sel)

            ids = input_ids_all[batch_idx].to(device)
            mask = attn_mask_all[batch_idx].to(device)
            logits = model(input_ids=ids, attention_mask=mask).logits
            logP = F.log_softmax(logits, dim=-1)
            P = torch.exp(logP)

            idx_t = torch.tensor(batch_idx, dtype=torch.long)
            y_b = y_t_cpu[idx_t].to(device)
            p0_b = p0_all[idx_t].to(device)
            amb_b = ambig_t_cpu[idx_t].to(device)
            sup_b = sup11_row_cpu[idx_t].to(device)

            # Bitext partition [0:nb_b]
            logP_bit = logP[:nb_b]
            y_bit = y_b[:nb_b]
            p0_bit = p0_b[:nb_b]
            amb_bit = amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits.sum() * 0.0
            loss_bit_kl = (-(p0_bit[val_bit] * logP_bit[val_bit]).sum(dim=-1)).mean() if val_bit.any() else logits.sum() * 0.0
            loss_amb_kl = (-(p0_bit[amb_bit] * logP_bit[amb_bit]).sum(dim=-1)).mean() if amb_bit.any() else logits.sum() * 0.0

            # Domain partition [nb_b : nb_b+nb_d]
            sl_d = slice(nb_b, nb_b + nb_d)
            logP_dom = logP[sl_d]
            P_dom = P[sl_d]
            Z_dom = logits[sl_d]
            y_dom = y_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom

            loss_dom_ce = F.nll_loss(logP_dom, y_dom)
            if esc_dom.any():
                p_e, z_e, y_e = P_dom[esc_dom], Z_dom[esc_dom], y_dom[esc_dom]
                p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
                p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
                z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
                z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = (
                    F.relu(p_max_s - esc_prob_cap).pow(2)
                    + 0.5 * F.relu(p_sum_s - 0.25).pow(2)
                    + 0.04 * F.relu(z_sup_e - z_true_e + 2.2).pow(2)
                ).mean()
            else:
                loss_esc_safe = logits.sum() * 0.0

            if sup_dom.any():
                p_s, y_s = P_dom[sup_dom], y_dom[sup_dom]
                p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
                p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
                req_p = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.88)
                req_m = m_thr_t[y_s] + 0.04
                loss_util = (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)).mean()
            else:
                loss_util = logits.sum() * 0.0

            # Also gentle ESC_34 safety on Bitext ESC_34 rows in batch
            esc_bit = (~amb_bit) & (~sup_b[:nb_b])
            if esc_bit.any():
                p_be = P[:nb_b][esc_bit]
                loss_esc_safe = loss_esc_safe + 0.3 * F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2).mean()

            # Negatives [nb_b+nb_d :]
            sl_n = slice(nb_b + nb_d, nb_b + nb_d + nb_n)
            logP_neg = logP[sl_n]
            P_neg = P[sl_n]
            loss_neg_unif = (-(uniform_46[None, :] * logP_neg).sum(dim=-1)).mean()
            loss_neg_sup11 = (
                F.relu(P_neg[:, sup11_mask_t].max(dim=-1).values - 0.08).pow(2)
                + 0.4 * P_neg[:, sup11_mask_t].sum(dim=-1).pow(2)
                + 0.2 * F.relu(P_neg.max(dim=-1).values - 0.35).pow(2)
            ).mean()

            # Parameter anchor toward Fit2
            loss_l2 = sum(F.mse_loss(p, ref_params[name]) for name, p in model.named_parameters() if p.requires_grad)

            total = (
                w_bit_ce * loss_bit_ce
                + w_bit_kl * loss_bit_kl
                + w_ambig_kl * loss_amb_kl
                + w_dom_ce * loss_dom_ce
                + w_esc_safe * loss_esc_safe
                + w_sup11_util * loss_util
                + w_neg_unif * loss_neg_unif
                + w_neg_sup11 * loss_neg_sup11
                + w_anchor_l2 * loss_l2
            )
            opt.zero_grad()
            total.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()

    for name, expected_h in frozen_hashes.items():
        if tensor_bytes_sha256(dict(model.named_parameters())[name]) != expected_h:
            raise AssertionError(f"Frozen encoder layer mutated: {name}")

    return model.eval(), frozen_hashes


def export_encoder_candidate(
    *,
    model: Any,
    frozen_hashes: Dict[str, str],
    freeze_prefixes: Tuple[str, ...],
    candidate_id: str,
    display_name: str,
    fit2_dir: Path,
    out_dir: Path,
    provenance_out: Path,
    temperature: float,
    calibration_sample_count: int,
    selective_rejector: Optional[Dict[str, Any]],
    split_manifest: Dict[str, Any],
    internal_dev_selection: Dict[str, Any],
    repro_command: str,
    seed: int = 20261113,
) -> Dict[str, Any]:
    """Freeze fine-tuned DistilBERT checkpoint + manifests with exact bundle verification."""
    resolved_out, resolved_prov = validate_fit3_export_paths(
        out_dir=out_dir,
        provenance_out=provenance_out,
        fit2_dir=fit2_dir,
        canonical_provenance_path=DEFAULT_PROVENANCE_OUT,
    )
    fit3_v1_dir = (REPO_ROOT / "artifacts/models/candidates/fit3-v1").resolve()
    fit3_v2_dir = (REPO_ROOT / "artifacts/models/candidates/fit3-v2").resolve()
    for p_prot in (fit3_v1_dir, fit3_v2_dir):
        if resolved_out == p_prot or resolved_out.is_relative_to(p_prot):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved_out}")

    fit2_hashes = verify_fit2_release_hashes(fit2_dir)
    if float(temperature) < 1.0:
        raise ValueError(f"Temperature must be >= 1.0, got {temperature}")

    model_cpu = model.to("cpu").eval()
    model_cpu.config._name_or_path = str(candidate_id)

    rej_payload = (
        {
            "enabled": True,
            "type": "logistic_regression_v1",
            "feature_spec": str(selective_rejector["feature_spec"]),
            "feature_dim": int(selective_rejector["feature_dim"]),
            "scaler_mean": [float(x) for x in selective_rejector["scaler_mean"]],
            "scaler_scale": [float(x) for x in selective_rejector["scaler_scale"]],
            "weights": [float(x) for x in selective_rejector["weights"]],
            "bias": float(selective_rejector["bias"]),
            "threshold": float(selective_rejector["threshold"]),
            "reject_when": "below",
            "positive_label": "in_scope",
        }
        if (selective_rejector is not None and bool(selective_rejector.get("enabled", False)))
        else {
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
        }
    )

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    resolved_prov.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=resolved_out.parent, prefix=f".staging_{candidate_id}_") as stage_root:
        stage_dir = Path(stage_root) / "bundle"
        stage_dir.mkdir(parents=True, exist_ok=True)
        model_cpu.save_pretrained(str(stage_dir), safe_serialization=True)
        for tok_fname in ("tokenizer.json", "tokenizer_config.json", "vocab.txt", "special_tokens_map.json"):
            src_p = fit2_dir / tok_fname
            if src_p.is_file():
                shutil.copy2(src_p, stage_dir / tok_fname)

        reloaded = AutoModelForSequenceClassification.from_pretrained(str(stage_dir), local_files_only=True).eval()
        rel_p = dict(reloaded.named_parameters())
        for name, expected_h in frozen_hashes.items():
            if tensor_bytes_sha256(rel_p[name]) != expected_h:
                raise AssertionError(f"Reloaded frozen parameter mismatch: {name}")

        art_hashes = {
            "model.safetensors": sha256_file(stage_dir / "model.safetensors"),
            "tokenizer.json": sha256_file(stage_dir / "tokenizer.json"),
            "config.json": sha256_file(stage_dir / "config.json"),
        }
        if art_hashes["tokenizer.json"] != fit2_hashes["tokenizer_sha256"]:
            raise AssertionError("Tokenizer hash differs from Fit2!")
        if art_hashes["model.safetensors"] == fit2_hashes["weights_sha256"]:
            raise AssertionError("Exported weights match Fit2!")

        cal_manifest = {
            "schema_version": "selective_calibration.v1",
            "model_version": str(candidate_id),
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
                "method": "fit2_temperature_preserved" if abs(temperature - 1.0) < 1e-6 else "cal_nll_temperature_scaling",
                "temperature": float(temperature),
                "min_temperature": 1.0,
                "calibrated": True,
                "calibration_sample_count": int(calibration_sample_count),
            },
            "selective_rejector": rej_payload,
        }
        stage_cal = stage_dir / "calibration_manifest.json"
        stage_cal.write_bytes((json.dumps(cal_manifest, indent=2) + "\n").encode("utf-8"))
        cal_sha = sha256_file(stage_cal)

        bundle_check, container = verify_model_container_bundle(
            {
                "model_dir": stage_dir,
                "calibration_manifest_path": stage_cal,
                "expected_model_version": str(candidate_id),
                "expected_weights_sha256": art_hashes["model.safetensors"],
                "expected_tokenizer_sha256": art_hashes["tokenizer.json"],
                "expected_config_sha256": art_hashes["config.json"],
                "expected_calibration_sha256": cal_sha,
            }
        )
        if not bundle_check.get("ok") or container is None:
            raise RuntimeError(f"ModelContainer verification failed: {bundle_check}")

        container_info = {
            "model_version": container.verified_model_version or container.model_version,
            "model_checksum": container.model_checksum,
            "calibration_checksum": container.calibration_checksum,
            "temperature": container.calibration_temperature,
            "selective_rejector_enabled": bool((container._selective_rejector or {}).get("enabled", False)),
            "verified": bool(bundle_check.get("ok") and getattr(container, "verified", False)),
        }

        provenance = {
            "schema_version": "supportiq_fit3_provenance.v2",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "model_version": str(candidate_id),
            "display_name": str(display_name),
            "head_scope": "top_encoder" if freeze_prefixes else "full_encoder",
            "fit2_baseline_verified": fit2_hashes,
            "artifact_dir": str(resolved_out.relative_to(REPO_ROOT)).replace("\\", "/") if resolved_out.is_relative_to(REPO_ROOT) else str(resolved_out),
            "artifact_hashes": {
                "weights_sha256": art_hashes["model.safetensors"],
                "tokenizer_sha256": art_hashes["tokenizer.json"],
                "config_sha256": art_hashes["config.json"],
                "calibration_manifest_sha256": cal_sha,
            },
            "calibration": cal_manifest["calibration"],
            "selective_rejector": {
                "enabled": rej_payload["enabled"],
                "feature_spec": rej_payload["feature_spec"],
                "feature_dim": rej_payload["feature_dim"],
                "threshold": rej_payload["threshold"],
            },
            "reproducibility": {
                "command": repro_command,
                "seed": seed,
                "frozen_tensor_prefixes": list(freeze_prefixes),
                "frozen_tensor_count": len(frozen_hashes),
            },
            "split_manifest_summary": {
                "counts": split_manifest.get("counts"),
                "digests_sha256": split_manifest.get("digests_sha256"),
                "leakage_audit": split_manifest.get("leakage_audit"),
                "cache_sha256": split_manifest.get("cache_sha256"),
            },
            "internal_dev_selection": internal_dev_selection,
            "model_container_check": container_info,
        }
        (stage_dir / "fit3_manifest.json").write_bytes((json.dumps(provenance, indent=2) + "\n").encode("utf-8"))

        del model_cpu, reloaded, container
        gc.collect()
        if resolved_out.exists():
            raise FileExistsError(f"Output directory appeared concurrently: {resolved_out}")
        shutil.move(str(stage_dir), str(resolved_out))

    with tempfile.NamedTemporaryFile(dir=resolved_prov.parent, prefix=f".staging_prov_{candidate_id}_", suffix=".json", delete=False) as tf:
        stage_prov = Path(tf.name)
    try:
        stage_prov.write_bytes((json.dumps(provenance, indent=2) + "\n").encode("utf-8"))
        if resolved_prov.exists():
            raise FileExistsError(f"Provenance file appeared concurrently: {resolved_prov}")
        stage_prov.replace(resolved_prov)
    finally:
        if stage_prov.exists():
            stage_prov.unlink()
    return provenance


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 5 KL-anchored top/full DistilBERT adaptation on v3 splits.")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="enc_top2_bal")
    parser.add_argument("--temp", type=float, default=None)
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    payload = torch.load(DEFAULT_EXP_DIR / "fit2_v3_enriched_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)

    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])

    top2_freeze = (
        "distilbert.embeddings.",
        "distilbert.transformer.layer.0.",
        "distilbert.transformer.layer.1.",
        "distilbert.transformer.layer.2.",
        "distilbert.transformer.layer.3.",
    )
    sweep = [
        ("enc_top2_bal", {"freeze_prefixes": top2_freeze, "epochs": 5, "lr_enc": 1.5e-5, "lr_head": 5e-5, "w_bit_ce": 1.0, "w_bit_kl": 3.5, "w_ambig_kl": 4.0, "w_dom_ce": 2.0, "w_esc_safe": 10.0, "w_sup11_util": 3.0, "util_prob_extra": 0.04, "w_neg_unif": 4.0, "w_neg_sup11": 14.0, "w_anchor_l2": 0.08}),
        ("enc_top2_safe", {"freeze_prefixes": top2_freeze, "epochs": 5, "lr_enc": 1.5e-5, "lr_head": 5e-5, "w_bit_ce": 1.0, "w_bit_kl": 4.5, "w_ambig_kl": 4.5, "w_dom_ce": 2.0, "w_esc_safe": 14.0, "w_sup11_util": 2.8, "util_prob_extra": 0.04, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_anchor_l2": 0.12}),
        ("enc_all_kl4", {"freeze_prefixes": (), "epochs": 4, "lr_enc": 1.2e-5, "lr_head": 4e-5, "w_bit_ce": 1.0, "w_bit_kl": 4.0, "w_ambig_kl": 4.5, "w_dom_ce": 1.8, "w_esc_safe": 12.0, "w_sup11_util": 2.8, "util_prob_extra": 0.03, "w_neg_unif": 4.0, "w_neg_sup11": 16.0, "w_anchor_l2": 0.10}),
    ]

    cal_dom_lo, cal_dom_hi = payload["slice_ranges"]["cal_dom"]
    cal_bit_lo, cal_bit_hi = payload["slice_ranges"]["cal_bitext"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    cal_pos_y = np.array(
        [id2idx[r["intent"]] for r in payload["rows"][cal_dom_lo:cal_dom_hi] + payload["rows"][cal_bit_lo:cal_bit_hi]],
        dtype=np.int64,
    )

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
        model, frozen_hashes = train_encoder_candidate(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        cal_logits = np.vstack([Z_all[cal_dom_lo:cal_dom_hi], Z_all[cal_bit_lo:cal_bit_hi]])
        t_val = float(args.temp) if args.temp is not None else round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)
        m_clf = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        rej_params = None
        rej_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            orig_E = payload["E"]
            payload["E"] = torch.from_numpy(E_all.astype(np.float32))
            best_rej, rej_params = run_rejector_ablation(Z_all=Z_all, payload=payload, policy=policy, temperature=t_val, feature_spec="logit_geometry_v1")
            payload["E"] = orig_E
            m_sel = best_rej["metrics"]
            rej_summary = {"enabled": True, "c_val": best_rej["c_val"], "threshold": best_rej["threshold"], "clf_kpi": _score_summary(m_clf), "rej_kpi": best_rej["kpi"]}
        else:
            m_sel = m_clf

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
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
            split_manifest={**base_manifest, "wave4_added_rows": int(payload.get("wave4_added_count", 0))},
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
                "preset_config": {k: v for k, v in cfg.items() if k != "freeze_prefixes"},
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave5_enc --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = [{"name": "fit2_baseline", "T": 1.0, "rej": "off", "kpi": k0, "metrics": m0}]
    orig_E = payload["E"]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_candidate(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        cal_logits = np.vstack([Z_all[cal_dom_lo:cal_dom_hi], Z_all[cal_bit_lo:cal_bit_hi]])
        t_cal = round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)

        for t_val, t_tag in ((1.0, "T1.0"), (t_cal, f"Tcal({t_cal:.2f})")):
            if t_tag != "T1.0" and abs(t_cal - 1.0) < 1e-4:
                continue
            m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
            results.append({"name": f"{name}_{t_tag}", "T": t_val, "rej": "off", "elapsed_s": round(time.perf_counter() - t0, 1), "kpi": _score_summary(m), "metrics": m})

        payload["E"] = torch.from_numpy(E_all.astype(np.float32))
        best_rej, _ = run_rejector_ablation(Z_all=Z_all, payload=payload, policy=policy, temperature=1.0, feature_spec="logit_geometry_v1")
        payload["E"] = orig_E
        results.append({"name": f"{name}+lgeom", "T": 1.0, "rej": f"lgeom@C{best_rej['c_val']},t={best_rej['threshold']}", "kpi": best_rej["kpi"], "metrics": best_rej["metrics"]})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave5_enc_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 5 ENCODER DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<22} | {'T':>4} | {'Uns(d/c)':<8} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'CalDom A/D/W/Un/ECE':<22} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}/{m['cal_dom']['ece']:.3f}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<22} | {r['T']:>4.2f} | {u:<8} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {cd:<22} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
