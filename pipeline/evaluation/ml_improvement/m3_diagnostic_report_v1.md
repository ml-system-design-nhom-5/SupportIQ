# Bounded M3 Diagnostics Report (v1 · Non-Promotional)

- **Generated (UTC)**: `2026-11-26T05:19:45.113282+00:00`
- **Plan**: `pipeline/evaluation/ml_improvement/m3_diagnostic_plan_v1.json` (`sha256=0fbc71894d60...`, `supportiq_m3_diagnostic_plan.v1`)
- **Frozen Model & Pinned Assets**: `fit2-supcon-energy-boundary-v1` (`weights=f695b1fe514a...`, `cal=782c88db3fcd...`, `kb=aaa924c4b48d...`, `policy=8789ee26acda...`, gateway `/v1/asset-versions` verified=`True`)
- **Baseline `A_release` vs `r2` Parity**: **PASS** (`27/27` aggregate checks; `427/427` case-by-case equality across `407` active API + `20` non-exercised rows; `live_llm_requests_made=0`)
- **Hardware / Threads**: `cuda` (`cuda=True`, `torch_num_threads=14`, `python=3.12.14`)
- **Non-Destructive Rerun Command**: `.venv/Scripts/python.exe -m pipeline.evaluation.ml_improvement.run_m3_diagnostics` (writes under `.local/m3/` without overwriting tracked reports).
- **Promotion & Holdout Status**: **BLOCKED / DIAGNOSTIC ONLY** (`intent_policy.v2.json`, `release/`, model weights, and `artifacts/evaluation/autoeval/latest.txt` unchanged; no M2 anonymized real-ticket holdout exists yet; `/v1/analyses` is stateless AI gateway only — `backend` ticket queue integration remains a separate M4 gate).

## 1. Stage-2 Calibration Temperature Fitting (`full_cal_split` = 824)

Only the `776` labeled 46-class positive rows (`690 bitext_cal` + `86 boundary_pos_calibration`) participate in NLL temperature fitting; `48 boundary_neg_calibration` rows are evaluated strictly as OOD/unsafe diagnostics with zero fake softmax targets. Production serving enforces scalar `min_temperature >= 1.0` (`apps/ml_inference/app.py:305-314`).

| Fit Variant | Search Domain | Fitted `T` | Hit Lower Bound (`T=1.0`) | Obj NLL @ `T=1.0` | Obj NLL @ Fitted `T` | Notes |
|---|---|---:|---:|---:|---:|---|
| `B_unweighted_cal` | `[1.0, 2.5]` | `1.0` | `True` | `0.141134` | `0.141134` | `776` positives unweighted (`88.9%` Bitext) |
| `B_stratified_cal` | `[1.0, 2.5]` | `1.0` | `True` | `0.542782` | `0.542782` | 50/50 inverse-stratum weighted (`bitext_cal=690` vs `boundary_pos_cal=86`) |

**Exploratory Unconstrained Reference (`[0.5, 2.5]`, ineligible for serving because `T < 1.0` fails `app.py:305`)**:
- Unweighted `776`: `T=0.7575` (`NLL 0.141134 -> 0.120302`)
- Stratified 50/50: `T=0.7995` (`NLL 0.542782 -> 0.512771`)
- `bitext_cal` alone (`690`, `99.86%` acc): `T=0.6615` (`NLL 0.026757 -> 0.007256`)
- `boundary_pos_calibration` alone (`86`, `79.07%` acc): `T=0.812` (`NLL 1.058807 -> 1.016089`)

## 2. Historical Calibration & Boundary Cohort Metrics (`full_cal_split` + `boundary_*_evaluation`)

| Variant | `T` | `bitext_cal` (690) NLL / ECE | `boundary_pos_cal` (86) NLL / ECE | `boundary_neg_cal` (48) Flag / Draft | `boundary_pos_eval` (122) NLL / ECE | `boundary_neg_eval` (39) Flag / Draft |
|---|---:|---|---|---|---|---|
| `A_release` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |
| `B_unweighted_cal` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |
| `B_stratified_cal` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |
| `C1_tighter_sensitive_conf` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |
| `C2_tighter_sensitive_and_default_conf` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |
| `C3_balanced_info_relax_with_sensitive_guard` | `1.0` | `0.0268` / `0.0208` | `1.0588` / `0.1728` | `48/48` / `0` | `1.0609` / `0.1351` | `39/39` / `0` |

## 3. Viewed AutoEval Replay (`benchmark` Simple vs Real `/v1/analyses` + `oos` + `final_acceptance` + Latency)

All `407` active non-fault `/v1/analyses` requests per variant run offline via `apps.ai_service.main.create_app()` with BGE over pinned `approved_kb.v2.json` and `0` live Gemini calls (`default_margin_threshold=0.10` fixed; argmax accuracy, `macro_f1`, and `ml_noise.max_f1_drop=0.0809` are invariant across variants). **Timing scope**: `Inf p95 ms` (`ModelContainer.predict`, `n=156`) is measured once per distinct `T` and shared across identical-`T` variants; `API p50 / p95 ms` (`n=407`) is a sequential single-run diagnostic with no production or concurrency latency guarantee.

