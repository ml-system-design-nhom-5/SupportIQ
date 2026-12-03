# ADR-0040: Authority re-evaluation on explicit `intent_override`

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Team (approved on 2026-12-03)
- **Related:** [Requirements](../product/requirements.md) (FR-01, FR-04, FR-05, FR-06, NFR-05, ESC-01, ESC-02, ESC-03), [ADR-0005](0005-intent-independent-retrieval.md), [ADR-0012](0012-roles-v1.md), [ADR-0025](0025-routing-configuration-of-the-first-release.md), [contracts v1 design](../design/contracts-v1.md#authority-rule-fr-06), [backend ticket workflow design](../design/backend-ticket-workflow.md#authority), [backend foundation design](../design/backend-foundation.md#database-roles-and-privileges), [testing rules](../rules/testing.md#guardrail-tests), [design doc](../design/product-context-retry-draft-and-staff-recovery.md)

## Context

- Under [FR-06](../product/requirements.md#4-functional-requirements) and [ESC-03](../product/requirements.md#41-escalation-and-fallback-rules), tickets involving refund decisions, transaction disputes, policy exceptions, legal claims, or suspected fraud require a `manager` to decide and send the reply (`is_authority_required = true`).
- `ai-service` sets `requires_authority` deterministically from two signals ([ADR-0005](0005-intent-independent-retrieval.md), [ADR-0025](0025-routing-configuration-of-the-first-release.md)):
  1. when no `intent_override` is present, any sensitive intent (`cancel_order`, `request_refund`, `return_product`, `payment_issue`) reaching at least `sensitive_intent_min_probability` (0.10) anywhere in the predicted distribution; or when `intent_override` is present, whether the chosen intent itself is a sensitive intent;
  2. any term from the 53-term `sensitive_terms` list appearing in the pseudonymized message.
- Currently, [contracts v1](../design/contracts-v1.md#authority-rule-fr-06), [backend ticket workflow](../design/backend-ticket-workflow.md#authority), and a PostgreSQL trigger ([backend foundation](../design/backend-foundation.md#database-roles-and-privileges)) make `tickets.is_authority_required` strictly sticky: once set to `true`, no intent override can clear it.
- In live testing on a benign non-sensitive inquiry (`TCK-1002`: `"what is name of this order?"`), the uncalibrated model predicted `track_order` (26%, low confidence) and `cancel_order` (11%, above 0.10). That noisy 11% probability locked `is_authority_required = true` permanently, blocking Tier 1 `staff` from sending a reply even after confirming the non-sensitive intent (`track_order` or `product_information`).
- Removing `FR-06` / `is_authority_required` completely would violate [FR-06](../product/requirements.md#4-functional-requirements), [SEC-18](../rules/security-and-privacy.md#authentication-and-authorization), [ADR-0012](0012-roles-v1.md), and [TEST-26](../rules/testing.md#guardrail-tests).

## Decision drivers

1. **Safety and human oversight (`FR-06`, `NFR-05`):** genuinely sensitive requests (sensitive chosen intents and any message containing a `sensitive_terms` phrase) MUST still require `manager` approval, and `staff` MUST be rejected (`403 authority-required`) whenever authority is active or uncertain.
2. **Traceability:** every change to `tickets.is_authority_required` must be auditable (`NFR-09`, `SEC-39`).
3. **Human control and low friction (`FR-01`, `NFR-11`):** when staff explicitly confirm or correct a low-confidence misclassification to a non-sensitive intent and no sensitive term exists in the message, Tier 1 `staff` should not stay blocked by stale initial model probability spillover.
4. **Fail-closed behavior (`ERR-11`, `TEST-26`):** technical failures or pending suggestions must never clear an active authority requirement.

## Considered options

1. Keep `tickets.is_authority_required` permanently sticky for the lifetime of the ticket.
2. Re-evaluate `tickets.is_authority_required` strictly on the completion of a current `INTENT_OVERRIDE` suggestion, preserving fail-closed behavior while pending or failed and preserving `sensitive_terms` and sensitive `intent_override` protection.
3. Remove `is_authority_required` enforcement for `staff` across all tickets (rejected: directly conflicts with `FR-06`, `ESC-03`, `NFR-05`, `SEC-18`, [ADR-0012](0012-roles-v1.md), and `TEST-26`).

## Decision

We will adopt option 2. Once accepted, this ADR replaces the sticky-only passages noted below while keeping [FR-06](../product/requirements.md#4-functional-requirements), [SEC-18](../rules/security-and-privacy.md#authentication-and-authorization), and [TEST-26](../rules/testing.md#guardrail-tests) intact:

```mermaid
sequenceDiagram
    actor Staff
    participant BE as backend
    participant DB as PostgreSQL
    participant AI as ai-service
    Staff->>BE: POST /suggestions with non-sensitive intent_override
    BE->>DB: Insert pending suggestion (trigger = intent_override); keep is_authority_required unchanged
    Note over BE,DB: While pending, sendReply by staff still returns 403 authority-required (TEST-26)
    BE->>AI: POST /v1/drafts with intent_override
    alt Valid 200 response with analysis/routing verdict
        Note over AI: requires_authority = (override in sensitive_intents) or holds_sensitive_term(message)
        BE->>DB: Store result; update is_authority_required = completion.is_authority_required; append audit event if changed
    else ai_service_unavailable or pseudonymization_failed (no routing verdict)
        BE->>DB: Store unavailable result; keep existing is_authority_required (fail closed)
    end
```

1. **Non-override triggers remain monotonic.** When storing completed results for `ticket_created`, `kb_version_changed`, `retry`, or `retry_draft`, `tickets.is_authority_required` only transitions `false -> true` (`existing OR completion.is_authority_required`).
2. **`intent_override` sets the ticket flag to the new authoritative verdict on completion.** When a current suggestion with `trigger = intent_override` stores a valid routing result (`analysis` ready or `draft` outcome carrying an embedded analysis, excluding `ai_service_unavailable` and `pseudonymization_failed`) on an `open` ticket, `backend` sets `tickets.is_authority_required` to `completion.is_authority_required`:
   - `ai-service` already evaluates `requires_authority` against both the overridden intent (`override in sensitive_intents`) and all `sensitive_terms` in the customer message ([routing_rules.py](../../ai-service/app/suggestions/domain/routing_rules.py)), so any message with legal, fraud, dispute, policy-exception, or refund-decision terms stays `is_authority_required = true` regardless of the override.
   - Because `createSuggestion` returns `is_authority_required` unchanged while the override suggestion is `pending`, any `sendReply` by `staff` during `pending` still fails immediately with `403 authority-required` (`TEST-26`).
   - If the `intent_override` suggestion ends in `ai_service_unavailable` or `pseudonymization_failed` without a routing verdict, `tickets.is_authority_required` stays unchanged (fail closed).
3. **Database trigger update (`backend` migration).** Replace the PostgreSQL trigger rejecting any `true -> false` transition on `tickets.is_authority_required` ([backend foundation design](../design/backend-foundation.md#database-roles-and-privileges)) with an application-guarded check allowing `true -> false` only when `current_suggestion_id` references a current `intent_override` suggestion whose stored completed analysis/draft part has `requires_authority = false` (or enforced atomically in the ticket-update trigger against `suggestions` / `suggestion_parts`), while still blocking clearing on non-`open` tickets (`awaiting_approval`, `escalated`, `closed`).
4. **Auditability (`SEC-39`).** Whenever a completed `intent_override` suggestion changes `tickets.is_authority_required` (either `false -> true` or `true -> false`), `backend` appends a `ticket.authority_changed` entry in the same transaction recording `suggestion_id`, `previous_value`, `new_value`, and `intent_override`.
5. **Preserved rule boundaries.**
   - Out-of-scope intents such as `product_information` still abstain (`OUT_OF_SCOPE_INTENT`, `ESC-02`) per [requirements §3.2](../product/requirements.md#32-in-scope-intents).
   - Allowing manual writing under `choose_intent` ([console UI design](../design/console-ui.md)) is safe under `FR-06` because `tickets.is_authority_required` was already computed on the initial analysis and stays `true` unless cleared by a completed non-sensitive `intent_override`.

### Passages of existing documents replaced when accepted

- [contracts v1 design, Authority rule](../design/contracts-v1.md#authority-rule-fr-06): replaces *"The property is never cleared in v1. Correcting the intent or re-running the suggestion cannot remove it."* with rule 2 above.
- [backend ticket workflow design, Authority](../design/backend-ticket-workflow.md#authority): replaces *"The flag is never cleared."* with rules 1 and 2 above.
- [backend foundation design, Database roles and privileges](../design/backend-foundation.md#database-roles-and-privileges): replaces the unconditional trigger forbidding `true -> false` on `tickets.is_authority_required` with rule 3 above.

## Consequences

### Positive

- False positives caused by noisy secondary sensitive intent probabilities (such as 11% `cancel_order` on a product name question) can be recovered legitimately when staff confirm a non-sensitive intent, without sacrificing `FR-06` safety.
- Sensitive phrases in messages and sensitive chosen intents continue to enforce manager approval automatically (`SEC-18`, `TEST-26`).
- Every change to `is_authority_required` stays traceable in `audit_log_entries`.

### Negative

- Requires a PostgreSQL schema migration replacing the existing unconditional `is_authority_required` trigger, plus updates to `backend` contract descriptions (`createSuggestion`, `getConsoleTicket`), tests, and [TEST-26](../rules/testing.md#guardrail-tests) notes if phrasing assumed permanent stickiness.
- If a staff member overrides a noisy refund ticket that contains no sensitive terms (a rare phrasing edge case) to a non-sensitive intent, `is_authority_required` clears; this relies on `ASM-04` (staff judgment) and sensitive-term coverage, and is fully logged via `ticket.authority_changed` + `intent.overridden`.

### Follow-ups

- Create and approve the [design doc](../design/product-context-retry-draft-and-staff-recovery.md).
- Update [backend contract](../../contracts/backend.openapi.yaml) descriptions for `createSuggestion` and `is_authority_required`, implement the migration and domain/store tests, and re-verify all `TEST-26` guardrail tests.

## Pros and cons of the options

### Option 1: Keep `is_authority_required` permanently sticky

- Good, because the database trigger and authority check stay trivial and never clear a true positive.
- Bad, because low-confidence, uncalibrated model noise (such as 11% `cancel_order` on `"what is name of this order?"`) permanently blocks Tier 1 staff even after confirming the true non-sensitive intent.

### Option 2: Re-evaluate `is_authority_required` on completed `intent_override`

- Good, because it removes false locks on harmless tickets after staff intent correction while preserving `sensitive_terms` protection, fail-closed `pending`/error behavior, and full `FR-06` enforcement.
- Bad, because it requires a carefully guarded PostgreSQL trigger/migration and transactional audit tracking.

### Option 3: Remove `FR-06` authority enforcement for `staff`

- Good, because staff could send any reply immediately.
- Bad, because it violates mandatory product guardrails (`FR-06`, `ESC-03`, `NFR-05`, `SEC-18`, `ADR-0012`, `TEST-26`) and cannot be implemented without changing course/team requirements.

## Validation

- Guardrail tests (`TEST-26`):
  - Confirm `staff` still receives `403 authority-required` when `is_authority_required = true`, including while an `intent_override` suggestion is `pending`, after a sensitive `intent_override`, and when a message matches any `sensitive_terms` phrase even after a non-sensitive `intent_override`.
  - Confirm `staff` succeeds with `sendReply` only after a non-sensitive `intent_override` without sensitive terms completes with `requires_authority = false` and clears `tickets.is_authority_required`, recording `ticket.authority_changed`.
  - Confirm failed (`ai_service_unavailable`) `intent_override` calls preserve `is_authority_required = true`.
- Trigger tests against PostgreSQL 17 verifying direct `UPDATE tickets SET is_authority_required = false` outside a completed `intent_override` (or on a non-`open` ticket) is rejected by the database trigger.
- Revisit if `ticket.authority_changed` audit reviews show staff overriding sensitive requests to non-sensitive intents to bypass manager review.
