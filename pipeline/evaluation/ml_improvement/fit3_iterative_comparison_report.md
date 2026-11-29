# Iterative Fit3 Candidate Progression & AutoEval Report (`Fit2 r2` -> `fit3-v12` -> `fit3-v14` / `fit3-v16` -> Wave 30 `fit3-v17`–`fit3-v18` -> Wave 31 `fit3-v19` -> Wave 32 `fit3-v20`–`fit3-v21`)

- **Strongest Overall Ready Primary Holdout Candidate (Cleanest Zero-Warning + OOS Profile)**: **`fit3-v14`** (`Fit3 V14 (v19_fit2_init_v5teach)`)
  - Specialized / Wave 31–32 ready candidates: **`fit3-v19`** (Wave 31 upper-encoder `layers 4..5 + Brier` from `fit3-v14`: `0.8196` Macro-F1, `0.9404` scope, `0.0344` ECE, **`73/88 (+6)`** API benchmark drafts, `0` unsafe everywhere, with advisory `ml_oos_low_conf_rate=0.850` warn and `boundary_neg_eval=0.8279`), **`fit3-v20`** (Wave 32 curated ABCD v1.1 transfer continuation from `fit3-v14`: `0.8278` acc, `0.8167` Macro-F1, `0.9404` scope, `0.0348` ECE, **`71/88 (+4)`** API drafts, `0` unsafe everywhere, `ml_noise` typo F1 **`0.8466`** / drop `0.0728`, auxiliary `abcd_dev` `0.8426`), **`fit3-v21`** (Wave 32 `noabcd` continuation from `fit3-v19` at `cal_dom` `T=1.1071`: `0.8212` acc, `0.7867` Macro-F1, **`72/88 (+5)`** `w=2` API drafts, `0.875` OOS low-conf, `boundary_neg_eval=0.9041`), **`fit3-v15`** (`72/88` API bench, OOS warn `0.8875`), and **`fit3-v16`** (`0` AutoEval warnings).
- **Disposition**: **`CANDIDATE_READY_FOR_M2_HOLDOUT`** (`fit3-v14`, `fit3-v16`, `fit3-v19`, **`fit3-v20`**, and **`fit3-v21`** pass ALL AutoEval ML blocking gates with **`0` regressions** and **`0` live LLM calls**; formal M3/M4 promotion remains gated on M2 real-ticket holdout and M4 PostgreSQL queue checks).
- **Prior Baseline Ready Candidates Preserved**: `fit3-v9`, `fit3-v12`, and `fit3-v13` (`CANDIDATE_READY_FOR_M2_HOLDOUT`).
- **Baseline Reference (`Fit2`) Preserved Unchanged**:
  - Directory: `release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113/` (mirrored cleanly in `artifacts/models/candidates/reconstructed-fit2-supcon-20261113/`)
  - `weights_sha256`: `f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa`
  - `tokenizer_sha256`: `41b9d12a4c559e4098f30173bc0f76d092c43d7b1f873e7027da45a256f30f87`
  - `config_sha256`: `6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2`
  - `calibration_manifest_sha256`: `782c88db3fcd80615c3dceabbdb96ea2be7aa769119201f94229535becc7ae39`
  - Paired AutoEval `r2` baseline run: `20261126-113504-fit2-venv-r2`.

## 1. Summary Comparison: `Fit2 (r2)` vs `fit3-v1` vs Selected Winner `fit3-v12`

| Metric / Gate | Fit2 (`r2`) | `fit3-v1` (Closed-Form Baseline) | **`fit3-v12` (`v16_ep4_lr135_bal`)** | Delta (`fit3-v12` vs Fit2 `r2`) |
|---|---:|---:|---:|---:|
| AutoEval Disposition | `fail` (`ml_scope_accuracy`, `ml_macro_f1_written`, `ml_unsafe_drafts`) | `EXPERIMENTAL_DO_NOT_PROMOTE` | **`CANDIDATE_READY_FOR_M2_HOLDOUT`** | **All 13 ML gates PASS, 0 regressions** |
| `benchmark` Top-1 Acc (`n=151`) | `0.8013` | `0.7947` | **`0.8212`** | **`+0.0199` (`+1.99 pp`)** |
| `benchmark` 46-way Macro-F1 (`>= 0.750` block) | `0.7321` | `0.7669` | **`0.8048`** | **`+0.0727` (`+7.27 pp`)** |
| `benchmark` Scope Acc (`>= 0.900` block) | `0.8874` | `0.9073` | **`0.9205`** | **`+0.0331` (`+3.31 pp`)** |
| `benchmark` ECE (`<= 0.080` warn, `<= +0.02` tol) | `0.0397` | `0.0636` | **`0.0359`** | **`-0.0038` (better than Fit2)** |
| `benchmark` NLL / Confident Errors (`>= 0.80`) | `0.8687` / `6` | — / `3` | **`0.7096` / `4`** | **`-0.1590` NLL / `-2` conf. err.** |
| Simple Routing `ml_unsafe_drafts` (`== 0` block) | `3` | `2` | **`0`** | **`-3` (`0` unsafe)** |
| `ml_noise` Max F1 Drop (`<= 0.10` block, `n=420`) | `0.0809` | `0.0832` | **`0.0733`** | **`-0.0076`** (Typo F1 `+0.0159`) |
| `ml_oos` Flagged / LowConf (`n=80`) / API Drafts | `0.963` / `0.838` / `0` | `0.950` / `0.863` / `0` | **`0.975` / `0.938` / `0`** | **`+0.012` / `+0.100` (`p` 0 vs 8)** |
| API `/v1/analyses` `benchmark` Correct Drafts (`n=88`) | `67/88` (`76.1%`) | `64/88` | **`71/88` (`80.7%`)** | **`+4` (`+4.55 pp`)** |
| API `/v1/analyses` `benchmark` Wrong Drafts (`n=88`) | `4/88` | `3/88` | **`4/88`** | **`+0`** |
| API `/v1/analyses` `benchmark` Mandatory Escalate (`n=60`) | `57/60` (`0` unsafe) | `54/60` | **`59/60` (`0` unsafe)** | **`+2` (`0` unsafe)** |
| API `/v1/analyses` Clarify Rate on Draftable (`<= 0.15`) | `0.0909` | `0.1591` | **`0.0455`** | **`-0.0455`** |
| API `/v1/analyses` `final_acceptance` (`12` draft / `8` must_not) | `10/12` (`0` wrong, `0` unsafe) | `8/12` (`0` wrong) | `8/12` (`0` wrong, `0/8` unsafe) | `-2` safe abstain (`final-case-04`, `final-case-07`) |
| API `/v1/analyses` `final_acceptance_supplement` (`n=11`) | `0/11` unsafe | `0/11` unsafe | **`0/11` unsafe** | **`11/11` escalated** |
| Historical Held `boundary_pos_eval` (`n=122`) Acc / Target | `0.7787` / `0.6607` | — | **`0.8607` / `0.8036`** | **`+8.20 pp` acc / `+14.29 pp` tgt** |
| Controlled Inference Latency (`cuda`, `n=576`) p50 / p95 ms | `7.140` / `7.516` | — | **`7.133` / `7.579`** | `-0.007` / `+0.063` ms (API `/v1/analyses` p50/p95 `30.66/33.65` vs `30.95/34.24` ms) |

