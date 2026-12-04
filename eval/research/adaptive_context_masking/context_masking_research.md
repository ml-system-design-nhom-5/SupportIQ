# Research Report: Context Masking Approaches for SupportIQ

> **Scope & Status:** Research and design evaluation conducted in isolation under `experiments/adaptive_context_masking/`. DistilBERT weights, tokenizer, `max_length=64`, and all production files remain unchanged. No FastText was used and no classifier was retrained. Measured figures come from the frozen 240-message synthetic dataset (`synthetic-dev-only`) and do not imply production readiness; theoretical assessments for non-shortlisted approaches are explicitly labeled as **theoretical**.

---

## 1. Problem Formulation

SupportIQ classifies incoming pseudonymized customer messages into 46 Bitext intents using a frozen DistilBERT model (`max_length=64`, `padding="max_length"`, `truncation=True`). Under this constraint, intent classification fails for two distinct reasons:

1. **Positional truncation ($> 64$ tokens):** When a customer opens with greetings, order background, or narrative context, the actual request sits past token 64 and never reaches DistilBERT (`raw_head` achieves only **26.7%** accuracy on `long_gt_64` messages in `fit3-v19`, with **76/105** suffering end-to-end 64-token semantic loss).
2. **Contextual hijacking ($\le 64$ and $> 64$ tokens):** Even when the full message fits inside 64 tokens, past-order anecdotes (*"Last month I returned a broken mug..."*) or third-party comparisons introduce high-salience lexical cues that pull DistilBERT's `[CLS]` representation toward the historical distractor (`raw_head` accuracy on `misleading_history_short` is **47.5%** on `fit3-v19`, **32.5%** on `v1.0.0`).

**Objective:** Given a pseudonymized message $x$, produce a sequence $\tilde{x} = f(x)$ of at most **62 WordPiece content tokens** ($\le 64$ total with `[CLS]`/`[SEP]`) before DistilBERT inference, such that:
- Irrelevant historical spans and biographical filler are removed regardless of message length;
- Current requests, negations, entities (`[ORDER_ID]`, `[TRACKING_ID]`, `[CARD]`, etc.), temporal/channel constraints, and sensitive terms are **never dropped**;
- Uncertain inputs cleanly preserve the original text $x$;
- CPU, RAM, latency, and dependency costs remain minimal.

*(Note: `requires_authority()` sensitive-term scanning and KB `SemanticRetriever.search()` in `ai-service` always receive the unmasked `request.message`.)*

---

## 2. Literature & Approach Landscape

We surveyed eight families of input compression and context-selection methods, distinguishing **measured** SupportIQ results from **theoretical** expectations for heavyweight/non-shortlisted methods:

