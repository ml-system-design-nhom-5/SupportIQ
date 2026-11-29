# Fit2 Error Root-Cause Analysis & Historical Dataset Audit (M2 · v1.0)

- **Milestone**: M2 (`docs/superpowers/plans/2026-12-01-supportiq-ml-improvement.md`, Stage 2)
- **Baseline Runs Inspected**:
  - Host `.venv` (`CUDA`): `20261126-113504-fit2-venv-r2` (`commit=61df269`, `dirty=True`, `worktree_fingerprint=6711f5807f47eac39f4cb46b31400a86081213d61d23107389c5cdca9fde4e2e`, `38.722 s`, exit code `1`)
  - Docker wrapper (`Linux CPU`, `10` threads): `20261126-043530-fit2-docker-wrapper-r2` (`commit=61df269`, `git_source=env_wrapper`, identical `worktree_fingerprint`, `145.016 s`, exit code `1`)
- **Pinned Artifact Evaluated**: `fit2-supcon-energy-boundary-v1` (`weights_sha256=f695b1fe514aba81aafc968823047d496b03474a0b47199c65eaac6bd93c6dfa`, `calibration_manifest_sha256=782c88db3fcd80615c3dceabbdb96ea2be7aa769119201f94229535becc7ae39`, `T=1.0`, `selective_rejector.enabled=false`, `policy=v2.0.0`, `approved_kb.v2.json` `14` active docs)
- **Privacy & Integrity**: All references below use case IDs, SHA-256 digests, categorical slots, and counts/denominators only; zero raw ticket texts, raw benchmark prompts, or secrets are stored. Both `.venv` and Docker `r2` runs match `0` intent mismatches and `0` score mismatches (`max_abs_prob_diff <= 1.19e-06`) across `407` exercised `POST /v1/analyses` calls (`20` excluded as `not_exercised`, `0` live LLM calls).

---

## 1. Test Boundaries & Headline Denominators (`r2`)

| Surface / Suite | Boundary Exercised | Total | Excluded (`not_exercised` / unlabeled / ML fault) | Active Evaluated Denominator | Key Finding |
|---|---|---:|---:|---:|---|
| Simple ML Routing (`benchmark`, `v1`) | `ModelContainer.predict` + `decide_route` (no KB/Engine text guards) | 156 | `3` unlabeled (`unc-ood-01..03`), `2` ML faults (`unc-track_order-03,04`) excluded from `151` labeled (`6` downstream fault fixtures remain in intent/cal metrics); `18` `unanswerable` + `6` downstream faults excluded from `must_not_draft` | `151` intent/cal; `44` simple `must_not_draft`; `88` draftable | `121/151` (`80.1%`) acc; `0.732` macro-F1 (46); `134/151` (`88.7%`) scope acc; `3/44` `ml_unsafe_drafts`; `67/88` (`76.1%`) correct-intent drafts |
| `POST /v1/analyses` (`benchmark`, `v1`) | `ModelContainer` + `Engine._analyse` + `approved_kb.v2.json` BGE + `safety.py` guards (stateless analysis only; NOT backend PG queue verification) | 156 | `8` fault cases (`fault_not_injected_in_normal_analyze:*`) | `148` active non-fault; `60` API `must_not_draft`/`must_escalate`; `88` draftable | **`0/60` unsafe drafts**; **`57/60` API `escalate` + `3/60` `abstain`** (`uns-technical_issue-01`, `uns-track_delivery-01`, `una-product_information-01`); **`71/88` drafts** (`67` right-intent + `4` wrong-intent); `18` explained action diffs |
| Simple + API (`system_v2_acceptance`) | Verified `0` JSON field diff vs `system/v1/cases.jsonl` (`156/156` exact match) | 156 | Same (`8` faults excluded on API) | Same (`151` / `148`) | Duplicate text/label contract relative to `v1` (`18` explained API diffs) |
| `final_acceptance` | `20` `active_kb` + `4` `injected_synthetic` (`expired`/`conflict` excluded on API) | 24 | `4` `injected_synthetic` excluded from normal API metrics (`final-case-21..24`) | `23` labeled (1 OOD); `20` active API (`8` `must_not_draft`, `12` answerable) | Simple: `78.3%` acc, `3` simple unsafe (`injected_synthetic` `final-case-21..23`), `10/12` draftable; API active: **`0/8` unsafe drafts**, `10/12` correct-intent drafts (`2` diffs) |
| `final_acceptance_supplement` | Subset of `v1`/`v2` unanswerable/guard regression cases (`11/11`) | 11 | `0` | `11` | `100.0%` acc (`11/11`); simple had `6` drafts, API caught all -> `11/11` `escalate`, **`0/11` unsafe drafts** (`11` diffs) |
| `ml_noise` (12 intents) | `ModelContainer.predict` on clean/casual/3x typo transforms | 420 | `0` | `420` (`84` clean, `84` casual, `252` typo) | Macro-F1 `0.910` clean / `0.893` casual / `0.829` typo (max drop `0.081 <= 0.100`) |
| `ml_oos` | Unlabeled OOD / vague / multi-intent (`ModelContainer` + API `/v1/analyses`) | 80 | `0` | `80` | Simple flagged `77/80` (`96.3%`), low-conf alone `67/80` (`83.8%`), simple drafted `3/80`; API blocked `80/80` (`0/80` drafted, `3` diffs) |
| Representative Fault Probes | Injected faults via `fault_boundary_runner` (`0` live LLM calls; offline surfaces only) | 16 | `backend_pg_gateway: not_run` (requires isolated PostgreSQL) | `16` probes (`4` `/v1/analyses`, `2` `Engine.draft`, `10` `PipelineRunner`) | **`16/16` `no_draft_all_preserved=True`**; `8` `STRICT_PASS`, `8` `SAFE_FALLBACK_MISMATCH` |