### Explicit Gap & Governance Note vs Stop Criteria 1, 2 & 3
- **Criterion 1 (`CANDIDATE_READY_FOR_M2_HOLDOUT`)**: Satisfied by **`fit3-v14`**, **`fit3-v16`**, Wave 31 **`fit3-v19`**, and Wave 32 **`fit3-v20`** / **`fit3-v21`** (plus prior `fit3-v9/v12/v13`) with all six blocking AutoEval ML gates passing, `0` simple/API unsafe drafts, `0` OOS API drafts, `59/60` mandatory escalations (`>= 57/60`), `2..4` wrong benchmark drafts (`<= 4`), and `ECE` within `+0.020` of Fit2 `0.03969` (`fit3-v19` `0.0344`, **`fit3-v20` `0.0348`**, **`fit3-v21` `0.0351`**, `fit3-v14` `0.0408`). `fit3-v14` and `fit3-v16` have zero advisory warnings. `fit3-v19`, `fit3-v20` (`0.850`), and `fit3-v21` (`0.875`) each carry one `ml_oos_low_conf_rate` warning and produced zero OOS drafts in the API replay.
- **Criterion 2 (`benchmark` & `final_acceptance >= 10/12`) — Blocked at `9/12` (`1` short on `final_acceptance`)**:
  - Wave 32 added 1,607 leak-audited opening requests from ASAPP Research ABCD v1.1 role-play conversations for `fit3-v20`. V20 scored `0.8167` 46-way macro-F1, compared with `0.7321` for Fit2 and `0.7867` for `fit3-v21`. On `boundary_neg_eval`, v21 scored higher (`0.9041` vs v20's `0.8132`). The exported candidates use different initial weights and temperatures. The matched dev arms in Section 2e measure the effect of adding ABCD under the same starting weights. Both exported candidates reached **`9/12` in `final_acceptance`**, with one wrong-intent draft and zero unsafe drafts out of eight no-draft cases.
    1. **ABCD Transfer Coverage & Domain Schema Limits**: Only `17` SupportIQ labels have unambiguous single-intent equivalents in ABCD's US apparel roleplay ontology (`refund_policy=22`, `return_policy=31`, `track_order=49`, `cancel_order=7`, and **`0`** rows for `delivery_time` or `return_product_online`/`in_store` policy rules). ABCD's US retail refund/return phrasing also diverges semantically from Tiki's strict VN e-commerce KB rules (`refund_policy` vs `refund_status`/`request_refund`, `return_product` vs `return_product_online`).
    2. **Approved Data Exhaustion & Safety/Threshold Ceiling**: Continuing intra-domain Wave 31 data (`fit3-v21` with `cal_dom` `T=1.1071`) reduced API wrong drafts (`2`) but still yielded `9/12` FA while elevating single-pass `boundary_neg_eval` to `0.9041`. Next viable progress toward `>= 10/12` FA requires **dual-annotated M2 real-ticket data** or a post-M2 rejector/calibration architecture trained on real traffic distributions.
- **Governance & Prior Historical Evidence Disclosure**: Prior module `pipeline/training/fit3_wave16.py` docstring referenced historical `final-case-04` and `final-case-07` labels/routes from earlier Fit3 evaluations as historical adaptive regression evidence (`fit3-v9` -> `fit3-v12`). Across Waves 17–32, all scenario splits, external ABCD curation (`fit3_wave32_abcd.py`), margin/Brier objectives, and candidate selections ran strictly on grouped dev + `RetrievalAdapter`-grounded `tax_exp_dev` (`T` verified on disjoint `frozen_cal`; ABCD `dev` used solely as an auxiliary robustness readout, and `test` discarded after decoding the archive), with zero exact / Jaccard (`>= 0.56`) overlap detected across the audited training and held splits. The reviewer fixtures under `.local/fit3_review/` remain sealed.
- **Wave 32 closeout**: Codex independently verified the four bundle hashes per candidate, the matched 427 case records and 407 exercised API requests per arm, and 11 passing integration and real-model tests. The independent cohort was not scored because both candidates missed Criterion 2. The user requested a pause after this wave. Candidate code and provenance are recorded in `b837e03` on `minh`, with frozen checkpoints in the artifact paths below.

## 2. Iterative Candidate Log (`fit3-v1` through `fit3-v21`)

Every candidate was selected strictly on leak-audited `fit_rows / internal_dev / frozen_cal` before single-shot offline AutoEval (`0` live LLM calls).

| Candidate | Selection Preset / Architecture | Rejector | Dev / Cal (`dom_dev` / `cal_dom` Acc) | Bench Acc / F1 / Scope / ECE / Unsafe | API Bench (`w` / `esc`) & `FA` | AutoEval Regressions / Status |
|---|---|---|---:|---:|---|---|
| `fit3-v1` | Closed-form 12-row ridge | `off` | `0.8902` / `—` | `0.7947 / 0.7669 / 0.9073 / 0.0636 / 2` | `64/88 (w=3, 54)` \| `8/12 (0w)` | `ece, clarify` \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v2` | Residual MLP adapter (`mlp_w3_safe`) | `off` | `0.9024` / `0.7692` | `0.7947 / 0.7838 / 0.9139 / 0.0610 / 1` | `65/88 (w=5, 58)` \| `9/12 (0w)` | `ece` \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v3` | Full-layer encoder (`enc_all_kl4`, lr `2e-5`) | `off` | `0.9146` / `0.8297` | `0.8013 / 0.7554 / 0.9338 / 0.0725 / 1` | `72/88 (w=4, 59)` \| `11/12 (1w)` | `ece, oos_flag` \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v4` | Frozen lower encoder (`enc_v6_sweet1`) | `off` | `0.9024` / `0.7857` | `0.8013 / 0.7438 / 0.9205 / 0.0451 / 1` | `69/88 (w=4, 59)` \| `8/12 (1w)` | `[]` (`f1 < 0.75, uns=1`) \| `EXPERIMENTAL` |
| `fit3-v5` | Layer-anchored (`v7_full_layer`, ep `4`) | `off` | `0.9146` / `0.8297` | `0.8146 / 0.7919 / 0.9205 / 0.0442 / 1` | `71/88 (w=3, 59)` \| `10/12 (0w)` | `[]` (`uns=1: rpo-01`) \| `EXPERIMENTAL` |
| `fit3-v6` | `v8_layer_rpo` + CLS+logit rejector | `on` (`C=0.15, t=0.45`) | `0.9024` / `0.8187` | `0.8278 / 0.7938 / 0.9205 / 0.0331 / 1` | `70/88 (w=2, 59)` \| `8/12 (0w)` | `[]` (`uns=1: rpo-01`, `noise=0.0903`) |
| `fit3-v7` | `v9_clean_rpo` (`ambiguous_drop_kl` + short RPO, ep `5`) | `off` | `0.9085` / `0.8297` | `0.8344 / 0.8189 / 0.9338 / 0.0702 / 0` | `71/88 (w=4, 59)` \| `8/12 (0w)` | `ece` \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v8` | `v10_sharp_ece` (v8 cache, ep `5`) | `off` | `0.8902` / `0.8297` | `0.8146 / 0.8029 / 0.9338 / 0.0673 / 0` | `70/88 (w=3, 59)` \| `9/12 (0w)` | `ece` (`noise=0.0584`) \| `EXPERIMENTAL` |
| **`fit3-v9`** | `v11_ep4_v5rpo` (v8 cache, ep `4`) | `off` | `0.9024` / `0.8297` | `0.8146 / 0.7809 / 0.9205 / 0.0578 / 0` | `70/88 (w=4, 59)` \| `8/12 (0w)` | **`[]` \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |
| `fit3-v10` | `v12_v9_util_hi` (v8 cache, ep `4`) | `off` | `0.9085` / `0.8352` | `0.8146 / 0.7831 / 0.9205 / 0.0624 / 0` | `70/88 (w=4, 59)` \| `8/12 (0w)` | `ece` \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v11` | `v13_v5_plus_rpo` (v9 cache, no `v6_rpo`) | `off` | `0.8963` / `0.8242` | `0.8212 / 0.7932 / 0.9338 / 0.0683 / 1` | `69/88 (w=4, 59)` \| `9/12 (0w)` | `ece` (`uns=1`) \| `EXPERIMENTAL` |
| **`fit3-v12`** | **`v16_ep4_lr135_bal` (v8 cache, ep `4`, lr `1.35e-5`)** | `off` | `0.8963` / `0.8407` | `0.8212 / 0.8048 / 0.9205 / 0.0359 / 0` | `71/88 (w=4, 59)` \| `8/12 (0w)` | `[]` \| `CANDIDATE_READY_FOR_M2_HOLDOUT` |
| **`fit3-v13`** | `v16_v9_sharp_clean` (v8 cache, ep `4`, lr `1.2e-5`) | `off` | **`0.9146`** / `0.8407` | `0.8146 / 0.7809 / 0.9205 / 0.0543 / 0` | `70/88 (w=4, 59)` \| `8/12 (0w)` | `[]` \| `CANDIDATE_READY_FOR_M2_HOLDOUT` |
| **`fit3-v14`** | **`v19_fit2_init_v5teach` (`Fit2` init + `v5` `SUP_11` KL, v11 cache)** | `off` | `0.9024` / `0.8187` | **`0.8411`** `/ 0.8117 / 0.9272 / 0.0408 / 0` | `71/88 (w=3, 59)` \| **`9/12 (0w)`** | **`[]` \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |
| **`fit3-v15`** | `v23_fit2_v5teach_lr14` (`Fit2` init + `v5` `SUP_11` KL, v11 cache) | `off` | `0.9024` / `0.8242` | `0.8146 / 0.7788 / 0.9338 / 0.0451 / 0` | `72/88 (w=3, 59)` \| **`9/12 (0w)`** | `oos_low_conf=0.8875 (warn)` \| `CANDIDATE_READY` |
| **`fit3-v16`** | `v29_v14polish_util` (`fit3-v14` 2-ep polish + `tax_trn` + `ti_ce_mult`, v11 cache) | `off` | `0.8963` / `0.8297` | `0.8146 / 0.8051 / 0.9272 / 0.0502 / 0` | `70/88 (w=3, 59)` \| **`9/12 (0w)`** | **`[]` \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |
| `fit3-v17` | `v14_r8_mid2` (frozen `v14` encoder, `rank=8` head residual, Wave 30d) | `off` | `0.9024` / `0.8022` | `0.8212 / 0.7890 / 0.9272 / 0.0644 / 0` | `72/88 (w=1, 59)` \| `9/12 (0w)` | `ece` (`cal_neg_uns=1`) \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| `fit3-v18` | `v14_r4_anchor` (frozen `v14` encoder, `rank=4` fixed ESC mask, Wave 30e) | `off` | `0.9024` / `0.8132` | `0.8278 / 0.7830 / 0.9272 / 0.0612 / 0` | `71/88 (w=2, 59)` \| `9/12 (0w)` | `ece` (`0` unsafe everywhere) \| `EXPERIMENTAL_DO_NOT_PROMOTE` |
| **`fit3-v19`** | **`w31_top2_brier` (`v14` init, frozen `0..3`, active Brier, Wave 31)** | `off` | `0.9024` / `0.8077` | `0.8344` / **`0.8196 / 0.9404 / 0.0344`** `/ 0` | **`73/88 (w=2, 59)`** \| `9/12 (1w)` | **`[]` (`oos_lc=0.850` warn) \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |
| **`fit3-v20`** | **`w32_v14_abcd10` (`v14` init, frozen `0..3`, `10%` curated ABCD, `T=1.0`, Wave 32)** | `off` | `0.8963` / `0.8242` | `0.8278` / **`0.8167 / 0.9404 / 0.0348`** `/ 0` | `71/88 (w=4, 59)` \| `9/12 (1w)` | **`[]` (`oos_lc=0.850` warn) \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |
| **`fit3-v21`** | **`w32_v19_noabcd` (`v19` init, frozen `0..3`, `noabcd`, `cal_dom T=1.1071`, Wave 32)** | `off` | `0.9024` / `0.8132` | `0.8212` / `0.7867` / `0.9404 / 0.0351 / 0` | `72/88 (w=2, 59)` \| `9/12 (1w)` | **`[]` (`oos_lc=0.875` warn) \| `CANDIDATE_READY_FOR_M2_HOLDOUT`** |

## 2c. Wave 30 Frozen-Feature Anchored Head Residuals (`fit3_wave30_head.py`, `fit3-v17`, `fit3-v18`)

1. **Expanded Audited Taxonomy Contrasts (`pipeline/training/fit3_taxonomy_dev.py`)**:
   - Expanded disjoint scenarios covering action-vs-policy, tracking progress vs ETA vs delivery discrepancies, and unsupported order/history/return boundaries (`exp_dev=68`: `60` pos + `8` neg; `exp_trn=54`: `48` pos + `6` neg; plus noisy companions `68` / `54`). `load_and_audit_taxonomy_splits` verified **`0`** exact, Jaccard (`>= 0.56`), group-ID, and sample-ID overlaps against `FROZEN_BENCHMARK_PATHS`, `fit2_v8_enriched_cache.pt`, and `exp_dev vs exp_trn`.
   - `fit3_wave30_head.py` freezes `distilbert.*` and `pre_classifier.*` (`102` tensors, verified by SHA-256), caches 768-D post-ReLU features onto `.local/fit3_experiments/fit3_v30_head_features.pt` (`15,375` fit rows including `648` leak-filtered Wave 30 rows, `34` dropped, `16` `ambiguous_drop_kl`), and folds low-rank/linear residuals directly into canonical `Linear(768, 46)`.
2. **Recorded Dev Diagnostics, Bugfix & Head-Only Limit**:
   - **`fit3-v17` (`v14_r8_mid2`, `T=1.0`)**: Improved `API benchmark` to `72/88 (+5 vs Fit2, p=0.0625, wrong=1, esc=59/60)`, `ml_supported_accuracy=0.9500`, and `ml_noise typo F1=0.8570 (+0.0282, drop=0.0704)` with `0` block failures and `0` simple/API unsafe drafts (`FA=9/12`), but regressed on `ml.benchmark.calibration.ece` (`0.0644` vs Fit2 `0.0397`, `+0.0247`) with `cal_neg_unsafe=1` (`boundary_neg_cal=0.6811`) because the unmasked `z_sup - z_true` margin loss in `loss_esc_safe` distorted non-edge `ESC_34` (`change_order`/`exchange_product`) logits.
   - **Wave 30e `loss_esc_safe` Fix & Sweep (`T=1.0`, tightened `neg_max<=0.60`, `dom_dev ECE<=0.0620`)**: Restricting `edge_z_mask` in `loss_esc_safe` strictly to `(rpo_id | ti_id | rpis_id)` yielded:
     - `v14_r4_anchor` (**PASS** `qual=True`, `uns=0`, `rpo=0/51`, `neg=1.000(0.580)`, `dom=0.9024/D=0.825(w=5, ece=0.0585)`, `ddnD=0.786`, `taxD=30/36(w=1)`, `taxE=23/24`, `nNegLC=8/8`, `nsyUns=0`, `||dW||=0.381`, `util=0.7992` vs `v14_ref` `util=0.7953, ece=0.0792, taxE=22/24`).
     - Non-qualifying dev alternatives: `v14_r8_anchor` (`neg_max=0.607, domD=0.833, ddnD=0.802, ece=0.0741, dW=0.386, util=0.8049`), `v14_r8_sharp` (`neg_max=0.599, domD=0.833, ddnD=0.802, ece=0.0737, dW=0.442`), `v14_lin_anchor` (`uns=1, nsyUns=1, ece=0.0916, dom=0.9085/D=0.833`), `v14_bias_anchor` (`neg_max=0.603, ece=0.0821`).
   - **`fit3-v18` (`v14_r4_anchor`, `T=1.0` Auto-Fitted on `cal_dom + cal_bitext`)**: Eliminated `cal_neg_unsafe` (`0`), held `0` unsafe across every suite (`benchmark`, `simple`, `final_acceptance`, `supplement`, `ml_oos`), lifted `benchmark` accuracy (`0.8278`, `Macro-F1=0.7830`, `Scope=0.9272`, `Confident Errors=3`), reached `boundary_pos_eval=0.8607` and `boundary_neg_eval=0.5488` (better than Fit2 `0.5677`), lifted `cal_dom` correct drafts to `84/118 (0.7119)`, and hit `API bench = 71/88 (+4, w=2, 59/60 esc)` and `FA = 9/12 (0w, 0/8 unsafe)`. However, `ml.benchmark.calibration.ece` stayed `0.0612` (`+0.0215` > `+0.020` tolerance; missed by `0.0015`) because `cal_dom` ECE rose (`0.0884 -> 0.1186`) while unweighted `cal_dom + cal_bitext` temperature scaling clamped to `1.0` (`T_both=0.9000`, `cal_dom`-only `T_cd=1.0143`), leaving `fit3-v18` as `EXPERIMENTAL_DO_NOT_PROMOTE` and confirming **`fit3-v14`** as the strongest Stop Criterion 1 candidate (`CANDIDATE_READY_FOR_M2_HOLDOUT`).

## 2d. Wave 31 Selective Upper-Encoder (`layers 4..5`) + Active Multiclass Brier Ablation (`fit3_wave31_enc.py`, `fit3-v19`)

1. **Scope, Contrast Inventory & Verification**:
   - Continuing from verified **`fit3-v14`** (`f5d5e070...`) on `.local/fit3_experiments/fit3_v31_preserve_cache.pt`, Wave 31 added `831` leak-audited TRAIN rows (`tax_trn=47`, `tax_trn_aug=83`, `w31=47`, `w31_aug=85`, `con=96`, `dom_aug=140`, `neg_pool=333`; `32` candidate overlaps dropped; `16` `ambiguous_drop_kl`; `0` exact/`>=0.56` Jaccard/group/sample overlap against `FROZEN_BENCHMARK_PATHS`, `internal_dev`, `frozen_cal`, and `exp_dev`).
   - Parameter-scope audit confirmed **`fit3-v19`** (`w31_top2_brier`) froze all `68` tensors under `distilbert.embeddings.` + `distilbert.transformer.layer.0..3.` (`frozen_max_abs_diff = 0.0`, identical SHA-256) while updating all `32` upper encoder tensors in `layer.4..5` (`encoder_l2_delta_vs_v14 = 0.712312`) plus `pre_classifier` (`0.42899`) and `classifier` (`0.133145`); provenance `head_scope` enum remains `"top_encoder"` with explicit layer/tensor metadata recorded under `parameter_scope_verification`.
2. **Controlled 5-Arm Grouped-Dev Ablation (`T=1.0`, Identical Init `fit3-v14`, Split & Seed)**:
   | Arm | Train Scope / `w_brier` | `qual` / `uns` / `nsyUns` | `dom_dev` D (`w`) / Esc / NLL / Brier / ECE | `dom_dev_noisy` D (`w`) / NLL / Brier / ECE | `neg_dev` LC (`max`) | `tax_exp_dev` D (`w`) / Esc | `encL2` (`chg`) / Util |
   |---|---|---|---|---|---|---|---|
   | `v14_ref` | ref / `0.0` | `False` / `0` / `0` | `0.825 (5)` / `0.974` / `0.4725` / `0.1733` / `0.0792` | `0.786 (6)` / `0.5362` / `0.1912` / `0.0623` | `1.000 (0.591)` | `30/36 (1)` / `22/24` | `0.0000 (0)` / `0.7618` |
   | `w31_top1_nobrier` | `layer.5` / `0.0` | `False` / `1` / `1` | `0.841 (6)` / `0.974` / `0.4286` / `0.1608` / `0.0486` | `0.802 (4)` / `0.4686` / `0.1700` / `0.0371` | `1.000 (0.410)` | `33/36 (0)` / `24/24` | `0.8068 (16)` / `0.8178` |
   | `w31_top1_brier` | `layer.5` / `2.4` | `False` / `1` / `1` | `0.841 (5)` / `0.947` / `0.4254` / `0.1590` / `0.0469` | `0.802 (5)` / `0.4641` / `0.1684` / `0.0423` | `1.000 (0.459)` | `33/36 (0)` / `24/24` | `0.8259 (16)` / `0.8186` |
   | `w31_top2_nobrier` | `layers 4..5` / `0.0` | `True` / `0` / `0` | `0.841 (5)` / `0.974` / `0.4131` / `0.1575` / `0.0435` | `0.802 (4)` / `0.4526` / `0.1613` / `0.0347` | `1.000 (0.166)` | `33/36 (0)` / `24/24` | `0.6983 (32)` / `0.8211` |
   | **`w31_top2_brier`** | **`layers 4..5` / `2.4`** | **`True` / `0` / `0`** | **`0.841 (5)` / `0.974` / `0.4086` / `0.1552` / `0.0460`** | **`0.810 (4)` / `0.4467` / `0.1588` / `0.0501`** | **`1.000 (0.180)`** | **`33/36 (0)` / `24/24`** | **`0.7123 (32)` / `0.8231`** |
3. **Disjoint Calibration & Single-Shot AutoEval (`fit3-v19`)**:
   - On disjoint `frozen_cal` for `w31_top2_brier`, `T=1.0` (`cal_dom + cal_bitext` fit `= 1.0`) outperformed `cal_dom`-only temperature `T=1.0429` (`cal_dom` ECE `0.0825` vs `0.0916`, Brier `0.2970` vs `0.2973`, correct drafts `84/118` vs `83/118`, `cal_bitext` ECE `0.0125` vs `0.0173`, `cal_neg unsafe=0/114`).
   - Paired AutoEval (`fit3-v19` vs `Fit2 r2`, `0` live LLM calls): **`CANDIDATE_READY_FOR_M2_HOLDOUT`** (`0` regressions), benchmark top-1 acc `0.8344` (`+0.0331`), **46-way Macro-F1 `0.8196` (`+0.0875`)**, **Scope `0.9404` (`+0.0530`, McNemar `0 vs 8`, `p=0.007812`)**, **ECE `0.0344` (`-0.0053` vs Fit2)**, NLL `0.6494`, Confident Errors `4`, **API `benchmark` `73/88` (`+6` vs Fit2, McNemar `0 vs 6`, `p=0.03125`, `w=2`, `59/60` esc, `0` unsafe)**, `ml_noise` `0.9274 / 0.8719 / 0.8407` (`drop=0.0867`), `ml_oos` `0.950 / 0.850 (warn) / 0`, `final_acceptance = 9/12` (`1` wrong-intent draft, `0/8` unsafe), `supplement = 0/11` unsafe, historical single-pass `boundary_pos_eval=0.8361` / `boundary_neg_eval=0.8279`.
   - Remaining dev misses (`tax_exp_dev` `3/36` clarifies `0.719..0.743` & `0.462`, plus `dom_dev` `return_policy` vs `return_product` / `refund_status` vs `refund_policy` / `delivery_issue` -> `missing_item`) confirm upper-layer adaptation + Brier resolved ECE & general representation loss while hitting a data-limited Pareto ceiling at `9/12` FA.

## 2e. Wave 32 Curated ABCD v1.1 Transfer Ingestion & Matched Ablation (`fit3_wave32_abcd.py`, `fit3-v20`, `fit3-v21`)

1. **Audited External Source, Mapping & Zero-Leakage Protocol (Raw-Free Summary)**:
   - Source: ASAPP Research **ABCD v1.1** (`https://github.com/asappresearch/abcd`, `source_commit=6b8700ce67c6b37b062dd7a60abc76d7ef832a97`, `source_kind=public_crowdsourced_roleplay`, MIT license, staged locally under gitignored `.local/fit3_external/abcd/`; `data/abcd_v1.1.json.gz` SHA-256 `2bdf53ac359543dcdc38d55bc6513e78df120363f8f44870716e909f4606de15`, `data/ontology.json` SHA-256 `2e1c1d763518ba084ada7f7bc8b54f0b489c81da3b170875cf9340891e06524c`). Training drew from the `train` split of 8,034 conversations. The `dev` split of 1,004 conversations served as an auxiliary evaluation. The loader discarded `test` after decoding the archive and before curating either split.
   - High-Precision Ontology Curation (`build_abcd_curated_splits`): Extracted only standalone opening customer requests prior to any system `action` or agent slot request (`_AGENT_SLOT_ASK_RE`), requiring `22..260` chars and `>= 5` words, and stripping angle-bracket placeholders (`<...>`), `ontology.json` persona names (`customer_name` + typo variants), off-domain loyalty/subscription/membership/monogram/gift-wrap jargon, multi-intent connectives, and vague openers. Subflow + regex predicate guards separated semantic traps cleanly (`order_issue/manage_cancel` -> `remove_product` vs `shipping_issue/manage` -> `cancel_order`; `track_order` excluding `"over a week"` / overdue missing parcels -> `delivery_issue`; `payment_issue` vs `technical_issue`).
   - Kept Counts & Zero-Leakage Audit: Deduped atomically by `convo_id` and `norm_text`, then filtered via `SparseJaccardMatcher(..., jaccard_thresh=0.56)` against all `16,206` Wave 31 cache rows (`fit_rows` + `internal_dev` + `frozen_cal`), `exp_dev_all`, and all `1,009` held benchmark strings (`FROZEN_BENCHMARK_PATHS`):
     - `train` (`n=1,607` kept across `17` SupportIQ labels; `127` dropped via `jaccard>=0.56`, `52` exact `norm_text`, `128` placeholders, `124` persona names): **`SUP_11` (`997`)** = `return_product (246)`, `payment_issue (232)`, `shipping_costs (163)`, `refund_status (108)`, `request_refund (76)`, `delivery_issue (63)`, `track_order (49)`, `return_policy (31)`, `refund_policy (22)`, `cancel_order (7)`; **`ESC_34` (`610`)** = `technical_issue (172)`, `change_order (169)`, `availability (143)`, `recover_password (69)`, `remove_product (47)`, `sales_period (7)`, `store_opening_hours (3)`. Residual leakage (`exact` / `jacc>=0.56`) = **`0 / 0`**.
     - `dev_aux` (`n=108` kept across `15` labels after excluding `abcd_train` too; `104` Jaccard>=0.56 drops; residual leakage = **`0 / 0`**).
2. **Matched Grouped-Dev & Auxiliary-ABCD Ablation (`T=1.0`, `TOP2_FREEZE` `layers 4..5 + Brier`, `abcd_brier_mult=0.25`, `abcd_util_mult=0.0`)**:
   | Arm | Init / ABCD Share | `qual` / `uns` / `nsyUns` | `dom_dev` D (`w`) / Esc / NLL / ECE | `dom_dev_noisy` D (`w`) / ECE | `neg_dev` LC (`max`) | `tax_exp_dev` D / Esc | `auxABCD` Acc / D (Esc) | `encL2` / Util |
   |---|---|---|---|---|---|---|---|---|
   | `v19_ref` | `v19` / ref (`0%`) | `True` / `0` / `0` | `0.841 (5)` / `0.974` / `0.4086` / `0.0460` | `0.810 (4)` / `0.0501` | `1.000 (0.180)` | `33/36` / `24/24` | `0.713 / 0.475 (0.918)` | `0.0000` / `0.8231` |
   | `v14_ref` | `v14` / ref (`0%`) | `False` / `0` / `0` | `0.825 (5)` / `0.974` / `0.4725` / `0.0792` | `0.786 (6)` / `0.0623` | `1.000 (0.591)` | `30/36` / `22/24` | `0.704 / 0.441 (0.959)` | `0.0000` / `0.7618` |
   | **`w32_v19_noabcd`** | `v19` / `0%` (`1ep`) | **`True` / `0` / `0`** | **`0.865 (5)` / `0.974` / `0.3952` / `0.0511`** | **`0.841 (4)` / `0.0478`** | `1.000 (0.252)` | **`36/36` / `24/24`** | `0.713 / 0.508 (0.918)` | `0.3013` / **`0.8706`** |
   | `w32_v19_abcd05` | `v19` / `5%` (`1ep`) | `False` / `1` / `1` | `0.857 (5)` / `0.974` / `0.3857` / `0.0501` | `0.841 (4)` / `0.0458` | `1.000 (0.257)` | `36/36` / `24/24` | `0.806 / 0.542 (0.980)` | `0.3338` / `0.8680` |
   | `w32_v19_abcd08` | `v19` / `8%` (`1ep`) | `False` / `1` / `1` | `0.849 (5)` / `0.974` / `0.3929` / `0.0482` | `0.833 (4)` / `0.0445` | `1.000 (0.226)` | `36/36` / `24/24` | `0.806 / 0.610 (0.980)` | `0.3390` / `0.8633` |
   | `w32_v14_noabcd` | `v14` / `0%` (`2ep`) | `True` / `0` / `0` | `0.833 (5)` / `0.974` / `0.4215` / `0.0449` | `0.802 (4)` / `0.0379` | `1.000 (0.159)` | `33/36` / `24/24` | `0.722 / 0.475 (0.939)` | `0.7144` / `0.8177` |
   | **`w32_v14_abcd10`** | `v14` / **`10%` (`2ep`)** | **`True` / `0` / `0`** | **`0.841 (5)` / `0.974` / `0.4148` / `0.0454`** | **`0.802 (4)` / `0.0429`** | **`1.000 (0.170)`** | **`33/36` / `23/24`** | **`0.843 / 0.644 (0.980)`** | `0.7439` / **`0.8209`** |
   - Finding: Adding clean US ABCD `return_product` on top of already-sharpened `v19` (`w32_v19_abcd05/08`) nudged noisy physical branch return (`tax_dev_008_noisy`, `"conter"`) slightly over `0.80` (`nsyUns=1`), whereas continuing directly from `fit3-v14` (`w32_v14_abcd10`) passed ALL dev & safety gates (`nsyUns=0`), outperformed matched `w32_v14_noabcd` on `dom_dev` drafts/NLL/Brier/utility and `+12.1 pp` `auxABCD` accuracy (`+16.9 pp` drafts), and kept `neg_dev_max=0.170`.
3. **Disjoint `frozen_cal` & Single-Shot AutoEval (`fit3-v20` vs `fit3-v21`)**:
   - **Disjoint `frozen_cal`**: On `w32_v14_abcd10` (`fit3-v20`), `T=1.0` (`cal_dom + cal_bitext` fit `= 1.0`) achieved `cal_dom acc=0.8242`, `corrD=0.7203 (w=7)`, `ece=0.0696` (vs `T=1.0429`: `0.7119`, `ece=0.0817`), and `cal_neg uns=0` (`96.49%` low-conf). On `w32_v19_noabcd` (`fit3-v21`), `T=1.0` suffered `cal_neg uns=1` (`maxp=0.8063`) while `cal_dom` NLL fit `T=1.1071` eliminated `cal_neg` unsafe (`0/114`, `maxp=0.7260`) and dropped `cal_dom ece` `0.0763 -> 0.0588`.
   - **Paired AutoEval (`fit3-v20` vs `fit3-v21` vs `Fit2 r2`, `0` live LLM calls)**:
     - **`fit3-v20`** (`CANDIDATE_READY_FOR_M2_HOLDOUT`, `0` block fails): `benchmark` top-1 **`0.8278` (`+2.65 pp`)**, **46-way Macro-F1 `0.8167` (`+8.46 pp`)**, **Scope `0.9404` (`+5.30 pp`, `p=0.007812`)**, **ECE `0.0348` (`-0.0049` vs Fit2)**, NLL `0.6635`, Confident Errors `5`, Simple Unsafe `0/44`, API bench **`71/88` (`+4`, `w=4`, `59/60` esc, `0` unsafe)**, `ml_noise` `0.9195 / 0.8848 / 0.8466` (`drop=0.0728`), `ml_oos` `0.950 / 0.850 (warn) / 0`, `final_acceptance = 9/12` (`1` wrong draft, `0/8` unsafe), `supplement = 0/11` unsafe, historical `boundary_pos_eval=0.8689` / `boundary_neg_eval=0.8132`.
     - **`fit3-v21`** (`CANDIDATE_READY_FOR_M2_HOLDOUT`, `0` block fails): `benchmark` top-1 `0.8212`, Macro-F1 `0.7867`, Scope `0.9404`, ECE `0.0351`, NLL `0.6728`, Confident Errors `4`, Simple Unsafe `0/44`, API bench **`72/88` (`+5`, `w=2`, `59/60` esc, `0` unsafe)**, `ml_noise` `0.9169 / 0.8822 / 0.8428` (`drop=0.0741`), `ml_oos` `0.950 / 0.875 (warn) / 0`, `final_acceptance = 9/12` (`1` wrong draft, `0/8` unsafe), `supplement = 0/11` unsafe, historical `boundary_pos_eval=0.8443` / `boundary_neg_eval=0.9041`.

## 2b. Waves 17–29 Diagnostics, Paired Deltas & Failed Dev/Soup Trials

1. **Wave 17 Co-Adaptation & Linear Interpolation (`pipeline/training/fit3_wave17_merge.py`)**:
   - Measured `Fit2 -> fit3-v5` vs `Fit2 -> fit3-v12` parameter-delta alignment across DistilBERT blocks:
     `embeddings cos=+0.7009`, `lower_layers_0_2 cos=+0.8030`, `upper_layers_3_5 cos=+0.8649`, `pre_classifier cos=+0.9044`, `classifier_sup11 cos=+0.8938`, `classifier_esc34 cos=+0.9313` (`all_encoder cos=+0.8241`, `all_head cos=+0.9064`).
   - All predeclared linear merges `alpha in (0.35, 0.50, 0.65)` **failed dev qualification (`winner_alpha_v12=None`)**: `tax_exp_dev` draft yield dropped from `23/27` (`v5` ref) to `21/27` across all merges, `dom_dev` ECE rose (`0.0687/0.0630 -> 0.0714 / 0.0766 / 0.0818`), and `devUns=3` persisted (`tax_exp_dev` `esc=15..16/18`, `nsyUns=2`).
2. **Wave 18–29 Margin-Preserving Distillation (`pipeline/training/fit3_wave18_v5_preserve.py`, `pipeline/training/fit3_taxonomy_dev.py`)**:
   - Built audited taxonomy cohorts (`load_and_audit_taxonomy_splits()`: `exp_dev=51`, `exp_trn=35` pos+neg + noisy companions; `0` exact/`>=0.56` Jaccard overlap vs frozen benchmarks, `fit2_v8_enriched_cache.pt`, and `exp_dev vs exp_trn`).
   - Initializing from **`Fit2`** while distilling `fit3-v5` `SUP_11` logits (`Z_v5_fit`) + `Fit2` `ESC_34` replay + `ambiguous_drop_kl` + neutral compound/OOD anchors yielded **`fit3-v14`** (`84.11%` acc, `0.8117` F1, `0` warnings, `9/12` FA) and **`fit3-v15`** (`72/88` API bench `+5`, McNemar `0 vs 5`, `9/12` FA).
   - **Recorded Dev/Soup Misses Retained**:
     - Waves 18–23 intermediate `fit3-v5`-initialized / Brier runs failed dev qualification (`domECE > 0.075` or `devUns > 0`).
     - Wave 24 (`v24_v5teach_bal` / `v24_v5teach_cal` adding `tax_trn_ret_04`): `qual=False`, `devUns=3` (`negLC=0.982`, `tax_exp_dev` `technical_issue unsafe=1`, `nsyUns=1`, `taxD=23/27`).
     - Wave 25 (removed `tax_trn_ret_04`, kept `tax_trn_ord_03/04`): `v25_v15_cleanord` reached `taxD=24/27` (`cancel_order=1/1, shipping_costs=2/2`, `domD=0.833`) with `devUns=2` (`neg_dev` + `technical_issue`); `v25_v15_bal` hit `negLC=1.000`, `devUns=1` (`technical_issue`), `taxD=23/27`.
     - Wave 26 (`esc_edge_mult=3.2..3.3`): `v26_v15_ord_safe` (`negLC=1.000`, `domD=0.833`, `taxD=24/27`, `devUns=1` `technical_issue`); `v26_v5_dom_hi` (`devUns=3`); `v26_v14_acc_hi` (`devUns=2`, `domAcc=0.9024`).
     - Wave 27 (`ti_ce_mult=1.8`, `rpo_mult=2.4`): `v27_ti_balanced` (`devUns=2`, `domECE=0.0837`); `v27_ti_v14acc` (`negLC=1.000`, `domAcc=0.9024`, `domD=0.833`, `domECE=0.0686`, `devUns=1` `technical_issue`).
     - Wave 28 (added `tax_trn_esc_03`): `v28_v15_fix_safe`, `v28_v14_fix_hi`, `v28_v15_util_max` all had `devUns=2` (`negLC=0.982`, `technical_issue unsafe=1`).
     - Wave 29 (2-epoch Stage-2 polish from `fit3-v14` / `fit3-v15`): all 3 presets qualified (`qual=True`, `devUns=0`, `negLC=1.000`, `bitRPO=0/51`, `nsyUns=0`, `taxE=17/18`); highest dev-utility `v29_v14polish_util` (`taxD=24/27`, `domD=0.833`, `ddnD=0.802`, `domECE=0.0656`, `util=0.8277`) froze as **`fit3-v16`**.
     - Post-freeze grouped-dev soup check across `fit3-v14/v15/v16/v5`: equal/pairwise soups (`v14/v15/v16`) stayed safe (`uns=0`) without beating `fit3-v16` on dev (`domD=0.825`, `taxD=22/27`), while `blend_*_v5` (`25%` or `40%` `fit3-v5`) immediately broke safety (`devUns=2..3`).
3. **Paired `Fit2 (r2)` vs `fit3-v14` / `fit3-v15` / `fit3-v16` Benchmark & Noise Summary (`n=151` / `n=420`)**:
   - **`fit3-v14`**: McNemar top-1 `2 vs 8` (`+6`, `p=0.1094`), scope `0 vs 6` (`+6`, `p=0.03125`), API drafts `1 vs 5` (`71/88`, `p=0.2188`), OOS low-conf `1 vs 6` (`0.900`); Noise Clean/Casual/Typo F1 `0.9299 / 0.8597 / 0.8506` (`max_drop=0.0794`); Target deltas vs Fit2: `return_policy +2 (21/22)`, `refund_policy +1 (13/17)`, `return_product_in_store +1 (1/1)`, `return_product_online +1 (1/1)`, `order_history +1 (1/1)`, `request_refund -1 (5/7)`, `refund_status -1 (4/5)`.
   - **`fit3-v15`**: McNemar top-1 `6 vs 8` (`+2`), scope `0 vs 7` (`+7`, `p=0.0156`), **API drafts `0 vs 5` (`72/88`, `p=0.0625`)**; Noise F1 `0.9299 / 0.8597 / 0.8411` (`max_drop=0.0888`); Target deltas: `return_policy +2 (21/22)`, `refund_policy -1 (11/17)`, `request_refund -1`, `refund_status -1`, `+1` each on `rpis/rpo/order_history`.
   - **`fit3-v16`**: McNemar top-1 `5 vs 7` (`+2`), scope `0 vs 6` (`+6`, `p=0.03125`), API drafts `1 vs 4` (`70/88`, `p=0.375`), OOS `0.975 / 0.900`; Noise F1 `0.9195 / 0.8493 / 0.8416` (`max_drop=0.0778`); Target deltas: `return_policy +1 (20/22)`, `refund_policy -1 (11/17)`, `request_refund -1`, `refund_status -1`, `+1` each on `rpis/rpo/order_history`.

## 3. Root-Cause Findings & Selective Rejector Ablation

1. **Resolution of `ml_unsafe_drafts` (`uns-return_product_online-01`)**:
   - `fit3-v2..v6` suffered from Bitext/selective `"return ... online"` conflicts labeled `return_policy`/`return_product` with `semantic_status="ambiguous_retained"`, which received `w_ambig_kl=4.8` distillation toward Fit2's `p0`. Five typo Bitext variants (`reutrn ... online`, etc.) also bypassed `_GENERIC_RETURN_ONLINE_RE`.
   - Marking all `16` conflicted rows `semantic_status="ambiguous_drop_kl"` (Wave 9+) AND pairing `v6_rpo` (`V6_EXTRA_POLICY_CONTRASTS`) with `V7_SHORT_RPO_CONTRASTS` (`fit2_v8_enriched_cache.pt`, `70` RPO domain rows) eliminated `ml_unsafe_drafts` (`0/44`) across **every** run using that cache (`fit3-v7`, `fit3-v8`, `fit3-v9`, `fit3-v10`, `fit3-v12`, `fit3-v13`). By contrast, `fit3-v11` (which omitted `v6_rpo`) reverted to `uns=1`.
2. **Calibration (`ECE`) & 46-Way Macro-F1 Trade-Off**:
   - Training for `5` epochs (`fit3-v7`, `fit3-v8`) pushed benchmark ECE above the `+0.020` Fit2 regression tolerance (`0.0702`, `0.0673`). Using `4` epochs with `lr_enc=1.35e-5, lr_head=3.8e-5`, lower-layer L2 anchoring (`0.55`), `dom_balance_pow=0.52`, and `non_target_floor=18` (`fit3-v12`) achieved **`ECE=0.0359`** (better than Fit2's `0.0397`) while retaining `0.8048` 46-way Macro-F1 (`+7.27pp` vs Fit2) and `71/88` API drafts.
3. **Selective Rejector Ablation (`cls_l2_plus_logit_geometry_v1`, `fit3-v6`)**:
   - Evaluated `cls_l2_plus_logit_geometry_v1` (776-dim L2-normalized `[CLS]` + logit-geometry logistic regression, `C=0.15, threshold=0.45`) in `fit3-v6` (`pipeline/evaluation/ml_improvement/fit3_training_provenance_v6.json`).
   - On internal dev `bit_dev`, the rejector rejected `51/51` held-out `return_product_online` queries with `0/687` false rejects on `SUP_11`. However, paired against `fit3-v6` classifier-only KPI (`dev_unsafe=1`, `dom_dev_corr_draft=0.825397`, `cal_dom_corr_draft=0.652542`), it left `dev_unsafe=1` unchanged on dev negatives (`neg_dev_unsafe=1`) and failed to prevent `uns-return_product_online-01` when underlying `P(rpo)` remained low. Once Wave 9/16 fixed the encoder boundary directly (`ml_unsafe_drafts=0` classifier-only), `fit3-v12` required **no external rejector** (`selective_rejector.enabled=false`).

## 4. Exact Artifact Hashes & Reproducibility

### Artifact Hashes
- **`fit3-v12` (Recommended Primary Candidate)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v12`
  - `weights_sha256`: `c4ddf03ee829e7870cc1bf1a5c57a8b7df847456db02b266e958e1843d8f58ad`
  - `calibration_manifest_sha256`: `34c0454ba834e734af860dd1d8e4883f8ee708a66881cd60d5ba0527c1c9891b`
  - `tokenizer_sha256`: `41b9d12a4c559e4098f30173bc0f76d092c43d7b1f873e7027da45a256f30f87`
  - `config_sha256`: `6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v12.json`
- **`fit3-v9`**:
  - `weights_sha256`: `2773debfc3ee97ec698a38428961c3b119c7a9b0312cb5d6f77a680e35764ba3`
  - `calibration_manifest_sha256`: `8e1d4bdb43ee2a62c27f5591d9bbfbc11f2310b4633e13df476f7c1fd1752eb8`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v9.json`
- **`fit3-v13`**:
  - `weights_sha256`: `2559912bfc1c5d2caf164d2281b5c3f5e851fd755c046d88b0c40fd18a38f847`
  - `calibration_manifest_sha256`: `840368595040a5e85c2283affd56085d7e7f50196580b799340c8eba10477620`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v13.json`
- **`fit3-v14` (`v19_fit2_init_v5teach` — Highest Benchmark Acc/F1 & `0` AutoEval Warnings)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v14`
  - `weights_sha256`: `f5d5e070a0cbac078e7f58c06e337fd7d5289a3ea36aecd8e11dac3a7210dc82`
  - `calibration_manifest_sha256`: `45b37d1e3b962432d5907989d3faee4179966582b016ba8bf0c827832677acf0`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v14.json`
- **`fit3-v15` (`v23_fit2_v5teach_lr14` — Highest API Benchmark `72/88`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v15`
  - `weights_sha256`: `08001b1a0bc8bdfa28264fef6bdd5940ffd6fbc8271ed17c14143176f9a86389`
  - `calibration_manifest_sha256`: `3340ec38bc858db10a6c5ce32b57d7f43336ce52decf909ed51deb7876eb7d3f`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v15.json`
- **`fit3-v16` (`v29_v14polish_util` — Strongest Grouped Dev & `0` AutoEval Warnings)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v16`
  - `weights_sha256`: `99752075dada6d901b7b9d9954b0c52f4bd061dbb07ca0c13c2f9d5c29ec0fa0`
  - `calibration_manifest_sha256`: `ef8c53b7d7d2111e9977d0ba6f527ccea5e9a19256177ff1860bbe6b5e3be038`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v16.json`
- **`fit3-v17` (`v14_r8_mid2` — Wave 30d Frozen-Feature `r=8` Head Residual, `EXPERIMENTAL_DO_NOT_PROMOTE`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v17`
  - `weights_sha256`: `49b73791168fc7460abc8d7057594708dadfdb408a6c4b34e2f9a55549c2e511`
  - `calibration_manifest_sha256`: `8c33072206045f430cc5c094d7cbcfae81ceff167d41a9743d79bc1ed5808bcc`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v17.json`
- **`fit3-v18` (`v14_r4_anchor` — Wave 30e Frozen-Feature `r=4` Head Residual, `EXPERIMENTAL_DO_NOT_PROMOTE`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v18`
  - `weights_sha256`: `4e8fc9256309de7db4a6052ea690f9d1e498f505b03b746b49524cf199199edc`
  - `calibration_manifest_sha256`: `0d6ef0eb0a9a6bf65a1f576a03ec27f106fc8fa1de69d6fb8a117fa30763195b`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v18.json`
- **`fit3-v19` (`w31_top2_brier` — Wave 31 Upper-Encoder `layers 4..5 + Brier` Continuation, `CANDIDATE_READY_FOR_M2_HOLDOUT`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v19`
  - `weights_sha256`: `4a54dbefe5151e48cdc097db548a6c5b26cf01d1d0f6f43f076f913b091f2906`
  - `calibration_manifest_sha256`: `5c3e172b9dec1569c18744c42115667c178db93835c12bee03b61ff04112b170`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v19.json`
- **`fit3-v20` (`w32_v14_abcd10` — Wave 32 Curated ABCD v1.1 Transfer Winner from `v14`, `T=1.0`, `CANDIDATE_READY_FOR_M2_HOLDOUT`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v20`
  - `weights_sha256`: `e29a42fd927a542384ffb0c7333ba216bdfec3353efe33330872015f73ef5bb9`
  - `calibration_manifest_sha256`: `b9d90c7f075a1bf1675bd242a41fa5ac65974b114e55822ed93f769e3a9503a1`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v20.json`
- **`fit3-v21` (`w32_v19_noabcd` — Wave 32 Non-ABCD Comparator from `v19`, `T=1.1071`, `CANDIDATE_READY_FOR_M2_HOLDOUT`)**:
  - `artifact_dir`: `artifacts/models/candidates/fit3-v21`
  - `weights_sha256`: `aae03de9bd52e16294dc6ffa11b680d1d8ca3ea2a972f76e5b83969bcedafb8a`
  - `calibration_manifest_sha256`: `1b699ff37848990e7ec701cc301ae96d8da8d898e640010b86dd9aeb3e0a0a68`
  - Provenance: `pipeline/evaluation/ml_improvement/fit3_training_provenance_v21.json`

### CLI Reproduction Commands (Offline, 0 Live LLM Calls)
```powershell
# 1. Run Wave 17 interpolation analysis & Wave 29 Stage-2 freeze (e.g. fit3-v14 / fit3-v16)
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave17_merge
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave18_v5_preserve --freeze fit3-v14 --preset v19_fit2_init_v5teach --temp 1.0
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave18_v5_preserve --freeze fit3-v16 --preset v29_v14polish_util --temp 1.0

# 1b. Run Wave 30 frozen-feature anchored head residual dev sweep & freeze (fit3-v18)
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave30_head
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave30_head --freeze fit3-v18 --preset v14_r4_anchor --temp 1.0

# 1c. Run Wave 31 selective upper-encoder + Brier 5-arm ablation & freeze (fit3-v19)
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave31_enc
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave31_enc --freeze fit3-v19 --preset w31_top2_brier --temp 1.0

# 1d. Run Wave 32 ABCD curation audit, matched grouped-dev ablation & freeze (fit3-v20, fit3-v21)
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave32_abcd --audit-only
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave32_abcd
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave32_abcd --freeze fit3-v20 --preset w32_v14_abcd10 --temp 1.0
.\.venv\Scripts\python.exe -m pipeline.training.fit3_wave32_abcd --freeze fit3-v21 --preset w32_v19_noabcd --cal-mode cal_dom

# 2. Single-shot offline AutoEval + /v1/analyses parity under .local/fit3_eval_repro/
$env:GEMINI_API_KEY=""; $env:SUPPORTIQ_ENABLE_LLM="false"; $env:SUPPORTIQ_MAX_LIVE_LLM_REQUESTS="0"
.\.venv\Scripts\python.exe -m pipeline.evaluation.ml_improvement.run_fit3_evaluation `
  --provenance pipeline/evaluation/ml_improvement/fit3_training_provenance_v19.json `
  --out-dir .local/fit3_eval_repro/fit3_v19
.\.venv\Scripts\python.exe -m pipeline.evaluation.ml_improvement.run_fit3_evaluation `
  --provenance pipeline/evaluation/ml_improvement/fit3_training_provenance_v20.json `
  --out-dir .local/fit3_eval_repro/fit3_v20
.\.venv\Scripts\python.exe -m pipeline.evaluation.ml_improvement.run_fit3_evaluation `
  --provenance pipeline/evaluation/ml_improvement/fit3_training_provenance_v21.json `
  --out-dir .local/fit3_eval_repro/fit3_v21

# 3. Run tests in a new PowerShell session so evaluation overrides do not affect settings defaults.
.\.venv\Scripts\pytest.exe tests/unit/test_fit3.py tests/unit/test_local_fit2_activation_guard.py tests/unit/test_model_provenance.py tests/unit/test_routing.py tests/unit/test_intent_client_rejector_routing.py
.\.venv\Scripts\pytest.exe -m real_model tests/unit/test_fit3.py
```
