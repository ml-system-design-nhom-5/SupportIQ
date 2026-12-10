# Design: Search and filters in the console inbox

- **Status:** Approved
- **Owner:** frontend engineer
- **Reviewers:** backend engineer, contracts gatekeeper, project lead
- **Last reviewed:** 2026-12-10
- **Related:** [Requirements](../product/requirements.md) (FR-08, NFR-11), [ADR-0004](../decisions/0004-api-conventions.md), [ADR-0012](../decisions/0012-roles-v1.md), [ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [console UI design](console-ui.md#inbox), [backend foundation design](backend-foundation.md), [backend ticket workflow design](backend-ticket-workflow.md), [contracts v1 design](contracts-v1.md), [LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry), [CON-14](../rules/contracts.md#api-conventions), [CON-19](../rules/contracts.md#evolution)

## Summary

The inbox lists the tickets of one status in a fixed order, so staff cannot find a ticket by its ID, its order, or its customer, and cannot narrow a queue to one intent or one escalation reason. This design adds a search box and two filters to the inbox, and matching optional query parameters to `listConsoleTickets`, and an optional `order_id` to `TicketSummary`, so the inbox shows the order of each ticket. A search for a name ignores case and accents. The contract change is compatible (CON-19): `backend` contract 1.8.0 adds optional parameters and an optional response field only. Permissions do not change: `backend` still refuses staff every status other than `open` (FR-08). The design was approved on 2026-12-10.

## Goals and non-goals

### Goals

- Staff and managers find a ticket in the selected queue by its ticket ID, its order ID, or part of the customer's name, with or without accents: "Tran" finds "Trần".
- Each ticket of the inbox shows its order ID, so staff see why it matched a search by order ID.
- Staff and managers narrow the selected queue to one or more intents.
- Managers narrow the Escalated and Closed queues to one or more staff reason codes of the escalation.
- Search and filters keep the order, the pagination, and the 30 s poll of the queue ([console UI design](console-ui.md#inbox)).
- No Confidential value reaches a log, a trace, a cursor, or the address bar.

### Non-goals

- Searching across statuses. A search runs inside the selected queue, so the permissions of the queues stay as they are. A customer's earlier tickets belong to the customer history of the follow-up and history work, which has its own design.
- Searching the text of the customer's message, the draft, or the reply.
- Fuzzy matching of names, such as a typo or a reordered name.
- Saved searches, or a filter that `backend` does not enforce.
- Any change to `ai-service`, the AI behavior, or a metric.

## Background

- `listConsoleTickets` takes `status`, `limit`, and `cursor`. Staff may list `open` only; managers every status. Open, Awaiting approval, and Escalated are ordered oldest first by `created_at`; Closed newest first by `closed_at`; ties by `ticket_id` ([contract](../../contracts/backend.openapi.yaml)).
- The cursor holds the status, the time that orders the queue, and the last ticket ID. A cursor of another status returns `422`. A cursor never holds a Confidential value ([backend foundation design](backend-foundation.md)).
- `listShopTickets` already takes a Confidential filter, `order_id`, in its query string, and keeps it out of the cursor ([backend foundation design](backend-foundation.md)). This design follows that precedent.
- `backend` never logs the raw path or query: the request log records the route template, the Uvicorn access log is off, and the span processor drops `url.query`, `http.url`, and `http.target` before export (LOG-29). The Pages Function logs no path or query ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md#frontend-and-the-ingress-on-cloudflare-pages), item 6).
- `TicketSummary` carries the customer's display name, the predicted intent when the model chose it, and the draft status. It carries no order ID and no escalation.
- In the database, the order ID and the customer are columns of `tickets`; the intent is inside the `result` of the analysis part of the current suggestion; the staff reason codes of an escalation are in `escalations.staff_reason_codes`. No search index exists.

## Design

### Components and responsibilities

| Component | Change |
|---|---|
| `contracts/` | Three optional query parameters on `listConsoleTickets`, their `422` cases, examples, and changelog entry 1.8.0 |
| `backend` | Parses and validates the parameters, adds their conditions to the queue query, and extends the cursor with the Internal filters. The permission check stays first and unchanged |
| `frontend` | The search box and the filter menu in the inbox header, the empty state of a search, and the parameters on every page request and poll |

### Contract

`listConsoleTickets` gets three optional query parameters. Absent parameters mean the queue as today.

| Parameter | Type | Data class | Matches |
|---|---|---|---|
| `q` | string, 1 to 100 characters after trimming | Confidential | A ticket whose `ticket_id` equals `q`, or whose order ID equals `q`, or whose customer's display name contains `q`, ignoring case and accents. `%`, `_`, and `\` in `q` match themselves |
| `intent` | `IntentLabel`, repeatable, at most 12 values, no repeats | Internal | A ticket whose current intent is one of the values: the label of the analysis of the current suggestion, whether the model predicted it or staff chose it. A ticket without a ready analysis never matches |
| `escalation_reason` | `StaffReasonCode`, repeatable, at most 8 values, no repeats | Internal | A ticket with an escalation that has at least one of the values among its `staff_reason_codes`. A ticket that was never escalated never matches |

- Several parameters combine with AND; the values of one repeatable parameter combine with OR.
- The order of the queue does not change.
- `q` is not in the cursor, because it is Confidential, as with `order_id` on `listShopTickets`. With another `q`, the page holds the matching tickets that come after the cursor's position. The contract states this in the description of `Cursor`.
- `intent` and `escalation_reason` are in the cursor. A cursor sent with other values of them returns `422`, as a cursor of another status does today.
- `InvalidConsoleListRequest` adds: `q` empty or longer than 100 characters after trimming, an unknown or repeated `intent` or `escalation_reason`, and more values than allowed. New example files: `problems/invalid-search.json` and `problems/invalid-filter.json`, and `listConsoleTickets/search-by-order.json` and `listConsoleTickets/filtered-by-intent.json` for `200`.
- `TicketSummary` gets an optional `order_id`: the order that the ticket is about, present exactly when the ticket has one. Data class: Confidential, like `customer`. The workspace already shows the order to the same roles, so no role sees more than today. Every example of `listConsoleTickets` gets the field where the ticket has an order.
- Decided on 2026-12-10: names match without accents, and `TicketSummary` carries `order_id`.

### Backend

- The router parses the new parameters by hand, like `status`, `limit`, and `cursor`, and maps every failure to `422 invalid-request`.
- The use case authorizes before it reads anything: `require_support`, then `require_manager` for a status other than `open`. A filter never widens what a role may list (FR-08).
- The main query of the queue already reads `tickets.order_id`; the response now maps it to `order_id`.
- The store adds conditions to the existing select:
  - `q`: `tickets.ticket_id = :q OR tickets.order_id = :q OR unaccent(customers.display_name) ILIKE unaccent(:pattern) ESCAPE '\'`, with `q` as a bound parameter and the pattern built from escaped `q`. `unaccent` removes diacritics, including the Vietnamese letters, such as "ầ" and "đ"; a test checks the letters of the sample names.
  - `intent`: the label in the `result` of the analysis part of `tickets.current_suggestion_id`, compared with the values as bound parameters.
  - `escalation_reason`: `escalations.staff_reason_codes ?| :codes` on the escalation of the ticket.
- One migration, `r0008`, runs `CREATE EXTENSION IF NOT EXISTS unaccent` as the owner role. The extension ships with the PostgreSQL 17 image of the local run and is available on Supabase. Its downgrade drops the extension. No table changes and no index: the demo holds hundreds of tickets, and `tickets_by_status` still serves the order. The p95 of the list is measured with and without filters against the [NFR-08](../product/requirements.md#5-quality-requirements) budget; a measured need for an index is a separate change with its own migration.

### Frontend

- Each ticket of the inbox shows its order ID in monospace after the customer's name, when the ticket has one (UI-08).
- The inbox header gets a second row under the status dropdown: a search field labeled "Search tickets", with the help text "Ticket ID, order ID, or customer name", and a Filters menu button that shows the count of active filters.
- The search runs when staff press Enter or pause typing for 400 ms, and a Clear search button empties it. The field never sends an empty value.
- The Filters menu lists the 12 in-scope intents, grouped as in the [Other intent menu](console-ui.md#other-intent-menu), and, in the Escalated and Closed queues only, the staff reason codes with their labels. Each is a checkbox item (UI-31), and Clear filters removes them all.
- `intent` and `escalation_reason` are kept in the address, like `status`, so a reload and a link keep them. `q` is kept only in the state of the page, never in the address, the browser history, or browser storage, because it can hold an order ID or a name.
- Changing the status keeps the search and the intent filter and drops `escalation_reason` when the new queue is Open or Awaiting approval.
- The 30 s poll and Check for new tickets send the same parameters.
- States:

| State | Shown |
|---|---|
| A search or a filter is active | Above the list: "Showing tickets that match" with Clear search and Clear filters |
| No ticket matches | "No tickets match this search." with Clear search and Clear filters; the middle column keeps its current content |
| `422` on a search | "This search could not be run." with the help text; the field keeps its text |
| Other failures | As for the queue today |

The action count of UI-41 does not change, because search and filters come before a ticket is opened.

### Flow

```mermaid
sequenceDiagram
    actor Staff
    participant FE as frontend
    participant BE as backend
    Staff->>FE: Type in Search tickets, or choose a filter
    FE->>BE: GET /v1/console/tickets?status&q&intent&escalation_reason
    alt Allowed and valid
        BE-->>FE: 200 matching tickets, in the order of the queue, with next_cursor
        FE-->>Staff: The matching tickets, or "No tickets match this search."
    else Staff ask for a status other than open
        BE-->>FE: 403 forbidden
        FE-->>Staff: The permission state of the inbox, as today
    else Invalid q, unknown filter value, or a cursor with other filters
        BE-->>FE: 422 invalid-request
        FE-->>Staff: "This search could not be run."; the text stays
    else 5xx, timeout, or the ingress
        BE-->>FE: Failure
        FE-->>Staff: The tickets on screen stay, with "The inbox could not be updated."
    end
    loop Every 30 s while the inbox is open
        FE->>BE: The same request
    end
```

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Staff send `status` other than `open` with any filter | `403`, before any query runs | Contract permission test; backend unit test |
| `q` empty, blank, or over 100 characters | `422 invalid-request` | Backend integration test; contract example |
| `q` holds `%`, `_`, or `\` | They match themselves, never as wildcards | Backend integration test |
| The `unaccent` extension is missing | The migration fails before the release, so `backend` never starts without it | Migration test in the backend integration tests |
| Unknown, repeated, or too many `intent` or `escalation_reason` values | `422 invalid-request` | Backend integration test |
| A cursor sent with other `intent` or `escalation_reason` values | `422 invalid-request` | Backend integration test |
| A cursor sent with another `q` | The matching tickets after the cursor's position; never a ticket twice when following `next_cursor` with one `q` | Backend integration test |
| `q` in a log, a span, or a cursor | Never: the cursor holds no `q`, and the existing redaction drops the query | Guardrail test, extended with a request that carries `q` |
| A filter that the inbox does not offer, such as `escalation_reason` on the Open queue | `backend` applies it as sent; the page holds only matching tickets, often none | Backend integration test |

Staff approval, the absence of automatic sending, and abstention are not touched: search and filters only choose which tickets the inbox lists.

## Alternatives considered

- **`POST /v1/console/tickets/search` with the search in a JSON body:** keeps the Confidential value out of every URL. Not chosen, because the query string is already kept out of every log and span (LOG-29), `listShopTickets` already filters by a Confidential order ID in its query string, and a `POST` for a read loses the caching and retry semantics of a `GET`.
- **Separate parameters `ticket_id`, `order_id`, and `customer_name`:** clearer to validate, but the inbox has one search box, and `frontend` would have to guess the kind of a value from its form, which CON-15 forbids for identifiers.
- **Filtering in `frontend` over the loaded pages:** no contract change, but it misses the tickets on pages not loaded yet, so a filter could show an empty queue that is not empty.
- **Search across every status:** would let staff see tickets of queues they may not list, or would need a new permission rule; the customer history work covers the need to see a customer's earlier tickets.
- **Full-text search with `tsvector` or trigram indexes:** not needed at the demo's size, and it needs more extensions and indexes.
- **Case-insensitive matching only, without `unaccent`:** no migration, but staff who type a name without accents, which is common, would find nothing. Not chosen on 2026-12-10.
- **Filters by AI status (draft status) and by the authority flag:** `TicketSummary` already carries both, and each item of the inbox already shows them as badges. Not chosen on 2026-12-10: the search and the two filters above cover the need.
- **A search by order ID without showing the order in the inbox:** keeps `TicketSummary` as it is, but a ticket found by its order would not show why it matched. Not chosen on 2026-12-10.

## Testing and evaluation

- **Contract:** the new parameters, `order_id` in `TicketSummary`, their `422` cases, and the new examples pass `pnpm run check` and `pnpm run check:mock` in `contracts/`.
- **Backend unit tests:** parsing and validation of each parameter, the escaping of `q`, the cursor with filters, and the order of the permission checks.
- **Backend integration tests (PostgreSQL):** each match rule of `q`, including a name found without its accents and with "d" for "đ"; `order_id` in `TicketSummary` exactly when the ticket has an order; the migration up and down; `intent` for a predicted and for a staff-chosen intent; `escalation_reason` with one and with several codes; the combination of parameters; pagination to the last page with filters; `422` for a cursor with other filters; `403` for staff with another status.
- **Guardrail test:** the telemetry of a request with `q` holding an order ID and a name carries neither ([LOG-30](../rules/logging-and-observability.md#privacy-in-telemetry)).
- **Frontend component tests:** the order ID of an inbox item, present and absent; the search field (Enter, the pause, Clear search, never an empty `q`), the Filters menu and its count, the parameters on page requests, polls, and Check for new tickets, `q` absent from the address, the empty and `422` states, and the drop of `escalation_reason` when the queue changes.
- **Performance:** the p95 of `listConsoleTickets` with and without `q` on the demo data, compared with the current p95.
- No model metric changes.

## Observability

- No new log event. The request log keeps recording the route template only.
- Span attributes do not change. `q` is a bound parameter, so it is not in `db.statement`; the guardrail test checks it.

## Security and privacy

- `q` is Confidential. It travels only in the query string of an HTTPS request to `backend`, which never logs or exports it, and never in a cursor, the address bar, or browser storage.
- The platform request logs of Render are not documented to exclude the query string; the same holds for `order_id` on `listShopTickets` today ([Open questions](#open-questions)).
- `backend` enforces every permission; the filters only narrow what a role may already list (FR-08, SEC-20).
- `q` is always a bound parameter, never part of the SQL text.
- `order_id` in `TicketSummary` is Confidential and goes only to `staff` and `manager`, who already see the order in the workspace. `frontend` shows it and never writes it to the address or browser storage.

## Rollout

1. Done on 2026-12-10: this design was approved.
2. Contract PR: `backend` contract 1.8.0 with the parameters, `order_id` in `TicketSummary`, the examples, and the changelog entry.
3. `backend` PR: the migration `r0008`, the parsing, the queries, the cursor, `order_id` in the response, and the tests. Before the release, check that the owner role of Supabase may create `unaccent` and that the app role can call it.
4. `frontend` PR: the inbox header, the states, and the tests; the [console UI design](console-ui.md#inbox) gets a revision of 2026-12-10 for the new header row and the order ID.
5. Rollback: `frontend` stops sending the parameters and ignores `order_id`; the contract change is compatible, so `backend` can keep them. The extension can stay, because nothing else depends on it.

## Open questions

- Whether the platform request logs of Render record the query string, and if so whether that is acceptable for `q` as it is for `order_id` today.
