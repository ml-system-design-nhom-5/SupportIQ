# Design: General support questions on the shop Support page

- **Status:** Approved
- **Owner:** team
- **Reviewers:** backend engineer, frontend engineer, contracts gatekeeper
- **Last reviewed:** 2026-12-03
- **Related:** [Requirements](../product/requirements.md) (FR-03, FR-04, FR-06, FR-08, FR-09, FR-11), [ADR-0041](../decisions/0041-shop-general-support-questions.md), [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0013](../decisions/0013-shop-demo-with-read-only-catalog.md), [ADR-0014](../decisions/0014-citations-to-order-context.md), [ADR-0038](../decisions/0038-shop-demo-cart-ordering-and-mock-orders-schema.md), [ADR-0039](../decisions/0039-product-order-context-and-money-grounding.md), [ADR-0040](../decisions/0040-authority-reevaluation-on-intent-override.md), [shop UI design](shop-ui.md), [backend foundation design](backend-foundation.md), [backend ticket workflow design](backend-ticket-workflow.md), [contracts v1 design](contracts-v1.md), [contract rules](../rules/contracts.md), [UI rules](../rules/ui.md), [security rules](../rules/security-and-privacy.md), [testing rules](../rules/testing.md)

## Summary

This design implements [ADR-0041](../decisions/0041-shop-general-support-questions.md) (accepted 2026-12-03) so signed-in customers can submit general support questions directly from `/shop/support` via an **Ask a question** button without needing to attach an order or item, view general and order-attached tickets together in the chronological Support list, and open any general ticket thread (and read the staff reply) at `/shop/support/{ticket_id}`. Order-specific questions from `/shop/orders/{order_id}` continue working unchanged.

## Goals and non-goals

### Goals

- Add an **Ask a question** primary button on `/shop/support` (`PageHeader` action) opening a modal dialog where a customer writes a 1–2,000-character message and sends it directly without attaching an order or product.
- Make `order_id` optional in `CreateShopTicketRequest` and `ShopTicketView` in `contracts/backend.openapi.yaml` and drop the PostgreSQL constraint `tickets_shop_tickets_have_an_order` via Alembic migration `0005`.
- Keep `/shop/support` as a unified, cursor-paginated feed of all customer tickets (`GET /v1/shop/tickets`) while linking general tickets to a dedicated detail route `/shop/support/{ticket_id}` backed by the existing `GET /v1/shop/tickets/{ticket_id}` (`getShopTicket`) operation.
- Support reloading on browser window focus at `/shop/support/{ticket_id}` (matching `OrderPage`) so customers see `"Replied"` and `"Reply from support"` without polling.
- Preserve every AI guardrail (`ADR-0013`, `FR-04`, `FR-06`, `SEC-17`, `SEC-36`, `TEST-26`): orderless tickets run `assisted` suggestions with `order_context` omitted, never mutate commerce data, and never expose AI fields in `/v1/shop/*` responses.

### Non-goals

