# Design: SupportIQ course compliance remediation plan

- **Owner:** FatPandaC8
- **Reviewers:** Course Evaluators, Architecture Lead
- **Status:** Proposed
- **Last reviewed:** 2026-11-25
- **Related:** [Topic 1 Specifications](../CHỦ%20ĐỀ%201.md), [Product Requirements](../product/requirements.md), [ADR-0001](../decisions/0001-system-architecture.md), [ADR-0005](../decisions/0005-intent-independent-retrieval.md), [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0014](../decisions/0014-citations-to-order-context.md), [ADR-0025](../decisions/0025-routing-configuration-of-the-first-release.md), [ADR-0036](../decisions/0036-retrieval-benchmark-v2.1-and-pool-expansion.md)

---

## Overview

This technical design document establishes the engineering specifications to bring the SupportIQ AI Copilot into full compliance with the course requirements in [docs/CHỦ ĐỀ 1.md](../CHỦ%20ĐỀ%201.md) ("Topic 1: AI Customer Support Copilot for E-commerce").

SupportIQ combines non-generative intent classification with semantic retrieval and grounded Large Language Model (LLM) drafting under strict human review. While the core hexagonal architecture, role-based access control, insert-only audit log, and safety boundaries are operational on `main`, five compliance deficits remain:

