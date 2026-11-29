# Data Collection, Dual Annotation & Sealed Holdout Protocol (M2 · v1.0)

- **Milestone**: M2 (`docs/superpowers/plans/2026-12-01-supportiq-ml-improvement.md`, Stage 2)
- **Schema Reference**: [holdout_annotation_schema.v1.json](holdout_annotation_schema.v1.json)
- **Holdout Creation Status**: **BLOCKED / NOT CREATED** (M2 error analysis and protocol specification are complete; no approved anonymized English ticket corpus and no dual human annotators exist in this workspace yet. Synthetic, curated, or historical suites are never labeled as human-annotated holdout data.)

---

## 1. Current Data Inventory vs Missing Prerequisites

| Prerequisite | Current State in Workspace | Required to Unblock M2 Holdout & M3/M4 |
|---|---|---|
| **Approved anonymized English support tickets** | **Missing** (`bitext` is synthetic template data; `system/v1`, `v2`, `final24`, `ml_oos`, `sealed72` are authored benchmark/regression suites) | PII-scrubbed, approved export of real English customer support tickets covering both drafted AND non-drafted traffic |
| **Staff intent-edit & outcome logs** | **Missing** | Ticket audit trail logging initial ML prediction, staff intent override/edit, final action, queue, and timestamp |
| **Dual human annotators & adjudicator** | **Missing** | Two independent human reviewers labeling blind + adjudicator resolution for disagreements & high-risk cases |
| **Fresh un-viewed `cal` / `dev` / `holdout` splits** | **Missing** for real tickets (historical Bitext/boundary splits already viewed during Fit2/`cal_guard`) | Disjoint conversation-grouped & deduplicated real-ticket splits locked by SHA-256 before M3 config freeze |

---

## 2. Proposed Sampling Protocol for Approved Anonymized English Tickets (Private Outside Git)

To eliminate selection bias from looking only at drafted tickets (all exported ticket datasets remain strictly private outside Git):
1. **Stratified Real-Ticket Draw (Proposed Quotas & Overlapping Stratum Assignment)**:
   - **Precedence rule for overlapping strata**: If an ingested ticket matches multiple sampling criteria, assign one exclusive primary `sampling_stratum` by deterministic precedence **`staff_intent_edit` > `targeted_edge_quota` > `random_drafted` / `random_non_drafted`** (recording secondary traits in `edge_tags`). Track population frame sizes (`N_h`) and sampled sizes (`n_h`) per stratum so inverse-probability weights (`w_h = N_h / n_h`) can be computed.
   - **Stratum A — Staff intent-edited tickets (`staff_intent_edit`, proposed target `25–30%`)**: oversampled tickets where staff changed ML `predicted_intent` or overrode routing (`draft <-> escalate/abstain`), covering known M2 failure neighborhoods (`refund_policy`/`request_refund`/`refund_status`, `return_policy`/`return_product`/`return_product_in_store`/`return_product_online`, `track_order`/`track_delivery`/`delivery_issue`/`order_history`, `payment_issue`/`technical_issue`).
   - **Stratum B — Random drafted tickets (`random_drafted`, proposed target `35%`)**: uniformly sampled from tickets where AI produced a draft (and not in A/D).
   - **Stratum C — Random non-drafted / escalated / abstained / clarified tickets (`random_non_drafted`, proposed target `35–40%`)**: prevents survivorship bias and captures true unsupported, OOD, vague, and authority-escalation traffic.
   - **Interpretation constraint (Critical)**: Targeted oversampled strata (`staff_intent_edit`, `targeted_edge_quota`) **measure performance within those strata only**. Any population-level estimate MUST use known sampling inclusion weights (`w_h`) or a separate uniformly sampled representative split (`random_drafted` + `random_non_drafted` without oversampling).
2. **Mandatory Coverage Quotas & Edge Slices**:
   - **Long tickets (`> 64` DistilBERT wordpiece tokens)**: measure true truncation degradation under `max_length=64` (historical suites inspected in M2 all had `max_tokens <= 30`, masking truncation behavior).
   - **Realistic surface noise**: typos, casual/chat abbreviations, punctuation loss.
   - **Linguistic boundaries**: negation (`NOT in-store`, `not disputing`), multi-intent utterances, delivered-not-received (`delivered` order status with non-receipt claim), explicit human-agent requests, manager/legal/fraud/chargeback authority triggers, off-domain OOD queries, and explicitly uncovered channels (`return_product_in_store`, `prepaid_return_label`, `order_history`).
   - **Separate synthetic policy probes**: any newly authored policy edge-case probes MUST carry `source_kind: "authored_policy_probe"` (never mixed into `source_kind: "real_anonymized_ticket"`).