- Adding an order or product picker inside the `/shop/support` **Ask a question** dialog (see [Open questions](#open-questions)).
- Multi-message conversations or customer follow-up replies within the same ticket (`contracts v1`, single message + single staff reply per ticket).
- Polling timers in `/shop`; updates remain pull-on-load and focus refresh.
- Unauthenticated (guest) support tickets.

## Background

Inspecting the repository shows that the database schema, console backend, console UI, and AI pipeline already handle orderless tickets cleanly (originally for `import`-sourced tickets):

- `tickets.order_id` is nullable in [tables.py](../../backend/app/tickets/adapters/tables.py#L26).
- [PostgresConsoleTicketStore](../../backend/app/tickets/adapters/console_store.py#L279), [GetConsoleTicket](../../backend/app/tickets/application/console.py#L146-L150), [PostgresCustomerRecords.load_addressed_orders](../../backend/app/commerce/adapters/customer_records.py#L118-L158), and [to_workspace](../../backend/app/tickets/api/console_views.py#L119) all handle `order_id is None`, leaving `TicketWorkspace.order` absent while still loading `other_orders`, and [WorkspaceHeader](../../frontend/src/features/console/components/workspace-header.tsx#L45-L48) renders `"No order attached"`.
- [build_suggestion_request](../../backend/app/suggestions/domain/requests.py#L51) sends `order_context=None` when `order is None`, and [release_pipeline.py](../../ai-service/app/suggestions/application/release_pipeline.py#L491) returns `()` for `_order_facts` when `facts is None`.
- [build_shop_tickets_router](../../backend/app/tickets/api/shop.py#L211-L218) already serves `GET /v1/shop/tickets/{ticket_id}` (`getShopTicket`).

Only four boundaries currently forbid orderless shop tickets:

1. `contracts/backend.openapi.yaml` (`CreateShopTicketRequest.required` and `ShopTicketView.required` mandate `order_id`).
2. PostgreSQL check constraint `tickets_shop_tickets_have_an_order` (documented in [ticket_store.py](../../backend/app/tickets/adapters/ticket_store.py#L151)).
3. `backend/app/tickets` shop domain/application/adapter/API code (`NewShopTicket`, `ShopTicket`, `CreateShopTicket`, `PostgresTicketStore._to_shop_ticket`, `to_shop_ticket_view`).
4. `frontend/src/features/shop` (`SupportPage` lacks an **Ask a question** composer, `SupportTicketRow` unconditionally links to `/shop/orders/{order_id}`, and no `/shop/support/{ticket_id}` route exists).

## Design

### Components and responsibilities

| Component | Responsibilities in this design |
|---|---|
| `contracts/` | Make `order_id` optional in `CreateShopTicketRequest` and `ShopTicketView`, clarify `createShopTicket` / `listShopTickets` / `getShopTicket` descriptions, add general-question OpenAPI examples, bump `backend.openapi.yaml` (bundled into `1.6.0` if unreleased with Track 1, or `1.7.0` if published separately), and update `CHANGELOG.md`. |
| `backend` | Regenerate models (`datamodel-codegen`), add Alembic migration `0005` dropping `tickets_shop_tickets_have_an_order`, make `order_id` optional in shop ticket domain/store/API mappers, skip `is_order_of_customer` in `CreateShopTicket` when `order_id` is `None`, keep `order_id` in idempotency request hashing, and add unit, PostgreSQL, pseudonymization, contract, and `TEST-26` guardrail tests. |
| `frontend` | Regenerate contract types, make `ShopTicket.orderId` optional (`string \| undefined`), add `useShopTicket(ticketId)`, add **Ask a question** in `SupportPage` `PageHeader` with `AskQuestionDialog` (`FormDialog`, `Idempotency-Key`, unknown-outcome banner), update `SupportTicketRow` to link orderless tickets to `/shop/support/{ticket_id}`, add `SupportTicketRoute` / `SupportTicketPage`, and add Storybook stories + axe + Vitest + 360 px + Playwright tests. |
| `ai-service` | No endpoint or pipeline changes required; add/keep unit coverage confirming `order_context=None` produces KB-grounded drafts or clean abstentions (`ADR-0014`). |

### Data and contracts

In `contracts/backend.openapi.yaml`:

- **`CreateShopTicketRequest`**:
  - `required: [message]` (removes `order_id` from `required`).
  - `order_id`: stays optional `type: string`, `minLength: 1`, `Data class: Confidential`, documented as optional—omitted for a general support question not tied to an order.
  - Add example `$ref` for a general question request body (no `order_id`).
- **`ShopTicketView`**:
  - `required: [ticket_id, message, created_at, customer_status]` (removes `order_id` from `required`; omitted per `CON-12` when the ticket has no order).
  - Add examples covering `createShopTicket` (general question created), `listShopTickets` (mixed or general page item without `order_id`), and `getShopTicket` (general question `received` and `replied`).
- **`listShopTickets`**:
  - When `order_id` query parameter is omitted (used by `/shop/support`), items include both order-attached tickets (with `order_id`) and general tickets (without `order_id`), newest first by `(created_at DESC, ticket_id ASC)`.
  - When `order_id` query parameter is supplied (used by `/shop/orders/{order_id}`), `backend` verifies `is_order_of_customer` (`404 not-found` otherwise) and returns only tickets referencing that `order_id`.

### Database schema and `backend` changes

1. **Alembic migration `0005` (`down_revision = "0004"`):**
   - `upgrade()`: drops check constraint `tickets_shop_tickets_have_an_order` on `tickets`.
   - `downgrade()`: restores `CHECK (source <> 'shop' OR order_id IS NOT NULL)` named `tickets_shop_tickets_have_an_order` (matching existing non-lossy downgrade conventions in `test_migration.py`).
   - Database role privileges (`supportiq_app`) and triggers remain unchanged: `supportiq_app` can `SELECT, INSERT` on `tickets`, can never `UPDATE tickets.order_id`, and cannot `UPDATE` or `DELETE` `customer_messages`.
2. **Domain ([tickets.py](../../backend/app/tickets/domain/tickets.py)):**
   - Change `NewShopTicket.order_id` and `ShopTicket.order_id` to `OrderId | None`.
   - Update `build_new_shop_ticket(order_id: str | None, message: str) -> NewShopTicket` so `None` stays `None` and non-empty strings wrap in `OrderId(order_id)`. (Blank strings continue failing schema validation `minLength: 1` -> `422 invalid-request`.)
3. **Application ([shop_tickets.py](../../backend/app/tickets/application/shop_tickets.py)):**
   - Build the canonical request with `{"message": ticket.message}` when `ticket.order_id is None` and `{"order_id": ticket.order_id, "message": ticket.message}` when attached (`CanonicalValue` stays `str | int | bool`, and omitting `order_id` produces a distinct hash from any attached order, preventing cross-mode `Idempotency-Key` collisions -> `409 idempotency-key-reused`).
   - Only check `await stores.orders.is_order_of_customer(customer.customer_id, ticket.order_id)` when `ticket.order_id is not None`.
   - Continue creating the initial `assisted` suggestion and job so `ai-service` processes general questions using KB retrieval with `order_context=None`.
4. **Adapter & API ([ticket_store.py](../../backend/app/tickets/adapters/ticket_store.py), [shop.py](../../backend/app/tickets/api/shop.py)):**
   - Update `_to_shop_ticket` from `OrderId(row.order_id)` to `None if row.order_id is None else OrderId(row.order_id)`.
   - Update `handle_create_shop_ticket` to convert `body.order_id` (`MISSING` -> `None`) before calling `build_new_shop_ticket`.
   - Update `to_shop_ticket_view` to emit `order_id=MISSING if ticket.order_id is None else ticket.order_id`.

### Frontend UI and routing

#### 1. Support list screen (`/shop/support`)

- **`PageHeader`:** `title="Support"`, `action` renders primary `<Button variant="primary" leadingIcon={MessageSquarePlus}>Ask a question</Button>` (which takes full width at 360 px phone width per existing `PageHeader` styles). Keep one **Ask a question** button in `PageHeader` in both non-empty and empty states to avoid duplicate accessible button names.
- **Helper line:** Update `"Your messages to support, newest first. Each one opens on the page of its order."` to `"Your messages to support, newest first. Order questions open on their order page; general questions open here."`
- **`SupportTicketRow`:**
  - `ShopTicket.orderId?: string | undefined`.
  - Link destination: if `ticket.orderId !== undefined`, `${buildOrderPath(ticket.orderId)}#ticket-${ticket.ticketId}`; otherwise `buildSupportTicketPath(ticket.ticketId)` (`/shop/support/${ticket.ticketId}`).
  - Subtitle:
    - Order-attached: `${ticket.ticketId} · Order ${ticket.orderId}` followed by `·` and `<RelativeTime />`
    - General: `${ticket.ticketId} · General question` followed by `·` and `<RelativeTime />`
- **`useAllTickets`:** Enable `shouldRefetchOnWindowFocus: true` (matching `OrderPage` / `OrdersPage`) so switching back from `/console` updates `Received` badges to `Replied` without polling.

#### 2. `AskQuestionDialog` (`FormDialog`)

- Opens from the **Ask a question** button and returns focus to that button (`DialogReturnFocus`) when cancelled or closed with `Escape`.
- **Content:**
  - Title: `"Ask a question"`
  - Description (`tone="muted"`): `"Each message gets one reply from a person on our support team. No order needs to be attached."`
  - Input: `FormField` wrapping `TextArea` with `label="Your question"`, live character counter `"{count} / 2,000 characters"`, empty/over-limit validation (`Send question` disabled via an optional `isSubmitDisabled` prop on `FormDialog` while empty, over 2,000 characters, or pending; inline warning if over 2,000 characters), `readOnly` while sending, and `placeholder="Describe your question."`.
  - Submit button: `"Send question"` (showing `"Sending…"` while pending).
- **`Idempotency-Key` and failure handling (`ERR-15`, `TS-29`):**
  - Uses `useFormIdempotencyKey`: any edit calls `forgetKey()`; submitting reuses the current key on retries or after an unknown outcome (`timeout`, `network_error`, `502`, `504`, unreadable `2xx`), keeping text and key intact inside the open dialog.
  - On unknown outcome, renders `StatusBanner` (`tone="danger"`, `lead="Your message may have arrived."`: *"We could not confirm it. Sending the same text again is safe: support gets it once."*).
  - On `422` or `404` or `409`, renders `FailureBanner` (`lead="Your message was not sent."`), keeping the text.
  - On `401`, delegates to session re-authentication.
  - On `201 Created`: closes dialog, forgets key, prepends or invalidates `shopQueryKeys.ticketLists()`, and shows a top `StatusBanner` (`tone="success"`, `lead="Message sent."`: *"A person from our support team replies here."*) with an `action` `<ButtonLink variant="secondary">` `"View question"` to `/shop/support/{ticket_id}` while the new row also appears at the top of `"Your messages to support"`.

#### 3. General ticket detail screen (`/shop/support/:ticketId`)

- Add nested route `{ path: SUPPORT_TICKET_ROUTE, element: <SupportTicketRoute /> }` under `/shop` in [router.tsx](../../frontend/src/app/router.tsx).
- `SupportTicketPage`:
  - Fetches via new `useShopTicket(ticketId)` hook (`GET /v1/shop/tickets/{ticket_id}`, `refetchOnWindowFocus: true`, `useQuery` keyed under `shopQueryKeys.ticket(ticketId)`).
  - Shows `<Breadcrumbs steps={[{ label: "Support", to: SUPPORT_PATH }, { label: ticketId }]} />`.
  - Shows `<PageHeader focusTargetId={headingId} title={ticket.orderId === undefined ? "General question" : "Question about order"} action={ticket.orderId === undefined ? undefined : <ButtonLink to={buildOrderPath(ticket.orderId, ticketAnchorId(ticket.ticketId))} variant="secondary">View order</ButtonLink>} />`.
  - Renders `<TicketItem anchorId={ticketAnchorId(ticket.ticketId)} ticketId={ticket.ticketId} status={presentationByShopTicketStatus[ticket.customerStatus]} message={ticket.message} createdAt={ticket.createdAt} reply={ticket.reply} />`, matching `/shop/orders/{order_id}` identically (`"You"` on the right, `"Reply from support"` or `"No reply yet. A person from our support team replies here."` on the left).
  - Handles `404 not-found` with `StateMessage` (*"This question was not found"*, `"Back to Support"`), `403` with `AreaLoadFailure` (`"shop"`), `5xx`/network error with retry, and `Loading` skeleton (`UI-24`, `UI-25`).

### Flows

#### Asking a general question from `/shop/support`

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend (/shop/support)
    participant BE as backend
    Customer->>FE: Choose "Ask a question", write 1..2000 chars, choose "Send question"
    FE->>FE: Reuse or create Idempotency-Key for current text
    FE->>BE: POST /v1/shop/tickets (message, no order_id)
    alt Created
        BE-->>FE: 201 ShopTicketView (no order_id, customer_status: received)
        FE-->>Customer: Close dialog, refresh Support list, show confirmation banner
    else Empty, over 2000 chars, or malformed
        BE-->>FE: 422 invalid-request
        FE-->>Customer: Inline error in dialog, text and key kept
    else Rejected by Origin check or non-customer role
        BE-->>FE: 403 forbidden
        FE-->>Customer: Error banner with trace ID, text kept
    else Session expired
        BE-->>FE: 401 unauthenticated
        FE-->>Customer: Redirect to /sign-in
    else Timeout, lost connection, 502, 504, or unreadable 2xx
        BE-->>FE: No valid response (write may have committed)
        FE-->>Customer: "Your message may have arrived" banner, text and Idempotency-Key kept
    else Other 5xx or ingress error
        BE-->>FE: Error response
        FE-->>Customer: Error banner with trace ID, text and key kept
    end
```

#### Viewing a general ticket and AI/staff reply lifecycle

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend (/shop/support/{ticket_id})
    participant BE as backend
    participant AI as ai-service
    actor Staff as staff (/console)
    Note over BE,AI: Background suggestion job runs when ticket is created
    BE->>AI: POST /v1/analyses and POST /v1/drafts (pseudonymized message, order_context omitted)
    AI-->>BE: KB-grounded draft or abstention (reason codes, zero order facts)
    Staff->>BE: Open workspace (shows "No order attached"), send reply
    Customer->>FE: Open /shop/support/{ticket_id} or return focus to window
    FE->>BE: GET /v1/shop/tickets/{ticket_id}
    alt Own ticket
        BE-->>FE: 200 ShopTicketView (message, customer_status: replied, reply)
        FE-->>Customer: Render TicketItem ("You" + "Reply from support")
    else Unknown or another customer's ticket
        BE-->>FE: 404 not-found
        FE-->>Customer: "This question was not found" with "Back to Support"
    end
```

### Errors and guardrails

| Failure or risk | Behavior | Test |
|---|---|---|
| A customer views another customer's general ticket via `GET /v1/shop/tickets/{ticket_id}` | `404 not-found` (`SEC-17`) | Integration & unit permission tests |
| Non-customer role opens `/shop/support` or `/shop/support/{ticket_id}` | `403` permission-denied state (`SEC-16`) | Component & permission tests |
| Double submit or retry after timeout/502/504 creates duplicate ticket | Same `Idempotency-Key` returns original `201` (`ERR-15`) | Idempotency test; component test |
| Same `Idempotency-Key` reused between general and order-attached ticket | Different request hash -> `409 idempotency-key-reused` | Unit/handler test |
| Customer sees any AI field on general ticket responses | Impossible: `ShopTicketView` defines zero AI fields (`ADR-0013`, `TEST-26`) | Schema & guardrail tests over `/v1/shop/` |
| Customer or staff text contains HTML or Markdown | Rendered strictly as plain text (`SEC-22`) | Component test (`<img src=x onerror=alert(1)>`) |
| `supportiq_app` attempts to alter `tickets.order_id` after creation | Rejected by column privileges (`42501` `INSUFFICIENT_PRIVILEGE`) | PostgreSQL privilege test (`test_privileges.py`) |
| `order_id` query filter is empty (`?order_id=`) on `listShopTickets` | Rejected with `422` (`parse_order_filter`) | Contract/handler test |

## Alternatives considered

- **Separate endpoint `/v1/shop/general-tickets`:** rejected because `/shop/support` needs one cursor-paginated feed of all customer tickets, and `getShopTicket` + `createShopTicket` already model tickets uniformly (`ADR-0041`).
- **Inline accordion expansion inside `SupportPage` list rows instead of `/shop/support/{ticket_id}`:** not chosen because existing rows are `RowListItem` links with chevrons; mixing expandable buttons and page links inside the same list weakens visual uniformity, lacks deep links, and leaves `getShopTicket` unused.
- **Require or show an order dropdown inside `AskQuestionDialog`:** not chosen as the default flow because users explicitly asked to ask general questions directly without needing to attach order or product details; order-scoped questions remain one click away on each order page, and an optional picker could still be added backward-compatibly later without contract changes.

## Testing and evaluation

- **`contracts/`:** `pnpm run check` and `pnpm run check:mock` with new examples for general-question `createShopTicket`, `listShopTickets`, and `getShopTicket`.
- **`ai-service/`:** unit test verifying general non-order message (`order_context=None`) yields KB-grounded policy draft or clean abstention without failing `_order_facts`.
- **`backend/`:**
  - Migration `0005` upgrade/downgrade test in `test_migration.py`.
  - Unit and PostgreSQL integration tests for `CreateShopTicket`, `ListShopTickets` (mixed order + orderless feed vs `order_id` filter), and `GetShopTicket` (customer ownership `404`).
  - Suggestion job test verifying pseudonymization and `ai-service` call when `ticket.order_id is None`.
  - Schemathesis provider tests and `TEST-26` AI-output-absence guardrail checks.
- **`frontend/`:**
  - Storybook stories (`WithGeneralAndOrderTickets`, `AskQuestionOpen`, `AskQuestionUnknownOutcome`, `SupportTicketReceived`, `SupportTicketReplied`, `SupportTicketNotFound`) with axe checks (`UI-32`).
  - Vitest unit/component tests for **Ask a question** dialog validation, `Idempotency-Key` reuse, unknown-outcome banner, focus return, 360 px mobile layout, mixed rows in `SupportPage`, and `SupportTicketPage`.
  - Playwright E2E test: customer asks general question on `/shop/support` -> staff sees `"No order attached"` in `/console` and sends reply -> customer sees `Replied` on `/shop/support` and reads reply on `/shop/support/{ticket_id}` (plus 360 px viewport).

## Observability

- Existing `ticket.created` and `ticket.viewed` audit/telemetry events require no schema changes; `LOG-29` (`order_id` never logged) stays satisfied automatically.
- `frontend` emits no telemetry in v1 (`LOG-04`).

## Security and privacy

- Message bodies and staff replies remain Confidential; `AskQuestionDialog` never writes draft text to `localStorage` or `sessionStorage`.
- `getShopTicket` and `listShopTickets` always filter by authenticated `customer_id`, returning `404 not-found` for unknown or other customers' tickets (`SEC-17`).
- General tickets still undergo full pseudonymization before leaving `backend` (`SEC-36`).

## Rollout

1. Review `ADR-0041` (`Proposed`) and this design (`Draft`) and resolve [Open questions](#open-questions).
2. Update `contracts/backend.openapi.yaml` and examples -> verify `pnpm run check` and `check:mock`.
3. Add migration `0005`, update `backend` shop ticket feature & tests, verify `ai-service` unit tests.
4. Update `frontend` shop models/hooks/pages/routes/stories/tests and update living docs (`shop-ui.md`, `contracts-v1.md`, `README`s).

## Open questions

- **Resolved on 2026-12-03 — Single message field inside `/shop/support` `Ask a question` dialog:** Confirmed message-only (`Your question`, 1–2,000 characters) with no optional order or item selector; `/shop/orders/{order_id}` remains the dedicated flow for order-attached questions.
