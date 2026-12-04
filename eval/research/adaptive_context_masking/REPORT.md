# Adaptive Context Masking Validation Report

> **Scope:** Strictly isolated feasibility & validation experiment. No production code, DistilBERT weights, tokenizer, or `max_length=64` were modified. No FastText was used. Results come from synthetic data and do **not** represent production readiness.

## 1. Frozen Dataset Composition & Label Distribution

- **Total messages:** 240 independently authored synthetic customer-support messages (0 overlap with the earlier 24 diagnostic examples or existing benchmarks).
- **Physical separation:** Inputs (`texts.jsonl`, SHA-256 `dde5a7ed...`) and ground-truth labels/annotations (`labels.jsonl`, SHA-256 `9107a7bb...`) are stored separately; masking methods only receive `text`.
- **Length split (`fit3-v19` tokenizer):** `short_le_64` = **135** (56.3%), `long_gt_64` = **105** (43.8%); mean original content tokens = **54.0**.
- **Misleading historical context:** **83** messages total — **42** in `short_le_64` and **41** in `long_gt_64`.

| Challenge Category | Total | `short_le_64` | `long_gt_64` | Focus |
|---|---:|---:|---:|---|
| `punctuated_long_intro` | 40 | 0 | 40 | Narrative intros before request |
| `unpunctuated_run_on` | 40 | 31 | 9 | Minimal/zero punctuation stream-of-consciousness |
| `misleading_history_short` | 40 | 40 | 0 | Past/third-party distractor intent cues in `<=64` tokens |
| `misleading_history_long` | 40 | 0 | 40 | Extended misleading history in `>64` tokens |
| `indirect_request` | 40 | 30 | 10 | Implicit requests without textbook cues |
| `multi_intent_ambiguous` | 40 | 34 | 6 | Competing intents, negations, constraints |

- **Label distribution (20 of 46 Bitext labels):**
  - **12 in-scope intents (192 messages):** `cancel_order` (20), `request_refund` (19), `payment_issue` (18), `track_order` (18), `delivery_issue` (17), `refund_status` (17), `human_agent` (16), `return_product` (16), `shipping_costs` (14), `return_policy` (13), `delivery_time` (12), `refund_policy` (12).
  - **8 confusable unsupported neighbors (48 messages, 6 each):** `change_order`, `damaged_delivery`, `exchange_product`, `missing_item`, `payment_methods`, `return_product_in_store`, `track_delivery`, `wrong_item`.

---

## 2. Overall Comparison

### Primary Checkpoint: `fit3-v19` (`artifacts/models/candidates/fit3-v19`, `max_length=64`)

| Method | Acc [95% CI] | Macro F1 [95% CI] | Avg Conf | Right `>=0.70` | False `>=0.70` | Avg Retained Tokens | Fallback Freq | Mask Sem Fail | 64-Tok Sem Fail | Latency p50 / p95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|
| `raw_head` | 42.5% [36.7, 48.8] | 0.450 [0.376, 0.499] | 0.382 | 44 (18.3%) | 17 (7.1%) | 48.2 (89.3%) | 0 (0.0%) | 0 | 76 | 39.37 / 46.67 |
| `tail_64` | 55.0% [48.8, 60.8] | 0.563 [0.490, 0.610] | 0.458 | 57 (23.8%) | 20 (8.3%) | 48.2 (89.3%) | 0 (0.0%) | 0 | 2 | 39.66 / 42.76 |
| `context_masking` | 54.2% [47.9, 60.4] | 0.523 [0.448, 0.572] | 0.606 | 78 (32.5%) | 37 (15.4%) | 37.4 (69.4%) | 68 (28.3%) | 28 | 39 | 41.09 / 41.81 |
| `adaptive_context_masking` | **63.3%** [57.1, 69.2] | **0.627** [0.551, 0.675] | 0.588 | **97 (40.4%)** | 20 (8.3%) | 36.0 (66.7%) | 75 (31.3%) | 20 | 20 | 42.82 / 43.86 |

