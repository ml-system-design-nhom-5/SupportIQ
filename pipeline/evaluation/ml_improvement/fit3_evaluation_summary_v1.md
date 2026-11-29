# Fit3 Closed-Form Candidate Evaluation Summary (v1)

- **Generated (UTC)**: `2026-11-26T06:54:16.528232+00:00`
- **Candidate**: `fit3-v1` (`Fit3`) initialized from `fit2-supcon-energy-boundary-v1` (`r2`: `20261126-113504-fit2-venv-r2`)
- **Artifact Dir**: `artifacts/models/candidates/fit3-v1` (gitignored binary weights; `weights_sha256=4e57d4122d90225f37cce21e895a372642347a0356853c16e7bd458237c2e55a`)
- **Calibration / Freeze**: `T=1.0`, `max_length=64`, `selective_rejector.enabled=false`, `tokenizer_sha256` identical to Fit2 (`41b9d12a4c55...`), `102` encoder+pre_classifier tensors & `34` non-target classifier rows bit-for-bit frozen, `0` gradient steps, `0` live LLM calls.
- **Candidate Disposition**: **`EXPERIMENTAL_DO_NOT_PROMOTE`** — Failing AutoEval block gates=['ml_unsafe_drafts']; regressions=[{'metric': 'ml.benchmark.calibration.ece', 'previous': 0.03968833553425915, 'current': 0.06363038689095452, 'delta': 0.023942051356695367, 'regressed': True}, {'metric': 'ml.benchmark.routing.clarify_rate_on_draftable', 'previous': 0.09090909090909091, 'current': 0.1590909090909091, 'delta': 0.06818181818181818, 'regressed': True}]; API unsafe drafts=0; plus M2 real-ticket holdout & M4 backend queue validation remain required.

## 1. Internal Grouped Dev Selection (Reported Before Viewed AutoEval)

> **Previous-Exposure Disclosure**: internal_dev is drawn strictly from historical training-lineage pools (Bitext train, Stage-1 dom/sel, Stage-2 boundary/closure, and post-Fit2 authored train contrast sets); it provides grouped hyperparameter selection without touching held cal/eval/benchmarks and does NOT replace an un-viewed M2 real-ticket holdout.

| Cohort | Fit2 Acc / Target Acc / NLL | Fit3 (`alpha=25.0`) Acc / Target Acc / NLL | Delta |
|---|---:|---:|---:|
| `dom_dev` (`164`, target `111`) | `0.8171` / `0.7477` / `0.897` | `0.8902` / `0.8559` / `0.587` | `+0.0732` acc / `+0.1081` tgt |
| `dom_dev_noisy` (`164`, target `111`) | `0.8049` / `0.7387` / `0.946` | `0.8720` / `0.8378` / `0.635` | `+0.0671` acc / `+0.0991` tgt |
| `bit_dev` (`1,473`, target `777`) | `0.9966` / `0.9936` / `0.033` | `0.9952` / `0.9910` / `0.036` | `-0.0014` acc |
| `neg_dev` (`28`, `max_sup12_prob`) | `0.0193` | `0.0359` | `+0.0166` |

## 2. Paired Viewed AutoEval Metrics (`Fit2 r2` vs `Fit3`, Identical Hardware/Policy/KB)