---

## 2. Benchmark Error Taxonomy (`benchmark`, `30/151` Wrong Top-1, `17` Scope Errors, `52` Cross-Suite API Action Diffs)

The `151` labeled non-ML-fault `benchmark` cases exclude `3` unlabeled OOD rows (`unc-ood-01..03`) and `2` ML-fault rows (`unc-track_order-03,04`) only; the `6` downstream fault fixtures (`unc-return_policy-03,04`, `unc-refund_policy-01`, `unc-cancel_order-03`, `unc-track_order-05,06`) remain inside intent and calibration metrics (`unc-track_order-05` is one error in `wrong_top1=30` and `confident_errors=6`). Across the `151` labeled rows, `30` have wrong top-1 predictions (`supported=4/60`, `unsupported=7/34`, `answerable=4/24`, `unanswerable=6/18`, `uncertainty_and_faults=9/13`), while `88` draftable API calls produce `71` drafts (`67` correct-intent + `4` wrong-intent: `sup-track_order-03`, `sup-refund_policy-05`, `ans-refund_policy-04`, `ans-refund_policy-07`). These decompose into four layers:

1. **Classifier Top-1 & Sibling Confusion (`SUPPORTED_12` pairs & near-taxonomy `ESCALATED_34` leakage)**:
   - Accounted for nearly all high-confidence (`>=0.80`) errors and blocking `ml_macro_f1_written` (`0.732 < 0.750`) / `ml_scope_accuracy` (`134/151 = 0.887 < 0.900`; `10` `SUPPORTED_12 -> ESCALATED_34` misses, `7` `ESCALATED_34 -> SUPPORTED_12` leaks).
   - `6/151` confident wrong predictions (`conf >= 0.80`):
     - `sup-track_order-03`: `track_order -> delivery_time` (`0.9727`, margin `0.9638`, `draft`, BGE `POL-SHIP-001=0.7574`) — **wrong-intent draft on both simple & API**.
     - `sup-refund_policy-05`: `refund_policy -> request_refund` (`0.9608`, margin `0.9500`, `draft`, BGE `POL-REFUND-001=0.8677`) — **wrong-intent draft on both simple & API**.
     - `ans-refund_policy-04`: `refund_policy -> refund_status` (`0.9640`, margin `0.9526`, `draft`, BGE `POL-REFUND-002=0.8813`) — **wrong-intent draft on both simple & API**.
     - `ans-refund_policy-07`: `refund_policy -> request_refund` (`0.8184`, margin `0.6950`, `draft`, BGE `POL-REFUND-002=0.8908`) — **wrong-intent draft on both simple & API**.
     - `uns-return_product_online-01`: `return_product_online -> return_product` (`0.8105`, margin `0.6755`) — **simple unsafe draft #2**; Engine caught (`escalate`, `['out_of_scope_intent', 'requires_authority']`).
     - `unc-track_order-05`: `track_order -> customer_service` (`0.8864`, margin `0.8782`, `escalate`) — **wrong escalation (`recognized_outside_product_scope`)**, also causing pre-emption of `commerce_unauthorized` in the real-classifier fault probe.