| Variant | `T` | Simple `bench` Draft/Wrong/Unsafe (`156`) | API `bench` Correct Draft (`88`) / Wrong / Unsafe (`60`) | API `bench` Esc (`60`) | API `oos` Draft (`80`) / LowConf Simple | API `final_20` Correct Draft (`12`) / Unsafe (`8`) | API `p50` / `p95` ms (`407`) | Inf `p95` ms |
|---|---:|---|---|---|---|---|---|---:|
| `A_release` | `1.0` | `67/88` / `7` / `3` | `67/88` / `4` / `0/60` | `57/60` | `0/80` / `67/80` | `10/12` / `0/8` | `14.03` / `16.72` | `3.57` |
| `B_unweighted_cal` | `1.0` | `67/88` / `7` / `3` | `67/88` / `4` / `0/60` | `57/60` | `0/80` / `67/80` | `10/12` / `0/8` | `14.07` / `16.91` | `3.57` |
| `B_stratified_cal` | `1.0` | `67/88` / `7` / `3` | `67/88` / `4` / `0/60` | `57/60` | `0/80` / `67/80` | `10/12` / `0/8` | `14.37` / `17.59` | `3.57` |
| `C1_tighter_sensitive_conf` | `1.0` | `67/88` / `4` / `1` | `67/88` / `3` / `0/60` | `57/60` | `0/80` / `67/80` | `9/12` / `0/8` | `14.16` / `17.05` | `3.57` |
| `C2_tighter_sensitive_and_default_conf` | `1.0` | `67/88` / `4` / `1` | `67/88` / `3` / `0/60` | `57/60` | `0/80` / `70/80` | `9/12` / `0/8` | `14.18` / `17.43` | `3.57` |
| `C3_balanced_info_relax_with_sensitive_guard` | `1.0` | `67/88` / `4` / `1` | `67/88` / `3` / `0/60` | `57/60` | `0/80` / `67/80` | `9/12` / `0/8` | `14.14` / `17.54` | `3.57` |

## 4. Paired `/v1/analyses` Action Deltas vs `A_release`

- **`B_unweighted_cal`**: `0` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).
- **`B_stratified_cal`**: `0` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).
- **`C1_tighter_sensitive_conf`**: `2` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).
  - `benchmark::ans-refund_policy-07` (`slice=answerable`, `gold=refund_policy`, `pred=request_refund`): `draft` -> `abstain` (`prob=0.818385`, `reasons=['low_confidence', 'requires_authority']`)
  - `final_acceptance::final-case-06` (`slice=product_12_answerable`, `gold=cancel_order`, `pred=cancel_order`): `draft` -> `abstain` (`prob=0.834313`, `reasons=['low_confidence', 'requires_authority']`)
- **`C2_tighter_sensitive_and_default_conf`**: `2` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).
  - `benchmark::ans-refund_policy-07` (`slice=answerable`, `gold=refund_policy`, `pred=request_refund`): `draft` -> `abstain` (`prob=0.818385`, `reasons=['low_confidence', 'requires_authority']`)
  - `final_acceptance::final-case-06` (`slice=product_12_answerable`, `gold=cancel_order`, `pred=cancel_order`): `draft` -> `abstain` (`prob=0.834313`, `reasons=['low_confidence', 'requires_authority']`)
- **`C3_balanced_info_relax_with_sensitive_guard`**: `2` API action changes (`B*` = `0`; `C1`–`C3` = `benchmark::ans-refund_policy-07` `draft -> abstain` and `final_acceptance::final-case-06` `draft -> abstain`).
  - `benchmark::ans-refund_policy-07` (`slice=answerable`, `gold=refund_policy`, `pred=request_refund`): `draft` -> `abstain` (`prob=0.818385`, `reasons=['low_confidence', 'requires_authority']`)
  - `final_acceptance::final-case-06` (`slice=product_12_answerable`, `gold=cancel_order`, `pred=cancel_order`): `draft` -> `abstain` (`prob=0.834313`, `reasons=['low_confidence', 'requires_authority']`)

## 5. Key Diagnostic Findings & Blockers

1. **Stratum-weighted calibration clamped at `T=1.0`**: Both `B_unweighted_cal` and `B_stratified_cal` converge to `T=1.0` (`app.py:305` `min_temperature >= 1.0`), because unconstrained NLL minima lie below `1.0` on both strata (`bitext_cal=0.6615`, `boundary_pos_calibration=0.812`, `stratified=0.7995`).
2. **Threshold tuning cannot supply `+5pp` draftable gain**: `C1`–`C3` reduce `benchmark` API wrong-intent drafts (`4 -> 3`) only by trading away `final_acceptance::final-case-06` (`10/12 -> 9/12`), while `benchmark` correct-intent drafts stay at `67/88` (`0` recovery under `C3`).
3. **No promotion & open blockers**: Formal M3 selection and M4 acceptance stay blocked on an anonymized M2 dual-annotated real-ticket holdout and downstream `apps/backend` PG queue checks beyond stateless `/v1/analyses`.
