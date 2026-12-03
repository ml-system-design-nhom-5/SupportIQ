# ADR-0038: Demo shop cart, simulated ordering, and commerce schema redesign

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Team
- **Related:** [Requirements](../product/requirements.md) (FR-04, FR-06, FR-08, FR-09, FR-11, CST-03, CST-06), [ADR-0001](0001-system-architecture.md), [ADR-0002](0002-shop-demo-scope.md), [ADR-0009](0009-demo-accounts-and-cookie-sessions.md), [ADR-0010](0010-pseudonymization-and-egress-control.md), [ADR-0012](0012-roles-v1.md), [ADR-0013](0013-shop-demo-with-read-only-catalog.md), [ADR-0014](0014-citations-to-order-context.md), [ADR-0015](0015-account-creation-and-password-changes.md), [ADR-0029](0029-rule-based-detectors-and-a-pre-send-check.md), [shop cart and commerce redesign](../design/shop-cart-and-commerce-redesign.md), [UI-38](../rules/ui.md#shop), [SEC-39](../rules/security-and-privacy.md#audit-log), [TEST-26](../rules/testing.md#guardrail-tests)

> [!NOTE]
> Open PR #77 also uses the number `ADR-0038`. If PR #77 merges to `main` first, renumber this ADR to `ADR-0039` before accepting it.

## Context

- [ADR-0013](0013-shop-demo-with-read-only-catalog.md) fixed `/shop` as a read-only catalog with one shared neutral product image and no cart, checkout, or order creation, so that no operation creates or modifies orders and real commerce stays out of scope.
- The shared simulated order dataset ([mock_orders.json](../../data/knowledge/mock_orders.json)) is now in the repository. It contains 100 linked simulated orders (`ORD-1001` through `ORD-1100`) spanning 8 order statuses (`Shipping`, `Delivery_Delayed`, `Processing`, `In_Transit`, `Cancelled`, `Returned`, `Payment_Failed`, `Delivered`), 15 unique products (numbered `PROD-1` through `PROD-100` per order line), VND prices, 4 carriers with tracking codes and shipping timelines, payment methods and reconciliation records, refund destinations and expected timelines, cancellation flags and notes, and delivery, return-window, and warranty metadata.
- The current `backend` database schema ([backend foundation design](../design/backend-foundation.md)) and seed file (`backend/seed/synthetic-dev-only-v1.json`) store only a minimal synthetic catalog (5 USD products and 3 demo customers) and cannot represent most of the structured fields in `data/knowledge/mock_orders.json`, nor can customers save products to a cart or place a new simulated order during a demo.
- Testers and reviewers want `/shop` to seed all 100 linked orders from `data/knowledge/mock_orders.json`, display per-product local images, let signed-in customers manage a persistent cart in PostgreSQL, and place simulated orders (without real payment or real delivery) so they can exercise the full support workflow on both seeded and newly placed orders.
- Guardrail 1 ([FR-04, FR-06](../product/requirements.md#4-functional-requirements): the AI only suggests, never sends replies, and never approves refunds or executes transactions) and Guardrail 4 ([CST-03, FR-09](../product/requirements.md#4-functional-requirements): simulated data only, pseudonymization before egress) are binding and must not weaken.

## Decision drivers

1. **Human-only commerce boundary (FR-04, FR-06, NFR-05):** Only an authenticated `customer` acting explicitly in `/shop` may change their own cart or place a simulated order. Neither `ai-service` nor any `staff`, `manager`, or `admin` operation may create or modify orders or refunds.
2. **No payment or fulfillment system (CST-03, scope boundary):** No payment gateway, card capture, billing ledger, external carrier API, or warehouse fulfillment enters the system. Every order remains simulated data in PostgreSQL.
3. **Full relational fidelity with `mock_orders.json` (`DATA-06`):** All 100 simulated orders and their linked products, customers, lines, shipments, timeline events, payment reconciliation metadata, refunds, and after-sales eligibility are seeded relationally without modifying `data/knowledge/mock_orders.json`.
4. **Offline-safe, CSP-compliant product images (`SEC-23`, `UI-02`, `UI-05`):** Static product assets live in `frontend/public/` and load same-origin with no external URLs and no CSP relaxation.
5. **Least privilege and immutability (`SEC-17`, `SEC-39`, NFR-09):** `supportiq_app` gets only the narrowest table privileges required for cart and simulated order writes; `audit_log_entries` remains insert-only and commerce rows are never deleted by the application role.

## Considered options

1. **Keep ADR-0013 unchanged:** keep the read-only USD catalog, the single neutral icon, and the small `synthetic-dev-only-v1.json` seed.
2. **Client-side cart only (`localStorage`) plus a partial seed:** seed `mock_orders.json` into the existing tables (dropping unmatched fields) and store cart state only in browser storage without creating orders.
3. **Supersede ADR-0013 with a redesigned commerce schema, PostgreSQL-backed customer cart, simulated non-payment order placement, and local `frontend/public/` product images.**
4. **Full simulated checkout and fulfillment engine:** add simulated payment gateway callbacks, inventory stock locking, and background carrier state machines.

## Decision

We adopt option 3. The statements below are normative once this ADR is accepted.

```mermaid
flowchart LR
    C["Customer in /shop"] -->|"browse with local images"| P["Catalog & products"]
    C -->|"save items"| CT["PostgreSQL cart_items"]
    CT -->|"place simulated order<br/>(Idempotency-Key, no payment)"| O["Simulated order<br/>(orders, order_lines, shipments)"]
    O -->|"create support ticket"| T["Support ticket"]
    T -->|"pseudonymized message +<br/>identifier-free OrderContext"| AI["ai-service<br/>(read-only, suggests only)"]
    AI -.->|"never writes commerce<br/>or sends replies (FR-04, FR-06)"| O
```

1. **Supersedes ADR-0013 on acceptance.** Once accepted, this ADR replaces [ADR-0013](0013-shop-demo-with-read-only-catalog.md). [Requirements §2](../product/requirements.md#2-scope) and FR-11 are updated in the same change sequence to state that a complete sales, payment, or delivery system remains out of scope, while `/shop` includes a PostgreSQL-backed cart, simulated customer-only order placement without real payment or fulfillment, and local static product images. Sign-up, profile editing, reviews, promo codes, real payment processing, and external shipping integration remain out of scope.
2. **AI and internal roles remain strictly read-only on commerce data (FR-04, FR-06).** `ai-service` keeps no tools and performs no writes. `/v1/console/` and `/v1/admin/` expose no commerce write operations. Every commerce write lives under `/v1/shop/`, requires role `customer`, checks the `Origin` header ([ADR-0009](0009-demo-accounts-and-cookie-sessions.md)), requires `Idempotency-Key` on retryable writes ([CON-13](../rules/contracts.md#api-conventions), [ERR-15](../rules/errors-and-reliability.md#idempotency)), and enforces object-level ownership ([SEC-17](../rules/security-and-privacy.md#authentication-and-authorization)).
3. **Redesigned relational commerce schema seeded from `mock_orders.json`.** The commerce tables in PostgreSQL are redesigned cleanly around the full structure of `data/knowledge/mock_orders.json`: deduplicated catalog `products` (with `image_path` and a `product_source_aliases` mapping from `PROD-1` through `PROD-100`), `customers`, `cart_items`, `orders` (VND `amount_minor`/`currency`, payment method/status, reconciliation metadata, cancellation/return/warranty attributes), `order_lines`, `shipments`, `shipment_events` (representing `shipping_timeline`), and `refunds` (including `refund_destination` and `expected_refund_time`). `backend seed` ingests all 100 orders deterministically while keeping `data/knowledge/mock_orders.json` unchanged ([DATA-06](../rules/data-and-ml.md#data-layout)).
4. **Local product images in `frontend/public/`.** Each catalog product references a relative same-origin static asset under `/images/products/` served from `frontend/public/images/products/`. The neutral design-system icon stays as the fallback when an image fails to load. External image URLs are forbidden ([SEC-23](../rules/security-and-privacy.md#input-and-output-handling), [SEC-40](../rules/security-and-privacy.md#transport-and-runtime)). [UI-38](../rules/ui.md#shop) is updated in the frontend implementation PR ([RULE-06](../rules/README.md#changing-a-rule)) so product images render through a single design-system `ProductImage` component with Storybook stories and accessibility checks ([UI-02, UI-03, UI-04](../rules/ui.md#design-system-structure)).
5. **Narrow `supportiq_app` privileges and audit log integrity (`SEC-39`).** `supportiq_app` receives `SELECT` on `product_source_aliases` and `shipment_events`, `SELECT, INSERT, UPDATE, DELETE` on `cart_items`, `SELECT, INSERT` on `orders`, `order_lines`, and `shipments`, and column-scoped `UPDATE (order_status, can_cancel)` on `orders` guarded by a database trigger (`reject_disallowed_order_update`) that allows only transitions from `processing` with `can_cancel = true` to `cancelled`. `supportiq_app` never receives `DELETE` on `products`, `customers`, `orders`, `order_lines`, `shipments`, `shipment_events`, or `refunds`. `audit_log_entries` remains insert-only with its trigger intact, and records `order.placed` and `order.cancelled` with identifiers and statuses only.
6. **Pseudonymization and `OrderContext` alignment (`ADR-0010`, `ADR-0014`, `ADR-0029`).** Because `mock_orders.json` uses 4-digit order IDs (`ORD-1001`), carrier tracking codes (`GIAO...`, `TIKI...`, `NINJ...`, `VIET...`), payment transaction IDs (`TIKI-TXN-...`), and dot-separated phone numbers (`0938.242.854`), `backend` pseudonymization detectors are updated and unit-tested before enabling the new seed. `OrderContext` remains strictly allow-listed and identifier-free ([SEC-05](../rules/security-and-privacy.md#data-sent-to-llm-providers)).
7. **Contract-first, `TEST-26` amendment, and staged rollout (`CON-01`, `WF-01`, `WF-02`).** No changes to `contracts/`, `backend/`, or `frontend/` start until this ADR is `Accepted` and the [shop cart and commerce redesign](../design/shop-cart-and-commerce-redesign.md) is `Approved`. Upon acceptance, the third bullet of [TEST-26](../rules/testing.md#guardrail-tests) ("No endpoint performs a refund, an order change, or any other transaction") is amended ([RULE-06](../rules/README.md#changing-a-rule)) to: *"No `ai-service`, `/v1/console/`, or `/v1/admin/` endpoint performs a refund, an order creation or change, or any other transaction; customer-initiated `/v1/shop/` cart and simulated order endpoints perform no real payment or refund and enforce `customer` role and `SEC-17` ownership."* Implementation proceeds in order: contract PR, backend migration/seed/API PR, then frontend UI PR.

## Consequences

### Positive

- All 100 simulated orders from `data/knowledge/mock_orders.json` and all of their linked shipping, payment, refund, return, and warranty facts are persisted relationally and visible in `/shop` and `/console`.
- Customers can browse products with local images, persist a cart in PostgreSQL across sessions, and place new simulated orders to test end-to-end support tickets immediately.
- Zero external image hosts, zero payment gateways, and zero AI write capabilities keep the security and guardrail surface tightly bounded.
- Contract tests and `supportiq_app` privilege checks continue to enforce that only `customer` can call shop cart/order operations and that AI/staff cannot perform transactions.

### Negative

- Breaks the previous simplifying invariant of `ADR-0013` that no API operation ever creates an order, requiring updates to the `backend` OpenAPI contract, contract assertions, `supportiq_app` grants, and database migrations.
- Existing `backend` integration tests and `frontend` Playwright tests that assert the old 5-product USD seed (`synthetic-dev-only-v1.json`) or the "The demo shop has no cart" notice must be updated in the implementation PRs.
- Expanding pseudonymization patterns for 4-digit `ORD-` IDs, carrier tracking codes, and `TIKI-TXN-` IDs requires regression verification against the NFR-06 leak suite to avoid over-detection or missed values.

### Follow-ups

- Review and approve the companion [shop cart and commerce redesign](../design/shop-cart-and-commerce-redesign.md) and resolve its [open questions](../design/shop-cart-and-commerce-redesign.md#open-questions).
- Upon acceptance of this ADR: mark [ADR-0013](0013-shop-demo-with-read-only-catalog.md) as `Superseded by ADR-0038` (or `ADR-0039` if renumbered), update [docs/product/requirements.md](../product/requirements.md) (§2, FR-11, Appendix row 12), [docs/glossary.md](../glossary.md) (entry `Product`, plus `Cart`), [docs/design/contracts-v1.md](../design/contracts-v1.md), and [docs/rules/ui.md](../rules/ui.md) (`UI-38`).
- Execute the contract-first PR (`contracts/backend.openapi.yaml` 1.5.0 and shared schemas), followed by the `backend` PR and the `frontend` PR.

## Pros and cons of the options

### Keep ADR-0013 unchanged

- Good, because no contract, migration, or test suite changes.
- Bad, because `data/knowledge/mock_orders.json` remains disconnected from PostgreSQL and `/shop` cannot showcase realistic order scenarios, product images, or cart/order creation.

### Client-side cart only (`localStorage`) plus a partial seed

- Good, because `backend` keeps zero commerce write endpoints.
- Bad, because cart contents disappear across browsers/devices, customers still cannot place simulated orders to generate tickets against, and dropping `mock_orders.json` fields loses shipping timelines, reconciliation status, and warranty data needed by support scenarios.

### Redesigned commerce schema, PostgreSQL cart, simulated ordering, and local images

- Good, because all 100 orders and their relationships are modeled cleanly, cart and order state survive reloads in PostgreSQL, images stay local and CSP-safe, and Guardrail 1 (FR-04, FR-06) stays structurally intact.
- Bad, because it requires coordinated contract, database migration, pseudonymization, and test updates across `contracts/`, `backend/`, and `frontend/`.

### Full simulated checkout and fulfillment engine

- Good, because the shop would behave like a complete retail application.
- Bad, because it violates the project scope boundary ([requirements §2](../product/requirements.md#out-of-scope)), adds high maintenance cost unrelated to the AI support copilot, and risks blurring simulated data with transaction processing.

## Validation

- **Contract checks:** `pnpm run check` and `pnpm run check:mock` in `contracts/` pass, and contract tests verify that `/v1/shop/cart*` and `POST /v1/shop/orders` allow `customer` only (`403` for `staff`, `manager`, `admin`), require `Origin` and `Idempotency-Key`, and expose no AI fields.
- **Database and privilege tests:** Integration tests verify that `backend seed` deterministically loads all 100 orders from `data/knowledge/mock_orders.json` with intact foreign keys, that `supportiq_app` cannot `DELETE` commerce rows or `UPDATE`/`DELETE` `audit_log_entries` (`SEC-39`), and that customer A cannot read or mutate customer B's cart or orders (`SEC-17`).
- **Guardrail tests (`TEST-26`, FR-04, FR-06, NFR-06):** Pseudonymization unit tests (>= 5 positive and >= 5 negative examples per new pattern) and NFR-06 scans confirm zero raw personal data leaks from `mock_orders.json` orders, and no AI or staff path can create or modify orders or refunds.
- **UI and accessibility tests:** Storybook stories with axe checks (`UI-04`, `UI-32`) and Playwright flows confirm product images load from `/images/products/` under strict CSP (`SEC-23`) and cart + simulated order placement work from 360 px width (`UI-33`).