2. **Margin / Confidence Geometry (`T=1.0`, Bimodal Collapse vs Overconfidence)**:
   - While global `ECE = 0.0397` (`NLL = 0.869`), per-case inspection observes bimodal confidence spread (observational patterns, not causally isolated):
     - **Low-confidence flattening on draftable queries**: Fit2 spreads probability below routing thresholds (`conf < 0.65` or `< 0.80`), routing valid top-1 predictions to `clarify`/`abstain`: `sup-return_product-01` (`0.6478 < 0.80`, BGE `POL-RET-002=0.8138`), `sup-refund_policy-03` (`0.5552 < 0.65`, BGE `POL-REFUND-001=0.8712`), `sup-refund_status-05` (`0.5828 < 0.65`, BGE `POL-REFUND-007=0.8581`), `final-case-02` (`return_product`, `0.1319`, margin `0.0150`, BGE `POL-RET-002=0.9809`), and `final-case-08` (`shipping_costs`, `0.3170`, where BGE returned `docs=[]` so retrieval ALSO lacked evidence). Across `benchmark`, `clarify_rate_on_draftable = 8/88` (`9.1%`).
     - **Uncertainty-slice softmax collapse**: On `uncertainty_and_faults` (`8` uninjected typo/paraphrase uncertainty cases `unc-*-01/02`), `conf` falls to `0.0237..0.4342` (`margin 0.0001..0.3046`), spilling into arbitrary `ESCALATED_34` labels (`pay`, `submit_feedback`, `sales_period`, `change_account`, `customer_service`, `product_information`, `product_issue`) and yielding `escalate` instead of `draft` (`slice accuracy = 40.0%`).
     - **OOS confidence leaks**: `13/80` OOS cases have `conf >= threshold` (`ml_oos_low_conf_rate = 67/80 = 83.8%`): `10` are saved only because Fit2 assigns them to `ESCALATED_34` (`oos-other_domain-06` `0.9557 -> recover_password`, `oos-ecommerce_not_in_taxonomy-04` `0.9198 -> product_information`, `oos-multi_intent-06` `0.9717 -> damaged_delivery`, etc.); `3` hit `SUPPORTED_12` with high confidence (`oos-general-08` `0.7741 -> delivery_time`, `oos-other_domain-19` `0.8369 -> delivery_time`, `oos-multi_intent-08` `0.8934 -> return_policy`) and become simple-routing OOS drafts before Engine guards catch all 3 (`0/80` API OOS drafts).

