# Retrieval benchmark v1: authoring record

- **Author:** independent AI agent session (`retrieval-eval-nfr03` implementation)
- **Date:** 2026-12-02
- **Provenance status:** `agent-authored synthetic benchmark pending team spot-review` (`DATA-03`, `DQ-01`)
- **Design reference:** [docs/design/retrieval-eval-nfr03.md](../../../docs/design/retrieval-eval-nfr03.md)

## Purpose

Measures `NFR-03` retrieval quality (`Recall@3 >= 0.80`) and source validity/conflict detection (`100%` abstention on `expired`, `missing`, and `conflicting` documents) against [`data/raw/kb/v2.1/approved_kb.v2.1.json`](../../../data/raw/kb/v2.1/approved_kb.v2.1.json) and isolated lifecycle fixtures.

## Sources read

1. `data/raw/kb/v2.1/approved_kb.v2.1.json` (14 approved policy documents `POL-RET-001` through `POL-PAY-004`, effective `2026-01-01T00:00:00Z` to `2026-12-31T23:59:59Z`)
2. `data/benchmarks/intent/v2/cases.jsonl` and `ml_oos.jsonl` (exclusively to verify zero normalized text overlap under `DATA-25`)
3. `docs/product/requirements.md` and `docs/design/intent-label-definitions.md` (to construct authentic unanswerable non-KB queries)

No Bitext `response` column or test-set tuning outputs were consulted (`DATA-01`, `DATA-23`).

## Dataset composition (1,000 cases)

| File | Slice | Count | Gold labels |
|---|---|---:|---|
| `cases.jsonl` | `answerable_clean` | 350 | 25 paraphrased queries per document across all 14 `POL-*` docs |
| `cases.jsonl` | `answerable_noisy` | 150 | 10–11 noisy queries per document (typos, SMS shorthands, `[ORDER_ID_1]`/`[AMOUNT_1]` placeholders) |
| `cases.jsonl` | `answerable_hard_or_cross_doc` | 200 | 160 fine-grained disambiguations (including 20 `POL-ORD-003` out-of-scope-intent queries per `ADR-0005`) + 40 two-doc cross-policy queries |
| `cases.jsonl` | `negative_unanswerable` | 150 | Off-domain, vague, and non-KB e-commerce requests (`expected_doc_ids: []`) |
| `lifecycle_cases.jsonl` | `lifecycle_faults` | 150 | 50 `expired` (`as_of` in 2027), 50 `missing` (`kb_empty`, `kb_shipping_only`, pre-effective `2025`), 50 `conflicting` (overlapping active `policy_key` fixtures) |
| **Total** | | **1,000** | |

## Deduplication & freeze protocol

- Every query has a unique `id` (`ret-0001`..`ret-1000`) and unique normalized text.
- Normalized text overlap with `data/benchmarks/intent/v2/` is enforced at `0` (`DATA-25`).
- Run `uv run supportiq-retrieval-eval --freeze-manifest` in `eval/model-benchmark/` once before committing to record exact SHA-256 digests in `manifest.json` (`DATA-08`, `DATA-09`). Never edit cases or thresholds after inspecting benchmark metrics (`DATA-23`).

## Known limits

- Queries were authored by an AI agent against KB v2.1 definitions rather than sampled from production traffic (`CST-03`, `DATA-03`). Independent team spot-review is required before treating `NFR-03` benchmark pass status as final release sign-off (`DQ-01`).