- Preprocessing median latency (`prep_p50`): `adaptive_context_masking` adds **0.81 ms** (`context_masking`: 0.49 ms).
- Paired McNemar tests (`fit3-v19`):
  - `adaptive_context_masking` vs `raw_head`: **53 wins / 3 losses** (net +50, $p = 8.1 \times 10^{-13}$)
  - `adaptive_context_masking` vs `tail_64`: **27 wins / 7 losses** (net +20, $p = 8.2 \times 10^{-4}$)
  - `adaptive_context_masking` vs `context_masking`: **37 wins / 15 losses** (net +22, $p = 3.2 \times 10^{-3}$)
- At `fit3-v19`'s configured threshold `τ = 0.95`: wrong predictions `>= 0.95` are **3** (`raw_head`), **2** (`tail_64`), **7** (`context_masking`), and **9** (`adaptive_context_masking`).

### Secondary Cross-Check: `v1.0.0` (`.local-run/release/model`, `max_length=64`)

| Method | Acc [95% CI] | Macro F1 | Avg Conf | Right `>=0.70` | False `>=0.70` | Fallback Freq | Mask Sem Fail | Latency p50 / p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| `raw_head` | 26.3% [20.8, 32.1] | 0.244 | 0.479 | 25 (10.4%) | 28 (11.7%) | 0 (0.0%) | 0 | 42.62 / 52.03 |
| `tail_64` | 34.6% [28.8, 40.8] | 0.303 | 0.504 | 32 (13.3%) | 24 (10.0%) | 0 (0.0%) | 0 | 42.36 / 44.23 |
| `context_masking` | 35.0% [29.2, 41.3] | 0.303 | 0.529 | 37 (15.4%) | 26 (10.8%) | 68 (28.3%) | 28 | 47.94 / 49.65 |
| `adaptive_context_masking` | **42.9%** [36.7, 49.6] | **0.372** | 0.531 | **51 (21.3%)** | 23 (9.6%) | 75 (31.3%) | 20 | 47.80 / 50.74 |

Paired McNemar on `v1.0.0`: `adaptive_context_masking` vs `raw_head` = **45 wins / 5 losses** ($p = 4.2 \times 10^{-9}$); vs `tail_64` = **24 wins / 4 losses** ($p = 1.8 \times 10^{-4}$); vs `context_masking` = **30 wins / 11 losses** ($p = 4.3 \times 10^{-3}$).

---

## 3. Per-Category & Length-Bucket Comparison (`fit3-v19`)

| Slice | N | `raw_head` | `tail_64` | `context_masking` | `adaptive_context_masking` |
|---|---:|---:|---:|---:|---:|
| `punctuated_long_intro` | 40 | 37.5% | 72.5% | 67.5% | **80.0%** |
| `unpunctuated_run_on` | 40 | 65.0% | 70.0% | **80.0%** | 75.0% |
| `misleading_history_short` (`<=64`) | 40 | 47.5% | 47.5% | 52.5% | **72.5%** |
| `misleading_history_long` (`>64`) | 40 | 20.0% | 50.0% | 40.0% | **62.5%** |
| `indirect_request` | 40 | 42.5% | **47.5%** | **47.5%** | **47.5%** |
| `multi_intent_ambiguous` | 40 | **42.5%** | **42.5%** | 37.5% | **42.5%** |
| Length `short_le_64` | 135 | 54.8% | 54.8% | 54.1% | **63.0%** |
| Length `long_gt_64` | 105 | 26.7% | 55.2% | 54.3% | **63.8%** |

---

## 4. Error Analysis Summary (`fit3-v19`)

1. **Where masking improves predictions (53 vs `raw_head`):**
   - `acm-001` (`punctuated_long_intro`, `track_order`): 88-token pantry renovation intro truncated the ask in `raw_head` (`request_invoice`, 0.032). Adaptive masking kept `"so could you tell me where [ORDER_ID] is right now?"` -> `track_order` (0.886).
   - `acm-081` (`misleading_history_short`, `track_order`): *"I already received my refund for last month's broken mug; right now I just want to check where [ORDER_ID_1] is in transit."* `raw_head` and `context_masking` both failed (`refund_status`, 0.792); adaptive masking removed the past refund clause -> `track_order` (0.991).