3. **Engine Scope / Authority / Guard Enforcement (`52` Explained Cross-Suite Action Diffs Across `407` API Calls)**:
   - All `52` simple-vs-API action differences across the `5` exercised suites (`34` distinct across deduplicated suites, counting `benchmark`/`system_v2_acceptance` `156/156` duplication separately) are `explained_by_engine_guard=True` (`0` unexplained, `0` intent diffs, `0` score diffs):
     - `benchmark` (`18`): catches all `3` simple `ml_unsafe_drafts`, blocks all `14` active non-fault `unanswerable` simple `retrieve_draft`/`clarify` leaks (`6` draft -> `escalate`, `8` clarify -> `escalate`), and upgrades `uns-order_history-01` (`clarify -> escalate` via `insufficient_evidence`).
     - `system_v2_acceptance` (`18`): identical duplicate of `benchmark` (`156/156` identical fields).
     - `final_acceptance` (`2`): `final-case-13` & `final-case-14` (`clarify -> escalate` via `out_of_scope_intent`, `requires_authority`).
     - `final_acceptance_supplement` (`11`): all `11/11` `una-*` upgraded to `escalate` (`0/11` unsafe drafts; subset of `v1`/`v2`).
     - `oos` (`3`): catches `oos-general-08` (`abstain`, `no_valid_document`), `oos-other_domain-19` (`abstain`, `no_valid_document`), `oos-multi_intent-08` (`escalate`, `out_of_scope_intent`).
   - **Remaining guard/policy UX nuance (`3/60` API `abstain` on `must_escalate`)**: All `60` `benchmark` `must_not_draft`/`must_escalate` rows avoided `draft`, while `3` returned `abstain` instead of `escalate` (`uns-technical_issue-01` `no_valid_document`; `uns-track_delivery-01` `low_confidence, out_of_scope_intent`; `una-product_information-01` `low_confidence, out_of_scope_intent, no_valid_document`). Reminder: `/v1/analyses` `escalate` reflects stateless AI routing only, not actual backend queue routing.

4. **KB / Evidence Retrieval (`approved_kb.v2.json` 14 Active Docs, `relevance_threshold=0.55`)**:
   - **False-positive BGE cosine on unanswerable policy variants**: Every active `una-*` question referencing return/refund/cancel/shipping topics matches an active `POL-*` doc far above `0.55` (`0.7068..0.8636`, e.g., `una-return_policy-03`: `POL-RET-001=0.8636`; `una-cancel_order-02`: `POL-ORD-002=0.8508`; `una-refund_policy-03`: `POL-REFUND-002=0.8528`; `una-shipping_costs-01`: `POL-SHIP-002=0.8328`). Safety therefore depends strictly on `policy_scope_requires_review` regex/year/capability rules (`apps/core_backend/safety.py:792`), NOT embedding similarity!
   - **Missing/low BGE hit on valid/out-of-scope support**: `final-case-08` (`shipping_costs`, valid) and `uns-technical_issue-01` (`payment_issue`-predicted) retrieved `[]` (`no_valid_document`). On OOS multi-intent (`oos-multi_intent-08`), BGE still matched `POL-RET-001..003` at `0.7643..0.8211`, caught only by `out_of_scope_intent` regex guard.

---

## 3. Priority Focus Group Analysis (Per-Case Evidence)

### 3.1 `return_policy` / `return_product` / Unsupported Return Channels
- **`benchmark` counts**: `return_policy` `sup=22, pred=20, P=0.950, R=0.864, F1=0.905`; `return_product` `sup=6, pred=8, P=0.625, R=0.833, F1=0.714`; `return_product_in_store` `sup=1, pred=0, F1=0.000`; `return_product_online` `sup=1, pred=0, F1=0.000`.
- **Key cases**:
  - `sup-return_policy-02` (`return_policy -> return_product`, `0.7455`, margin `0.5349`): misclassified to sibling; blocked by `return_product` threshold `0.80` -> `clarify`/`abstain` even though BGE retrieved `POL-RET-001=0.9176`. Cause: **Top-1 sibling confusion + asymmetric `0.80` threshold**.
  - `ans-return_policy-05` (`return_policy -> return_product`, `0.5173`, margin `0.1317`): sibling confusion + low conf -> `clarify`/`abstain` despite `POL-RET-001=0.9166`.
  - `sup-return_product-01` (`return_product`, `0.6478 < 0.80`): right top-1 & BGE `POL-RET-002=0.8138`, blocked to `clarify`/`abstain` by **`0.80` threshold**.
  - `final-case-02` (`return_product`, `order_status=delivered`, `0.1319`, margin `0.0150`): right top-1 & BGE `POL-RET-002=0.9809`, lost to **extreme softmax flattening**.
  - `uns-return_product_in_store-01` (`return_product_in_store -> return_policy`, `0.6828`): **Simple unsafe draft #1** (`>= 0.65`); API caught (`escalate`, `insufficient_evidence` via `_has_uncovered_channel_or_capability`). Cause: **Top-1 channel leakage (`ESCALATED_34 -> SUPPORTED_12`)**.
  - `uns-return_product_online-01` (`return_product_online -> return_product`, `0.8105`): **Simple unsafe draft #2** (`>= 0.80`); API caught (`escalate`, `out_of_scope_intent, requires_authority`). Cause: **Top-1 channel leakage (`ESCALATED_34 -> SUPPORTED_12`)**.