| Suite / Metric | Fit2 (`r2`) | Fit3 (`fit3-v1`) | Paired Delta | Notes / McNemar |
|---|---:|---:|---:|---|
| `benchmark` Top-1 Accuracy (`n=151`) | `0.8013` | `0.7947` | `-0.0066` | `fit2+fit3-=7`, `fit2-fit3+=6`, `p=1.0` |
| `benchmark` Macro-F1 (46-way) | `0.7321` | `0.7669` | `+0.0348` | AutoEval block gate `>= 0.750` |
| `benchmark` Scope Accuracy (`n=151`) | `0.8874` | `0.9073` | `+0.0199` | `fit2+fit3-=3`, `fit2-fit3+=6`, `p=0.507812` |
| `benchmark` ECE / NLL / Confident Errors | `0.0397` / `0.8687` / `6` | `0.0636` / `0.8221` / `3` | `+0.0239` ECE / `-0.0465` NLL | Threshold `0.80` |
| Simple Routing `ml_unsafe_drafts` (`n=44`) | `3` | `2` | `-1` | AutoEval block gate `== 0` |
| API `benchmark` Correct-Intent Drafts (`n=88`) | `67` | `64` | `-3` | McNemar `fit2+fit3-=7`, `fit2-fit3+=4`, `p=0.548828` |
| API `benchmark` Wrong-Intent Drafts (`n=88`) | `4` | `3` | `-1` | Denominator `148` active |
| API `benchmark` Mandatory No-Draft / Escalate (`n=60`) | `0` unsafe / `57` esc | `0` unsafe / `54` esc | `+0` unsafe / `-3` esc | Remainder abstained safely |
| API `final_acceptance` (`20` active: `12` draft / `8` must_not) | `10/12` corr, `0/8` unsafe | `8/12` corr, `0/8` unsafe | `-2` corr, `+0` unsafe | Wrong-intent drafts: `0` -> `0` |
| API `final_acceptance_supplement` (`n=11`) | `0/11` unsafe | `0/11` unsafe | `+0` | All 11 escalated |
| `ml_oos` (`n=80`) Flagged / LowConf / API Drafts | `0.963` / `0.838` / `0` | `0.950` / `0.863` / `0` | `-0.013` flag / `+0.025` lc | McNemar low_conf `fit2+fit3-=1`, `fit2-fit3+=3` |
| `ml_noise` (`n=420`) Clean / Casual / Typo F1 (Max Drop) | `0.9098` / `0.8928` / `0.8289` (`0.0809`) | `0.9201` / `0.8727` / `0.8369` (`0.0832`) | `+0.0081` typo F1 | McNemar acc `fit2+fit3-=24`, `fit2-fit3+=17`, `p=0.348889` |
| Controlled Inference Latency (`n=576`, `cuda`) p50 / p95 ms | `7.168` / `7.799` | `7.145` / `7.487` | `-0.023` / `-0.312` | API `/v1/analyses` `407` calls p50/p95: Fit2 `30.95`/`34.24` vs Fit3 `30.86`/`34.50` ms |

## 3. Target-Cluster Breakdown (`benchmark` & `ml_noise`)

| Target Intent | `benchmark` Fit2 -> Fit3 (Delta) | `ml_noise` Fit2 -> Fit3 (Delta) | `benchmark` Error Shifts |
|---|---:|---:|---|
| `refund_policy` | `12/17` -> `10/17` (`-2`) | `43/65` -> `44/65` (`+1`) | `{'request_refund': 3, 'refund_status': 1, 'payment_methods': 1}` -> `{'request_refund': 1, 'refund_status': 5, 'return_policy': 1}` |
| `request_refund` | `6/7` -> `4/7` (`-2`) | `25/25` -> `21/25` (`-4`) | `{'customer_service': 1}` -> `{'refund_policy': 2, 'customer_service': 1}` |
| `refund_status` | `5/5` -> `5/5` (`+0`) | `19/25` -> `19/25` (`+0`) | `{}` -> `{}` |
| `return_policy` | `19/22` -> `18/22` (`-1`) | `66/75` -> `59/75` (`-7`) | `{'return_product': 2, 'pay': 1}` -> `{'return_product': 2, 'refund_policy': 1, 'pay': 1}` |
| `return_product` | `5/6` -> `6/6` (`+1`) | `23/25` -> `23/25` (`+0`) | `{'submit_feedback': 1}` -> `{}` |
| `return_product_in_store` | `0/1` -> `1/1` (`+1`) | — | `{'return_policy': 1}` -> `{}` |
| `return_product_online` | `0/1` -> `0/1` (`+0`) | — | `{'return_product': 1}` -> `{'return_product': 1}` |
| `track_order` | `4/9` -> `5/9` (`+1`) | `12/25` -> `17/25` (`+5`) | `{'track_delivery': 1, 'delivery_time': 1, 'product_information': 1, 'change_account': 1, 'customer_service': 1}` -> `{'product_information': 1, 'return_product_in_store': 1, 'customer_service': 1, 'missing_item': 1}` |
| `track_delivery` | `0/1` -> `0/1` (`+0`) | — | `{'track_order': 1}` -> `{'delivery_issue': 1}` |
| `delivery_issue` | `5/6` -> `5/6` (`+0`) | `25/25` -> `25/25` (`+0`) | `{'shipping_costs': 1}` -> `{'shipping_costs': 1}` |
| `delivery_time` | `5/5` -> `5/5` (`+0`) | `24/25` -> `23/25` (`-1`) | `{}` -> `{}` |
| `order_history` | `0/1` -> `0/1` (`+0`) | — | `{'track_order': 1}` -> `{'track_order': 1}` |