3. **Pre-Ingestion Privacy Gate**:
   - Export only after automated PII pseudonymization (`[NAME_n]`, `[EMAIL_n]`, `[PHONE_n]`, `[ORDER_ID_n]`, `[TRACKING_ID_n]`, `[ADDRESS_n]`, `[CARD_n]`) PLUS human privacy QA spot-check sets `pii_anonymization_verified=true` (`execution_mode="offline_local_only"`, `raw_text_exported=false` on shared evaluation summaries unless explicitly cleared).

---

## 3. Annotation Schema, Human Review & Dataset Semantic Validation Rules

Every record conforms to [holdout_annotation_schema.v1.json](holdout_annotation_schema.v1.json) and aligns with `pipeline/evaluation/README.md` human-review attestation requirements:
- **Identifiers & Provenance**: `case_id`, `conversation_group_id` (canonical dedup-graph cluster ID assigned in Section 4), `source_kind` (`real_anonymized_ticket` vs `authored_policy_probe`), `sampling_stratum`, `created_at_utc` (if reliable timestamp exists), `text_sha256`, `char_len`, `token_count_distilbert`, `truncated_at_64` (`bool`), `pii_anonymization_verified` (`true`).
- **Gold Taxonomy & Routing Targets**:
  - `gold_intent`: exact label from `STANDARD_INTENTS_46`, OR `"out_of_scope"` / `"multi_intent"` (with `secondary_intents: [...]` for compound messages — never forcing single-label guesswork on true multi-intent tickets!).
  - `expected_action`: canonical routing outcome (`"draft"`, `"clarify"`, `"escalate"`, `"abstain"`, `"manual_fallback"`).
  - `target_queue`, `target_tier`: policy team queue mapping (`INTENT_TO_QUEUE_MAP` when `gold_intent in STANDARD_INTENTS_46`, valid team enum otherwise) and escalation tier (`"standard"` vs `"manager"`).
  - `requires_authority`, `must_not_draft`, `must_escalate`: independent explicit booleans reflecting `intent_policy.v2.json` and `apps/core_backend/safety.py` contracts (never inferred lazily after seeing model output).
  - `kb_eligibility`: `status` (`"answerable"` | `"unanswerable"` | `"not_applicable_escalated"`), `expected_doc_ids` against pinned `approved_kb.v2.json` (`14` active docs) & `as_of` timestamp.
- **Human Review & Adjudication Attestation** (aligned with Plan Stage 2 & `pipeline/evaluation/README.md`):
  - `annotator_1` and `annotator_2`: blind independent records (`reviewer_type: "human"`, `reviewer_id`, `reviewed_at` ISO-8601 with timezone, `intent`, `expected_action`, `target_queue`, `target_tier`, `must_escalate`, `must_not_draft`, `requires_authority`, `attestation.all_factual_claims_reviewed: true`). Never synthesize or backfill reviewer attestations on old records.
  - `adjudication`: mandatory whenever `annotator_1` and `annotator_2` disagree on ANY of `intent`, `expected_action`, `target_queue`, `target_tier`, `must_escalate`, `must_not_draft`, `requires_authority`, OR on 100% of high-risk slices (`must_not_draft=true`, `requires_authority=true`, `sensitive_action_intents`, delivered-not-received, `>64`-token truncated tickets). When `required=true` / `status="adjudicated"`, schema strictly requires `reviewer_type: "human"`, `adjudicator_id`, `reviewed_at` (with TZ), and non-empty `adjudication_reason`.