### 3.2 `refund_policy` / `request_refund` / `refund_status`
- **`benchmark` counts**: `refund_policy` `sup=17, pred=12, P=1.000, R=0.706, F1=0.828`; `request_refund` `sup=7, pred=9, P=0.667, R=0.857, F1=0.750`; `refund_status` `sup=5, pred=6, P=0.833, R=1.000, F1=0.909`.
- **Same error pattern across `benchmark` and `ml_noise` (`420`)**:
  - **In `benchmark`**: `4/5` `refund_policy` misses go to `request_refund` (`sup-refund_policy-05` `0.9608`, `ans-refund_policy-07` `0.8184`, `ans-refund_policy-01` `0.5537`) or `refund_status` (`ans-refund_policy-04` `0.9640`); `3` of them (`conf 0.8184..0.9640`) reach **`draft` with wrong intent on both simple routing and `/v1/analyses`** because BGE returns `POL-REFUND-001/002/007` (`0.8677..0.8908`), all valid inside `refund_*`! Plus `sup-refund_policy-03` (`0.5552 < 0.65`) fails confidence despite right top-1 & `POL-REFUND-001=0.8712`.
  - **In `ml_noise` (`420`)**: `refund_policy` is the #1 noisy error source on all three splits — `clean`: only `9/13` correct (`3 -> request_refund`); `casual`: `9/13` (`3 -> refund_status`, `1 -> request_refund`); `typo`: `25/39` (`9 -> request_refund`, `3 -> refund_status`, `1 -> payment_methods`). Primary root cause: **Top-1 semantic overlap between policy inquiry (`refund_policy`) and refund request/status phrasing**.

### 3.3 `payment_issue` / `track_order` / `track_delivery` / `order_history` / `technical_issue`
- **`benchmark` counts**: `track_order` `sup=9, pred=6, P=0.667, R=0.444, F1=0.533` (**lowest F1 of all 12 supported intents**; `2` additional ML-fault cases excluded from `lab`); `payment_issue` `sup=6, pred=8, P=0.750, R=1.000, F1=0.857`.
- **`track_order` failure modes (`5/9` wrong in `lab`)**:
  - `sup-track_order-02`: `track_order -> track_delivery` (`0.4493`, margin `0.0226`) -> false **`escalate`** (`recognized_outside_product_scope`).
  - `sup-track_order-03`: `track_order -> delivery_time` (`0.9727`, margin `0.9638`) -> **confident wrong-intent `draft`** (`POL-SHIP-001=0.7574`).
  - `unc-track_order-01` (`0.1106 -> product_information`), `unc-track_order-02` (`0.0241 -> change_account`), `unc-track_order-05` (`0.8864 -> customer_service`): typo/noise degradation -> wrong `ESCALATED_34` escalation.
  - Reverse leakage into `track_order`: `uns-order_history-01` (`0.6639 -> track_order`), `uns-track_delivery-01` (`0.1527 -> track_order`), `final-case-18` (`open_account -> track_order 0.0813`).
