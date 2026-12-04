# Context Masking Recommendation for SupportIQ

> **Scope & Status:** Design and architecture recommendation based on isolated research in [context_masking_research.md](context_masking_research.md). **No production code has been modified or implemented.** Production rollout remains gated on team design approval and offline evaluation on an approved benchmark.

---

## Final Decision

- **Primary Recommended Approach:** **`conservative_discourse`** — Safety-First Linguistic & Discourse-Gated Context Masking with Coreference/Premise Guards and Uncertainty Fallback.
- **Single Alternative Approach:** **`head_tail_guarded`** — Minimal Dismissed-History Prefix Drop + `head(18)+tail(44)` Token Budget Window (for teams preferring minimal lexical rules over discourse scoring, trading ~3.8 pp accuracy for even simpler code and ~0.33 ms p50 latency).
- **Explicitly Not Recommended:** Embedding/BGE scoring (`bge_clause_hybrid`: `+1.7 pp` is not statistically significant at $p=0.2188$ while costing 31× higher latency and cross-component coupling) and token-level FastText/LOO deletion (`adaptive_span_masking`: drops negations/authority signals).

---

## 1. Recommended Approach

Adopt **`conservative_discourse`**, a pure-Python, deterministic pre-classifier discourse masker that segments customer messages along safe syntactic/discourse boundaries, scores spans for **historical/biographical background** versus **current request/supporting premise**, enforces **zero-loss coreference, negation, entity, and sensitive-term guards**, and **falls back to raw text whenever relevance is uncertain**.