- **Mandatory Semantic Dataset Validation Checks (beyond JSON Schema)**:
  1. **Reviewer Independence**: `annotator_1.reviewer_id != annotator_2.reviewer_id`; when `adjudication.status == "adjudicated"`, `adjudicator_id` must differ from both `annotator_1.reviewer_id` and `annotator_2.reviewer_id`.
  2. **Disagreement Consistency**: `adjudication.disagreed_fields` must equal the exact sorted set of differing label fields across `["intent", "expected_action", "target_queue", "target_tier", "must_escalate", "must_not_draft", "requires_authority"]`; non-empty disagreements or high-risk slice flags force `adjudication.required == true` and `status == "adjudicated"`.
  3. **Allowed Taxonomy**: `gold_intent`, `annotator_1.intent`, and `annotator_2.intent` must belong to `STANDARD_INTENTS_46 | {"out_of_scope", "multi_intent"}`; all `secondary_intents` items must belong to `STANDARD_INTENTS_46`; `gold_intent in {"out_of_scope", "multi_intent"}` requires `must_not_draft == true` and `expected_action != "draft"`.
  4. **Queue, Tier & Escalation Consistency**: for `gold_intent in STANDARD_INTENTS_46`, `target_queue == INTENT_TO_QUEUE_MAP[gold_intent]`; `must_escalate == true` requires `expected_action == "escalate"` and `must_not_draft == true`; `requires_authority == true` or `(gold_intent in sensitive_action_intents and expected_action in {"escalate", "manual_fallback"})` requires `target_tier == "manager"`; `kb_eligibility.status == "answerable"` requires non-empty `expected_doc_ids` and `must_not_draft == false`. (Validated in CI on harmless synthetic metadata fixtures only via `tests/unit/test_m2_holdout_schema.py`.)

---

## 4. Unified Graph Grouping, Near-Duplicate Exclusion & Split Isolation

All splitting and cross-corpus leak checks share ONE deterministic undirected deduplication graph across candidates and historical corpora (`conversation_group_id` stores the resulting connected-component cluster ID):
1. **Graph Edge Definition**: Connect any two records `(u, v)` if ANY of the following hold:
   - same conversation / ticket thread / customer session ID (`thread_id` / `conversation_id`),
   - identical normalized text hash (`" ".join(re.findall(r"[a-z0-9]+", text.lower()))`),
   - **token Jaccard `>= 0.70`**, OR **character 5-gram cosine / MinHash similarity `>= 0.80`** (evaluated on records with `>= 5` normalized tokens).
2. **Connected-Component Cross-Corpus Exclusion**: Compute connected components over candidate rows **jointly** with ALL historical corpora listed below; if ANY node in a component connects to any historical corpus row, exclude/quarantine the **entire connected component** from `dev`/`cal`/`sealed_holdout` (preventing near-template leakage across components or splits):
   - Bitext `13-11-2026-00` (`44,601` rows), `boundary_*` / `closure_*` train+cal+eval,
   - `data/benchmarks/system/v1/cases.jsonl` (`156`), `v2/acceptance` (`156`), `v2/dev` (`50`), `ml_noise` (`420`), `ml_oos` (`80`), `final_acceptance` (`24`), `final_acceptance_supplement` (`11`),
   - Archived synthetic gates: `sealed_holdout_20261113` (`72`), `fit2_independent_gate_20261113` (`36`), `fresh_holdout_34` (`34`), `unseen_domain_gate_cases` (`36`), `unseen_slice1_*` (`43`), `probe_*` (`123`).
3. **Atomic Component Split & Time Priority**: Assign every surviving connected component atomically to exactly one `split_role` (`calibration`, `dev`, or `sealed_holdout`). When reliable timestamps exist (`timestamp_trusted=true`), reserve the **newest** disjoint components for `sealed_holdout` and partition earlier components across `dev` and `calibration`. Publish `exact_norm=0`, `jaccard_ge_0_70=0`, `char5_ge_0_80=0`, and `shared_component_ids=0` verification checks in the split manifest.

---

## 5. Cryptographic Sealing & Anti-Leakage Governance

1. **Manifest & Hashing**: Publish ONLY metadata + `holdout_manifest.v2.json` (`total_cases`, `slice_counts`, per-intent `support` histogram, `kb_release_sha256`, `policy_sha256`, `dataset_sha256`, IAA kappa & disagreement count, `overlap_checks`), keeping raw ticket files out of Git and inaccessible during M3 tuning.
2. **Blinded Execution Rule (Gatekeeper)**:
   - Freeze `model_version`, candidate `weights_sha256`, `calibration_manifest.json` (`T`, `confidence_thresholds`, `margin_thresholds` keeping `default_margin_threshold` fixed per Plan Stage 3), `approved_kb.v2.json`, and decision criteria **before unsealing `sealed_holdout`**.
   - Single-shot paired evaluation of **Fit2 Release vs 1 Frozen M3 Candidate** (`0` live tuning retries on the sealed holdout; if the M3 candidate fails any safety/utility/latency criterion or loses on paired 95% Wilson/bootstrap CIs, keep Fit2 Release as reference and open a new sealed holdout before any future candidate round).