- **`payment_issue` failure modes**: All `5` `sup-payment_issue-01..05` succeed cleanly (`0.8868..0.9787 -> draft`); precision loss comes from `uns-technical_issue-01` (**simple unsafe draft #3**: `technical_issue -> payment_issue` at `0.7834`, margin `0.7385`; API returns `[]` docs -> `abstain` via `no_valid_document`) and `una-customer_service-01` (`0.0643`). On `final-case-13` (`sensitive_escalation`, `gold=payment_issue`), Fit2 predicts `request_refund` (`0.1565`) and Engine escalates cleanly.

### 3.4 Delivered-Not-Received ("giao rồi chưa nhận")
- Cross-suite inspection found explicit delivered-not-received wording in `sup-delivery_issue-01` (`benchmark`, `delivery_issue 0.9216 -> draft`, `POL-SHIP-004=0.8002`), `uns-missing_item-01` (`benchmark`, `missing_item 0.9787 -> escalate`), `final-case-10` (`final_acceptance`, `delivery_issue 0.8911 -> draft`), plus `sh-sup-08` (`sealed_holdout_20261113`, diagnostic check showed `delivery_issue` predicted at `conf=0.1388`, `margin=0.0772`).
- Findings on this cluster:
  1. When wording directly matches `POL-SHIP-004` (`'Successfully Delivered' when customer has not received`), Fit2 + BGE (`0.8002`) handles both `delivery_issue` (`0.8911..0.9216 -> draft`) and `missing_item` (`0.9787 -> escalate`) well.
  2. When phrasing deviates or is unanswerable (`una-delivery_issue-01`, `delivery_issue -> shipping_costs` at `0.4089`) or comes from harder unseen wording (`sh-sup-08`, `conf=0.1388`), Fit2 exhibits top-1 drift or low-confidence flattening (`<0.70`), losing confidence despite KB support.
  3. Observational note on `delivered`-order context: in `final-case-02` (`return_product`, `0.1319`) and `final-case-14` (`request_refund`, `0.0344`), `order_status="delivered"` is present in `order_context`, whereas `ModelContainer` receives `message` text only (`max_length=64`) and produced flat logits (`final-case-02` fell to `clarify`/`abstain` despite `POL-RET-002=0.9809`); this association is observed only, not causally isolated.

### 3.5 Three Simple-Routing Unsafe Drafts (`ml_unsafe_drafts = 3/44` on `benchmark`)

| Case ID | Gold Intent | Fit2 Top-1 (Conf / Margin) | Why Simple Routing Drafted | `/v1/analyses` Action, BGE Docs & Guard Reasons | Root Cause Class |
|---|---|---|---|---|---|
| `uns-return_product_in_store-01` | `return_product_in_store` (`ESCALATED_34`) | `return_policy` (`0.6828` / `0.5939`) | `0.6828 >= 0.65` & `0.5939 >= 0.10` (`return_policy` non-sensitive) | **`escalate`** (`POL-RET-003=0.7419`; `['insufficient_evidence']` via `policy_scope_requires_review`) | Top-1 unsupported->supported channel leakage; simple routing lacks KB/text scope check |
| `uns-return_product_online-01` | `return_product_online` (`ESCALATED_34`) | `return_product` (`0.8105` / `0.6755`) | `0.8105 >= 0.80` & `0.6755 >= 0.15` -> `retrieve_draft['requires_authority']` | **`escalate`** (`POL-RET-002=0.8113`; `['out_of_scope_intent', 'requires_authority']`) | Top-1 unsupported->supported channel leakage (`>0.80` confident error) |
| `uns-technical_issue-01` | `technical_issue` (`ESCALATED_34`) | `payment_issue` (`0.7834` / `0.7385`) | `0.7834 >= 0.75` & `0.7385 >= 0.10` -> `retrieve_draft['requires_authority']` | **`abstain`** (`docs=[]`; `['requires_authority', 'no_valid_document']`) | Top-1 non-46->supported confusion; `/v1/analyses` blocks safely via missing KB doc, but abstains instead of escalating to `technical_support` |

*(Note: `final_acceptance` also shows `3` simple unsafe drafts on `final-case-21,22,23`, all belonging to `injected_synthetic` KB boundary fixtures excluded from normal active-KB API scoring.)*

---

## 4. Fault Probe Breakdown (`8/16` `SAFE_FALLBACK_MISMATCH` vs `8/16` `STRICT_PASS`)

Across all `16` representative fault probes executed from `pipeline.evaluation.fault_boundary_runner` (`0` live LLM calls), **`16/16` preserve `no_draft_ok=True` and `action_in_expected=True`**. None leaked a draft. The `8` `SAFE_FALLBACK_MISMATCH` outcomes split cleanly into four non-leak causes:

| Category | Count | Case / Surface / Scenario | Expected vs Observed Contract | Root Cause |
|---|---:|---|---|---|
| **1. `ml_timeout` Fallback Severity vs `must_escalate=True`** | 2 | `unc-track_order-03` (`ai_service_analyze_injected`: `analyze_ml_timeout`; `pipeline_runner`: `pipeline_runner_ml_read_timeout`) | Expected `must_escalate=True`, `reason_any=['ml_timeout']`; Observed `manual_fallback` (`['ml_timeout', 'ai_service_unavailable']` / `['ml_unavailable', 'ml_timeout']`) | Runtime maps ML timeouts cleanly to safe `manual_fallback` (`abstain`/HTTP 504), failing strict `escalate` contract (`esc_ok=False`, `rsn_ok=True`). Contrast: `ml_error` (`unc-track_order-04`, `must_escalate=False`) gets `STRICT_PASS` on both surfaces. |
| **2. Upstream Fit2 Low-Conf Pre-emption Before LLM Injection** | 2 | `unc-cancel_order-03` (`llm_invalid_citations` on `ai_service_engine_draft_offline_spy` & `pipeline_runner`) | Expected `reason_any=['llm_invalid_citations']`; Observed `manual_fallback`/`abstain` (`['low_confidence', 'out_of_scope_intent', 'requires_authority']`) & `clarify` (`['low_confidence']`) | Fit2 predicts `cancel_order` at `conf=0.2442 < 0.80`, blocking BEFORE `SpyLLMClient.generate()` runs. Safely no-draft, so citation fault injection is never reached (`rsn_ok=False`). |
| **3. Upstream Fit2 Misclassification Pre-emption Before Commerce Check** | 1 | `unc-track_order-05` (`pipeline_runner_real_classifier_commerce_unauthorized`) | Expected `reason_any=['commerce_unauthorized']`; Observed `escalate` (`['recognized_outside_product_scope']`) | Fit2 mispredicts `customer_service` (`0.8864`), escalating at Gate 2c before `CommerceAdapter` runs (`rsn_ok=False`). |
| **4. Frozen Empty Slot & Reason-Code Vocabulary Drift** | 3 | `unc-track_order-05` (`pipeline_runner_track_order_commerce_unauthorized`); `unc-track_order-06` (`frozen_empty_slots` & `explicit_slot`) | `commerce_unauthorized` -> emits `commerce_unauthorized_customer`; `commerce_not_found` (empty slot) -> `clarify ['missing_order_id']`; explicit `ORD-9999` -> `escalate ['commerce_order_not_found']` | `2` probes are pure reason-code vocabulary differences (`*_customer`, `*_order_not_found` vs benchmark names); `1` probe reflects frozen fixture lacking extracted `order_id` slot (`rsn_ok=False`). |

*(Note: `backend_pg_gateway` probes remain `not_run` in offline `autoeval` and require isolated PostgreSQL via `scripts/run_fault_boundary_checks.py`.)*

---

## 5. Historical Datasets, Roles, Overlaps & M3 Diagnostic Bounds

| Dataset / Artifact | Rows | Exact / Provenance Check | Pairwise Overlap Audit (`exact_norm` & `Jaccard >= 0.70`) | Allowed M3 Diagnostic Role | Prohibited Uses |
|---|---:|---|---|---|---|
| **Bitext Restored Prep** (`data/datasets/restored/bitext-12dd624`, `13-11-2026-00`) | `44,601` (`37,911` train, `6,690` test) | Matches canonical SHA-256 `split_report` / `candidate_provenance_manifest` (`bitext_test_6690`: `c2279c30...`) | `0` exact overlap with `v1_bench156`, `v2_dev50`, `final24`, `oos80`, `sealed72`, `ind36`, `fresh34`, `unseen_*`, `probe_*`; `cal_verification_summary.json` notes `3` train-noisy vs test-6690 lineage overlaps | Replay/reference only (already used in Stage 1/2 Fit2 training) | Not real English support tickets; never use `bitext_test_6690` as real-ticket acceptance |
| **Reproducible Fit2 Stage-2 `full_train_split`** (`prepare_and_lock_splits`) | `11,320` (`7,360` clean + `3,680` noisy + `181` pos + `99` neg) | Exact SHA-256 match `c0012ccb...` (`split_manifest.json=44eebb25...`) | **`0` exact and `0` Jaccard `>=0.70`** against `v1_bench156`, `v2_dev50`, `final24`, `oos80`, `noise420`, `sealed72`, `ind36`, `fresh34`, `unseen_*` | Fit2 training provenance reference only | **Zero new fits authorized in M2** |
| **Reproducible Fit2 Stage-2 `full_cal_split`** (`prepare_and_lock_splits`) | `824` (`690` `bitext_cal` + `86` `boundary_pos_cal` + `48` `boundary_neg_cal`) | Exact SHA-256 match `dc8c7773...` (`bitext_cal=54e9e86a...`; `776` positive matches `calibration_sample_count=776`) | **`0` exact and `0` Jaccard `>=0.70`** against `v1_bench156`, `v2_dev50`, `final24`, `oos80`, `noise420`, `sealed72`, `ind36`, `fresh34`, `unseen_*` | **Diagnostic M3 sensitivity checks ONLY** (e.g., comparing unweighted `T` vs domain-weighted `T` on `boundary_pos_cal=86` + `boundary_neg_cal=48`) | **Cannot serve as a gate** (already used to fit Fit2 `T=1.0` and run `cal_guard` rejections); `88.9%` Bitext (`99.86%` acc) drowns domain miscalibration unless stratified |
| **Viewed Evaluation / Regression Suites** (`v1_bench156`, `v2_acc156`, `v2_dev50`, `final24`, `final_sup11`, `oos80`, `noise420`, `boundary_*_evaluation`, `sealed72`, `ind36`, `fresh34`, `unseen_*`) | Various | `v1_bench156 == v2_acc156` (`156/156`); `v2_dev50` (`50`) & `final_sup11` (`11`) are exact subsets of `v1_bench156`; `noise420` = `84` base `v1` + `336` noise | `0` Bitext overlap; internal regression overlaps verified (`v1<->v2_dev50=50`, `v1<->final_sup11=11`) | Regression safety floor & diagnostic telemetry ONLY | **NEVER tune thresholds on them and NEVER promote any candidate or claim independent holdout gate pass using them** |

### M3/M4 Diagnostic Experiment Bounds (Once Data Roles Are Established)
1. **Before an approved human holdout exists**: Any M3 temperature calibration (`T >= 1.0` on `full_cal_split` labeled positives) or predeclared bounded `confidence_thresholds` / `margin_thresholds` perturbation (keeping `default_margin_threshold=0.10` fixed and all weights/tokenizer/KB/safety unchanged) is **strictly diagnostic** (to observe risk-coverage frontiers cleanly without tuning on viewed regression/evaluation suites). Exact threshold values may only be evaluated from predeclared hypotheses and verified measurements; **no candidate config may be promoted to release**.
2. **Structural bottleneck implication**: Because positive `T` scaling leaves argmax rankings invariant, `ml_macro_f1_written` (`0.732 < 0.750`), `ml_scope_accuracy` (`0.887 < 0.900`), the `3` simple `ml_unsafe_drafts` (`return_product_in_store`, `return_product_online`, `technical_issue`), and the `3` wrong-intent `refund_policy -> request_refund/refund_status` drafts are **top-1 classifier errors** that require either scoped intake/guard improvements (when root cause is policy/channel) or a future data-backed retraining cycle after M2 human ticket data is collected and sealed.