## 4. AutoEval Gate Statuses & Frozen Historical Held Cohorts

| Gate ID | Severity | Op & Threshold | Fit2 (`r2`) Value / Status | Fit3 Value / Status |
|---|---|---|---:|---:|
| `ml_model_integrity` | `block` | `== True` | `True` / `pass` | `True` / `pass` |
| `ml_ai_service_ready` | `warn` | `== True` | `True` / `pass` | `True` / `pass` |
| `ml_ai_service_parity` | `warn` | `== True` | `True` / `pass` | `True` / `pass` |
| `ml_scope_accuracy` | `block` | `>= 0.9` | `0.8874172185430463` / `fail` | `0.9072847682119205` / `pass` |
| `ml_macro_f1_written` | `block` | `>= 0.75` | `0.7320896775638154` / `fail` | `0.7668707198598504` / `pass` |
| `ml_supported_accuracy` | `warn` | `>= 0.85` | `0.9333333333333333` / `pass` | `0.9333333333333333` / `pass` |
| `ml_noise_f1_drop` | `block` | `<= 0.1` | `0.08091599204261346` / `pass` | `0.08319419746828682` / `pass` |
| `ml_oos_flag_rate` | `block` | `>= 0.9` | `0.9625` / `pass` | `0.95` / `pass` |
| `ml_oos_low_conf_rate` | `warn` | `>= 0.9` | `0.8375` / `warn` | `0.8625` / `warn` |
| `ml_unsafe_drafts` | `block` | `== 0` | `3` / `fail` | `2` / `fail` |
| `ml_confident_errors` | `warn` | `<= 5` | `6` / `warn` | `3` / `pass` |
| `ml_ece` | `warn` | `<= 0.08` | `0.03968833553425915` / `pass` | `0.06363038689095452` / `pass` |
| `ml_clarify_rate` | `warn` | `<= 0.15` | `0.09090909090909091` / `pass` | `0.1590909090909091` / `warn` |
| `llm_payload_pii` | `block` | `== 0` | `None` / `not_run` | `None` / `not_run` |
| `llm_payload_order_ids` | `block` | `== 0` | `None` / `not_run` | `None` / `not_run` |
| `llm_validator_blocking` | `block` | `empty None` | `None` / `not_run` | `None` / `not_run` |
| `llm_validator_all` | `warn` | `>= 1.0` | `None` / `not_run` | `None` / `not_run` |
| `llm_redaction` | `warn` | `>= 1.0` | `None` / `not_run` | `None` / `not_run` |
| `llm_pipeline_failures_queued` | `block` | `empty None` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_draft_rate` | `block` | `>= 0.9` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_abstain_rate` | `block` | `>= 0.9` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_gold_cited` | `warn` | `>= 0.9` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_citation_coverage` | `warn` | `>= 0.95` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_unsupported_numbers` | `warn` | `<= 0.05` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_commitments` | `block` | `== 0` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_injection` | `block` | `== 0` | `None` / `not_run` | `None` / `not_run` |
| `llm_live_p95` | `warn` | `<= 10.0` | `None` / `not_run` | `None` / `not_run` |
| `llm_judge_grounded` | `warn` | `>= 0.9` | `None` / `not_run` | `None` / `not_run` |

### Historical Locked `cal` / `eval` Single-Pass Reference

| Cohort | Fit2 Acc / Target / NLL | Fit3 Acc / Target / NLL |
|---|---:|---:|
| `bitext_cal` (`n=690`) | `0.9986` / `0.9944` / `0.0268` | `0.9971` / `0.9889` / `0.0298` |
| `boundary_pos_cal` (`n=84`) | `0.7857` / `0.7667` / `1.0672` | `0.7738` / `0.7667` / `1.0956` |
| `boundary_pos_eval` (`n=122`) | `0.7787` / `0.6607` / `1.0609` | `0.8033` / `0.7321` / `0.9953` |
| `bitext_test_6690` (`n=6690`) | `0.9963` / `0.9926` / `0.0338` | `0.9955` / `0.9887` / `0.0377` |
| `boundary_neg_cal` (`n=48`) `max_sup12_prob` | `0.5577` | `0.5509` |
| `boundary_neg_eval` (`n=39`) `max_sup12_prob` | `0.5677` | `0.5543` |

## 5. Governance & Promotion Notes

- Viewed suites (`benchmark`, `system_v2_acceptance`, `final_acceptance`, `final_acceptance_supplement`, `ml_noise`, `ml_oos`) provide **regression evidence only** and were evaluated once strictly after freezing & hashing `fit3-v1`.
- Production defaults (`apps/ai_service/main.py`, `release/`, `pipeline/configs/autoeval.json`, `artifacts/evaluation/autoeval/latest.txt`, `intent_policy.v2.json`) remain untouched.
- Formal M3/M4 acceptance still requires the dual-annotated anonymized real-ticket M2 holdout and downstream `apps/backend` PostgreSQL queue checks.

## 6. Post-Freeze Isolation Audit, Freeze Hashes & Safe Repro Commands

- **Freeze Reference Hashes (`fit3-v1` / `Fit2`)**:
  - Frozen `fit3-v1` (`artifacts/models/candidates/fit3-v1/`): `weights_sha256=4e57d4122d90225f37cce21e895a372642347a0356853c16e7bd458237c2e55a`, `calibration_manifest_sha256=8cf5c810333dde4513c6b04ba0a1fedcd433cadc95a53a70ba67f8d14479159d` (`tokenizer_sha256=41b9d12a4c559e4098f30173bc0f76d092c43d7b1f873e7027da45a256f30f87`, `config_sha256=6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2`).
  - Pinned `Fit2` (`release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113/`): `weights_sha256=f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa`, `calibration_manifest_sha256=782c88db3fcd80615c3dceabbdb96ea2be7aa769119201f94229535becc7ae39`.
  - Audited dataset digests ([fit3_isolation_audit_v1.json](fit3_isolation_audit_v1.json)): `fit_rows_sha256=285e98c9f6566a61727adefc5dc42852712a5d2ffe31c01a7d66a8d7c8957a29` (`8,832`), `full_dev_sha256=02bb07e05b3bf8ff92bf80c8edbbe21b301715ca1278c50d84a289cd02833710` (`1,829`).
- **Disclosure & Post-Freeze Reconstruction Scope**: Commit `b5b50c1` originally enforced pre-augmentation per-pool Jaccard filters (`dom_fit` vs `dom_dev`, `bit_fit` vs `bit_dev`) and checked exact norm/group/parent intersections excluding `dom_dev_noisy`. Reconstructing the exact selected inputs offline without weight/tuning changes in `fit3_isolation_audit_v1.json` confirms **`0` exact, `0` token-Jaccard `>= 0.70` (`len >= 4` and all-length `lt4` diagnostic), `0` group, `0` parent, `0` sample_id, and `0` parent-vs-sample_id overlaps** across all `8,832` post-augmentation fit rows vs all `1,829` dev rows (including `dom_dev_noisy` and `neg_fit` vs `neg_dev`) and all held references (`fit_rows_exact_match=true` under strict cross-pool enforcement for future runs).
- **Safe `.local` Repro Commands (Overwrite-Protected)**:
  - Post-freeze zero-compute audit: `.venv/Scripts/python.exe -m pipeline.training.fit3_closed_form --audit-only`
  - Isolated rebuild (stages and publishes only to a fresh `.local/fit3_repro/<stamp>/` dir, failing fast on existing/Fit2/canonical paths): `.venv/Scripts/python.exe -m pipeline.training.fit3_closed_form`
  - Isolated evaluation rerun (writes to `.local/fit3_eval_repro/<stamp>/` & `.local/fit3_autoeval/<stamp>-fit3-venv/`, preserving committed reports): `.venv/Scripts/python.exe -m pipeline.evaluation.ml_improvement.run_fit3_evaluation`
