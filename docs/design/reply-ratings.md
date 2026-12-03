# Design: Star ratings of support replies

- **Status:** Draft
- **Owner:** frontend engineer
- **Reviewers:** backend engineer, contracts gatekeeper, project lead
- **Last reviewed:** 2026-12-02
- **Related:** [ADR-0041](../decisions/0041-star-ratings-of-support-replies.md) (Proposed), [ADR-0013](../decisions/0013-shop-demo-with-read-only-catalog.md), [ADR-0012](../decisions/0012-roles-v1.md), [requirements](../product/requirements.md) (FR-07, FR-10, NFR-09), [shop UI design](shop-ui.md#support-for-this-order), [console UI design](console-ui.md#reports), [backend ticket workflow design](backend-ticket-workflow.md#reports), [contracts v1 design](contracts-v1.md)

## Summary

After staff send a reply, the customer can rate it with 1 to 5 stars on the order page. Each ticket gets at most one rating, it never changes, and it has no text. Managers see the count, the average, and the count per star value for a period on the Reports page. This design defines the contract change, the table, the checks, and the screens. It follows [ADR-0041](../decisions/0041-star-ratings-of-support-replies.md), which is Proposed; nothing is built before both are approved.

## Goals and non-goals

### Goals

- A customer rates the reply of their own ticket in two steps: choose the stars, then Send rating.
- `backend` keeps each rating once and refuses every rating that the rules below do not allow.
- Managers read the ratings of a period as aggregates on the Reports page.

### Non-goals

- Changing a rating, a comment, or ratings of products (ADR-0013, ADR-0041).
- Showing a rating on a ticket in the console. Staff see no rating.
- Using ratings for the AI: they never reach `ai-service`, training, tuning, prompts, or the decision-record export.

## Background

- A ticket holds one customer message and at most one reply. The table `replies` has a unique `ticket_id`, so a ticket is replied to once ([backend ticket workflow design](backend-ticket-workflow.md#tables)).
- `ShopTicketView` shows the reply once staff sent it, with `customer_status` `replied` ([contract](../../contracts/backend.openapi.yaml)).
- `getConsoleReport` computes every figure from `backend` records on request, for a period [`start_at`, `end_at`) ([backend ticket workflow design](backend-ticket-workflow.md#reports)).

## Design

### Components and responsibilities

| Component | Change |
|---|---|
| `contracts/` | `backend` contract 1.6.0: the operation `createShopTicketRating`, the field `rating` in `ShopTicketView`, and the field `reply_ratings` in `ConsoleReport` |
| `backend`, feature `tickets` | The table `reply_ratings`, the operation, and its checks |
| `backend`, feature `reports` | The aggregates of `reply_ratings` in the period |
| `frontend`, design system | `StarRating`: five stars to choose, and the read-only stars of a sent rating, with stories |
| `frontend`, feature `shop` | The rating under the reply on the order page |
| `frontend`, feature `console` | The section Reply ratings on the Reports page |

### Flow

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend
    participant BE as backend
    Customer->>FE: Open the order page of a replied ticket
    FE->>BE: listShopTickets (rating absent)
    FE-->>Customer: Reply, then "How helpful was this reply?" with five stars
    Customer->>FE: Choose 4 stars, then Send rating
    FE->>BE: createShopTicketRating {stars: 4}, Idempotency-Key
    BE->>BE: Check role, owner, replied, not yet rated, 1 to 5
    BE-->>FE: 201 ShopTicketView with rating
    FE-->>Customer: "You rated this reply 4 out of 5."
```

### Screens

**Order page, under each reply** ([shop UI design](shop-ui.md#support-for-this-order)):

- While the ticket is `replied` and has no rating: the question "How helpful was this reply?", five stars as a radio group named by the question, with the accessible names "1 star" to "5 stars", and Send rating, disabled until a star is chosen. The help line says "You can rate each reply once." The stars follow the radio group pattern: Tab reaches the group, the arrow keys move the choice ([UI-30](../rules/ui.md#accessibility)). Each star has a visible label of its number at phone width and on hover, so the meaning does not rely on the icon alone.
- While sending: Send rating shows that it is busy and keeps the focus.
- After a success: the stars become read-only, with the text "You rated this reply 4 out of 5.", and the focus moves to that text. The page shows the sent rating at once, without waiting for the tickets to load again.
- After a failure: the choice stays, and a message says the rating was not sent. Send rating sends the same choice again with the same `Idempotency-Key`. A `409`, such as when another tab rated the ticket, loads the tickets again and shows the sent rating.
- While the ticket is `received`: no rating.

**Reports page** ([console UI design](console-ui.md#reports)): a new section Reply ratings, after Speed, with the rows Ratings; Average; 5 stars; 4 stars; 3 stars; 2 stars; 1 star. The unit is ratings, and the average shows the two decimals that `backend` rounded, without rounding them again, such as "4.25 out of 5" or "4 out of 5". The average is "No ratings" when the count is 0. Every row shows "No target".

### Data and contracts

`backend` contract 1.6.0. Every change is compatible ([CON-19](../rules/contracts.md#evolution)): a new operation, a new optional field in a response, and a new field in the report.

- **`POST /v1/shop/tickets/{ticket_id}/rating`**, `createShopTicketRating`. Role `customer`. Header `Idempotency-Key` ([ADR-0004](../decisions/0004-api-conventions.md)). Body `ShopTicketRatingRequest`: `stars`, an integer from 1 to 5. Responses:
  - `201` with the `ShopTicketView` of the ticket, now with `rating`.
  - `404` for an unknown ticket, another customer's ticket, or an imported ticket, the same answer as `getShopTicket` (SEC-17).
  - `409 invalid-ticket-state` while the ticket has no reply, and when it was rated already. Both are a state of the ticket, so the contract adds no problem type; after either, the page loads the tickets again and shows their state.
  - `422` for a value outside 1 to 5.
  - `403` for another role.
- **`ShopTicketView.rating`**, optional: `stars` (1 to 5) and `rated_at`. Present exactly when the ticket was rated. Data class: Internal.
- **`ConsoleReport.reply_ratings`**: `rating_count`, the ratings with `rated_at` in the period; `average_stars`, rounded to two decimals, halves up, and absent when `rating_count` is 0; and `by_stars`, always five `StarRatingCount` items, from 5 stars down to 1, each with `stars` and `rating_count`. Data class: Internal.

**Table `reply_ratings`** (feature `tickets`), added by migration `r0004`:

| Columns and data class | Notes |
|---|---|
| `rating_id` UUID; `ticket_id` unique, referencing `replies (ticket_id)`, so a rating exists only for a replied ticket; `stars` smallint with a check from 1 to 5; `rated_by_account_id`; `rated_at`, with an index (Internal) | Inserted once. The unique `ticket_id` makes a second rating impossible ([ERR-16](../rules/errors-and-reliability.md#idempotency)). `supportiq_app` gets `SELECT` and `INSERT` only, so `UPDATE` and `DELETE` fail |

The insert and an audit entry of the new event type `reply.rated`, with the ticket, the account, the time, and `data` `{"stars": n}`, are written in one transaction (NFR-09). `r0004` adds `reply.rated` to the check of `audit_log_entries.event_type`. The insert uses `ON CONFLICT (ticket_id) DO NOTHING`, so two tabs that rate at once get `409`, never a database error. The log event `reply.rated` carries the ticket ID only (LOG-29). The report figure is one aggregate: the count of `reply_ratings` by `stars`, with `rated_at` in the period; it reads neither the ticket nor the account.

### Errors and guardrails

- `backend` checks in this order: the role; the `Idempotency-Key` header and the body (`422`); the ticket owner (`404`); a reused key (`409`); then the ticket was replied to and has no rating yet (`409`). Every check runs in `backend`; the screen only hides the stars where rating is not possible ([UI-40](../rules/ui.md#boundaries)).
- A rating has no text field, so no personal data enters with it, and nothing needs pseudonymization.
- No code path passes a rating to `ai-service`, the decision-record export, training, tuning, or a prompt. A test checks the export and the `SuggestionRequest` builder ([DATA-23](../rules/data-and-ml.md#leakage)).
- The report holds aggregates only, never a rating of a single ticket.

## Alternatives considered

- **A rating that the customer can change:** rejected by the author on 2026-12-02. The first rating is final, which also keeps the table insert-only.
- **Stars with an optional comment:** rejected by the author on 2026-12-02. A comment is free text from a customer, with the rules for Confidential data.
- **Sending the rating on the click of a star, without Send rating:** rejected, because a rating cannot change, so a slip of the mouse would be final.
- **Ratings on the ticket in the console:** rejected. Managers read aggregates; a rating next to a ticket could pressure single staff members, and the author asked only for managers to read them.

## Testing and evaluation

- `backend`: unit tests of the checks and of the aggregates; database tests that `UPDATE` and `DELETE` on `reply_ratings` fail and that a second insert fails; contract tests of every response.
- `contracts/`: examples for every response, checked by `pnpm run check` and `check:mock`.
- `frontend`: stories of `StarRatingForm` and `RatedStars` in each state with axe (UI-04, UI-32); tests of the order page for choosing, sending, failure, `409`, and the read-only state; a Playwright flow at 360 px and desktop width; a test of the Reports section.

## Observability

- The span of `createShopTicketRating` carries the ticket ID and the outcome, never the account name ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)).
- No new metric: the Reports page shows the figures.

## Security and privacy

- Only the owner of a ticket can rate it, and only with the role `customer` (ADR-0012, SEC-17).
- The rating is Internal data: a number and a time, linked to an account ID.
- Ratings are simulated in the demo, like every customer.

## Rollout

1. The project lead approves ADR-0041 and this design. The requirements add the ratings to FR-10 and to the shop scope in §2.
2. Contract PR: `backend` contract 1.6.0 with examples and its changelog entry ([CON-24](../rules/contracts.md#evolution)).
3. `backend`: the migration, the operation, the report aggregates, and their tests.
4. `frontend`: `StarRating` with stories, the order page, and the Reports section, against the Prism mock, then against `backend`.
5. The shop UI design and the console UI design point to this design in their sections.

## Open questions

- Whether a rating stays possible for a closed ticket at any age, or only for a time after the reply.