| Approach Family | Mechanism | Expected / Measured Fit for SupportIQ Constraints | Status |
|---|---|---|---|
| **1. Structural Truncation (`tail_64`, `head_tail_guarded`)** | Slice last 62 tokens or `head(18)+tail(44)` (with optional safe dismissed-history prefix drop) | **Measured:** Zero mask-stage semantic loss, <0.35 ms p50, zero dependencies; misses mid-message asks and leaves $\le 64$-token misleading history mostly untouched unless prefix-gated | **Shortlisted** (`head_tail_guarded`) & Baseline (`tail_64`) |
| **2. Rule-Based Clause Masking (`context_masking`)** | Split on `[.!?;,]` + coordinating conjunctions; keep clauses matching cue/topic word lists (`>=3` words) | **Measured:** Fails on unpunctuated run-ons, keeps historical clauses that contain topic words, drops short constraints/negations (**28** mask-stage failures, **37** false $\ge 0.70$ predictions) | Baseline |
| **3. Discourse-Aware Masking (`adaptive_context_masking`, `conservative_discourse`)** | Segment punctuated + run-on discourse; distinguish historical/dismissed anecdotes vs live requests; protect negations/entities/premises; abstain when uncertain | **Measured:** Eliminates unpunctuated monolith failures and short misleading history; naive pivots/deletion still caused 20 semantic losses in `adaptive_context_masking`, whereas adding **coreference & premise guards** (`conservative_discourse`) reduced mask-stage semantic loss to **0** at `<0.8 ms` p50 | **Shortlisted** (`conservative_discourse`) & Baseline (`adaptive_context_masking`) |
| **4. Semantic Similarity / Embedding Selection (`bge_clause_hybrid`)** | Reuse existing `ai-service` `bge-small-en-v1.5` encoder to score clauses against startup-embedded intent anchors + safety guards | **Measured:** Highest `punctuated_long_intro` accuracy (87.5%) and 0 mask-stage failures, but only `+1.7 pp` over `conservative_discourse` ($p = 0.219$, not significant) while adding **24.8 ms** p50 / **60.6 ms** p95 prep latency and coupling `intent/` to `retrieval/` | **Shortlisted** (`bge_clause_hybrid`) |
| **5. Lexical Prototype Scoring (TF-IDF / BM25)** | Score clauses via sparse TF-IDF or BM25 against 46 intent descriptions | **Theoretical:** Fast (~1–2 ms CPU, tiny memory) and deterministic, but lexical bag-of-words shares `context_masking`'s fatal flaw: a historical clause (*"last month I got a refund on a damaged mug"*) scores *high* on BM25/TF-IDF intent keywords, so it cannot separate past vs current without discourse/tense rules | Not shortlisted (subsumed by discourse rules) |
| **6. Small NLP Classifiers (Cross-Encoder, NLI Zero-Shot, spaCy Dependency/NER)** | Score each clause with DeBERTa-v3-xsmall NLI (`current request` vs `background`) or parse tense/negation scopes via spaCy | **Theoretical:** Cross-encoder/NLI per clause adds ~80–400 ms on 2 CPU threads and 100–350 MB RAM plus a new model asset; spaCy adds ~45–120 MB wheel/model build complexity and still mis-segments unpunctuated mobile run-ons | Not shortlisted (violates lightweight/dependency priorities) |
| **7. Query-Focused Context Selection** | Retrieve sentences relevant to an explicit query $q$ | **Theoretical:** Works well in RAG/QA where $q$ is known beforehand; in SupportIQ, the customer's intent *is* the unknown target, so only generic "current-request" anchors apply (tested empirically via `bge_clause_hybrid`) | Evaluated via `bge_clause_hybrid` |
| **8. Extractive Token Compression (LLMLingua / LOO Token Pruning)** | Drop individual low-perplexity or low-LOO-importance tokens | **Measured (prior FastText LOO) & Theoretical (LM perplexity):** Breaks syntax, deletes negations/prepositions, loses FR-06 authority signals, and produces ungrammatical fragments that drive overconfident misclassifications | Rejected (prior evidence + theoretical) |

---

## 3. Candidate Method Comparison

All seven evaluated configurations (`4` baselines + `3` newly shortlisted candidates) were tested on the exact same frozen 240-message dataset (`fit3-v19`, `max_length=64`, `torch.set_num_threads(2)`, sequential single-ticket execution).

### 3.1 Overall Metrics (`fit3-v19`)

| Method | Acc | Macro F1 | Avg Conf | Right $\ge 0.70$ | False $\ge 0.70$ | False $\ge 0.95$ | Avg Ret Tokens | Fallback Freq | Mask Sem Fail | 64-Tok Sem Fail | Prep p50 / p95 (ms) | Total p50 / p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| `raw_head` | 42.5% | 0.450 | 0.382 | 44 | **17** | 3 | 48.2 | 0.0% | **0** | 76 | 0.16 / 0.23 | 39.37 / 46.67 |
| `tail_64` | 55.0% | 0.563 | 0.458 | 57 | 20 | **2** | 48.2 | 0.0% | **0** | **2** | 0.23 / 0.32 | 39.66 / 42.76 |
| `context_masking` | 54.2% | 0.523 | 0.606 | 78 | 37 | 7 | 37.4 | 28.3% | 28 | 39 | 0.49 / 0.78 | 41.09 / 41.81 |
| `adaptive_context_masking` | **63.3%** | **0.627** | 0.588 | 97 | 20 | 9 | 36.0 | 31.3% | 20 | 20 | 0.81 / 1.56 | 42.82 / 43.86 |
| `head_tail_guarded` *(new)* | 57.9% | 0.585 | 0.498 | 70 | 20 | 4 | 46.0 | 50.8% | **0** | 6 | **0.33 / 0.54** | **39.22 / 40.63** |
| `conservative_discourse` *(new)* | **61.7%** | **0.609** | 0.557 | 86 | **17** | 4 | 38.4 | 44.2% | **0** | 13 | 0.79 / 1.53 | 39.96 / 41.08 |
| `bge_clause_hybrid` *(new)* | **63.3%** | **0.621** | 0.588 | **100** | 18 | 4 | 35.6 | 42.9% | **0** | 17 | 24.77 / 60.56 | 64.84 / 100.17 |