2. **Where masking damages predictions (3 vs `raw_head` — cases where masking should have abstained):**
   - `acm-048` (`unpunctuated_run_on`, `refund_policy`): `raw_head` got `refund_policy` (0.963). Adaptive masking stripped `"i just wanna understand your refund rules..."` (`wanna` missed the demand regex), leaving `"how many business days does it take to hit my bank account..."` -> `damaged_delivery` (0.026).
   - `acm-119` (`misleading_history_short`, `return_product`): `raw_head` got `return_product` (0.438); stripping the first clause shifted prediction to `return_policy` (0.478).
   - `acm-138` (`misleading_history_long`, `return_product_in_store`): `raw_head` got `return_product_in_store` (0.811), whereas adaptive masking dropped the earlier sentence containing `"return"` (`"Previously I mailed an online return..."`), leaving `"can I bring the unopened headphones from [ORDER_ID] directly to the retail store counter today?"` -> `availability_in_store` (0.839).
3. **Historical context hijacking (28 wrong on `adaptive_context_masking` across `has_misleading_history`):**
   - `acm-229` (`multi_intent_ambiguous`, `refund_status`): `"I am NOT asking for a brand new refund request—my returned toaster under [ORDER_ID] was already approved ten days ago"` was mis-scored as past history (em-dash prevented splitting, `"ten days ago"` triggered history), while `"I know your help center policy says..."` was kept -> `refund_policy` (0.989).
4. **Semantic preservation failures (20 mask-stage failures on `adaptive_context_masking` vs 28 on `context_masking`):**
   - Breakdown: 8 negation losses, 11 entity losses, 5 constraint losses, 2 anchor losses.
   - Example (`acm-064`, `wrong_item`): `"instead"` in `"instead of what i bought"` was misidentified as a discourse pivot, causing the preceding clause containing `[ORDER_ID_1]` and the wrong item description to be dropped -> `return_product` (0.970).
   - Example (`acm-167`, `refund_status`): `"last Tuesday"` caused `"Your inspection team emailed [EMAIL] last Tuesday saying my payout for [ORDER_ID] was cleared"` to be dropped, leaving only `"yet my bank balance on [CARD] still shows zero incoming transfers today"` -> `payment_issue` (0.970).

---

## 5. Statistical Uncertainty & Limitations

- All 240 messages are synthetically authored (English only, single authoring session), so absolute accuracies cannot be extrapolated directly to real production tickets.
- Confidence intervals at $N=240$ are ~$\pm 6\%$ overall (and $\pm 12$–$15\%$ per 40-item category).
- The 20-intent subset (with 6 examples per unsupported neighbor) has high per-intent variance for rare unsupported labels (`track_delivery`, `wrong_item`).
- Heuristic masking rules share the general risk of lexical brittleness (punctuation variants such as em-dashes, colloquial contractions like `wanna`/`didnt`, and polysemous connectors like `instead of`).

---

## 6. Generalization & Recommendation

- **Does context masking generalize beyond the original 24 examples?**
  **Partially — only on specific surface patterns, and insufficiently as a standalone fix.** Across 240 independent examples and both checkpoints (`fit3-v19` and `v1.0.0`), `adaptive_context_masking` significantly improves over `raw_head` (+20.8 pp on `fit3-v19`, +16.7 pp on `v1.0.0`), `tail_64` (+8.3 pp), and `context_masking` (+9.2 pp), especially when long intros or explicit historical clauses precede a clear request. However, it yields **zero gain on `multi_intent_ambiguous` (42.5%) and `indirect_request` (47.5% vs `tail_64` 47.5%)**, leaves overall accuracy at **63.3%** (`fit3-v19`) / **42.9%** (`v1.0.0`), introduces **20 semantic preservation failures**, and **increases very-high-confidence (`>= 0.95`) wrong predictions** from 3 (`raw_head`) / 2 (`tail_64`) to 9 (`adaptive_context_masking`).
- **Recommendation: Redesign.**
  Do **not** integrate heuristic context masking into SupportIQ production code. While removing background spans mitigates the `max_length=64` bottleneck better than baseline clause masking or `tail_64`, heuristic pre-filtering is brittle (dropping premise context or misreading pivots) and exacerbates overconfident misclassifications on fragments. Instead, redesign intent handling by removing the `max_length=64` truncation bottleneck in a retrained classifier (e.g., `max_length=256` trained on indirect, multi-intent, and historical-distractor examples) or evaluating a learned/calibrated multi-span sequence model rather than heuristic text deletion.
