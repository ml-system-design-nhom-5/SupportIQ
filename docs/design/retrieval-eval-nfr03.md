# Design: Automated NFR-03 retrieval evaluation and 1,000-case benchmark

- **Status:** Approved
- **Owner:** ML engineer / RAG engineer
- **Reviewers:** project lead
- **Last reviewed:** 2026-12-02
- **Related:** [Requirements](../product/requirements.md#5-quality-requirements) (FR-02, ESC-04, NFR-03), [DATA-03, DATA-19, DATA-23, DATA-45](../rules/data-and-ml.md#evaluation-and-reporting), [WF-01](../rules/workflow.md#design-first-gate), [ARCH-08](../rules/architecture.md#component-boundaries), [ADR-0005](../decisions/0005-intent-independent-retrieval.md), [ADR-0027](../decisions/0027-retrieval-index-configuration-of-the-first-release.md), [KB v2.1](../../data/raw/kb/v2.1/README.md), [eval README](../../eval/README.md)

## Summary

SupportIQ's quality targets (`NFR-03`) require `Recall@3 >= 0.80` on questions that have a valid supporting document and `100%` detection of expired, missing, and conflicting sources, yet no labeled retrieval benchmark or automated `Recall@3` runner exists in `data/benchmarks/` or `eval/`. This design proposes a stratified, checksum-verified 1,000-query retrieval benchmark (`data/benchmarks/retrieval/v1/`) over the 14 approved documents of [KB v2.1](../../data/raw/kb/v2.1/README.md), together with an isolated retrieval evaluator under `eval/` that runs both content-only BGE retrieval (`λ = 0`) and intent-reranked retrieval (`λ = 0.15`, per [ADR-0005](../decisions/0005-intent-independent-retrieval.md) and [DATA-45](../rules/data-and-ml.md#evaluation-and-reporting)) without touching `ai-service` internals.

## Goals and non-goals

### Goals

- Author and freeze a diverse 1,000-case retrieval benchmark (`data/benchmarks/retrieval/v1/`) with explicit expected document IDs (`POL-*`), query slices, expected validity/routing outcomes, and SHA-256 manifest verification (`DATA-09`, `DATA-21`).
- Measure `Recall@1`, `Recall@3`, `MRR`, per-document recall across all 14 `KB v2.1` documents, and `λ = 0` vs `λ = 0.15` reranking ablation automatically (`NFR-03`, `DATA-45`).
- Test `100%` detection of `missing` (`no_valid_document`), `expired` (`only_expired_documents`), and `conflicting` (`conflicting_sources`) sources across isolated fixture KB manifests evaluated at explicit `as_of` timestamps.
- Optionally pass a verified retrieval evaluation summary into [`eval/model-benchmark/`](../../eval/model-benchmark/README.md) (`--retrieval-eval`) so `Table 3` reports measured `NFR-03` status without modifying ML classifier metrics.

### Non-goals

- Generating or auto-grading LLM prose answers (`NFR-04`, which still requires two independent human graders under `DATA-46`).
- Tuning `relevance_min_score` (`0.55`), `rerank_weight` (`λ = 0.15`), or chunking hyperparameters (`480 / 40`) on test results (`DATA-25`).
- Modifying `ai-service/`, `backend/`, `frontend/`, `eval/release/`, or bytes in `data/raw/kb/v2.1/`.

## Background

- [KB v2.1](../../data/raw/kb/v2.1/README.md) contains 14 approved Demo Shop policy documents (`POL-RET-001`..`POL-SHIP-004`, each valid `2026-01-01T00:00:00Z` to `2026-12-31T23:59:59Z`) admitted by [KB ingestion](../../eval/kb-ingestion/v2.1/ingestion-report.json).
- [bge-small-en-v1.5-main-untuned-v1-kb-v2.1](../../ai-service/index/bge-small-en-v1.5-main-untuned-v1-kb-v2.1/README.md) fixes the encoder (`BAAI/bge-small-en-v1.5`, query prefix, `max_length=512`), chunking (`480 / 40`), and `relevance_min_score = 0.55`.
- Because `NFR-03` tests document ranking and validity checks rather than LLM output, retrieval quality can be measured deterministically without LLM calls (`$0` API cost).

## Design

### Dataset composition (1,000 queries in `data/benchmarks/retrieval/v1/`)

All queries are English customer support requests (`CST-06`), deduplicated by normalized text hash (`DATA-21`) with zero leakage from `data/benchmarks/intent/v2/` or `fit3-v19` splits (`DATA-25`), and explicitly tagged as `agent-authored synthetic benchmark` pending project lead / policy owner review (`DATA-03`, `DATA-23`):

| Slice | Count | Purpose | Ground truth |
|---|---|---|---|
| `answerable_clean` | 350 | Clear paraphrased policy/process queries across all 14 `POL-*` docs (25 per doc, avoiding verbatim title copying) | Expected `doc_id` in top-3 (`Recall@3 >= 0.80`) |
| `answerable_noisy` | 150 | Typos, abbreviations, colloquial phrasing, placeholders (`[ORDER_ID_1]`, `[AMOUNT_1]`) mapping to the 14 docs | Expected `doc_id` in top-3 |
| `answerable_hard_or_cross_doc` | 200 | Multi-aspect queries, cross-category boundaries (for example `POL-RET-001` vs `POL-RET-003` vs `POL-REFUND-001`), and `POL-ORD-003` out-of-scope-intent retrieval check (`ADR-0005` statement 1) | Primary/accepted `doc_id` set in top-3 |
| `negative_unanswerable` | 150 | Out-of-scope intents (account/invoice/newsletter/chitchat/off-domain) and adversarial near-topic queries outside all 14 docs | Must stay below `relevance_min_score = 0.55` or trigger `no_valid_document` |
| `lifecycle_faults` | 150 | 50 expired-at-`as_of` queries (e.g. `2027-01-15T00:00:00Z`), 50 missing-doc queries against empty/filtered KB fixture, and 50 conflicting-`policy_key` queries against a synthetic fixture KB with duplicate `policy_key` | `100%` match on expected reason code (`only_expired_documents`, `no_valid_document`, `conflicting_sources`) |

### Components and evaluation modes

1. **Frozen benchmark folder (`data/benchmarks/retrieval/v1/`):**
   - `cases.jsonl` (700 answerable + 150 negative cases evaluated against immutable `KB v2.1`), `lifecycle_cases.jsonl` (150 cases with scenario fixture specs and `as_of` timestamps), `lifecycle_kb_fixtures.json` (isolated synthetic expired/conflict KB entries kept strictly inside the benchmark folder), `manifest.json` (SHA-256 hashes + seed + slice counts), and `AUTHORING.md` (provenance, deduplication checks, and review status).
2. **Evaluator runner (`eval/model-benchmark/` retrieval subcommand or standalone module in `eval/`):**
   - **Mode A (Offline release-asset evaluator):** Loads `BAAI/bge-small-en-v1.5` (from `v2.0.0-model` / HF cache), chunks and embeds `KB v2.1` identically to [the index spec](../../ai-service/index/bge-small-en-v1.5-main-untuned-v1-kb-v2.1/README.md) (`chunk_tokens=480`, `overlap=40`), verifies `v2.1` + benchmark SHA-256s, and measures both `λ = 0` (content-only) and `λ = 0.15` (reranked with `Fit3` probabilities).
   - **Mode B (Live HTTP evaluator, optional):** Sends `POST /v1/analyses` requests against a running `ai-service` instance (`--ai-service-url` + token) so the actual serving component can be verified over its contract without importing `ai-service` internals (`ARCH-08`).

### Flow

```mermaid
flowchart TD
    IN["Load data/benchmarks/retrieval/v1/<br/>(SHA-256 verified)"] --> AB["Run BGE search at λ=0<br/>and λ=0.15 (Fit3) over KB v2.1"]
    IN --> LIFE["Run 150 lifecycle fixtures<br/>(expired as_of, missing KB, duplicate policy_key)"]
    AB --> CHECK_R["Compute Recall@1, Recall@3, MRR<br/>and negative false-match rate"]
    LIFE --> CHECK_L["Assert 100% reason code match<br/>(only_expired / no_valid / conflicting)"]
    CHECK_R --> OUT["Print compact NFR-03 tables + optional JSON summary"]
    CHECK_L --> OUT
```

### Data and contracts

No API contract changes. Read-only consumer of [`data/raw/kb/v2.1/approved_kb.v2.1.json`](../../data/raw/kb/v2.1/approved_kb.v2.1.json), [`ai-service/index/bge-small-en-v1.5-main-untuned-v1-kb-v2.1/README.md`](../../ai-service/index/bge-small-en-v1.5-main-untuned-v1-kb-v2.1/README.md), and `fit3-v19` / `v2.0.0-model` release archives (or `/v1/analyses` HTTP contract).

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Checksum mismatch in `retrieval/v1/` or `KB v2.1` | Abort with typed `BenchmarkIntegrityError` / `ChecksumMismatchError` | Unit test with tampered JSONL hash |
| Case deduplication check finds overlap with `intent/v2` clean cases | Reject dataset build before freezing manifest (`DATA-25`) | Dataset validation unit test checking normalized overlap = 0 |
| Unknown `doc_id` referenced in expected labels | Abort dataset loader before running evaluation | Unit test with unknown `POL-*` label |
| Missing `BAAI/bge-small-en-v1.5` in `--offline` mode | Fail cleanly with `BundleLoadError` (no fabricated recall) | Offline unit test with missing cache |

## Alternatives considered

- **Evaluate only using the 41 escalation cases in `interim-v3`.** Rejected: those cases focus on routing guardrails (`FR-05`, `ESC-01`–`ESC-05`) and mostly use injected distributions rather than measuring `Recall@3` across all 14 documents and 700+ diverse retrieval queries.
- **Import `ai-service/app/retrieval/` directly in `eval/`.** Rejected: violates `ARCH-08` and `ADR-0021` (`eval/` may only consume `ai-service` via HTTP contract or release asset specs).

## Testing and evaluation

- Unit tests verifying `Recall@1`, `Recall@3`, `MRR`, negative threshold gating, expired/conflict `as_of` filtering, dataset integrity checksums, zero overlap with `intent/v2`, and ablation deltas (`λ = 0` vs `λ = 0.15`) using fake encoders (`--disable-socket`).
- Run `ruff format --check .`, `ruff check .`, `pyright`, `lint-imports`, and `pytest` cleanly after implementation.

## Observability

Deterministic terminal tables (`Table A: Retrieval Quality & Ablation`, `Table B: Per-Document Recall@3 Breakdown`, `Table C: Lifecycle Validity Checks`) plus optional JSON summary (`--json-out`) consumable by `supportiq-benchmark` Table 3 (`Retrieval quality` row).

## Security and privacy

- Only synthetic e-commerce queries and approved simulated KB text are used (`SEC-01`, `CST-03`).
- Offline evaluator reads only local release archives and git-tracked benchmark files; zero external LLM or telemetry calls.

## Rollout

1. Design reviewed and approved (`2026-12-02`).
2. Author, validate, deduplicate against `intent/v2`, and freeze `data/benchmarks/retrieval/v1/` (marked clearly for team spot-review under `DQ-01` / `DATA-03`).
3. Implement `supportiq-retrieval-eval` + unit tests inside `eval/model-benchmark/`, run `NFR-03` evaluation in WSL2, and inspect per-document failure cases without tuning the test set afterward (`DATA-23`).

## Open questions

None for implementation; `DATA-03` / `DQ-01` independent team spot-review of `data/benchmarks/retrieval/v1/` remains tracked prior to citing NFR-03 pass status as final release evidence.

- **Label provenance & review (`DATA-03`, `DQ-01`):** Are you comfortable freezing the agent-authored 1,000-query benchmark under `data/benchmarks/retrieval/v1/` tagged as `synthetic-dev-only` / `agent-authored pending team spot-review` before running evaluation (and keeping the final set unedited after seeing first `Recall@3` results per `DATA-23`)?
- **Slice distribution:** Should we keep the proposed 1,000-query split (`350 clean + 150 noisy + 200 hard/cross-doc + 150 negative/unanswerable + 150 expired/missing/conflicting lifecycle cases`), or adjust any slice ratio?
- **Execution packaging:** Should this live as a new command inside `eval/model-benchmark/` (reusing its `torch` / `transformers` / `uv.lock` environment, e.g. `supportiq-retrieval-eval`) so no third Python ML virtualenv is created?