### 3.2 Per-Category & Length-Bucket Accuracy (`fit3-v19`)

| Slice | N | `raw_head` | `tail_64` | `context_masking` | `adaptive_context_masking` | `head_tail_guarded` | `conservative_discourse` | `bge_clause_hybrid` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `punctuated_long_intro` | 40 | 37.5% | 72.5% | 67.5% | 80.0% | 70.0% | 80.0% | **87.5%** |
| `unpunctuated_run_on` | 40 | 65.0% | 70.0% | **80.0%** | 75.0% | 72.5% | 72.5% | 70.0% |
| `misleading_history_short` | 40 | 47.5% | 47.5% | 52.5% | **72.5%** | 55.0% | 65.0% | 65.0% |
| `misleading_history_long` | 40 | 20.0% | 50.0% | 40.0% | 62.5% | 57.5% | 60.0% | **65.0%** |
| `indirect_request` | 40 | 42.5% | 47.5% | 47.5% | 47.5% | **50.0%** | 47.5% | 47.5% |
| `multi_intent_ambiguous` | 40 | 42.5% | 42.5% | 37.5% | 42.5% | 42.5% | **45.0%** | **45.0%** |
| `short_le_64` | 135 | 54.8% | 54.8% | 54.1% | **63.0%** | 57.0% | 60.0% | 60.0% |
| `long_gt_64` | 105 | 26.7% | 55.2% | 54.3% | 63.8% | 59.0% | 63.8% | **67.6%** |

---

## 4. Computational Complexity & Deployment Costs

| Method | Time Complexity | Measured Prep p50 / p95 | Extra Memory | New Dependencies / Assets | Architectural Coupling |
|---|---|---|---|---|---|
| `raw_head` / `tail_64` | $O(L)$ tokenization | 0.16–0.23 ms | 0 B | None | None |
| `context_masking` | $O(L)$ regex | 0.49 / 0.78 ms | < 50 KB | Optional word-list asset | Self-contained in `intent/` |
| `head_tail_guarded` | $O(L)$ regex + 1 tokenize | 0.33 / 0.54 ms | < 50 KB | None | Self-contained in `intent/` |
| `conservative_discourse` | $O(L)$ regex + bounded span re-encode | **0.79 / 1.53 ms** | < 100 KB | None | Self-contained in `intent/` |
| `bge_clause_hybrid` | $O(k \cdot L_c^2)$ Transformer batch ($k$ clauses) | **24.77 / 60.56 ms** | ~0 MB extra if sharing `retrieval` encoder; ~133 MB if separate | Couples `intent/` to `bge-small-en-v1.5` index asset | Breaks clean independence of `intent/` from `retrieval/` |
| *Small NLI / Cross-Encoder (theoretical)* | $O(k \cdot L_c^2)$ per clause pair | ~80–400 ms (est.) | ~100–350 MB | New HF model asset + checksums | High ops & latency cost |

---

## 5. Semantic Preservation Analysis

Evaluating both **masking-stage losses** (did the masker itself delete required negations, entities, constraints, or request anchors?) and **64-token end-to-end losses** (what DistilBERT actually receives) reveals why naive heuristics fail:

