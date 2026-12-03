# Design: Product order context, `Retry draft`, and staff recovery on low-confidence tickets

- **Status:** Approved
- **Owner:** team
- **Reviewers:** backend engineer, ai-service engineer, frontend engineer, contracts gatekeeper (approved on 2026-12-03)
- **Last reviewed:** 2026-12-03
- **Related:** [Requirements](../product/requirements.md) (FR-01 to FR-06, FR-09, NFR-04 to NFR-09, NFR-11, ESC-01 to ESC-05), [ADR-0005](../decisions/0005-intent-independent-retrieval.md), [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0014](../decisions/0014-citations-to-order-context.md), [ADR-0040](../decisions/0040-shop-demo-cart-ordering-and-mock-orders-schema.md), [ADR-0041](../decisions/0041-product-order-context-and-money-grounding.md) (Accepted), [ADR-0042](../decisions/0042-authority-reevaluation-on-intent-override.md) (Accepted), [contract rules](../rules/contracts.md#contract-first-process), [security rules](../rules/security-and-privacy.md), [UI rules](../rules/ui.md#console-interaction)

## Summary

This design covers three coordinated improvements requested after live stack testing on simulated orders while keeping every [FR-04, FR-06, and FR-09](../product/requirements.md#4-functional-requirements) guardrail intact. First, under [ADR-0041](../decisions/0041-product-order-context-and-money-grounding.md), `backend` sends non-identifying product line summaries (`OrderContext.items`) and `ai-service` formats both item prices and order/shipping/refund `Money` amounts using an ISO 4217 minor-unit mapping so Gemini can answer product-specific and shipping-cost questions with verifiable citations (no customer PII or IDs leave `backend`). Second, `/console` gains a **Retry draft** action (`retry_draft`) allowing staff or managers to regenerate a fresh draft when a ready draft already exists, without misrecording an intent override. Third, `/console` unlocks the manual reply editor during `low_confidence` (`choose_intent`) so staff can reply manually without waiting for an intent choice, and under [ADR-0042](../decisions/0042-authority-reevaluation-on-intent-override.md), an explicit `intent_override` re-evaluates `tickets.is_authority_required` on completion so benign questions falsely flagged by low-probability model spillover can be unblocked after staff confirmation.

## Goals and non-goals

### Goals

- Enable `ai-service` drafts to accurately state ordered product names, categories, quantities, unit prices, and order/shipping/refund amounts backed by [ADR-0014](../decisions/0014-citations-to-order-context.md) `order_context` citations.
- Preserve zero customer PII and zero internal ID leakage (`FR-09`, `NFR-06`, `SEC-04`).
- Allow staff and managers to trigger **Retry draft** on any `open` `assisted` ticket whose current suggestion has a `draft_ready` outcome, preserving any existing `intent_override`.
- Allow staff and managers to compose and send manual `no_ai_draft` replies (or submit proposals when authority is required) directly from the `low_confidence` (`choose_intent`) screen (`UI-42` update).
- Allow a completed `intent_override` suggestion to re-evaluate `tickets.is_authority_required` safely under `FR-06` and `TEST-26`.

### Non-goals

- Removing or bypassing `FR-06` (`is_authority_required` / `manager` approval) or `ESC-03` ([ADR-0012](../decisions/0012-roles-v1.md)).
- Sending customer profile data (`display_name`, `email`, `phone`, `shipping_address`, `recipient_*`), `order_id`, or `product_id` to `ai-service` or Gemini (`SEC-04`, `SEC-05`).
- Expanding the 12 in-scope intents of [requirements §3.2](../product/requirements.md#32-in-scope-intents) (note `product_information` stays out of scope under `ESC-02` unless changed separately).
- Regenerating drafts on `closed`, `awaiting_approval`, or `escalated` tickets, or on `abstained` / `escalation_recommended` outcomes without choosing an intent.

## Background

- `OrderContext` currently holds ten order-level fields and omits `order_lines` ([`OrderContext.yaml`](../../contracts/schemas/OrderContext.yaml), [`build_order_context`](../../backend/app/suggestions/domain/requests.py)), while `ai-service` drops `Money` values (`order_total`, `shipping_cost`, `refund_amount`) in [`_order_facts`](../../ai-service/app/suggestions/application/release_pipeline.py) because no currency exponent table exists ([`ai-service` README](../../ai-service/README.md)).
- `createSuggestion` (`POST /v1/console/tickets/{ticket_id}/suggestions`) only allows a body without `intent_override` when `retry_suggestion` is active after `ai_service_unavailable` or `llm_unavailable` ([`backend` contract](../../contracts/backend.openapi.yaml), [`Suggestion.can_retry`](../../backend/app/suggestions/domain/suggestions.py)).
- In `frontend`, [`NoDraftPanel`](../../frontend/src/features/console/components/no-draft-panel.tsx) omits `WritingTools` when `outcome.kind === "choose_intent"`, and [`findSuggestionBlock`](../../frontend/src/features/console/model/reply-block.ts) disables sending with `"Choose an intent to get a draft."`, even though `backend` already accepts `basis: "no_ai_draft"` whenever no draft is ready ([contracts v1](../design/contracts-v1.md#backend-contract-backendopenapiyaml)).
- In `backend`, `tickets.is_authority_required` is sticky ([contracts v1](../design/contracts-v1.md#authority-rule-fr-06), [backend ticket workflow](../design/backend-ticket-workflow.md#authority)), reinforced by a PostgreSQL trigger ([backend foundation](../design/backend-foundation.md#database-roles-and-privileges)).

## Design

### Components and responsibilities

| Component | Changes |
|---|---|
| `contracts/` | Bump `ai-service.openapi.yaml` (`1.2.0`) and `backend.openapi.yaml` (`1.7.0`); extend [`OrderContext.yaml`](../../contracts/schemas/OrderContext.yaml) (`items`), [`OrderContextField.yaml`](../../contracts/schemas/OrderContextField.yaml) (`order_items`), `TicketAction` (`retry_draft`), `SuggestionTrigger` (`retry_draft`), `CreateSuggestionRequest` (`is_draft_retry`), `AuditEventType` (`ticket.authority_changed` in internal audit docs), examples, and `CHANGELOG.md` (`CON-01`). |

| Component | Change summary |
|---|---|
| `ai-service/` | Validate and ingest `OrderContext.items`; add ISO 4217 minor-unit exponent mapping for `Money` formatting (`shipping_cost`, `order_total`, `refund_amount`, `unit_price`); emit `order_items` and money `OrderFact`s in `_order_facts`; update `grounding.py` matching for `order_items` and formatted amounts; author prompt version `grounded-v5` instructing Gemini how to cite product lines and amounts; pack and gate a new release manifest (`DATA-56`, `DATA-57`). |
| `backend/` | Regenerate Pydantic models from contracts; enrich `OrderContext` in `build_order_context` / `CommerceGateway` with non-identifying catalog categories + `OrderLine` items (`product_name`, `category`, `quantity`, `unit_price`); populate `CitationView.value` for `order_items`; implement `retry_draft` in `Suggestion.can_retry_draft` / `TicketAction` / `plan_requested_suggestion` / `CreateSuggestion`; update `JobRunner` authority update rule per [ADR-0042](../decisions/0042-authority-reevaluation-on-intent-override.md) with new DB migration replacing the unconditional sticky trigger and adding `retry_draft` trigger enum + `ticket.authority_changed` audit event. |
| `frontend/` | Regenerate/update API contract types; add `retry_draft` to `TicketAction` and render a **Retry draft** action button in `DraftReplyPanel` / `DraftPanelHeader` (or secondary action next to `Edit draft` / `Reject draft`) showing `outdatedDraft` while regenerating (`UI-22`); render `WritingTools` in `NoDraftPanel` for `choose_intent` and remove the client-side `isIntentChoiceNeeded` send block; add `order_items` to [`order-citation.ts`](../../frontend/src/features/console/model/order-citation.ts). |

### Flow

#### Flow 1: Order item enrichment and money grounding (`ADR-0041`)

```mermaid
sequenceDiagram
    participant CL as backend job runner
    participant CG as CommerceGateway
    participant AI as ai-service /v1/drafts
    participant LLM as Gemini
    CL->>CG: Load Order + Catalog categories (no PII sent onward)
    CG-->>CL: OrderLines (product_name, category, quantity, unit_price) + Money amounts
    CL->>CL: build_order_context (strip product_id, order_id, customer PII)
    CL->>AI: POST /v1/drafts (pseudonymized message + OrderContext with items)
    AI->>AI: Format OrderFacts (order_items, formatted shipping_cost/order_total/refund_amount)
    AI->>LLM: Prompt with policy_sources + order_facts
    alt LLM returns grounded draft citing [S_n]
        LLM-->>AI: answer + citations
        AI->>AI: check_draft verifies item product_name and money values
        AI-->>CL: 200 DraftReady (OrderContextCitation field=order_items/shipping_cost/...)
    else Grounding mismatch or unsupported currency or LLM error
        AI-->>CL: 200 NoDraft (grounding_failed or llm_unavailable)
    end
```

#### Flow 2: `Retry draft` (`retry_draft`)

```mermaid
sequenceDiagram
    actor Staff as Staff or manager
    participant FE as frontend
    participant BE as backend
    participant CL as backend claim loop
    Staff->>FE: Click Retry draft on a ready draft (open, assisted)
    FE->>BE: POST /suggestions {is_draft_retry: true} with Idempotency-Key
    alt Allowed (open, assisted, not pending, current has draft_ready)
        BE->>BE: Supersede current suggestion; preserve current.intent_override; trigger=retry_draft
        BE-->>FE: 202 pending SuggestionView
        FE->>FE: Keep old draft as outdatedDraft while SSE/poll waits
        CL->>CL: Call /v1/drafts (and /v1/analyses unless intent_override != null)
        CL-->>FE: SuggestionProgressEvent -> reload workspace with new draft
    else Suggestion pending or no ready draft or not open
        BE-->>FE: 409 suggestion-pending / invalid-ticket-state or 422 invalid-request
        FE->>BE: Reload workspace to resync allowed_actions
    end
```

#### Flow 3: Manual reply under `choose_intent` and authority re-evaluation (`ADR-0042`)

```mermaid
sequenceDiagram
    actor Staff
    participant FE as frontend
    participant BE as backend
    Staff->>FE: Open low_confidence ticket (choose_intent)
    alt Staff types manual reply immediately
        Staff->>FE: Type body and click Send reply (or Submit for approval if is_authority_required)
        FE->>BE: POST /replies or /reply-proposals (basis: no_ai_draft)
        BE-->>FE: 201 (closed or awaiting_approval; 403 authority-required if staff & authority active)
    else Staff clicks Use this intent (non-sensitive intent_override)
        FE->>BE: POST /suggestions {intent_override}
        BE-->>FE: 202 pending (is_authority_required still true while pending)
        Note over BE: ai-service evaluates override + sensitive_terms in message
        alt Completed with requires_authority = false
            BE->>BE: Update is_authority_required = false + record ticket.authority_changed audit
            BE-->>FE: SSE/reload unlocks Send reply for staff
        else Completed with requires_authority = true or ai_service_unavailable
            BE-->>FE: Keep is_authority_required = true (fail closed)
        end
    end
```

### Data and contracts

1. **`ai-service.openapi.yaml` (`1.1.0`, `CON-19` additive):**
   - [`OrderContext.yaml`](../../contracts/schemas/OrderContext.yaml): add optional `items`:
     - type `array`, `minItems: 1`, `maxItems: 50` (omit property when absent/empty, consistent with `CON-08`).
     - Item schema `OrderContextItem` (`additionalProperties: false`, required: `product_name`, `quantity`, optional: `category`, `unit_price`):
       - `product_name`: string (`minLength: 1`, `maxLength: 200`), data class: Confidential (when associated with a customer order).
       - `category`: string (`minLength: 1`, `maxLength: 100`), data class: Public.
       - `quantity`: integer (`minimum: 1`, `maximum: 99`), data class: Confidential.
       - `unit_price`: `$ref: './Money.yaml'`, data class: Confidential.
   - [`OrderContextField.yaml`](../../contracts/schemas/OrderContextField.yaml): add enum member `order_items`.
2. **`backend.openapi.yaml` (`1.7.0`, `CON-19` additive):**
   - Re-exports updated `OrderContext` and `OrderContextField` (`order_items`).
   - `OrderContextCitationView.value` already uses `oneOf: [string, Money]`; for `field: "order_items"`, `backend` emits a formatted summary string of the sent `items` (e.g., `"Mini Rechargeable Desktop Fan x 1 (210,000 VND); Anker Power Bank x 2 (890,000 VND)"`).
   - `TicketAction`: add `retry_draft`. Computed in `allowed_actions` exactly when `ticket.status == "open"`, `ticket.handling_mode == "assisted"`, no part is `pending`, and `suggestion.ready_draft is not None` (`staff` and `manager`).
   - `SuggestionTrigger`: add `retry_draft`.
   - `CreateSuggestionRequest`: add optional `is_draft_retry: boolean` (`default: false`, `additionalProperties: false`, following `CON-18` boolean prefixing).
     - Validation rule: setting both `intent_override` and `is_draft_retry: true` returns `422 invalid-request`.
     - Calling `{}` (neither field set) remains failure-recovery `retry` (`allowed_actions` requires `retry_suggestion`; returns `422 invalid-request` otherwise).
     - Calling `{ "is_draft_retry": true }` requires `retry_draft` in `allowed_actions`; returns `409 suggestion-pending` if a part is `pending`, `409 invalid-ticket-state` if not `open` or `manual`, and `422 invalid-request` if no ready draft exists.
   - Update `createSuggestion` and `TicketWorkspace.is_authority_required` descriptions per [ADR-0042](../decisions/0042-authority-reevaluation-on-intent-override.md).
3. **Database schema (`backend` migration):**
   - Extend `suggestions.trigger` check constraint / enum (whichever PostgreSQL type enforces `SuggestionTrigger`) with `retry_draft`.
   - Replace the existing unconditional `true -> false` trigger on `tickets.is_authority_required` ([backend foundation design](../design/backend-foundation.md#database-roles-and-privileges)) so `true -> false` is permitted only on `open` tickets whose `current_suggestion_id` points to a `suggestions` row with `trigger = 'intent_override'` having a completed non-pending result (`ready` / `draft_ready` / `abstained` / `escalation_recommended`) that did not carry `requires_authority`.
   - Update `ConsoleReport.end_to_end_latency` query comment/invariant verification: first non-cancelled suggestion of the ticket still drives `end_to_end_latency`, while `retry_draft` suggestions are counted in `ai_outcomes` and `llm_cost_micro_usd` like `retry` and `intent_override`.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| `CreateSuggestionRequest` carries both `intent_override` and `is_draft_retry: true` | Return `422 invalid-request`; no suggestion started | Contract example test & backend integration test |
| `is_draft_retry: true` called when a part is `pending` | Return `409 suggestion-pending` | Backend unit & integration tests |
| `is_draft_retry: true` called when no ready draft exists (`abstained`, `ai_unavailable`, etc.) | Return `422 invalid-request` | Backend unit & integration tests |
| Repeated `is_draft_retry: true` with same `Idempotency-Key` | Return original `202` without starting a duplicate job (`ERR-15`) | Backend integration test |
| Staff sends reply on `open` ticket while `intent_override` is `pending` (after initial `is_authority_required = true`) | Return `403 authority-required` (`TEST-26`) | Backend guardrail test (`TEST-26`) |
| Non-sensitive `intent_override` fails with `ai_service_unavailable` or `pseudonymization_failed` | Preserve `tickets.is_authority_required = true` (fail closed) | Backend integration test |
| Non-sensitive `intent_override` on message containing a `sensitive_terms` phrase | `ai-service` returns `requires_authority`; `is_authority_required` stays `true`; staff receives `403 authority-required` (`TEST-26`) | End-to-end & guardrail tests |
| Draft cites `order_items` or `shipping_cost` with wrong product name or wrong amount | `ai-service` rejects draft with `grounding_failed` (`ADR-0014`, `TEST-26`) | `ai-service` unit grounding tests |
| `OrderContext` currency missing from ISO 4217 table | Omit that monetary `OrderFact` safely rather than mis-scaling cents/whole units | `ai-service` unit test |
| Manual reply sent in `choose_intent` contains placeholder (`[ORDER_ID_1]`, `[EMAIL]`, etc.) | `frontend` disables send (`UI-43`); `backend` returns `422 invalid-request` (`SEC-38`) | Backend & frontend tests |

## Alternatives considered

1. **Reuse `intent_override = current.known_intent` for "Retry draft" instead of adding `retry_draft`:** simpler contract, but corrupts audit and evaluation metrics (`intent.overridden` events and `StaffIntent` overrides recorded even when staff neither confirmed nor changed the intent) and masks whether the model vs staff set the final intent in `export-decisions`. Rejected.
2. **Keep `choose_intent` manual reply blocked in `frontend`:** forces staff to guess an intent even when they intend to reject AI assistance and type manually; rejected because `backend` already supports `no_ai_draft` and `is_authority_required` is already computed from the initial analysis.
3. **Add `Product.description` and internal `product_id` to `OrderContext.items`:** excluded `product_id` (forbidden identifier under `SEC-04`) and omitted `description` initially to keep prompt tokens tight and avoid uncurated text confusing KB policy grounding (`FR-03`). Revisit in Open questions if questions frequently ask technical specs beyond `product_name` and `category`.

## Testing and evaluation

- **Contracts (`contracts/`):** `pnpm run check` and `pnpm run check:mock` with new examples for `createDraft` (citing `order_items` and `shipping_cost`), `createSuggestion` (`retry-draft.json`, invalid dual-field `422`), and `getConsoleTicket` (`retry_draft` in `allowed_actions`).
- **`ai-service/`:** unit tests for ISO 4217 money formatting (`VND`, `USD`, unknown currency), `order_items` `OrderFact` generation and grounding checks (exact product name match, wrong product name -> `grounding_failed`, amount mismatch -> `grounding_failed`), plus full offline evaluation suite (`eval/release` + `eval/model-benchmark`) on the new release manifest verifying `NFR-03`, `NFR-04`, `NFR-06` (0% PII leakage), and `NFR-08` latency/token cost.
- **`backend/`:** unit and PostgreSQL 17 integration tests for `build_order_context` PII stripping (`TEST-26`), `CitationView` rendering for `order_items`, `retry_draft` state transitions and idempotency, PostgreSQL trigger enforcement on `tickets.is_authority_required`, `ticket.authority_changed` audit entries, and full `TEST-26` guardrail suite.
- **`frontend/`:** Vitest unit and story tests for `DraftReplyPanel` (`Retry draft` button visibility/pending `outdatedDraft` state), `NoDraftPanel` (`choose_intent` with editor + intent chooser), `order-citation.ts` (`order_items`), and Playwright E2E scenarios covering `Retry draft`, `choose_intent` manual reply, and `intent_override` clearing noisy `Authority required`.
- **UI docs update when approved:** update [UI-16](../rules/ui.md#console-interaction) (placement of `Retry draft`), [UI-42](../rules/ui.md#console-interaction) (manual editor availability under `low_confidence`), and [console UI design](../design/console-ui.md) action counts (`NFR-11`).

## Observability

- **Audit log (`SEC-39`):** record `ticket.authority_changed` with `{suggestion_id, previous_value, new_value, trigger, intent_override}` (Internal fields only, zero message/reply text); keep existing `suggestion.part_completed` and `intent.overridden` semantics (`retry_draft` does not emit `intent.overridden`).
- **Events & telemetry (`LOG-29`):** record `trigger` attribute (`retry_draft`) on suggestion creation metrics; never log `items` (`product_name`, `unit_price`) or order context values (`Confidential`).
- **Reports (`FR-10`):** track `retry_draft` LLM calls naturally under `llm_cost_micro_usd` and `ai_outcomes`, while preserving `end_to_end_latency` over each ticket's first non-cancelled suggestion.

## Security and privacy

- **Data classes (`SEC-01`, `SEC-03`):** `OrderContext.items` is Confidential when linked to an order (`product_name`, `quantity`, `unit_price`) and Public for `category`; customer profile fields (`display_name`, `email`, `phone`, `shipping_address`, `recipient_*`), `order_id`, and `product_id` are never included (`SEC-04`, `SEC-05`, [ADR-0041](../decisions/0041-product-order-context-and-money-grounding.md)).
- **Role enforcement (`SEC-16`, `SEC-18`):** `backend` remains the sole authority enforcement point. Re-evaluating `is_authority_required` never overrides `sensitive_terms` or sensitive `intent_override` choices, and never opens a `pending` race window (`TEST-26`).

## Rollout

Follow the strict component and contract order (`CON-01`):

1. Review and approve [ADR-0041](../decisions/0041-product-order-context-and-money-grounding.md), [ADR-0042](../decisions/0042-authority-reevaluation-on-intent-override.md), and this design doc.
2. Contract PR (`contracts/`): update `ai-service.openapi.yaml`, `backend.openapi.yaml`, schemas, examples, and `CHANGELOG.md`; verify `pnpm run check` and `pnpm run check:mock`.
3. `ai-service` + release PR: implement `items`, currency formatting, grounding updates, and new prompt version; run offline evaluation gate (`DATA-57`) and publish a new release archive (`ADR-0030`) with `pinned-release.txt` updated.
4. `backend` PR: regenerate models, apply PostgreSQL migration, implement `build_order_context` enrichment, `retry_draft`, and `ADR-0042` authority re-evaluation + audit log; pass `ruff`, `pyright`, `lint-imports`, and full `pytest`.
5. `frontend` PR: regenerate client types, implement `Retry draft` button/state, `choose_intent` manual `WritingTools`, and `order_items` citation formatter; update UI rules/design doc and mockups; pass `pnpm run check` and `pnpm test`.

## Open questions

- **Placement of `Retry draft` button (settled 2026-12-03):** `Retry draft` sits alongside `Edit draft` and `Reject draft` in the `DraftReplyPanel` action bar (`DraftModeActions`), using `RotateCcw` and keeping `outdatedDraft` visible while the regenerated suggestion runs (`UI-22`).
- **Product description in `OrderContext.items` (settled 2026-12-03):** start with `product_name`, optional `category`, `quantity`, and optional `unit_price`; omit `Product.description` to keep prompt token budgets compact (`NFR-08`).
- **Prompt and scope of `product_information` (settled 2026-12-03):** keep the 12 in-scope intents of [requirements §3.2](../product/requirements.md#32-in-scope-intents) (`product_information` stays out of scope under `ESC-02`, handled via `track_order` or the unlocked manual `WritingTools` composer); keep `grounded-v4` prompt compatibility on `release-2026-12-01-01` while optionally refining prompts in a later release archive (`DATA-56`).
