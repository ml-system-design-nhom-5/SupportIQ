# ADR-0034: Retrieval benchmark v2.1 and candidate pool expansion

- **Status:** Proposed
- **Date:** 2026-11-25
- **Deciders:** Course Evaluators, Architecture Lead
- **Related:** [ADR-0005](0005-intent-independent-retrieval.md), [ADR-0021](0021-repository-layout-and-ai-ml-migration.md), [ADR-0025](0025-routing-configuration-of-the-first-release.md), [NFR-03](../product/requirements.md#5-quality-requirements), [DATA-06, DATA-23](../rules/data-and-ml.md#data-layout)

## Context

In earlier acceptance testing, the local application semantic retrieval benchmark recorded Recall@3 = 0.3824 against the required quality target of Recall@3 $\ge 0.80$ ([NFR-03](../product/requirements.md#5-quality-requirements)). Investigation revealed two distinct causes:

1. **Benchmark metadata mismatch:** The active Knowledge Base was upgraded and ingested as KB v2.1 ([`eval/kb-ingestion/v2.1/kb.json`](../../eval/kb-ingestion/v2.1/kb.json), [`data/raw/kb/v2.1/`](../../data/raw/kb/v2.1/)), renaming all shop references to the simulated tenant "Demo Shop" and incrementing document versions (e.g., `POL-RET-001` version `2.0` $\rightarrow$ `2.1`, `POL-REFUND-001` version `1.0` $\rightarrow$ `1.1`). However, the existing evaluation suite [`data/benchmarks/app_retrieval_gold_v2.json`](../../data/benchmarks/app_retrieval_gold_v2.json) remained pinned to KB v2.0 document keys (`POL-RET-001:2.0`) and "Tiki Trading" query text. When retrieval correctly identified `POL-RET-001:2.1`, the evaluation scorer marked it as a miss due to the version key mismatch.
2. **Immutability of evaluation datasets:** Rule [DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol) strictly states: *"Splits, folds, and test sets are never regenerated or edited after results have been seen. Every set keeps every byte."* Modifying `app_retrieval_gold_v2.json` in place would violate this invariant and invalidate historical evaluation reproducibility.
3. **Retrieval candidate window:** In accordance with [ADR-0005](0005-intent-independent-retrieval.md), semantic retrieval uses message content only and must not be hard-gated by predicted intent. Candidate search in `InMemoryIndex` must evaluate all chunks temporally valid at `as_of` without premature truncation, allowing soft additive intent reranking ($\text{score} + \lambda \times P(\text{intent})$) in `evidence.py` to order the top-3 results.

## Decision drivers

1. **Correctness and auditability:** Test sets must remain immutable byte-for-byte ([DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol)).
2. **Intent-independent resilience:** Avoid single points of failure by keeping vector search decoupled from intent classifier predictions ([ADR-0005](0005-intent-independent-retrieval.md)).
3. **Quality target compliance:** Verify Recall@3 $\ge 0.80$ and Hit@3 = 1.0 on answerable customer inquiries ([NFR-03](../product/requirements.md#5-quality-requirements)).

## Considered options

1. **In-place modification of `app_retrieval_gold_v2.json`:** Overwriting the existing benchmark file with updated version strings.
2. **Hard intent pre-filtering:** Filtering retrieval candidates to match the top predicted intent before vector similarity computation.
3. **Versioned benchmark suite v2.1 with intent-independent candidate evaluation:** Freezing a new benchmark dataset `data/benchmarks/app_retrieval_gold_v2.1.json` mapped to KB v2.1, while preserving intent-independent semantic retrieval and soft additive reranking.

## Decision

We adopt option 3. The statements below are normative:

1. **New versioned benchmark suite:** We create [`data/benchmarks/app_retrieval_gold_v2.1.json`](../../data/benchmarks/app_retrieval_gold_v2.1.json) containing 46 gold queries mapped to active KB v2.1 document keys (`POL-RET-001:2.1`, etc.) and "Demo Shop" entity phrasing. `app_retrieval_gold_v2.json` remains frozen and unmodified.
2. **Candidate pool evaluation:** In `ai-service/app/retrieval/adapters/in_memory_index.py`, `InMemoryIndex.search()` evaluates all chunks scoring $\ge \text{relevance\_min\_score}$ that are temporally valid at `as_of`, without early candidate truncation.
3. **Soft additive reranking:** In `ai-service/app/suggestions/domain/evidence.py`, `assess_evidence()` computes soft reranking scores:
   $$\text{score}_{\text{reranked}} = \text{score}_{\text{similarity}} + \lambda \sum_{i} P(\text{intent}_i)$$
   where $\lambda = 0.15$. The top-3 versions are returned. Hard pre-filtering by intent is prohibited.

## Consequences

### Positive

- Preserves byte-for-byte immutability of legacy test sets, strictly adhering to DATA-23.
- Aligns gold document keys with the ingested and active KB v2.1 release.
- Retains retrieval robustness against intent misclassification per ADR-0005.

### Negative

- Adds an additional benchmark file to the repository.

### Follow-ups

- Run evaluation script `eval/scripts/benchmark_retrieval.py` against `app_retrieval_gold_v2.1.json` and verify Recall@3 $\ge 0.80$.

## Pros and cons of the options

### In-place modification of `app_retrieval_gold_v2.json`

- Good, because it avoids introducing a new file path.
- Bad, because it violates DATA-23 and destroys historical test provenance.

### Hard intent pre-filtering

- Good, because candidates are guaranteed to match the predicted intent.
- Bad, because intent classification errors permanently evict relevant policies, creating a single point of failure and violating ADR-0005.

### Versioned benchmark suite v2.1 with soft reranking

- Good, because it adheres to DATA-23 and ADR-0005, and accurately measures retrieval recall against active KB policies.
- Bad, because candidate reranking evaluates more passages per query.

## Validation

- Execute `python eval/scripts/benchmark_retrieval.py` asserting Recall@3 $\ge 0.80$ and Hit@3 = 1.0 on `data/benchmarks/app_retrieval_gold_v2.1.json`.