**Measured benchmark performance (`fit3-v19`, 240 frozen messages):**
- **Accuracy / Macro F1:** **61.7%** / **0.609** (vs `raw_head` 42.5% / 0.450, $p = 3.8 \times 10^{-11}$; vs `tail_64` 55.0% / 0.563, $p = 0.0090$).
- **Semantic preservation:** **0** mask-stage failures (`negation_lost=0`, `entity_lost=0`, `constraint_lost=0`, `anchor_lost=0`), down from **28** (`context_masking`) and **20** (`adaptive_context_masking`).
- **False high-confidence errors:** `false >= 0.70` = **17** (equal to `raw_head`, down from **37** in `context_masking`); `false >= 0.95` = **4** (down from **9** in `adaptive_context_masking`).
- **Cross-checkpoint check (`v1.0.0`):** **39.6%** vs `raw_head` **26.3%**, with **0** mask-stage failures and `false >= 0.95` = **2** (fewer than `raw_head`'s 3).

---

## 2. Why It Is the Best Fit for SupportIQ

1. **Lightweight:** **0.79 ms** p50 / **1.53 ms** p95 preprocessing overhead on 2 CPU threads; `< 100 KB` memory; zero new Python packages, C++ builds, or extra model weights.
2. **Semantic preservation first:** Explicit coreference/anaphor restoration, supporting-premise retention, negation protection, and safe pivot matching (`instead(?!\s+of\b)`) reduced mask-stage semantic loss to **0/240** while matching `raw_head`'s low `false >= 0.70` count.
3. **Handles both short and long messages:** Removes misleading past/third-party clauses on $\le 64$-token messages (`47.5%` $\to$ `65.0%`) as well as long introductions (`37.5%` $\to$ `80.0%`) and unpunctuated run-ons (`65.0%` $\to$ `72.5%`).
4. **Practicality & maintainability:** Pure function of `(text, tokenizer)`, 100% deterministic, zero `intent/` $\leftrightarrow$ `retrieval/` coupling, easy to unit-test with property tests, and naturally aligned with `ai-service`'s hexagonal architecture.

---

## 3. Proposed Processing Pipeline

```mermaid
flowchart LR
    Raw["Pseudonymized request.message"] --> Auth["requires_authority() (always unmasked)"]
    Raw --> Ret["SemanticRetriever.search() (always unmasked)"]
    Raw --> Gate{"masking_enabled?"}
    Gate -->|false| DB["DistilBertClassifier (max_length=64)"]
    Gate -->|true| Norm["1. Normalize placeholders ([TYPE_n] -> [TYPE])"]
    Norm --> Seg["2. Safe punctuation + run-on discourse segmentation"]
    Seg --> Score["3. Role scoring: historical/dismissed vs live demand/symptom"]
    Score --> Guard["4. Coreference, premise, negation & sensitive-term guards"]
    Guard --> Abstain{"5. Confident noise removed & strong request kept?"}
    Abstain -->|No / uncertain / <=62 tok clean| RawOut["Fallback: return original text"]
    Abstain -->|Yes| Budget["6. Enforce <=62 WordPiece content tokens"]
    RawOut --> DB
    Budget --> DB
```

**Stage guarantees:**
1. **Normalization:** Applies `normalize_placeholders()` only when declared by `ModelArtifact`.
2. **Segmentation:** Splits on `[.!?;—\n]+`, commas preceding clause starters, and unpunctuated transition boundaries; never splits inside `"instead of"`, decimals, or placeholders.
3. **Role scoring:** Separates historical/third-party/dismissed spans (`last month`, `my friend`, `settled now`) from live demands (`wanna`, `please`, `?`), active symptoms (`charged twice`, `never arrived`), and active status predicates (`approved`, `cleared`).
4. **Safety guards:** Protects active negations, sensitive/authority terms (`fraud`, `chargeback`, `dispute`, `exception`, etc.), unique entities referenced by anaphors, and sole supporting domain premises.
5. **Abstention & budget:** Falls back to raw text on single-span inputs, weak request signals (`max_req < 1.5`), or clean $\le 62$-token inputs; iteratively trims lowest-priority unprotected spans when kept spans exceed 62 DistilBERT WordPiece tokens.

---

## 4. Component Responsibilities

- **`ai-service/app/intent/domain/discourse_masking.py` (pure domain logic):** Owns segmentation, role scoring, coreference/premise/negation guards, abstention criteria, and `MaskDecision` metadata (counts, status, fallback reason—no customer text in trace outputs). Zero framework/torch imports.
- **`ai-service/app/intent/adapters/adaptive_masking.py` (adapter):** Implements the `IntentMasker` port using `DistilBertClassifier`'s existing tokenizer for exact 62-token WordPiece budget checks, catches unexpected errors, and fails open to raw input with error telemetry.
- **`ai-service/app/suggestions/application/release_pipeline.py`:** Passes `masked_text` **only** to `classifier.classify()`, while passing unmasked `request.message` to `requires_authority()` and `search.search()`.
- **`ai-service/app/release/` & `routing/`:** Keeps `masking_enabled` (default `false`) and optional `masking_version` tied to the release manifest and gate record (per `DATA-56`/`DATA-58`).

---

## 5. Fallback Behavior

`conservative_discourse` abstains and returns the unmodified `request.message` whenever:
1. **Single unsplittable span (`single_span`):** Fewer than two discourse spans exist (observed: **8.3%** of frozen set).
2. **Short & clean (`short_fits_cleanly`):** Input is $\le 62$ content tokens and contains no high-confidence dismissed/historical distraction (**33.3%**).
3. **Uncertain request anchor (`uncertain_request_signal`):** No kept span reaches the minimum current-request confidence threshold (**2.1%**).
4. **No safe deletions (`no_spans_removed`) or runtime exception:** Safety guards retain all spans or an unexpected error occurs (**0.4%** + fail-safe catch).

Total measured fallback frequency on the 240-message challenge set: **44.2%** (`106/240`), rising appropriately toward ~80–90% on ordinary short tickets.

---

## 6. Expected Latency & Resource Requirements

| Resource | Requirement (Measured on 2 CPU Threads) | Notes |
|---|---|---|
| **Preprocessing latency** | **0.79 ms** p50 / **1.53 ms** p95 | Adds < 2% to DistilBERT inference (~39.2 ms) |
| **End-to-end classification** | **39.96 ms** p50 / **41.08 ms** p95 | Well within `ai-service` analysis SLO |
| **Memory overhead** | **< 100 KB** (compiled regexes) | No extra model weights or embeddings |
| **Container & build impact** | **Zero** new wheels, no `g++`, no `fasttext` | Removes FastText compile dependency if replacing PR #68 |

---

## 7. Integration Considerations

- **Feature-flag & golden parity:** Keep `masking_enabled = false` by default so `main` behavior is preserved bit-for-bit when off.
- **Routing threshold coupling (`DATA-58`):** Because masking raises `avg_confidence` (0.382 $\to$ 0.557 on `fit3-v19`), $\tau$ and $\delta$ in `routing.json` must be validated/re-tuned on a validation split *with masking enabled* before turning the flag on.
- **Observability (`LOG-29`):** Log only `execution_status`, `fallback_reason`, `dropped_span_count`, `original_tokens`, `retained_tokens`, and `duration_ms`; never log or persist masked/unmasked message substrings.
- **Boundary rules (`ARCH` / `import-linter`):** Keep all masking code inside `ai-service/app/intent/` with zero imports from `pipeline/` or `retrieval/`.

---

## 8. Remaining Risks

1. **Intrinsic DistilBERT ceiling:** Even with 0 mask-stage errors, `fit3-v19` scores 47.5% on `indirect_request`, 45.0% on `multi_intent_ambiguous`, and 0/6 on `track_delivery` vs `track_order`. Masking mitigates truncation and historical hijacking, not classifier label confusion.
2. **Residual truncation on unsplit $>64$-token run-ons:** When masking falls back (`single_span` or `uncertain_request_signal`) on $>64$-token messages, DistilBERT still truncates at token 64 (13/240 end-to-end 64-token losses in `conservative_discourse`).
3. **Unseen slang, typos, and non-standard punctuation:** Lexical rules can under-trigger on heavy typos or novel phrasing (mitigated safely by falling back to raw text rather than dropping critical context).
4. **Threshold sensitivity:** Shifting from raw text to cleaner fragments increases `>=0.95` predictions (`correct >= 0.95` up `17 -> 40`, `wrong >= 0.95` `3 -> 4`), requiring validation-set calibration checks.

---

## 9. Implementation Roadmap (After Design Review)

1. **Design & ADR Approval:** Review [context_masking_research.md](context_masking_research.md) and this recommendation; decide between `conservative_discourse` (primary) vs `head_tail_guarded` (minimal alternative), and decide whether to retire FastText (`fasttext_scorer.py`, `span_masking.py`).
2. **Approved Benchmark Gate:** Curate an approved human-authored long/mixed-context validation & test set (separate from `synthetic-dev-only` and Bitext test) to verify `accuracy`, `false >= 0.95`, and zero lost FR-06 authority flags, and tune/verify `routing.json` ($\tau, \delta$).
3. **Clean-Room Implementation in `ai-service`:** Implement `discourse_masking.py` behind `masking_enabled=false` + `MaskingExecution` trace schema without text fields, adhering to `ruff`, `pyright`, and `import-linter`.
4. **Verification Suite:** Ship unit, property (sensitive-term/negation/64-token invariants), and golden off-equals-main tests before enabling in any release manifest.
5. **Longer-Term Classifier Upgrade (Parallel Track):** Plan a future model release (`max_length=256`, trained with indirect/multi-intent/historical-distractor examples) so intent classification eventually outgrows pre-classifier masking altogether.