1. Unexecuted user value comparative study on handling time reduction ([NFR-11](../product/requirements.md#4-functional-requirements)).
2. Historical semantic retrieval recall shortfall (Recall@3 = 0.3824 vs. $\ge 0.80$ target, [NFR-03](../product/requirements.md#4-functional-requirements)).
3. Uncalibrated intent probability distribution and inactive routing threshold $\delta$ ([FR-01](../product/requirements.md#4-functional-requirements), [NFR-01](../product/requirements.md#4-functional-requirements)).
4. Absence of verified dual-grader human evaluation of LLM draft grounding ([NFR-04](../product/requirements.md#4-functional-requirements)).
5. Unrecorded deployment latency, memory, and token cost metrics ([NFR-08](../product/requirements.md#4-functional-requirements), [NFR-10](../product/requirements.md#4-functional-requirements)).

This design resolves these gaps by:

- Reconciling benchmark datasets with active Knowledge Base (KB) v2.1 entities under proposed [ADR-0036](../decisions/0036-retrieval-benchmark-v2.1-and-pool-expansion.md) while preserving intent-independent semantic retrieval ([ADR-0005](../decisions/0005-intent-independent-retrieval.md)).
- Formatting order context facts strictly conforming to [ADR-0014](../decisions/0014-citations-to-order-context.md) and OpenAPI v1.0.0 contracts.
- Fitting temperature scaling on out-of-fold validation logits and re-tuning routing thresholds $(\tau, \delta)$ subject to the active margin constraint $\delta > 2\tau - 1$.
- Establishing an offline dual-grader human evaluation protocol with discrete claim segmentation and Cohen's Kappa agreement ($\kappa \ge 0.70$).
- Executing a 30-case counterbalanced paired user study across two cohorts on the local stack to validate handling time reduction without staging audit log contamination.

---

## Problem statement

### 1. Retrieval candidate crowd-out and mismatched gold benchmarks (NFR-03)

In earlier revisions, the retrieval adapter restricted candidate search to `top_k_docs=3` before applying intent filtering. When the top three vector matches corresponded to general policies, the valid policy document for the user's intent was omitted before intent matching occurred. Furthermore, historical benchmark suite `app_retrieval_gold_v2.json` expected document identifiers formatted as `POL-RET-001:2.0` under simulated tenant "Tiki Trading", whereas active KB v2.1 ingested `POL-RET-001` with version `2.1` under simulated tenant "Demo Shop". This metadata discrepancy caused the drop in Recall@3 to 0.3824.

### 2. Missing order facts and citation false-positives (FR-03, NFR-04)

In earlier prompt assembly in `ai-service`, monetary amounts and date fields were omitted from the prompt fact table because currency string formatting was not implemented. Concurrently, strict sentence-level citation verification rejected entire drafts if conversational greetings ("Hello, thank you for reaching out") lacked KB citations, generating false-positive `uncited_claim` fallbacks.

### 3. Intent calibration inactivity and threshold dead code (FR-01, NFR-01)

DistilBERT was trained to a cross-validation Macro-F1 of 0.9952, but outputs raw, overconfident softmax scores (`calibration: null`). Furthermore, the active routing configuration sets $\tau = 0.70$ and $\delta = 0.10$. Because probabilities sum to 1.0, the margin $p_{(1)} - p_{(2)} \ge 2p_{(1)} - 1$. For any prediction with $p_{(1)} \ge 0.70$, the margin is guaranteed to be $p_{(1)} - p_{(2)} \ge 0.40 \gg 0.10$, rendering threshold $\delta$ completely inactive. If temperature scaling is applied in isolation without re-tuning $\tau$, softened probabilities will trigger `low_confidence` on answerable queries, reducing draft yield.

### 4. Methodological confounding and audit log pollution in user value study (NFR-11)

[NFR-11](../product/requirements.md#4-functional-requirements) mandates evaluating a $\ge 20\%$ handling time reduction across $\ge 30$ requests comparing manual versus assisted workflows. Current assets contain only 12 tasks with null timing data. Running an unpaired comparison (e.g. 15 manual tickets vs 15 different assisted tickets) introduces task-difficulty confounding. Conversely, testing the exact same ticket sequentially causes cognitive carryover bias: staff see the AI draft first, learn the policy answer, and perform the manual task artificially faster. Additionally, PostgreSQL `audit_log` is insert-only; executing trials in staging mixes test records into operational reports.

### 5. Unrecorded deployment telemetry and resource limits (NFR-08, NFR-10)

Documentation in [deploy/README.md](../../deploy/README.md) lists cold start latency, analysis latency, and draft costs as "Not measured yet". Bounded resource limits on free-tier hosting (Modal 2 CPU cores, Google AI Studio 15 RPM limits) require verified latency budgets, worker concurrency bounds, and retry jitter to prevent socket timeouts.

---

## Goals

- **Goal 1 (Retrieval Recall $\ge 0.80$):** Establish versioned benchmark suite `data/benchmarks/app_retrieval_gold_v2.1.json` mapped to KB v2.1. Expand vector candidate search in `in_memory_index.py` across all valid release documents at `as_of`, applying soft additive intent reranking ($\text{score} + \lambda \times P(\text{intent})$) in `evidence.py` to verify Recall@3 $\ge 0.80$ and Hit@3 = 1.0 without hard intent gating.
- **Goal 2 (Order context formatting & grounding guard):** Format all 10 canonical order context fields in `ai-service/app/suggestions/application/release_pipeline.py`. Adopt numeric token consistency checking and conversational framing exemptions in `ai-service/app/suggestions/domain/grounding.py`, emitting valid `OrderContextCitation` objects per [ADR-0014](../decisions/0014-citations-to-order-context.md).
- **Goal 3 (Calibrated probabilities & active thresholds):** Generate out-of-fold validation logits across DistilBERT folds. Fit scalar temperature $T$ (Expected Calibration Error $\le 0.05$). Jointly optimize $(\tau, \delta)$ subject to $\delta > 2\tau - 1$ to ensure $\delta$ actively filters margin uncertainty while maintaining $\ge 80\%$ routing coverage and $\ge 95\%$ selective accuracy.
- **Goal 4 (Dual-grader grounding verification $\ge 90\%$):** Batch generate 45 frozen drafts across all 14 KB v2.1 policy topics. Segment drafts into discrete propositional statements. Execute an independent dual-grader human evaluation with Cohen's Kappa $\ge 0.70$ to verify that $\ge 90\%$ of factual statements are supported by cited sources ([NFR-04](../product/requirements.md#4-functional-requirements)).
- **Goal 5 (30-pair counterbalanced user study):** Create versioned benchmark suite `data/benchmarks/user_study/v1/paired_agent_tasks.json` with 30 scenario templates. Evaluate across two counterbalanced operator cohorts ($N=30$ matched pairs) on the local stack, resetting state before and after using `backend reset --yes`. Quantify time reduction via offline analysis script `eval/scripts/evaluate_user_study.py` ([NFR-11](../product/requirements.md#4-functional-requirements)).
- **Goal 6 (Deployment telemetry & load verification):** Measure warm-state p50/p95 end-to-end latency, RAM usage, and token costs under 5 concurrent sessions against the local Docker stack. Record verified metrics in [deploy/README.md](../../deploy/README.md).

---

## Non-goals

- **Non-Goal 1 (Autonomous chatbot):** Generating and sending automated customer replies without human review is out of scope (violates Guardrail 1 and Course Scope §1.3).
- **Non-Goal 2 (Automated transactions):** Automatic approval of refunds, order cancellations, or payment changes is out of scope (violates Guardrail 1 and [FR-06](../product/requirements.md#4-functional-requirements)).
- **Non-Goal 3 (Model architecture replacement):** Replacing the self-trained DistilBERT classifier with an external LLM is out of scope; the non-generative ML requirement (CST-01) and 0.9952 F1 baseline are preserved.
- **Non-Goal 4 (Real production data):** Ingesting live customer data or connecting to commercial e-commerce production backends is out of scope (violates Guardrail 4 and CST-03).
- **Non-Goal 5 (Remote OTLP exporter in ai-service):** Installing remote HTTP telemetry exporters in `ai-service` is out of scope; it violates the outbound network allowlist ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), `SEC-40`).

---

## Critical user journeys

### CUJ 1: Staff handles ticket with grounded AI draft

- **Given:** Customer submits an answerable inquiry in `/shop` (e.g., return fee inquiry with an active order). `backend` creates a ticket, pseudonymizes personal identifiers, and dispatches suggestion analysis.
- **When:** `ai-service` classifies intent, retrieves matching KB v2.1 policies via pool expansion, formats all 10 order context facts, and invokes Gemini with `grounded-v4` prompt. The grounding guard verifies numerical tokens against cited sources.
- **Then:** Staff opens `/console`, sees predicted intent with calibrated confidence, cited KB excerpts, verified order facts formatted as `OrderContextCitation`, and a draft reply. Staff reviews, performs minimal edits if desired, and sends the reply. The reply is dispatched to the customer, and the staff decision is recorded in the insert-only audit log.

### CUJ 2: Low-confidence or sensitive inquiry escalation

- **Given:** Customer submits an ambiguous message or asks for an exception / refund dispute.
- **When:** Intent classification yields calibrated $p_{(1)} < \tau$ or margin $p_{(1)} - p_{(2)} < \delta$, or detects a sensitive intent (`request_refund`).
- **Then:** `ai-service` emits `recommendation: abstain` with `reason_code: low_confidence` or sets `is_authority_required: true`. In `/console`, staff cannot directly send a refund reply; staff either overrides the intent or submits a reply proposal for manager approval ([FR-06](../product/requirements.md#4-functional-requirements)).

### CUJ 3: Offline grounding batch certification with dual human grading

- **Given:** A frozen dataset of 45 representative support inquiries covering all 14 KB v2.1 policy topics and order fact combinations.
- **When:** An offline batch evaluation CLI invokes the calibrated release pipeline against the Gemini API. The resulting draft completions, prompt hashes, and cited context spans are written to an immutable JSON artifact.
- **Then:** Two human graders independently annotate all pre-segmented factual statements as `grounded` or `ungrounded`. Inter-annotator agreement is computed via Cohen's Kappa ($\kappa \ge 0.70$). Split claims are adjudicated by a third reviewer, verifying that $\ge 90\%$ of factual statements are grounded by sources ([NFR-04](../product/requirements.md#4-functional-requirements)).

### CUJ 4: Counterbalanced user value study trial (manual vs. assisted)

- **Given:** The local test database seeded with 30 tickets from `data/benchmarks/user_study/v1/paired_agent_tasks.json`.
- **When:** Operators in Cohort 1 process Suite A assisted and Suite B manual; operators in Cohort 2 process Suite A manual and Suite B assisted. The backend records interaction timestamps (ticket view, first edit, decision submission) into `decision_records`.
- **Then:** `eval/scripts/evaluate_user_study.py` parses `backend export-decisions` JSONL output, reporting median handling time delta ($\ge 20\%$ reduction in assisted mode) and draft decision breakdown (approve/edit/reject rates), validating [NFR-11](../product/requirements.md#4-functional-requirements).

---

## Proposed architecture

### Architectural data flow and pipeline sequencing

```mermaid
sequenceDiagram
    autonumber
    actor Staff as Staff / Manager
    participant Console as frontend (/console)
    participant Backend as backend (FastAPI + PG)
    participant AI as ai-service (FastAPI + PyTorch)
    participant LLM as Google Gemini API

    Note over Backend,AI: Ticket Created & Pseudonymized in Backend
    par Parallel Analysis and Draft Dispatch
        Backend->>AI: POST /v1/analyses (message, as_of)
        Backend->>AI: POST /v1/drafts (message, as_of, order_context)
    end

    critical AI Analysis Pipeline
        AI->>AI: DistilBERT tokenization & calibrated inference (T)
        AI->>AI: Vector search over all valid docs at as_of (in_memory_index)
        AI->>AI: Additive intent reranking: score + lambda * P(intent) (evidence.py)
        AI-->>Backend: AnalysisResult (intent distribution, documents, routing recommendation)
    end

    critical AI Drafting Pipeline
        AI->>AI: Format 10 order context fields (release_pipeline.py)
        alt In-Scope and High Confidence
            AI->>LLM: Generate draft with grounded-v4 prompt
            LLM-->>AI: Raw draft with [S1], [S2] citations
            AI->>AI: Grounding guard: numeric validation & framing waiver
            AI-->>Backend: DraftResult (grounded segments, OrderContextCitation, KbDocumentCitation)
        else Low Confidence / Out of Scope / Missing Evidence
            AI-->>Backend: DraftResult (abstained with reason_code)
        end
    end

    Staff->>Console: View ticket in /console
    Console->>Backend: GET /v1/tickets/{id}
    Backend-->>Console: Ticket details, suggestion, citations, authority flag
    Staff->>Console: Edit, approve, or escalate reply
    Console->>Backend: POST /v1/tickets/{id}/reply (or reply-proposals)
    Backend->>Backend: Insert audit_log & record decision metrics
```

### Component architecture & module modifications

#### 1. `ai-service` modifications

- **Retrieval candidate evaluation & intent reranking:**
  - *Modules:* `ai-service/app/retrieval/adapters/in_memory_index.py` and `ai-service/app/suggestions/domain/evidence.py`.
  - *Implementation:* In `in_memory_index.py`, ensure `search()` evaluates all chunks temporally valid at `as_of` without early truncation. In `evidence.py`, preserve intent-independent retrieval: evaluate candidates scoring $\ge \text{relevance\_min\_score}$ (0.55), apply additive intent reranking ($\text{score} + \lambda \times P(\text{intent})$) where $\lambda = 0.15$, sort, and return top 3. Do not apply hard intent filtering.
- **Probability calibration & threshold optimization:**
  - *Modules:* `ai-service/app/intent/adapters/model_artifact.py`, `ai-service/app/intent/adapters/distilbert.py`, and `ai-service/app/intent/domain/distribution.py`.
  - *Implementation:* Update `_ArtifactDocument` to accept optional `temperature: float | None = None`. In `distilbert.py`, pass `temperature` into `distribution_from_logits()`. When $T$ is present, scale logits: $P(y = i) = \frac{\exp(z_i / T)}{\sum_j \exp(z_j / T)}$. Store tuned routing configuration in `ai-service/routing/v2/routing.json`.
- **Sentence-level grounding guard & framing waiver:**
  - *Module:* `ai-service/app/suggestions/domain/grounding.py`.
  - *Implementation:* Implement `_sentence_has_unsupported_numbers()` using regex to extract numeric, currency, and date tokens, verifying each against cited chunks or order facts with currency/date normalization. Implement `_is_safe_uncited_sentence()` matching standard conversational greeting and closing phrases to exempt them from citation requirements.
- **Order context fact formatting & citation schema compliance:**
  - *Modules:* `ai-service/app/suggestions/application/release_pipeline.py` and `ai-service/app/drafting/adapters/gemini.py`.
  - *Implementation:* In `release_pipeline.py` (`_order_facts`), format all 10 fields into text fact lines with proper VND/USD currency strings. Map order fact citations strictly to `OrderContextCitation(citation_id="S<idx>", source_type="order_context", field=OrderFieldName(...))` conforming to `contracts/schemas/OrderContextCitation.yaml`.

#### 2. `backend` modifications

- **Suggestion worker concurrency & connection pooling:**
  - *Modules:* `backend/app/suggestions/application/claim_loop.py` and `backend/app/suggestions/adapters/ai_service_client.py`.
  - *Implementation:* Concurrency is governed by `settings.suggestion_workers_per_replica = 5` via `ClaimLoop._has_free_slot()`. Long-lived connection pooling is maintained by process-wide `httpx.AsyncClient` in `Runtime`. Ensure worker loops gracefully handle timeouts without dropping queued tickets.
- **Distributed tracing configuration:**
  - *Modules:* `backend/app/platform/settings.py`, `backend/app/platform/adapters/telemetry.py`, and `backend/app/composition_root/runtime.py`.
  - *Implementation:* Add `otlp_headers: SecretStr | None = None` to `Settings`. Pass headers to `OTLPSpanExporter` in `telemetry.py` when configured. Maintain W3C `traceparent` propagation on outbound `ai-service` HTTP calls.

#### 3. Benchmark & evaluation assets (`data/benchmarks` and `eval`)

- **KB v2.1 aligned retrieval benchmark suite:**
  - *Path:* `data/benchmarks/app_retrieval_gold_v2.1.json` (Create).
  - *Implementation:* Author [ADR-0036](../decisions/0036-retrieval-benchmark-v2.1-and-pool-expansion.md) freezing 46 gold queries mapped to KB v2.1 document keys (`POL-RET-001`, `version: 2.1`) and Demo Shop entities.
- **Intent calibration & threshold tuning script:**
  - *Path:* `eval/scripts/calibrate_intent_model.py` (Create).
  - *Implementation:* Generate validation logits across the 10 folds of DistilBERT training data. Fit temperature $T$ to minimize NLL and ECE. Grid-search $(\tau, \delta)$ subject to $\delta > 2\tau - 1$ maximizing routing coverage subject to selective accuracy $\ge 0.95$. Emit `ai-service/routing/v2/routing.json`.
- **Dual-grader human grounding harness:**
  - *Paths:* `eval/scripts/generate_grounding_drafts.py` and `eval/scripts/evaluate_grounding_claims.py` (Create).
  - *Implementation:* Batch generate 45 frozen drafts against Gemini API across all 14 policy topics. Pre-segment drafts into discrete propositional statements. Provide an annotation CLI computing Cohen's Kappa ($\kappa \ge 0.70$) and percentage of supported claims ($\ge 90\%$).
- **Counterbalanced user study suite & analysis:**
  - *Paths:* `data/benchmarks/user_study/v1/paired_agent_tasks.json` and `eval/scripts/evaluate_user_study.py` (Create).
  - *Implementation:* Define 30 counterbalanced ticket templates. Run crossover study across two staff cohorts on the local Docker stack. Analyze exported decision records to verify median handling time reduction $\ge 20\%$.

---

## Risks and mitigations

| Risk | Impact | Likelihood | Mitigation Strategy |
|---|---|---|---|
| **Inter-annotator agreement shortfall ($\kappa < 0.70$)** | Grounding evaluation fails quality target [NFR-04](../product/requirements.md#4-functional-requirements). | Medium | Pre-segment draft text into discrete propositional units before annotation so claim boundaries are identical. Provide explicit rubric examples for order facts vs KB claims, and use a third senior adjudicator for split decisions. |
| **Operator carryover bias in user value study** | Distorts manual vs assisted handling times, failing [NFR-11](../product/requirements.md#4-functional-requirements). | Medium | Employ a two-cohort crossover design: Cohort 1 completes Suite A assisted and Suite B manual; Cohort 2 completes Suite A manual and Suite B assisted. Each task is evaluated under both conditions with independent operators. |
| **Calibration distribution shift on out-of-scope inputs** | Under-confident predictions on unseen customer queries. | Low | Enforce strict fall-closed routing: if margin $p_{(1)} - p_{(2)} < \delta$ or $p_{(1)} < \tau$, system abstains with `low_confidence` (ESC-01). Queries outside the 12 in-scope intents route directly to manual handling (ESC-02). |
| **Downstream LLM rate limit exhaustion (15 RPM on free tier)** | Suggestion generation times out under 5 concurrent staff sessions. | Medium | Bounded worker pool (5 workers) combined with exponential backoff and jitter on retries (ERR-10). UI fails open to manual ticket response without blocking operator workflows. |
| **Network egress violation during telemetry export** | Security rule `SEC-40` violated, failing release gates. | High | Prohibit external OTLP exporters in `ai-service`. Maintain all metrics collection internally via PostgreSQL event records (`backend export-decisions`) and W3C traceparent propagation. |

---

## Alternatives considered

### Alternative 1: Soft additive reranking vs. hard intent candidate gating

- **Pros of hard gating:** Fast candidate filtering, guarantees retrieved documents share the predicted intent label.
- **Cons of hard gating:** Single point of failure. If intent classification predicts an adjacent intent (e.g. `track_order` vs delivery inquiry), hard gating eliminates all relevant delivery policies, collapsing retrieval recall to zero. Directly breaches [ADR-0005](../decisions/0005-intent-independent-retrieval.md).
- **Trade-off & Decision:** Soft reranking preserves intent-independent vector search over all valid documents, applying an additive boost $\lambda \times P(\text{intent})$ in `evidence.py`. High semantic similarity allows relevant policies to be retrieved even if intent classification is noisy.

### Alternative 2: In-memory analysis caching vs. serialized HTTP pipeline

- **Pros of serialization:** Backend evaluates analysis first and only invokes `/v1/drafts` if routing recommends drafting, theoretically saving LLM calls.
- **Cons of serialization:** Adds analysis latency ($0.5\text{s}-1.5\text{s}$) directly to drafting latency ($3\text{s}-7\text{s}$), risking the 12s p95 SLA ([NFR-08](../product/requirements.md#4-functional-requirements)). Furthermore, passing precomputed evidence to `/v1/drafts` breaks OpenAPI contract v1.0.0.
- **Trade-off & Decision:** Retain parallel dispatch (`POST /v1/analyses` and `POST /v1/drafts`) conforming to contract v1.0.0 and [ADR-0005](../decisions/0005-intent-independent-retrieval.md). `ai-service` evaluates confidence internally within `createDraft` and emits an abstained result if routing thresholds are unmet.

### Alternative 3: Standard local stack isolation vs. dedicated Compose profile

- **Pros of dedicated Compose profile:** Completely independent database container (`supportiq-study-db`).
- **Cons of dedicated Compose profile:** Operational sprawl, port conflicts on development machines, additional CI configuration files to maintain.
- **Trade-off & Decision:** The standard local run stack (`deploy/local/local-run.sh`) already runs in an isolated container on port 5434. The backend CLI command `backend reset --yes` cleanly truncates and reseeds all tables within seconds. Running the 30-case study against the local stack with pre- and post-test resets guarantees audit log isolation without extra infrastructure files.

### Alternative 4: Versioned routing configuration asset vs. in-place artifact mutation

- **Pros of in-place mutation:** Requires no new asset directories.
- **Cons of in-place mutation:** Breaches `_ArtifactDocument` schema validation (fails closed with `release.invalid`), breaks frozen git SHA checksums, and violates data rule [DATA-23](../rules/data-and-ml.md).
- **Trade-off & Decision:** Package a versioned routing configuration asset `ai-service/routing/v2/routing.json` referencing tuned $(\tau, \delta)$ and model temperature $T$, preserving immutable historical release artifacts.

### Alternative 5: Frozen completion corpus vs. live LLM calls during CI gate

- **Pros of live calls:** Evaluates the live Gemini API endpoint on every build.
- **Cons of live calls:** Violates offline gate determinism ([ADR-0021](../decisions/0021-repository-layout-and-ai-ml-migration.md)), incurs API costs, and fails builds during external network blips or rate limits.
- **Trade-off & Decision:** Pre-generate a frozen corpus of 45 completions for dual-grader human evaluation. Automated release gates verify grounding verification logic deterministically using mock providers without live network calls.

---

## Non-functional requirements

### 1. Security and privacy

- **Role-based access control:** All actions remain strictly partitioned across `customer`, `staff`, `manager`, and `admin` roles, enforced at backend endpoints ([FR-08](../product/requirements.md#4-functional-requirements)).
- **Data protection and pseudonymization:** Personal Identifiable Information (PII) including customer names, phone numbers, emails, addresses, and order numbers is pseudonymized before leaving `backend` ([FR-09](../product/requirements.md#4-functional-requirements)). The fail-closed pre-send check ([ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)) aborts outbound requests if unmasked PII residues are detected.
- **Egress control:** External outbound traffic from `ai-service` is restricted strictly to Google Generative Language API via `egress-allow-list.v1.json` ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), `SEC-40`). Remote OTLP telemetry exporters are excluded from `ai-service`.

### 2. Performance, latency and capacity (NFR-08)

- **Latency budget:** Warm-state end-to-end suggestion processing latency targets p50 $\le 4$s and p95 $\le 12$s under 5 concurrent sessions.
- **Timeouts and retry jitter:** LLM calls are bounded by a strict 10s budget with at most 2 retries incorporating exponential backoff and jitter (`ERR-10`). The UI remains fully responsive during AI outages, falling back to manual handling.
- **Resource constraints:** The entire local stack runs within 5 GB of RAM on an 8 GB development machine (CST-07).

### 3. Rollout, rollback and compatibility

- **Atomic release candidates:** Model calibration or routing threshold updates are bundled into a versioned release candidate (`supportiq-release`), leaving active pinned releases untouched until gate certification passes.
- **Rollback:** Rollback on Modal or local runs is performed by updating `pinned-release.txt` to the previous verified release tag (e.g. `release-2026-11-23-01`).
- **Database isolation:** User value study trials run exclusively on the local Docker database instance with pre- and post-test resets via `backend reset --yes`, ensuring staging and production audit logs remain unpolluted by test records.

---

## Open questions

- **Question 1:** For academic grading criteria, does benchmark certification on the local Docker Compose reference stack (`deploy/local/local-run.sh`) satisfy evaluation requirements, or is a live Cloudflare+Render+Modal cloud deployment measurement strictly mandatory? (Local measurement is recommended as the reproducible primary baseline).
- **Question 2:** Should the dual-grader annotation records be stored as versioned repository artifacts in `data/benchmarks/groundedness/v1/annotations.json` or committed as release manifest attachments? (Repository benchmark directory is recommended for audit visibility).

---

## Additional resources

- [Topic 1 Specifications](../CHỦ%20ĐỀ%201.md): Course Specification Authority (Topic 1: AI Customer Support Copilot for E-commerce).
- [Product Requirements](../product/requirements.md): System Requirements, Quality Targets, and Guardrails.
- [ADR-0005: Intent-independent retrieval](../decisions/0005-intent-independent-retrieval.md): Dual Parallel Pipeline & Additive Intent Reranking.
- [ADR-0010: Pseudonymization & egress control](../decisions/0010-pseudonymization-and-egress-control.md): Outbound network boundaries and PII masking.
- [ADR-0014: Citations to order context](../decisions/0014-citations-to-order-context.md): Citations to Simulated Commerce Facts.
- [ADR-0025: Routing configuration](../decisions/0025-routing-configuration-of-the-first-release.md): Routing Thresholds $\tau$ and $\delta$.

---

## Future improvements

- **Adaptive per-intent routing thresholds:** Replace uniform $(\tau, \delta)$ with intent-specific thresholds $(\tau_c, \delta_c)$ based on downstream error asymmetry (stricter thresholds for financial refunds, relaxed for informational FAQs).
- **Hybrid sparse-dense retrieval (RRF):** Implement Reciprocal Rank Fusion merging BM25 lexical token matching with BGE dense embeddings to provide keyword guarantees on complex alphanumeric order inquiries.

---

## Detailed implementation plan

The remediation plan has five dependency-ordered phases:

```mermaid
flowchart TD
    P1["Phase 1: Retrieval Configuration & Benchmark v2.1"] -->|benchmark frozen| P2["Phase 2: Intent Calibration & Routing Optimization"]
    P2 -->|calibrated routing asset| P3["Phase 3: Grounding Verification & Dual-Grader Evaluation"]
    P3 -->|verified grounding pipeline| P4["Phase 4: Counterbalanced User Study"]
    P4 -->|empirical time delta| P5["Phase 5: Telemetry, Load Verification & Documentation"]
```

### Target files to create and modify

#### Phase 1: Retrieval configuration and benchmark v2.1

1. `docs/decisions/0036-retrieval-benchmark-v2.1-and-pool-expansion.md` (Create)

   - *Type:* Architecture Decision Record (Proposed).
   - *Actionable steps:* Document decision to freeze benchmark suite v2.1 mapped to KB v2.1 document keys and specify vector candidate pool evaluation over all temporally valid release documents at `as_of`.

2. `data/benchmarks/app_retrieval_gold_v2.1.json` (Create)

   - *Type:* Evaluation Dataset (JSON).
   - *Actionable steps:* Provide 46 verified gold query-document pairs mapped to active KB v2.1 document keys (`POL-RET-001:2.1`, `POL-DEL-001:2.1`, etc.) and "Demo Shop" entities.

3. `ai-service/app/retrieval/adapters/in_memory_index.py` (Modify)

   - *Type:* Python Adapter.
   - *Actionable steps:* In `InMemoryIndex.search()`, remove premature candidate truncation. Return all document chunks scoring $\ge \text{relevance\_min\_score}$ (0.55) that are temporally valid at `as_of`.

4. `ai-service/app/suggestions/domain/evidence.py` (Modify)

   - *Type:* Python Domain Logic.
   - *Actionable steps:* In `assess_evidence()`, compute soft reranking scores: $\text{score} + \lambda \times P(\text{intent})$ where $\lambda = 0.15$. Sort candidates by reranked score and return top 3. Maintain intent-independence: do not discard candidates that lack the top-1 intent.

5. `eval/scripts/benchmark_retrieval.py` (Create)

   - *Type:* Python Evaluation Script.
   - *Actionable steps:* Load `data/benchmarks/app_retrieval_gold_v2.1.json`, execute retrieval against `ai-service`, assert Recall@3 $\ge 0.80$ and Hit@3 = 1.0, and output a Markdown evaluation report.

#### Phase 2: Intent calibration and routing threshold optimization

1. `eval/scripts/calibrate_intent_model.py` (Create)

   - *Type:* Python Evaluation Script.
   - *Actionable steps:*

     - Load 10-fold cross-validation splits from `data/training/intent/bitext_train.jsonl`.
     - Run DistilBERT inference across out-of-fold validation splits to generate the out-of-fold logit matrix.
     - Optimize temperature $T > 0$ via L-BFGS to minimize negative log-likelihood on validation logits. Assert Expected Calibration Error $ECE \le 0.05$.
     - Perform 2D grid search over $\tau \in [0.50, 0.95]$ and $\delta \in [0.05, 0.40]$ subject to constraint $\delta > 2\tau - 1$ to eliminate dead code. Select $(\tau^*, \delta^*)$ that maximizes routing coverage subject to selective accuracy $\ge 0.95$.
     - Write tuned asset to `ai-service/routing/v2/routing.json`.
2. `ai-service/routing/v2/routing.json` (Create)

   - *Type:* JSON Routing Asset.
   - *Actionable steps:* Store schema containing `version: "2.0"`, `tau: <tau_star>`, `delta: <delta_star>`, and `temperature: <T_star>`.

3. `ai-service/app/intent/adapters/model_artifact.py` (Modify)

   - *Type:* Pydantic Schema.
   - *Actionable steps:* Update `_ArtifactDocument` to accept optional `temperature: float | None = None` while maintaining backward compatibility with legacy release artifacts.

4. `ai-service/app/intent/domain/distribution.py` (Modify)

   - *Type:* Python Domain Logic.
   - *Actionable steps:* Update `distribution_from_logits(logits: list[float], temperature: float | None = None)` to compute softmax over scaled logits $z_i / T$ when $T$ is provided.

5. `ai-service/app/intent/adapters/distilbert.py` (Modify)

- *Type:* Python Adapter.
- *Actionable steps:* Forward configured `temperature` from `ModelArtifact` into `distribution_from_logits()`.

1. `ai-service/tests/unit/intent/test_calibration_math.py` (Create)

- *Type:* Unit Test Suite.
- *Actionable steps:* Test domain mathematical invariants: temperature-scaled probabilities sum to 1.0, preserve argmax ranking order, and soften confidence when $T > 1.0$.

#### Phase 3: Sentence-level grounding verification and dual-grader evaluation

1. `ai-service/app/suggestions/domain/grounding.py` (Modify)

- *Type:* Python Domain Logic.
- *Actionable steps:*
  - Implement `_sentence_has_unsupported_numbers(sentence: str, evidence_texts: list[str]) -> bool`: extract numbers, currency values (VND/USD), and dates via regex. Verify every extracted token exists in cited sources or order facts after string normalization.
  - Implement `_is_safe_uncited_sentence(sentence: str) -> bool`: check sentence against an allowlist of conversational greeting/closing templates (e.g. "Hello", "Thank you for contacting us", "Have a great day") to exempt non-factual framing from citation requirements.

1. `ai-service/app/suggestions/application/release_pipeline.py` (Modify)

- *Type:* Python Application Service.
- *Actionable steps:*
  - In `_order_facts()`, format all 10 canonical fields into structured fact strings with normalized currency values (e.g. `order_total: "150,000 VND"`).
  - Emit `OrderContextCitation(citation_id="S<idx>", source_type="order_context", field=OrderFieldName(...))` conforming to `contracts/schemas/OrderContextCitation.yaml`. Do not emit `document_id`.

1. `eval/scripts/generate_grounding_drafts.py` (Create)

- *Type:* Python Evaluation CLI.
- *Actionable steps:* Batch generate 45 frozen draft completions against the Gemini API across all 14 policy topics. Parse completions into discrete propositional sentences. Save outputs and prompt hashes to `data/benchmarks/groundedness/v1/frozen_drafts.json`.

1. `eval/scripts/evaluate_grounding_claims.py` (Create)

- *Type:* Python Evaluation CLI.
- *Actionable steps:* Ingest independent annotations from Grader 1 and Grader 2. Calculate Cohen's Kappa ($\kappa \ge 0.70$). Ingest third-grader adjudications for discrepancies and output certified grounded claim percentage ($\ge 90\%$).

#### Phase 4: Counterbalanced user value study (NFR-11)

1. `data/benchmarks/user_study/v1/paired_agent_tasks.json` (Create)

- *Type:* Benchmark Dataset (JSON).
- *Actionable steps:* Author 30 realistic customer support scenarios covering order tracking, return requests, refund inquiries, and escalation cases. Group into Suite A (15 tasks) and Suite B (15 tasks).

1. `eval/scripts/seed_study_tickets.py` (Create)

- *Type:* Python Setup CLI.
- *Actionable steps:* Seed the 30 scenario tickets into the local database with pre-assigned test suite tags.

1. `eval/scripts/evaluate_user_study.py` (Create)

- *Type:* Python Analysis Script.
- *Actionable steps:* Parse raw JSONL output from `backend export-decisions`. Compute median handling time in manual mode vs. assisted mode across all 30 paired scenarios. Calculate percentage time reduction and assert $\ge 20\%$ reduction ([NFR-11](../product/requirements.md#4-functional-requirements)).

#### Phase 5: Telemetry, load verification and documentation

1. `backend/app/platform/settings.py` (Modify)

- *Type:* Pydantic Settings.
- *Actionable steps:* Add `otlp_headers: SecretStr | None = None` to `Settings`.

1. `backend/app/platform/adapters/telemetry.py` (Modify)

- *Type:* Python Telemetry Adapter.
- *Actionable steps:* In `create_otlp_span_exporter()`, pass `headers` from settings to `OTLPSpanExporter` when configured.

1. `eval/scripts/load_test_concurrency.py` (Create)

- *Type:* Python Load Test Harness.
- *Actionable steps:* Execute 5 concurrent staff sessions sending suggestion requests against local backend. Measure p50 and p95 latency and record memory usage.

1. `deploy/README.md` (Modify)

- *Type:* Markdown Documentation.
- *Actionable steps:* Update the Measurements table with measured warm-state p50/p95 suggestion latency, RAM usage from `docker stats`, and average token cost per draft.

---

## Verification plan

### 1. Compilation and type checking

- Run `pnpm run check` in `contracts/` to validate OpenAPI specifications, custom lint rules, and example schemas.
- Run `pnpm run check` in `frontend/` to validate TypeScript compiler checks (`tsc --noEmit`), ESLint, and boundaries.
- Run `uv run pyright` in `backend/` and `ai-service/` to enforce strict type compliance across Python services.

### 2. Unit and contract test execution

- Run `uv run pytest tests/unit` in `ai-service/` to verify in-memory retrieval, calibration math invariants, and numerical grounding validation.
- Run `uv run pytest tests/unit` in `backend/` to verify order context extraction, report domain calculations, and pseudonymization pre-send checks.
- Run `pnpm run check:mock` in `contracts/` to verify Prism mock contract compliance for sign-in, service tokens, and API endpoints.

### 3. Empirical quality gate verification

- **Retrieval recall (NFR-03):** Run `python eval/scripts/benchmark_retrieval.py` asserting Recall@3 $\ge 0.80$ and Hit@3 = 1.0 on `data/benchmarks/app_retrieval_gold_v2.1.json`.
- **Probability calibration (NFR-01):** Run `python eval/scripts/calibrate_intent_model.py` asserting validation Expected Calibration Error $\le 0.05$ and $\delta > 2\tau - 1$.
- **Grounding verification (NFR-04):** Run `python eval/scripts/evaluate_grounding_claims.py` verifying dual-grader Cohen's Kappa $\ge 0.70$ and grounded statement ratio $\ge 90\%$.
- **User value study (NFR-11):** Reset local database using `backend reset --yes`. Run `python eval/scripts/seed_study_tickets.py`. Execute the 30-case study with human operators. Export raw records via `backend export-decisions --start-at ... --end-at ... --output export.jsonl`. Run `python eval/scripts/evaluate_user_study.py --input export.jsonl` asserting median assisted handling time is $\ge 20\%$ faster than manual handling time across 30 paired requests.
- **Concurrency & latency (NFR-08):** Run `python eval/scripts/load_test_concurrency.py`. Verify p95 end-to-end latency $\le 12.0$s and RAM consumption $\le 5$ GB.