1. **Polysemous discourse markers:** In `adaptive_context_masking`, matching `"instead"` inside `"instead of what i bought"` (`acm-064`) or `"instead of the toaster I ordered"` (`acm-107`) split mid-clause and triggered a false pivot, deleting `[ORDER_ID]` and the item description while leaving `"instead of what i bought"` (predicted `return_product` at **0.970** confidence). Restricting pivot matching to `^instead\b(?!\s+of\b)` eliminates this failure class completely.
2. **Punctuation variants & contractions:** Unsplit em-dashes (`—` in `acm-229`) fused a negated request onto a historical clause, while colloquial `"wanna"` (`acm-048`) and `"didnt"` (`acm-042`) missed rigid cue regexes.
3. **Orphaned anaphors & supporting premises:** Dropping `"Previously I mailed an online return..."` (`acm-138`) removed the sole mention of `"return"`, flipping `return_product_in_store` (0.811) to `availability_in_store` (0.839). Dropping `"Your inspection team emailed [EMAIL] last Tuesday saying my payout for [ORDER_ID] was cleared"` (`acm-167`) left only `"yet my bank balance on [CARD] still shows zero incoming transfers today"`, turning `refund_status` into `payment_issue` at **0.970** confidence.
4. **Effect of coreference + premise + uncertainty guards (`conservative_discourse`):**
   - Mask-stage semantic failures dropped from **28** (`context_masking`) and **20** (`adaptive_context_masking`: 8 negation, 11 entity, 5 constraint, 2 anchor) down to **0** (`negation_lost=0`, `entity_lost=0`, `constraint_lost=0`, `anchor_lost=0`).
   - High-confidence errors dropped accordingly: `false >= 0.70` fell from **37** (`context_masking`) and **20** (`adaptive_context_masking`) to **17** (matching `raw_head`), and `false >= 0.95` fell from **9** to **4** (none caused by broken fragments).
   - Fallback frequency rose intentionally from 31.3% to **44.2%** (`short_fits_cleanly`: 80, `single_span`: 20, `uncertain_request_signal`: 5, `no_spans_removed`: 1), preserving raw text whenever irrelevant context was uncertain.

---

## 6. Experimental Evidence Summary

1. **Statistical significance (`fit3-v19`):**
   - `conservative_discourse` vs `raw_head`: **+19.2 pp** (61.7% vs 42.5%, 50 wins / 4 losses, McNemar $p = 3.8 \times 10^{-11}$).
   - `conservative_discourse` vs `tail_64`: **+6.7 pp** (61.7% vs 55.0%, 25 wins / 9 losses, McNemar $p = 0.0090$).
   - `bge_clause_hybrid` vs `conservative_discourse`: **+1.7 pp** (63.3% vs 61.7%, 5 wins / 1 loss, McNemar $p = 0.2188$ — **not statistically significant**, at 31× higher median prep latency).
2. **Cross-checkpoint replication (`v1.0.0`):**
   - `raw_head`: **26.3%** (`63/240`), `false >= 0.95` = **3**
   - `tail_64`: **34.6%** (`83/240`), `false >= 0.95` = **1**
   - `head_tail_guarded`: **36.7%** (`88/240`), `mask_sem_fail` = **0**, `false >= 0.95` = **3**
   - `conservative_discourse`: **39.6%** (`95/240`), `mask_sem_fail` = **0**, `false >= 0.95` = **2**
   - `adaptive_context_masking`: **42.9%** (`103/240`), `mask_sem_fail` = **20**, `false >= 0.95` = **4**

---

## 7. Limitations

- **Classifier ceiling on non-truncation failures:** Even with **0** mask-stage semantic losses, DistilBERT's accuracy on `indirect_request` (47.5%) and `multi_intent_ambiguous` (45.0%) remains low because the `max_length=64` Bitext-trained model itself struggles with implicit phrasing, `track_delivery` vs `track_order` (0/6 across all methods), and competing intents. Masking cannot create semantic capability the classifier lacks.
- **Synthetic dataset scope:** $N=240$ synthetic English messages yield ~$\pm 6\text{ pp}$ overall 95% confidence intervals; real production ticket distributions, typos, and code-switching require separate validation on curated real/approved data.
- **Residual 64-token truncation (`13` e2e losses on `conservative_discourse`):** When a single un-splittable run-on span exceeds 62 tokens or masking abstains on a $>64$-token message (`uncertain_request_signal`), DistilBERT's `max_length=64` truncation still applies (`head_tail_guarded` retains 6 e2e losses, `tail_64` 2).
- **Threshold calibration shift:** Any context masking shifts softmax confidence upward (`avg_confidence` 0.382 $\to$ 0.557), so `routing.json` thresholds ($\tau$, $\delta$) tuned on raw text must be re-validated before production activation.
