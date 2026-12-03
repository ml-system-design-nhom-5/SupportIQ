# ADR-0041: General support questions on the shop Support page without a required order

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Team
- **Related:** [Requirements](../product/requirements.md) (FR-03, FR-04, FR-06, FR-08, FR-09, FR-11), [ADR-0010](0010-pseudonymization-and-egress-control.md), [ADR-0013](0013-shop-demo-with-read-only-catalog.md), [ADR-0014](0014-citations-to-order-context.md), [ADR-0038](0038-shop-demo-cart-ordering-and-mock-orders-schema.md), [ADR-0039](0039-product-order-context-and-money-grounding.md), [ADR-0040](0040-authority-reevaluation-on-intent-override.md), [shop general support questions design](../design/shop-general-support-questions.md), [shop UI design](../design/shop-ui.md), [backend foundation design](../design/backend-foundation.md), [contracts v1 design](../design/contracts-v1.md), [CON-19, CON-20](../rules/contracts.md#evolution), [SEC-17](../rules/security-and-privacy.md#authentication-and-authorization), [TEST-26](../rules/testing.md#guardrail-tests)

## Context

- [ADR-0013](0013-shop-demo-with-read-only-catalog.md) and the [shop UI design](../design/shop-ui.md#non-goals) previously assumed every shop support ticket references one of the customer's orders:
  - Customers can write to support only from an order page (`/shop/orders/{order_id}`), and every row on `/shop/support` opens that order's page (`ShopTicketView.order_id` required).
  - `CreateShopTicketRequest` and `ShopTicketView` require `order_id`, and PostgreSQL enforces a check constraint (`tickets_shop_tickets_have_an_order`) requiring every `shop`-sourced row in `tickets` to carry a non-null `order_id`.
- Every downstream layer outside `/v1/shop/tickets` already supports orderless tickets (originally for `import`-sourced tickets):
  - `tickets.order_id` is already nullable in PostgreSQL (`backend/app/tickets/adapters/tables.py`).
  - `PostgresConsoleTicketStore`, `GetConsoleTicket`, `PostgresCustomerRecords.load_addressed_orders`, and `to_workspace` already handle `order_id = None`, returning `order` absent while still showing `other_orders`, and the console header renders `"No order attached"`.
  - `SuggestionRequest.order_context` in `contracts/ai-service.openapi.yaml` is optional, and `ai-service` returns no `order_facts` when `order_context` is absent so policy-grounded KB drafting still runs.
  - `GET /v1/shop/tickets/{ticket_id}` (`getShopTicket`) already exists in the `backend` contract and implementation, even though `frontend` previously had no route for it.
- Customers and testers on `/shop/support` expect an **Ask a question** button directly on the Support screen so they can ask general questions (shipping rates, return eligibility, payment options, warranty terms, or store policies) without first navigating to an order or attaching an order or item.

## Decision drivers

1. **Direct general-support workflow (`NFR-11`, `UI-31`):** Asking a non-order question directly from `/shop/support` should take one click on **Ask a question**, typing the message, and submitting, without adding a multi-step wizard or requiring an order selection.
2. **Single unified ticket history and API surface:** Customers should continue seeing all of their messages—both order-specific and general—in one chronological list (`GET /v1/shop/tickets`) with unified cursor pagination, rather than merging two separate endpoints in `frontend`.
3. **Zero AI leakage and strict customer ownership (`ADR-0013`, `SEC-17`, `TEST-26`):** `ShopTicketView` continues to omit all AI output (`suggestion`, intent, confidence, draft, staff note, escalation), and `getShopTicket`, `listShopTickets`, and `createShopTicket` strictly scope access to the authenticated caller's `customer_id`.
4. **Grounded AI assistance without order context (`FR-03`, `ADR-0014`, `ADR-0039`):** Orderless shop tickets run the standard `assisted` suggestion pipeline with `order_context` omitted. `ai-service` retrieves policy KB documents to draft grounded policy replies or abstains (`missing_information` / `low_confidence`), and staff keep full reply control (`FR-04`, `FR-06`, `ADR-0040`).
5. **Explicit contract coordination (`CON-19`, `CON-20`):** Making `ShopTicketView.order_id` optional removes a required response field under `CON-20` and therefore requires an explicit decision coordinated with `frontend` (the sole consumer of `/v1/shop/` in the monorepo).

## Considered options

1. **Option 1: Keep shop tickets restricted to orders only.** Leave `/shop/support` read-only with no **Ask a question** button and reject general questions without an order.
2. **Option 2: Add a separate general-ticket endpoint family (for example `/v1/shop/general-tickets`) leaving `ShopTicketView.order_id` required.** Avoid changing `ShopTicketView` by creating separate schemas, routes, and client queries for orderless questions.
3. **Option 3 (Recommended): Lift the order requirement on `/v1/shop/tickets`, add `Ask a question` on `/shop/support`, and add a general ticket view at `/shop/support/{ticket_id}`.** Make `order_id` optional in `CreateShopTicketRequest` and `ShopTicketView`, drop `tickets_shop_tickets_have_an_order`, keep `GET /v1/shop/tickets` as the unified feed, and use `getShopTicket` at `/shop/support/{ticket_id}` for orderless tickets.

## Decision

We adopt **Option 3**. The statements below are normative once this ADR is accepted.

```mermaid
flowchart LR
    C["Customer on /shop/support"] -->|"Ask a question (no order/item)"| API["POST /v1/shop/tickets (order_id omitted)"]
    CO["Customer on /shop/orders/{order_id}"] -->|"Write about this order"| APIO["POST /v1/shop/tickets (order_id required on page)"]
    API --> DB["PostgreSQL tickets (order_id NULL allowed for source = shop)"]
    APIO --> DB
    DB -->|"suggestion job (order_context = None)"| AI["ai-service (KB policy retrieval & draft, or abstain)"]
    DB -->|"GET /v1/shop/tickets & GET /v1/shop/tickets/{ticket_id}"| UI["/shop/support list & /shop/support/{ticket_id} detail"]
    UI -.->|"ShopTicketView: zero AI fields (ADR-0013, TEST-26)"| C
```

1. **Lift the non-order support restriction (`ADR-0013`, [shop UI design](../design/shop-ui.md#non-goals)).** Support questions submitted from `/shop` are no longer required to reference an order or product. Order-specific messages sent from `/shop/orders/{order_id}` keep attaching `order_id` (and item context per `ADR-0039`), while general questions may be submitted directly from `/shop/support` without an order.
2. **Contract update on `/v1/shop/tickets` (`CON-19`, `CON-20`).** In `contracts/backend.openapi.yaml`:
   - `CreateShopTicketRequest.order_id` becomes optional (`required: [message]`). Omitting `order_id` creates a general support ticket with no attached order; sending a non-empty `order_id` verifies customer ownership (`404 not-found` otherwise).
   - `ShopTicketView.order_id` becomes optional (`required: [ticket_id, message, created_at, customer_status]`) and is omitted per `CON-12` when the ticket has no attached order. When `listShopTickets` is called with the `order_id` query filter, every returned item belongs to that order and carries `order_id`.
   - Under `CON-20`, relaxing `ShopTicketView.order_id` from required to optional is accepted as a coordinated monorepo change with `frontend`, which is the only `/v1/shop/` consumer.
3. **Database migration and `backend` invariants (`PY-40`, `ERR-15`, `SEC-17`).** Alembic migration `0005` drops `tickets_shop_tickets_have_an_order` while preserving all existing table privileges (`supportiq_app` still cannot `UPDATE tickets.order_id` or `customer_messages`) and all other constraints. `CreateShopTicket` includes `order_id` (`None` vs string) in the `Idempotency-Key` request hash so a key cannot be reused across general and order-attached requests, and skips `is_order_of_customer` when `order_id` is `None`.
4. **Shop UI on `/shop/support` and `/shop/support/{ticket_id}` (`UI-24`, `UI-25`, `UI-30`, `SEC-22`).**
   - `/shop/support` adds an **Ask a question** button in `PageHeader` opening a modal `FormDialog` containing a 1–2,000-character message box, clear expectation text (*"Each message gets one reply from a person on our support team."*), `Idempotency-Key` retry safety, and unknown-outcome banner handling identical to `OrderSupportSection`—with no required order or item field.
   - `SupportTicketRow` keeps a uniform `RowList` of links: order-attached tickets navigate to `/shop/orders/{order_id}#ticket-{ticket_id}`, while general tickets show `"General question"` in their metadata and navigate to `/shop/support/{ticket_id}` backed by `getShopTicket` (`useShopTicket` with `refetchOnWindowFocus: true`), rendering the full customer message and `"Reply from support"` (or `"No reply yet..."`).
5. **AI pipeline and console behavior unchanged in guarantees (`FR-04`, `FR-06`, `ADR-0040`).** Orderless shop tickets follow `default_handling_mode` (`assisted`), pseudonymize the customer message, invoke `ai-service` with `order_context` omitted, and allow staff (or managers when authority is required) to review and send replies in `/console` (`"No order attached"` in the header). `ShopTicketView` never exposes AI fields.

## Consequences

### Positive

- Customers can ask store policy, payment, return, or general questions in two clicks right from `/shop/support` without creating a dummy order or opening an unrelated order page.
- Customer ticket history stays unified in one cursor-paginated feed (`/v1/shop/tickets`), and the previously unused `getShopTicket` operation now serves general ticket threads cleanly.
- Console, AI pipeline, and PostgreSQL schema already handle `order_id = None`, keeping backend and AI changes minimal and consistent.

### Negative

- Removing `order_id` from `ShopTicketView.required` is a coordinated `CON-20` response relaxation requiring regenerated `frontend` TypeScript types, updated schema assertions, and updated OpenAPI examples.
- General tickets that omit an order cannot cite order-specific facts (`OrderContext` absent), so questions that turn out to depend on an unmentioned order will still abstain with `missing_information` or let staff check `other_orders` in `/console` or reply manually (`ADR-0040`).
- Dropping `tickets_shop_tickets_have_an_order` requires updating any backend schema/constraint integration tests that previously assumed every `source = 'shop'` ticket had a non-null `order_id`.

### Follow-ups

- Review and approve the companion [shop general support questions design](../design/shop-general-support-questions.md) and settle its open question on whether an optional order selector is ever wanted inside the `/shop/support` dialog.
- When accepted, update [docs/design/shop-ui.md](../design/shop-ui.md) (lifting the non-order non-goal and documenting `/shop/support/{ticket_id}` + `Ask a question`) and [docs/design/contracts-v1.md](../design/contracts-v1.md).
- Implement contract updates -> Alembic migration & `backend` changes -> `frontend` UI & tests -> verify in WSL2 (`contracts`, `ai-service`, `backend`, `frontend`).

## Pros and cons of the options

### Option 1: Keep shop tickets restricted to orders only

- Good, because `ShopTicketView.order_id` stays required and zero contract, migration, or UI changes are needed.
- Bad, because customers cannot ask pre-order, policy, shipping, or payment questions without owning and picking an order.

### Option 2: Add a separate general-ticket endpoint family (`/v1/shop/general-tickets`)

- Good, because `ShopTicketView` stays untouched for callers assuming `order_id` is always required.
- Bad, because `/shop/support` would have to merge and paginate two independent cursors, duplicate idempotency/authorization/error handling in `backend`, and duplicate frontend query hooks.

### Option 3: Make `order_id` optional in `/v1/shop/tickets` and add `/shop/support/{ticket_id}`

- Good, because one feed (`listShopTickets`), one creation flow (`createShopTicket`), and existing `getShopTicket` handle both order-attached and general questions uniformly.
- Bad, because `ShopTicketView.order_id` changes from required to optional (`CON-20`), needing coordinated contract, backend model, and frontend updates.

## Validation

Acceptance will be verified after implementation via:

- `contracts/`: `pnpm run check` and `pnpm run check:mock` with examples covering both order-attached and general (orderless) `createShopTicket`, `listShopTickets`, and `getShopTicket` payloads.
- `ai-service/`: unit test confirming `release_pipeline` handles `order_context=None` with KB-only grounding or abstention.
- `backend/`: migration upgrade/downgrade tests (`0005`), unit & PostgreSQL integration tests for `CreateShopTicket` / `ListShopTickets` / `GetShopTicket` with and without `order_id`, pseudonymization job execution with `order_id=None`, `supportiq_app` privilege checks, Schemathesis contract tests, and `TEST-26` AI-field-absence checks.
- `frontend/`: Storybook stories + axe checks (`UI-32`), Vitest component tests (`AskQuestionDialog`, unknown-outcome retry, `SupportTicketRow`, `SupportTicketPage`, 360 px responsive layout), and Playwright end-to-end flow covering asking a general question on `/shop/support`, replying in `/console`, and reading the reply on `/shop/support/{ticket_id}`.
