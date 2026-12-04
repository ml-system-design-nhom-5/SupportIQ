# SupportIQ overview

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-12-03

The whole system on one page, for new members and for presentations. Each point is a short summary that links to its source, and the source wins when they differ ([documentation handbook](README.md#single-source-of-truth)).

## What SupportIQ does

SupportIQ is an AI copilot for e-commerce customer support staff. The AI only suggests: staff check every draft and decide what is sent ([requirements, 1. Product](product/requirements.md#1-product)).

- It classifies each customer message into one of 46 intents with a model the team trains, and shows a confidence and the top three candidates. [FR-01](product/requirements.md#4-functional-requirements) asks for a calibrated confidence; the intent model that `ai-service` serves reports uncalibrated softmax scores ([ai-service README, Known limits](../ai-service/README.md#known-limits)). It drafts for 11 of the 12 in-scope intents; a `human_agent` request gets no draft ([requirements, 3.2](product/requirements.md#32-in-scope-intents)).
- It retrieves the KB document versions in effect at `as_of` and drafts a reply. Policy claims cite a KB document version, and facts about the order cite a field of the order context ([FR-02, FR-03](product/requirements.md#4-functional-requirements); [ADR-0005](decisions/0005-intent-independent-retrieval.md); [ADR-0014](decisions/0014-citations-to-order-context.md)).
- Without enough evidence, or for a sensitive request, it abstains or recommends escalation with a reason code ([FR-05](product/requirements.md#4-functional-requirements), [ESC-01 to ESC-05](product/requirements.md#41-escalation-and-fallback-rules)).
- It replaces personal data with pseudonyms before any text leaves `backend` ([FR-09](product/requirements.md#4-functional-requirements), [ADR-0010](decisions/0010-pseudonymization-and-egress-control.md)).
- It records every staff decision and the versions behind each suggestion in an insert-only audit log, and computes reports for managers ([FR-07, FR-10](product/requirements.md#4-functional-requirements), [NFR-09](product/requirements.md#5-quality-requirements)).
- Four roles use it: `customer` in `/shop`, `staff` and `manager` in `/console`, and `admin` in `/admin` ([ADR-0012](decisions/0012-roles-v1.md)). The shop has a read-only catalog and no checkout ([ADR-0013](decisions/0013-shop-demo-with-read-only-catalog.md)).

## Parts of the system

Three components talk only through two versioned contracts ([ADR-0001](decisions/0001-system-architecture.md)). `ml/` and `eval/` are not on the serving path ([ARCH-08](rules/architecture.md#component-boundaries)).

| Part | Does | Never does |
|---|---|---|
| [`frontend`](../frontend/README.md) | The shop for customers, the console for staff and managers, and the admin area. It calls only `backend` and shows only the actions that `backend` allows ([contracts v1 design, Components](design/contracts-v1.md#components-and-responsibilities)) | Business logic, AI logic, or permission checks ([ADR-0001, Responsibilities](decisions/0001-system-architecture.md#responsibilities)) |
| [`backend`](../backend/README.md) | The ticket lifecycle, the suggestion job queue, pseudonymization, roles and the authority rule, the only path that sends a reply, the audit log, reports, and the simulated commerce data ([ADR-0001, Responsibilities](decisions/0001-system-architecture.md#responsibilities), [ADR-0011](decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue)) | Classify intents, choose documents, or write drafts |
| [`ai-service`](../ai-service/README.md) | Intent classification, retrieval and reranking of KB document versions, the routing recommendation, and drafts with citations, on pseudonymized text. It serves one release manifest at a time and calls only the LLM provider hosts on the egress allow-list ([ADR-0005](decisions/0005-intent-independent-retrieval.md), [DATA-56](rules/data-and-ml.md#models-and-artifacts), [ADR-0010, Egress control](decisions/0010-pseudonymization-and-egress-control.md#egress-control)) | Send anything to a customer, perform a transaction, or read the data of `backend` |
| [`contracts/`](../contracts/README.md) | The `backend` contract and the `ai-service` contract, with their examples, changelog, and mocks. A change at a component boundary starts here ([contract rules](rules/contracts.md#contract-first-process)) | — |
| [`ml/`](../ml/README.md) | The run records of the intent model that `ai-service` serves, in `ml/runs/` ([DATA-30](rules/data-and-ml.md#experiments-and-reproducibility)) | Serve requests (ARCH-08) |
| [`eval/`](../eval/README.md) | The release command of `ai-service`, the records of the offline evaluation gate, the published release manifests, and the pinned file that names the release in use ([ADR-0021, Release and the offline evaluation gate](decisions/0021-repository-layout-and-ai-ml-migration.md#release-and-the-offline-evaluation-gate), [ADR-0030](decisions/0030-release-archives-and-the-modal-function-of-ai-service.md)) | Serve requests (ARCH-08), or reach `ai-service` through its internals |

## Main flow

A ticket leads to a suggestion, the suggestion to a staff decision, and the decision to a reply. Dashed arrows are failure paths. Each one ends in manual handling, and none changes the ticket state ([contracts v1 design, Ticket lifecycle](design/contracts-v1.md#ticket-lifecycle)).

```mermaid
flowchart TD
    CUS(["Customer in /shop"]) -->|"creates a ticket about an order"| TKT["backend: ticket, open"]
    TKT -->|"handling mode manual: no suggestion"| MAN["Manual handling:<br/>staff work without AI output"]
    TKT -->|"handling mode assisted:<br/>suggestion job queued"| PSE{"backend: pseudonymization<br/>and pre-send check"}
    PSE -.->|"fails: pseudonymization_failed,<br/>nothing leaves backend"| MAN
    PSE -->|"pseudonymized text<br/>and order context"| AIS["ai-service: analysis and draft"]
    AIS -.->|"unreachable, timeout, error, or invalid<br/>response: ai_service_unavailable"| MAN
    AIS -.->|"LLM fails or runs out of time:<br/>llm_unavailable, no draft"| MAN
    MAN -->|"staff open the ticket or ask for a retry:<br/>new suggestion, never after pseudonymization_failed"| PSE
    AIS -->|"draft with citations, or abstain<br/>or escalate with reason codes"| SUG["Suggestion in /console,<br/>pseudonyms restored"]
    SUG -->|"low confidence: staff confirm or<br/>correct the intent, new suggestion"| PSE
    SUG -->|"intent, citations, warnings, draft"| DEC{"Staff decision"}
    MAN -->|"ticket and order, no AI output"| DEC
    DEC -->|"authority not required:<br/>staff send the reply"| REP["Reply"]
    DEC -->|"reply proposal or escalation,<br/>always when authority is required"| MGR["Manager"]
    MGR -->|"sends, as proposed or edited"| REP
    REP -->|"visible in /shop; decision<br/>and audit log recorded"| SEEN(["Customer reads the reply"])
```

1. The customer submits a request about one of their orders. `backend` creates the ticket and returns at once: the customer never waits for the AI. In the handling mode `assisted`, `backend` creates a suggestion and queues its suggestion job. In the handling mode `manual`, it creates none ([contracts v1 design, Ticket creation and staff handling](design/contracts-v1.md#ticket-creation-and-staff-handling)).
2. A worker claims the job and pseudonymizes the message first, for every suggestion, a retry or an intent override included ([SEC-36](rules/security-and-privacy.md#pseudonymization)). The pre-send check stops the text when a value of the pseudonym map or a known value is left outside a placeholder, or a residue of a value is left beside one. On any failure, both parts of the suggestion become `unavailable` with `pseudonymization_failed`, `ai-service` is not called, and no retry follows ([ADR-0010, Failure handling](decisions/0010-pseudonymization-and-egress-control.md#failure-handling), [ADR-0029](decisions/0029-rule-based-detectors-and-a-pre-send-check.md), [contracts v1 design, Suggestion lifecycle](design/contracts-v1.md#suggestion-lifecycle)).
3. `backend` requests the analysis and the draft in parallel. `ai-service` retrieves by message content, keeps only the KB document versions in effect at `as_of`, reranks them with the intent distribution, and routes conservatively. Only a draftable request whose draft passes the grounding check gets a draft ([ADR-0005, Decision](decisions/0005-intent-independent-retrieval.md#decision)). Before the LLM call, `ai-service` masks any personal-data pattern still present ([ADR-0010, Overview](decisions/0010-pseudonymization-and-egress-control.md#overview)).
4. When `ai-service` is unreachable, times out, returns an error, or returns a response that does not match the contract, the part becomes `unavailable` with `ai_service_unavailable`. When the LLM fails or runs out of time, the draft is `llm_unavailable`. In both cases staff handle the ticket manually, and opening the ticket or asking for a retry runs a new suggestion ([ESC-05](product/requirements.md#41-escalation-and-fallback-rules), [contracts v1 design, Retry after an AI failure](design/contracts-v1.md#retry-after-an-ai-failure)).
5. Staff see the intent with its confidence, the citations, the warnings, and the draft, with pseudonyms restored. On low confidence there is no draft until staff confirm or correct the intent with an intent override ([ESC-01](product/requirements.md#41-escalation-and-fallback-rules), [contracts v1 design, Intent confirmation and correction](design/contracts-v1.md#intent-confirmation-and-correction)).
6. Staff send a reply, submit a reply proposal, or escalate. Staff must acknowledge every warning before sending a reply based on the draft. `backend` derives the staff decision on the draft (approve, edit, or reject) from the reply that is sent, and records escalate for an escalation ([contracts v1 design, `backend` contract](design/contracts-v1.md#backend-contract-backendopenapiyaml), [ADR-0006](decisions/0006-staff-feedback-and-reason-codes.md)).
7. Refund decisions, transaction disputes, policy exceptions, legal claims, and suspected fraud make a ticket authority required, and then only a manager sends its reply ([contracts v1 design, Authority rule](design/contracts-v1.md#authority-rule-fr-06), [Manager handling](design/contracts-v1.md#manager-handling)).
8. The customer sees only replies that staff or a manager sent. Every staff decision and reply goes into the audit log ([contracts v1 design, Audit log](design/contracts-v1.md#audit-log)).

## Guardrails

These come from the requirements and rank above every other rule ([engineering rules, Precedence](rules/README.md#precedence)).

1. **The AI only suggests.** No code path sends a reply without a staff action, and nothing approves a refund, changes an order, or performs a transaction. A manager decides refunds, disputes, and policy exceptions ([FR-04, FR-06](product/requirements.md#4-functional-requirements), [NFR-05](product/requirements.md#5-quality-requirements)).
2. **No firm answer without evidence.** Drafts cite KB document versions for policy and order context fields for facts about the order. Without enough evidence, the AI abstains or recommends escalation with a reason code, and never guesses ([FR-03, FR-05](product/requirements.md#4-functional-requirements)).
3. **The Bitext `response` column is never policy.** It is not KB content and not an example ([ASM-03](product/requirements.md#assumptions), [DATA-01](rules/data-and-ml.md#sources-and-acceptable-use)).
4. **Simulated data, and personal data stays in `backend`.** Simulated data is handled as if it were real. Text is pseudonymized before it leaves `backend`, and nothing is sent when pseudonymization fails ([CST-03](product/requirements.md#constraints), [SEC-02](rules/security-and-privacy.md#data-classification), [FR-09](product/requirements.md#4-functional-requirements), [ADR-0010](decisions/0010-pseudonymization-and-egress-control.md)).
5. **No metric at the cost of a guardrail.** Test sets are never edited after their results are seen, and test data never reaches training, tuning, or prompts ([requirements, 5. Quality requirements](product/requirements.md#5-quality-requirements), [DATA-23](rules/data-and-ml.md#splits-and-evaluation-protocol), [DATA-25](rules/data-and-ml.md#leakage)).
6. **Out of scope.** An autonomous chatbot, transactions, a complete sales, payment, or delivery system, integration with a real e-commerce system, and real data ([requirements, Out of scope](product/requirements.md#out-of-scope)).

## Read more

| Need | Go to |
|---|---|
| Scope, requirements, and quality targets | [Requirements](product/requirements.md) |
| The meaning of a term | [Glossary](glossary.md) |
| Why the system is shaped this way | [Architecture decisions](decisions/README.md) |
| The architecture, its components, and the key design decisions with their trade-offs | [System architecture and design](architecture/system-architecture.md) |
| The ticket and suggestion lifecycles, and both contracts | [Contracts v1 design](design/contracts-v1.md), [contracts/README.md](../contracts/README.md) |
| How `ai-service` classifies, retrieves, and routes | [ADR-0005](decisions/0005-intent-independent-retrieval.md), [ai-service/README.md](../ai-service/README.md) |
| Pseudonymization and the egress allow-list | [ADR-0010](decisions/0010-pseudonymization-and-egress-control.md), [ADR-0029](decisions/0029-rule-based-detectors-and-a-pre-send-check.md) |
| Releases and the offline evaluation gate | [eval/README.md](../eval/README.md), [release command README](../eval/release/README.md) |
| Where the demo runs | [ADR-0016](decisions/0016-hosting-on-free-tiers.md), [ADR-0018](decisions/0018-hosting-of-ai-service-on-modal.md), [deploy README](../deploy/README.md) |
| How to run the whole system on your machine | [Local run](guides/local-run.md) |
| How we write code and documents | [Engineering rules](rules/README.md), [documentation handbook](README.md) |
