# Design: Shop cart, simulated ordering, and commerce schema redesign

- **Status:** Approved
- **Owner:** team
- **Reviewers:** backend engineer, frontend engineer, contracts gatekeeper
- **Last reviewed:** 2026-12-02
- **Related:** [Requirements](../product/requirements.md) (FR-04, FR-06, FR-08, FR-09, FR-11, CST-03, CST-06, NFR-05, NFR-06, NFR-09), [ADR-0038](../decisions/0038-shop-demo-cart-ordering-and-mock-orders-schema.md), [ADR-0013](../decisions/0013-shop-demo-with-read-only-catalog.md), [ADR-0009](../decisions/0009-demo-accounts-and-cookie-sessions.md), [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0012](../decisions/0012-roles-v1.md), [ADR-0014](../decisions/0014-citations-to-order-context.md), [ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md), [contracts v1 design](contracts-v1.md), [backend foundation design](backend-foundation.md), [shop UI design](shop-ui.md), [contract rules](../rules/contracts.md), [security and privacy rules](../rules/security-and-privacy.md), [UI rules](../rules/ui.md)

## Summary

This design extends the `backend` commerce database schema (`r0004`) around the full 100-order dataset in [mock_orders.json](../../data/knowledge/mock_orders.json), replaces the minimal `synthetic-dev-only-v1.json` catalog seed with `demo-accounts-v2.json` plus a deterministic relational loader reading `mock_orders.json` (mounted read-only in local Docker Compose without changing `backend/Dockerfile` or duplicating data), adds local static `.svg` product images under `frontend/public/images/products/`, and adds a PostgreSQL-backed customer shopping cart with simulated non-payment order placement and eligible `processing` order cancellation (`POST /v1/shop/orders/{order_id}/cancellations`) under `/shop`.

This design implements [ADR-0038](../decisions/0038-shop-demo-cart-ordering-and-mock-orders-schema.md) (accepted 2026-12-02).

## Goals and non-goals

### Goals

- Seed all 100 orders (`ORD-1001` through `ORD-1100`) and all linked structured attributes from `data/knowledge/mock_orders.json` deterministically into PostgreSQL while keeping `data/knowledge/mock_orders.json` immutable ([DATA-06](../rules/data-and-ml.md#data-layout)).
- Deduplicate the 100 order-level `PROD-1`..`PROD-100` references into canonical catalog products linked by foreign keys, with a mapping table preserving every source product ID.
- Persist each signed-in customer's shopping cart in PostgreSQL (`cart_items`), scoped strictly to their account ([SEC-17](../rules/security-and-privacy.md#authentication-and-authorization)).
- Allow a signed-in `customer` to place a simulated demo order from their cart without real payment processing or real delivery integration, using an `Idempotency-Key` ([CON-13](../rules/contracts.md#api-conventions), [ERR-15](../rules/errors-and-reliability.md#idempotency)), and immediately view the order and open support tickets on it.
- Display rich order details in `/shop` and `/console` matching `mock_orders.json`: shipping timeline events, carrier and tracking code, payment method and reconciliation status, refund destination and expected timeline, cancellation eligibility/note, and return/warranty windows.
- Serve per-product local static images from `frontend/public/images/products/` through a single design-system `ProductImage` component under strict CSP (`img-src 'self'`, [SEC-23](../rules/security-and-privacy.md#input-and-output-handling)).
- Preserve every AI safety and privacy guardrail: `ai-service` remains read-only with identifier-free `OrderContext` ([SEC-05](../rules/security-and-privacy.md#data-sent-to-llm-providers)), staff/manager/admin never create or mutate orders or refunds (FR-04, FR-06), `audit_log_entries` stays insert-only ([SEC-39](../rules/security-and-privacy.md#audit-log)), and pseudonymization catches every identifier format introduced by `mock_orders.json` (FR-09, NFR-06).

### Non-goals

- Real or simulated payment gateway integration, card validation, billing ledgers, wallets, or webhook callbacks.
- Real carrier integration, background shipment progression jobs, or inventory/stock decrementing.
- Customer sign-up, profile editing, saved shipping addresses, product reviews, promo codes, wishlists, or search/facet engines.
- Allowing `ai-service`, `staff`, `manager`, or `admin` to create, edit, cancel, or refund any order.
- Modifying `data/knowledge/mock_orders.json` in place.

## Background

Inspecting [mock_orders.json](../../data/knowledge/mock_orders.json) (2,507 lines, 100 orders `ORD-1001` through `ORD-1100`) shows the exact structure that the redesigned schema must hold:

- **Order statuses (8 raw values across 5 scenario bands):**
  - `ORD-1001`..`ORD-1025` (25 orders): `Shipping` and `Delivery_Delayed` — include `carrier`, `tracking_code`, `estimated_delivery`, `can_cancel: false`, and `shipping_timeline` (`[{time, status}]`).
  - `ORD-1026`..`ORD-1050` (25 orders): `Processing` (`can_cancel: true`) and `In_Transit` (`can_cancel: false`) — include `carrier`, `can_cancel`, and `cancel_note`.
  - `ORD-1051`..`ORD-1075` (25 orders): `Cancelled` and `Returned` — include `payment_status: "Refund_Processing"`, `refund_amount`, `refund_destination`, `refund_status: "Processing"`, and `expected_refund_time`.
  - `ORD-1076`..`ORD-1090` (15 orders): `Payment_Failed` — include `payment_status: "Failed_Reconciling"`, `transaction_id` (`TIKI-TXN-\d{7}`), and `reconciliation_status`.
  - `ORD-1091`..`ORD-1100` (10 orders): `Delivered` — include `delivery_date` (`YYYY-MM-DD`), `eligible_for_return`, `return_deadline`, `warranty_active`, and `warranty_expiry` (`YYYY-MM-DD`).
- **Products:** `items` lists `PROD-1` through `PROD-100` (a distinct sequential ID per order line), referencing **15 unique `(name, price)` products** in VND (210,000 VND to 7,890,000 VND).
- **Money and shipping cost:** All amounts are integer VND (`minor_units` = 1 VND per ISO 4217). Orders `ORD-1001`..`ORD-1025` have `total_amount = sum(price * quantity) + 22000` (22,000 VND shipping cost); orders `ORD-1026`..`ORD-1100` have `total_amount = sum(price * quantity)` (`0` VND shipping cost).
- **Carriers and tracking codes:** `GHN Express` (`GIAO\d{8}`), `TikiNOW Express` (`TIKI\d{8}`), `Ninja Van` (`NINJ\d{8}`), and `Viettel Post` (`VIET\d{8}`).
- **Payment methods (9 values) and statuses (3 values):** `MoMo E-Wallet`, `Napas ATM Card`, `Visa Credit Card (*8892)`, `Mastercard Credit Card (*1244)`, `Tiki Coins`, `COD (Cash on Delivery)`, `Kredivo Buy Now Pay Later`, `ZaloPay E-Wallet`, and `VNPay-QR Gateway`; `payment_status` values `Captured`, `Pending_COD`, `Refund_Processing`, `Failed_Reconciling` (4 values).
- **Customer IDs and PII anomaly:** Every order carries `customer_id`, `customer_name`, and `phone` (`09xx.xxx.xxx` dot-separated). Twelve orders share `"customer_id": "demo-customer"` with distinct `customer_name` and `phone` values per order, while the remaining 88 orders use unique IDs `cust-1002`..`cust-1099`.

## Design

### Components and responsibilities

| Component | Responsibilities in this design |
|---|---|
| `contracts/` | Bump `backend.openapi.yaml` from `1.4.0` to `1.5.0` (compatible additive change per [CON-19](../rules/contracts.md#evolution)). Add `/v1/shop/cart` endpoints, `POST /v1/shop/orders`, optional `POST /v1/shop/orders/{order_id}/cancellations`, `ShopProductView.image_path`, and optional enriched fields on `ShopOrderView`, `ShipmentView`, and `RefundView`. Add `returned` and `payment_failed` to `OrderStatus.yaml` and `processing` to `RefundStatus.yaml`. Add example files and contract assertions. |
| `backend` | Redesign the commerce schema in a new Alembic migration, update `TRUNCATE_EVERY_TABLE` and `supportiq_app` privileges, replace the commerce seed loader to ingest `data/knowledge/mock_orders.json` deterministically alongside internal demo accounts, implement cart and simulated order use cases with idempotency and audit logging, extend pseudonymization detectors for 4-digit `ORD-` IDs, carrier tracking prefixes, `TIKI-TXN-` IDs, and dot-formatted phones, and keep `OrderContext` strictly allow-listed and identifier-free. |
| `frontend` | Add 15 local static product illustrations under `frontend/public/images/products/`, add a `ProductImage` design-system component with Storybook stories and axe tests ([UI-03, UI-04](../rules/ui.md#design-system-structure)), add `/shop/cart` and top-bar cart link with item count, add Add-to-cart controls on `/shop` and `/shop/products/{product_id}`, render VND amounts with shared formatters ([UI-29](../rules/ui.md#content)), display enriched order timelines/payment/warranty details on `/shop/orders/{order_id}` and `/console`, and remove the "The demo shop has no cart" notice. |
| `ai-service` | No write endpoints, no tools, and no breaking changes. Accepts the new additive enum values in `OrderStatus` and `RefundStatus` via `OrderContext` (backward-compatible per [CON-19, CON-22](../rules/contracts.md#evolution)) and continues returning identifier-free citations ([ADR-0014](../decisions/0014-citations-to-order-context.md)). |

### Redesigned PostgreSQL schema

```mermaid
erDiagram
    customers ||--o| accounts : "linked_account"
    customers ||--o{ cart_items : "holds"
    products ||--o{ cart_items : "referenced_by"
    products ||--o{ product_source_aliases : "maps_from_seed"
    customers ||--o{ orders : "places"
    orders ||--|{ order_lines : "contains"
    products ||--o{ order_lines : "purchased_as"
    orders ||--o| shipments : "shipped_via"
    shipments ||--o{ shipment_events : "tracks"
    orders ||--o| refunds : "refunded_by"
    orders ||--o{ tickets : "subject_of"
    customers ||--o{ tickets : "opens"

    products {
        text product_id PK
        text slug UK
        text name
        text category
        text description
        text image_path
        bigint price_amount_minor
        text price_currency
        boolean is_active
    }
    product_source_aliases {
        text source_product_id PK
        text product_id FK
    }
    customers {
        uuid customer_id PK
        text external_customer_code UK
        text display_name
        text email
        text phone
    }
    accounts {
        uuid account_id PK
        text login_name UK
        uuid customer_id FK
    }
    cart_items {
        uuid customer_id PK
        text product_id PK
        int quantity
        timestamptz added_at
        timestamptz updated_at
    }
    orders {
        text order_id PK
        uuid customer_id FK
        text order_status
        timestamptz placed_at
        bigint shipping_cost_amount_minor
        text shipping_cost_currency
        bigint order_total_amount_minor
        text order_total_currency
        text shipping_address
        text transaction_id UK
        text payment_method
        text payment_status
        text payment_reconciliation_note
        boolean can_cancel
        text cancel_note
        boolean is_eligible_for_return
        text return_deadline_note
        boolean is_warranty_active
        date warranty_expiry_date
        text source_customer_code
        text recipient_name
        text recipient_phone
        text source_kind
    }
    order_lines {
        text order_id PK
        int line_number PK
        text product_id FK
        int quantity
        text source_product_id
        bigint unit_price_minor
    }
    shipments {
        uuid shipment_id PK
        text order_id UK
        text carrier
        text shipment_status
        text tracking_code
        text estimated_delivery_note
        timestamptz estimated_delivery_at
        timestamptz delivered_at
    }
    shipment_events {
        bigint event_id PK
        uuid shipment_id FK
        int sequence_no
        timestamptz occurred_at
        text status_text
    }
    refunds {
        uuid refund_id PK
        text order_id UK
        text refund_status
        bigint refund_amount_minor
        text refund_currency
        text destination
        text expected_refund_time_note
        timestamptz refund_requested_at
        timestamptz updated_at
    }
```

#### Table specifications and data classification (`SEC-03`)

Every column belongs to an explicit data class ([SEC-01](../rules/security-and-privacy.md#data-classification)):

- **`products` (Public / Internal):**
  - Keeps `r0001` columns (`product_id`, `name`, `description`, `category`, `price_amount_minor`, `price_currency`) and adds `slug` (`text NOT NULL UNIQUE`), `image_path` (`text NOT NULL`, validated `^/images/products/[a-z0-9-]+\.(svg|webp|png)$`), and `is_active` (`boolean NOT NULL DEFAULT true`).
- **`product_source_aliases` (Internal):**
  - Maps every sequential `PROD-1`..`PROD-100` from `mock_orders.json` to its canonical `products.product_id`, preserving complete lineage without duplicating catalog rows.
- **`customers` (Confidential):**
  - Keeps `r0001` `uuid` PK (`customer_id`) referenced by `accounts.customer_id` (`uuid UNIQUE REFERENCES customers(customer_id)`) and `tickets.customer_id`, and adds `external_customer_code` (`text UNIQUE`, nullable). Non-login seeded customers (`cust-1012`..`cust-1099`) receive deterministic `uuid5` customer rows with no row in `accounts`.
- **`cart_items` (Confidential):**
  - Composite PK `(customer_id, product_id)` (`uuid` FK to `customers`, `text` FK to `products`).
  - `quantity` (`integer NOT NULL CHECK (quantity BETWEEN 1 AND 99)`), `added_at` (`timestamptz NOT NULL`), `updated_at` (`timestamptz NOT NULL`).
  - Maximum 50 distinct products per cart enforced in the application layer (`422 invalid-request`).
- **`orders` (Confidential):**
  - Keeps `r0001` column names (`order_id`, `customer_id`, `order_status`, `placed_at`, `order_total_amount_minor`, `order_total_currency`, `shipping_cost_amount_minor`, `shipping_cost_currency`, `shipping_address` made nullable, `transaction_id` made nullable with `UNIQUE`), expands `order_status` check to include `returned` and `payment_failed`, and adds `payment_method`, `payment_status`, `payment_reconciliation_note`, `can_cancel`, `cancel_note`, `is_eligible_for_return`, `return_deadline_note`, `is_warranty_active`, `warranty_expiry_date`, `source_customer_code`, `recipient_name`, `recipient_phone`, and `source_kind` (`seeded_mock` | `shop_demo`).
- **`order_lines` (Confidential):**
  - Keeps `r0001` PK `(order_id, line_number)` + `UNIQUE (order_id, product_id)`, and adds nullable `source_product_id` and `unit_price_minor`.
- **`shipments` and `shipment_events` (Confidential):**
  - Keeps `r0001` `uuid` PK `shipment_id`, makes `tracking_code` nullable, and adds `carrier` and `estimated_delivery_note`. Keeps `shipments_delivered_at_exactly_when_delivered` (orders with status `Returned` in `mock_orders.json` have no shipment date, so no `shipments` row is inserted for them).
  - `shipment_events` stores ordered `shipping_timeline` rows with `event_id` identity PK, `shipment_id` FK (`uuid`), `UNIQUE (shipment_id, sequence_no)`, `occurred_at` (`timestamptz`), and `status_text`.
- **`refunds` (Confidential):**
  - Keeps `r0001` `uuid` PK `refund_id`, expands `refund_status` check to include `processing`, and adds `destination` and `expected_refund_time_note`.

#### Database role privileges (`supportiq_app`) and reset

| Table | `supportiq_app` privileges | Notes |
|---|---|---|
| `products`, `product_source_aliases` | `SELECT` | Catalog is managed only by `supportiq_owner` seed/migrations |
| `customers` | `SELECT` | Customer profiles remain read-only (`ADR-0038`) |
| `cart_items` | `SELECT, INSERT, UPDATE, DELETE` | Scoped strictly to authenticated caller's `customer_id` (`SEC-17`) |
| `orders`, `order_lines`, `shipments` | `SELECT, INSERT` (plus column-scoped `UPDATE (order_status, can_cancel)` on `orders`) | Trigger `reject_disallowed_order_update` restricts `supportiq_app` updates strictly to `processing` (`can_cancel = true`) -> `cancelled`; no `DELETE` granted |
| `shipment_events`, `refunds` | `SELECT` | Only seeded timeline events and refunds exist; neither AI nor staff nor customers mutate them (FR-06) |
| `audit_log_entries` | `SELECT, INSERT` | Insert-only trigger unchanged (`SEC-39`); adds `order.placed` and `order.cancelled` event types |

`backend/app/migrations/tables.py` (`TRUNCATE_EVERY_TABLE`) is updated in the same PR to include `cart_items`, `product_source_aliases`, and `shipment_events`, so `backend reset` cleanly truncates and re-seeds every table as `supportiq_owner` ([SEC-32](../rules/security-and-privacy.md#retention-and-exports)).

### Seeding and data normalization from `mock_orders.json`

`backend seed` reads two versioned sources deterministically without modifying or duplicating `data/knowledge/mock_orders.json` (`DATA-06`), and without changing `backend/Dockerfile` or Render's `backend/` build context (in `deploy/local/compose.yaml`, `backend-setup` mounts `../../data/knowledge:/srv/data/knowledge:ro`, and `seed_commands.py` probes `../data/knowledge/mock_orders.json` then `/srv/data/knowledge/mock_orders.json`):

1. `backend/seed/demo-accounts-v2.json` — defines internal accounts (`staff-1`, `staff-2`, `manager-1`, `manager-2`, `admin-1`, `admin-2`), demo customer login accounts (`customer-1`, `customer-2`, `customer-3`), and the 15 canonical catalog product metadata entries (categories, English descriptions, and local `/images/products/<slug>.svg` paths). Passwords still come exclusively from role secret settings, never from JSON files ([ADR-0009](../decisions/0009-demo-accounts-and-cookie-sessions.md), [SEC-09](../rules/security-and-privacy.md#secrets)).
2. `data/knowledge/mock_orders.json` — read verbatim without modifying a single byte ([DATA-06](../rules/data-and-ml.md#data-layout)).

#### Canonical 15-product catalog deduplication

| Canonical `product_id` | Product name in `mock_orders.json` | Category | Unit price (VND) | Local `image_path` |
|---|---|---|---|---|
| `prod-silk-bed-sheet` | Premium Silk Cotton Bed Sheet Set | Home & Bedding | 690,000 | `/images/products/silk-bed-sheet.svg` |
| `prod-ionic-hair-dryer` | Panasonic Negative Ionic Hair Dryer | Personal Care | 680,000 | `/images/products/ionic-hair-dryer.svg` |
| `prod-hunter-running-shoes` | Biti's Hunter Breathable Running Shoes | Footwear | 890,000 | `/images/products/hunter-running-shoes.svg` |
| `prod-robot-vacuum` | Ecovacs Smart Robot Vacuum and Mop | Smart Home | 7,890,000 | `/images/products/robot-vacuum.svg` |
| `prod-vacuum-tumbler` | Lock&Lock 304 Stainless Steel Vacuum Tumbler 800ml | Kitchen & Drinkware | 320,000 | `/images/products/vacuum-tumbler.svg` |
| `prod-digital-air-fryer` | Philips Digital Air Fryer 6.5L | Kitchen Appliances | 1,850,000 | `/images/products/digital-air-fryer.svg` |
| `prod-desktop-fan` | Mini Rechargeable Desktop Fan | Small Appliances | 210,000 | `/images/products/desktop-fan.svg` |
| `prod-power-bank` | Anker 20000mAh 65W Power Bank | Mobile Accessories | 890,000 | `/images/products/power-bank.svg` |
| `prod-mx-master-mouse` | Logitech MX Master 3S Wireless Mouse | Computer Accessories | 1,950,000 | `/images/products/mx-master-mouse.svg` |
| `prod-mx-mechanical-keyboard` | Logitech MX Mechanical Wireless Keyboard | Computer Accessories | 2,780,000 | `/images/products/mx-mechanical-keyboard.svg` |
| `prod-apple-watch-se` | Apple Watch SE 2023 Smartwatch | Wearables | 5,990,000 | `/images/products/apple-watch-se.svg` |
| `prod-nut-milk-carton` | Vinamilk Nut Milk 24-Pack Carton | Groceries | 310,000 | `/images/products/nut-milk-carton.svg` |
| `prod-laptop-backpack` | Premium Waterproof Laptop Backpack | Bags & Travel | 520,000 | `/images/products/laptop-backpack.svg` |
| `prod-sony-earbuds` | Sony WF-1000XM5 Noise-Canceling Bluetooth Earbuds | Audio | 4,650,000 | `/images/products/sony-earbuds.svg` |
| `prod-mens-polo-shirt` | Tiki Trading Premium Men's Polo Shirt | Apparel | 250,000 | `/images/products/mens-polo-shirt.svg` |

If `mock_orders.json` ever contains an unexpected product name or price mismatch, the seed loader fails fast with a validation error rather than silently inventing data ([DATA-12, DATA-13](../rules/data-and-ml.md#validation-at-every-boundary)).

#### Deterministic status and timestamp mapping

| `mock_orders.json` `order_status` | `orders.status` (`OrderStatus`) | `shipments.status` (`ShipmentStatus`) | `refunds.status` (`RefundStatus`) |
|---|---|---|---|
| `Processing` | `processing` | `not_shipped` | Absent |
| `In_Transit` | `shipped` | `in_transit` | Absent |
| `Shipping` | `shipped` | `in_transit` | Absent |
| `Delivery_Delayed` | `shipped` | `delayed` | Absent |
| `Delivered` | `delivered` | `delivered` | Absent |
| `Cancelled` | `cancelled` | Absent | `processing` (from `"Processing"`) |
| `Returned` | `returned` | `delivered` (optional / absent) | `processing` (from `"Processing"`) |
| `Payment_Failed` | `payment_failed` | Absent | Absent |

- `orders.payment_status` maps deterministically to `lower_snake_case`: `captured`, `pending_cod`, `refund_processing`, `failed_reconciling` ([CON-18](../rules/contracts.md#naming)).
- `orders.shipping_cost_minor` is computed directly from `total_amount - sum(item.price * item.quantity)` and validated to be `>= 0`.
- `shipment_events.occurred_at` parses each `shipping_timeline[].time` (`"YYYY-MM-DD HH:MM"`) deterministically as UTC+7 converted to UTC RFC 3339 (`Z`).
- `orders.placed_at` is derived deterministically per `ORD-1001`..`ORD-1100` (from the earliest `shipping_timeline` timestamp minus 1 day, or `delivery_date` minus 4 days, or a fixed base offset for orders lacking timestamps) so repeated seeds produce byte-identical timestamps.

#### Customer and account linkage

- `"demo-customer"` in `mock_orders.json` links to login account `customer-1`, giving `customer-1` immediate visibility of orders spanning every status band (`Shipping`, `Delivery_Delayed`, `Processing`, `In_Transit`, `Cancelled`, `Returned`, `Payment_Failed`, `Delivered`).
- Each of `cust-1002`..`cust-1099` is inserted into `customers` and linked by foreign key to its order(s) (see [Open questions](#open-questions) on whether subsets are also linked to `customer-2` and `customer-3` for multi-customer isolation demos).

### Local product images and shop UI

- **Static assets (`frontend/public/images/products/`):** 15 clean vector SVG product illustrations (one per canonical product), sized to a consistent 4:3 aspect ratio and styled using neutral visual contrast compatible with the light theme. Because they are served from the same origin as `frontend`, no external host is added to the Content Security Policy (`img-src 'self'`, [SEC-23](../rules/security-and-privacy.md#input-and-output-handling)).
- **Design-system component (`UI-02`, `UI-03`, `UI-04`):** Add `ProductImage` under `frontend/src/design-system/components/` with `src`, `alt`, `aspect`, and automatic fallback to the existing neutral box icon if `src` is absent or fails to load. Cover loaded, fallback, and compact thumbnail variants in Storybook with axe checks.
- **New and updated `/shop` screens (extending [shop UI design](shop-ui.md#screens)):**
  - **Top bar:** Add `Cart` link with an accessible item count badge (`Cart (3)`), next to `Products`, `My orders`, and `Support`.
  - **Products (`/shop`) and Product detail (`/shop/products/{product_id}`):** Render `ProductImage`, VND price via shared currency formatter (`UI-29`), quantity selector (`1`–`20`), and an `Add to cart` button. Remove the "The demo shop has no cart" notice.
  - **Cart (`/shop/cart`):** List cart lines with `ProductImage`, unit price, quantity stepper (`-` / `+`), `Remove item` action, subtotal + fixed demo shipping summary (`0 VND` or `22,000 VND`), a simulated payment-method selector (informational label only, e.g. `COD (Cash on Delivery)` / `MoMo E-Wallet (Demo)` — explicitly labeled *"Simulated demo order: no payment is charged and no real delivery occurs"*), and `Place demo order` button. Empty, loading, error, and order-placed states all follow [UI-23, UI-25](../rules/ui.md#states).
  - **Order detail (`/shop/orders/{order_id}`):** Keep the support section unchanged and render the structured fields when present: shipping timeline list, carrier and tracking code, payment method/status and reconciliation note (for `payment_failed`), refund destination and expected time (for `cancelled`/`returned`), return eligibility and warranty expiry (for `delivered`), and (if approved) a `Cancel demo order` confirmation button shown only when `can_cancel` is `true`.

### Flows

#### 1. Add or update an item in the customer cart

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend
    participant BE as backend
    participant DB as PostgreSQL

    Customer->>FE: Choose quantity and click "Add to cart"
    FE->>BE: PUT /v1/shop/cart/items/{product_id} (quantity)
    alt Origin missing or not allowed
        BE-->>FE: 403 forbidden
        FE-->>Customer: Show error banner with trace ID
    else Session missing or expired
        BE-->>FE: 401 unauthenticated
        FE-->>Customer: Redirect to /sign-in, then back to product
    else Signed in as staff, manager, or admin
        BE-->>FE: 403 forbidden
        FE-->>Customer: Show "The shop is for customer accounts"
    else Invalid quantity (<1 or >99) or cart line cap (>50) exceeded
        BE-->>FE: 422 invalid-request
        FE-->>Customer: Show inline validation message
    else Unknown or inactive product_id
        BE-->>FE: 404 not-found
        FE-->>Customer: Show "Product not found"
    else Valid customer request
        BE->>DB: Upsert cart_items (customer_id, product_id, quantity)
        alt Database unavailable or timed out
            DB-->>BE: Error / timeout
            BE-->>FE: 503 not-ready
            FE-->>Customer: Show retryable error with trace ID
        else Committed
            DB-->>BE: Updated cart rows
            BE-->>FE: 200 ShopCartView
            FE-->>Customer: Update cart count badge and show confirmation
        end
    end
```

`PUT /v1/shop/cart/items/{product_id}` is naturally idempotent (sets the exact quantity for that product). `DELETE /v1/shop/cart/items/{product_id}` removes one line and returns `200 ShopCartView` (or `404` if not in cart).

#### 2. Place a simulated demo order from the cart

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend
    participant BE as backend
    participant DB as PostgreSQL

    Customer->>FE: Click "Place demo order" on /shop/cart
    FE->>FE: Generate and retain Idempotency-Key until success or cart change
    FE->>BE: POST /v1/shop/orders (Idempotency-Key, payment_method)
    alt Origin invalid, unauthenticated, or non-customer role
        BE-->>FE: 401 unauthenticated or 403 forbidden
        FE-->>Customer: Redirect to /sign-in or show role error
    else Customer session
        BE->>DB: Begin tx, lock idempotency key record
        alt Same Idempotency-Key and same body already succeeded
            DB-->>BE: Stored 201 response
            BE-->>FE: Original 201 ShopOrderView
            FE-->>Customer: Open /shop/orders/{order_id}
        else Same Idempotency-Key reused with different body
            BE->>DB: Roll back
            BE-->>FE: 409 idempotency-key-reused
            FE-->>Customer: Refresh cart and show error
        else Cart is empty
            BE->>DB: Roll back
            BE-->>FE: 422 invalid-request (violated_rule: cart_empty)
            FE-->>Customer: Show empty cart notice
        else Valid non-empty cart
            BE->>DB: Insert orders (status=processing, can_cancel=true), order_lines, shipments (not_shipped), clear cart_items, insert audit_log_entries (order.placed), store idempotency response, commit
            alt Database unavailable, timed out, or lock wait exceeded
                DB-->>BE: Error / timeout
                BE->>DB: Roll back
                BE-->>FE: 503 not-ready
                FE-->>Customer: Keep Idempotency-Key, show safe-to-retry error
            else Timeout / 502 / 504 at ingress (outcome unknown)
                FE-->>Customer: "Your demo order may have been placed; retrying with the same button is safe"
            else Committed
                DB-->>BE: Commit OK
                BE-->>FE: 201 ShopOrderView
                FE-->>Customer: Clear cart badge and navigate to /shop/orders/{order_id}
            end
        end
    end
```

#### 3. Optional: customer cancels an eligible `processing` order

```mermaid
sequenceDiagram
    actor Customer
    participant FE as frontend
    participant BE as backend
    participant DB as PostgreSQL

    Customer->>FE: Confirm "Cancel demo order" on /shop/orders/{order_id}
    FE->>BE: POST /v1/shop/orders/{order_id}/cancellations (Idempotency-Key)
    alt Origin invalid, unauthenticated, or non-customer role
        BE-->>FE: 401 or 403
    else Order does not exist or belongs to another customer
        BE-->>FE: 404 not-found (SEC-17)
    else Order has can_cancel = false or status != processing
        BE-->>FE: 409 order-not-cancellable
        FE-->>Customer: Refresh order view and explain why it cannot be cancelled
    else Eligible own processing order
        BE->>DB: Begin tx, set status='cancelled', can_cancel=false, insert audit_log_entries (order.cancelled), store idempotency response, commit
        alt DB error / timeout
            BE-->>FE: 503 not-ready
        else Committed
            BE-->>FE: 201 ShopOrderView
            FE-->>Customer: Update status badge to Cancelled
        end
    end
```

### Data and contracts

All contract changes follow [CON-01](../rules/contracts.md#contract-first-process) and are backward-compatible ([CON-19](../rules/contracts.md#evolution)), bumping `contracts/backend.openapi.yaml` from `1.4.0` to `1.5.0`:

#### New operations in `contracts/backend.openapi.yaml`

| `operationId` | Method and path | Roles | `Idempotency-Key` | Responses |
|---|---|---|---|---|
| `getShopCart` | `GET /v1/shop/cart` | `customer` | No | `200 ShopCartView`, `401`, `403`, `500`, `503` |
| `upsertShopCartItem` | `PUT /v1/shop/cart/items/{product_id}` | `customer` | No (idempotent PUT) | `200 ShopCartView`, `401`, `403`, `404`, `422`, `500`, `503` |
| `deleteShopCartItem` | `DELETE /v1/shop/cart/items/{product_id}` | `customer` | No (idempotent DELETE) | `200 ShopCartView`, `401`, `403`, `404`, `500`, `503` |
| `createShopOrder` | `POST /v1/shop/orders` | `customer` | Yes | `201 ShopOrderView`, `401`, `403`, `409`, `422`, `500`, `503` |
| `cancelShopOrder` *(optional — see [Open questions](#open-questions))* | `POST /v1/shop/orders/{order_id}/cancellations` | `customer` | Yes | `201 ShopOrderView`, `401`, `403`, `404`, `409`, `422`, `500`, `503` |

#### Additive schema changes

- `contracts/schemas/OrderStatus.yaml`: add `returned` and `payment_failed` to the enum (compatible additive response values per [CON-19, CON-22](../rules/contracts.md#evolution)).
- `contracts/schemas/RefundStatus.yaml`: add `processing` to the enum (matching `mock_orders.json` `"Processing"` without inventing a different status).
- `ShopProductView`: add `image_path` (string, relative `/images/products/...`, Data class: Public).
- `ShopCartView` & `ShopCartItemView`: `items` (`product_id`, `name`, `image_path`, `unit_price`, `quantity`, `line_total`), `item_count`, `subtotal` (`Money`).
- `ShopOrderView` (and `ConsoleOrderView` for ticket workspace parity): add optional structured fields matching `mock_orders.json` (`payment_method`, `payment_status`, `payment_transaction_id`, `payment_reconciliation_note`, `can_cancel`, `cancel_note`, `is_eligible_for_return`, `return_deadline_note`, `is_warranty_active`, `warranty_expiry_date`) and enrich `ShipmentView` with optional `carrier`, `estimated_delivery_note`, and `timeline_events` (`[{occurred_at, status_text}]`), and `RefundView` with optional `destination` and `expected_refund_time_note`.
- `OrderContext.yaml` (`backend` ↔ `ai-service`): keeps **zero identifiers** (`SEC-05`). `order_status` and `refund_status` automatically accept the expanded shared enums. Adding optional non-identifying booleans (`can_cancel`, `is_eligible_for_return`, `is_warranty_active`) to `OrderContext` is deferred to a separate `ai-service` contract/grounding proposal so `ai-service` and evaluation baselines stay undisturbed in this rollout.

### Errors and guardrails

| Failure mode or threat | Where enforced | System behavior | Guardrail / Rule |
|---|---|---|---|
| `ai-service`, `staff`, `manager`, or `admin` calls a cart or order write endpoint | `backend` application layer + OpenAPI `x-supportiq-roles` | Returns `403 forbidden`; no state changes | FR-04, FR-06, SEC-16 |
| Customer A reads, mutates, or cancels Customer B's cart or order | `backend` ownership check (`customer_id = session.customer_id`) | Cart uses caller's `customer_id` implicitly; order endpoints return `404 not-found` | SEC-17 |
| Cross-site request attempts to modify cart or place order | `backend` `Origin` middleware before auth | Returns `403 forbidden` | ADR-0009, SEC-23 |
| Customer double-clicks "Place demo order" or retries after 502/504 | `backend` `idempotency_keys` unique index | Returns original `201 ShopOrderView` without creating a second order; mismatched payload returns `409 idempotency-key-reused` | CON-13, ERR-15 |
| Customer attempts to place an order with an empty cart or invalid quantity | `backend` validation | Returns `422 invalid-request` (`ProblemDetails`) | CON-12, SEC-21 |
| Customer attempts to cancel a shipped, delivered, or already cancelled order | `backend` state check (`can_cancel = true` and `status = processing`) | Returns `409 order-not-cancellable` | CON-11 |
| Customer message cites `ORD-1001`, `GIAO60929647`, `TIKI-TXN-7296605`, or `0938.242.854` | `backend` pseudonymization + pre-send check | Replaced with `[ORDER_ID_n]`, `[TRACKING_ID_n]`, `[PHONE_n]`, or fails closed with `pseudonymization_failed` | FR-09, SEC-36, ADR-0010, ADR-0029 |
| Product image references an external URL or fails to load | `backend` regex check + `frontend` CSP (`img-src 'self'`) + `ProductImage` fallback | Rejected at seed/schema; broken local asset falls back to neutral icon | SEC-23, UI-02 |
| `supportiq_app` attempts to `DELETE` orders or `UPDATE`/`DELETE` `audit_log_entries` | PostgreSQL role grants + insert-only trigger | Rejected by PostgreSQL permission/trigger error | SEC-39, NFR-09 |

## Alternatives considered

1. **Store the cart in browser `localStorage` and keep `backend` commerce read-only:** Rejected because the team explicitly chose PostgreSQL persistence so cart items survive across devices/browsers and convert atomically into real database rows in `orders` for end-to-end support ticket testing.
2. **Keep the v1 `orders` table unchanged and dump extra `mock_orders.json` fields into a `jsonb` blob:** Rejected because a clean relational schema with typed columns, foreign keys (`product_source_aliases`, `shipment_events`), and explicit check constraints enforces data integrity, supports clean SQL queries, and maps directly to typed OpenAPI schemas without untyped blobs.
3. **Host product photos on an external CDN or image URLs:** Rejected because external image origins weaken CSP (`SEC-23`), break offline local runs (`deploy/local/local-run.sh`), and introduce licensing/availability dependencies. Local assets in `frontend/public/images/products/` stay self-contained and deterministic.

## Testing and evaluation

Following [TEST-01](../rules/testing.md#required-tests-per-change) and [TEST-26](../rules/testing.md#guardrail-tests):

- **Contract tests (`contracts/`):** `pnpm run check` and `pnpm run check:mock` pass; custom OpenAPI assertions verify that `/v1/shop/cart*` and `POST /v1/shop/orders` allow `customer` only, require `Idempotency-Key` on `POST` writes, forbid unknown request properties (`additionalProperties: false`), and expose no AI fields in `/v1/shop/`.
- **Backend unit tests (`uv run pytest tests/unit`):**
  - Seed normalization unit tests verifying all 100 `mock_orders.json` rows map to 15 canonical products, valid non-negative shipping costs, and deterministic statuses/timestamps.
  - Pseudonymization detector unit tests with at least 5 positive and 5 negative cases per new/updated pattern (`ORD-\d{4,5}`, `GIAO|TIKI|NINJ|VIET\d{8}`, `TIKI-TXN-\d{7}`, dot-separated Vietnamese phones) per [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md#detection) and [ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md).
- **Backend integration & guardrail tests (`uv run pytest` against PostgreSQL 17):**
  - Migration up/down + `backend seed` + `backend reset` determinism check (100 orders, 15 products, 100 `product_source_aliases`, all `shipment_events` and `refunds` linked with intact FKs).
  - Cart CRUD, empty-cart `422`, atomic cart-to-order creation, idempotency replay (`201`) and conflict (`409`), and optional cancellation (`201` / `409`).
  - Role & object-level access tests (`403` for `staff`/`manager`/`admin` on cart/order writes; `404` for cross-customer order reads/cancellations; `supportiq_app` denied `DELETE` on `orders` and `UPDATE`/`DELETE` on `audit_log_entries`).
  - Schemathesis contract conformance suite passes against the updated `backend.openapi.yaml`.
- **Frontend tests (`pnpm run check` and `pnpm test`):**
  - Storybook stories and automated axe accessibility checks (`UI-04`, `UI-32`) for `ProductImage`, cart list/empty/error states, and enriched order detail views.
  - Playwright E2E flows covering browse catalog with local images → add items to cart → reload page (verifying PostgreSQL persistence) → place demo order → open new order → create support ticket → staff/manager review in `/console`.
- **Evaluation impact:** No change to the intent classifier, KB, retrieval index, or prompts. Re-run NFR-06 personal-data leak checks with sampled `mock_orders.json` order IDs, tracking codes, transaction IDs, and phone numbers to confirm 0% leakage.

## Observability

- **Audit log (`SEC-39`):** Add two insert-only event types written in the same transaction as the state change:
  - `order.placed`: records `actor_account_id`, `order_id`, `item_count`, `total_minor`, `currency`, and `trace_id` (Internal identifiers and counts only — no customer name, phone, or product text).
  - `order.cancelled` *(if self-cancellation is enabled)*: records `actor_account_id`, `order_id`, `previous_status`, `trace_id`.
- **Structured telemetry (`LOG-29`):** Log `shop.cart.updated`, `shop.order.placed`, and `shop.order.cancelled` with `trace_id`, `order_id` omitted or hashed per [LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry), `item_count`, and latency. Never log `customer_name`, `phone`, `recipient_phone`, `payment_transaction_id`, or raw `tracking_code`.
- **Tracing:** Standard W3C `traceparent` propagation applies to every new `/v1/shop/` operation.

## Security and privacy

- **Data classification (`SEC-01`–`SEC-03`):** `products` and `/images/products/*` are Public/Internal; `customers`, `cart_items`, `orders`, `order_lines`, `shipments`, `shipment_events`, and `refunds` are Confidential and never appear in logs or telemetry.
- **Object-level access (`SEC-17`):** Cart endpoints derive `customer_id` exclusively from the authenticated session (never from a path or body parameter). Order reads/cancellations filter by `(order_id, customer_id)` and return `404` for another customer's order.
- **CSRF protection (`ADR-0009`):** All state-changing cart/order endpoints (`PUT`, `DELETE`, `POST`) enforce the `Origin` header allow-list before authentication.
- **Pseudonymization updates (`FR-09`, `ADR-0010`, `ADR-0029`):**
  - Order IDs: match 4-digit and 5-digit `ORD-\d{4,5}` (currently `mock_orders.json` uses `ORD-1001`..`ORD-1100`).
  - Tracking & transaction IDs: match `(?:TRK-\d{10}|(?:GIAO|TIKI|NINJ|VIET)\d{8}|TIKI-TXN-\d{7})` under `[TRACKING_ID_n]` / `[ORDER_ID_n]`, plus add `orders.payment_transaction_id`, `shipments.tracking_code`, `orders.recipient_name`, and `orders.recipient_phone` to the ticket's known-values list (Step 2 of ADR-0010).
  - Phone numbers: verify existing dot-separated phone regex covers `0938.242.854` (10 digits with `.` separators) and add explicit regression tests.
- **Security review (`SEC-35`, `WF-15`):** Because this change touches authorization, database privileges, audit log events, and pseudonymization detectors, the implementation PRs require two approvals.

## Rollout

Changes land in four small, independently reviewable PRs ([WF-11](../rules/workflow.md#pull-requests), [CON-01](../rules/contracts.md#contract-first-process)):

1. **PR 1 — Design approval (this PR):** Review and resolve [Open questions](#open-questions), accept [ADR-0038](../decisions/0038-shop-demo-cart-ordering-and-mock-orders-schema.md) (renumbering to `ADR-0039` if PR #77 merges first), mark `ADR-0013` as superseded, approve this design doc, and update `docs/product/requirements.md`, `docs/glossary.md`, and `docs/design/contracts-v1.md`.
2. **PR 2 — Contracts (`contracts/`):** Bump `backend.openapi.yaml` to `1.5.0`, update `OrderStatus.yaml` and `RefundStatus.yaml`, add cart/order endpoints, examples, CHANGELOG entry, and contract tests; verify `pnpm run check` and `pnpm run check:mock`.
3. **PR 3 — Backend (`backend/`):** Add Alembic schema migration + `supportiq_app` privileges, replace commerce seed with `mock_orders.json` + `demo-accounts-v2.json` loader, implement cart and simulated order endpoints, extend pseudonymization detectors, regenerate contract models (`uv run datamodel-codegen`), and update unit/integration/Schemathesis tests.
4. **PR 4 — Frontend (`frontend/`):** Add local SVG images in `frontend/public/images/products/`, add `ProductImage` to the design system with Storybook stories, update `UI-38` in `docs/rules/ui.md`, regenerate the TypeScript API client, implement `/shop/cart`, Add-to-cart, simulated order placement, VND formatting, and enriched order views, and update Playwright E2E tests.

**Rollback:** In local or demo environments, reverting to the prior release and running `backend reset --yes` as `supportiq_owner` restores the previous schema and seed state cleanly.

## Resolved decisions (approved 2026-12-02)

1. **ADR numbering:** Kept `ADR-0038` (to be renumbered to `ADR-0039` only if PR #77 merges first).
2. **Customer account linkage:** `"demo-customer"` outside the `customer-2`/`customer-3` slices (13 orders) links to `customer-1`; `ORD-1002`..`ORD-1006` (5 orders) link to `customer-2`; `ORD-1007`..`ORD-1011` (5 orders) link to `customer-3` (with `source_customer_code`, `recipient_name`, and `recipient_phone` preserved on `orders`), and all remaining `cust-*` orders link to deterministic `uuid5` `customers` rows without `accounts` rows (80 customers total).
3. **Canonical product deduplication:** `PROD-1`..`PROD-100` deduplicate into 15 canonical catalog products with `product_source_aliases`.
4. **Customer self-cancellation:** `POST /v1/shop/orders/{order_id}/cancellations` (`cancelShopOrder`) is included for the order owner when `order_status = 'processing'` and `can_cancel = true`.
5. **Brand text:** Strings in `data/knowledge/mock_orders.json` (`"Tiki"`, `"Tiki Trading"`, `"TikiNOW Express"`) stay verbatim (`DATA-06`, `CST-02`).
6. **Local product images:** Provided as 15 custom vector `.svg` files in `frontend/public/images/products/`.

## Open questions

None remaining for v1 implementation; re-evaluate only if `OrderContext` needs boolean flags (`can_cancel`, `is_eligible_for_return`, `is_warranty_active`) exposed to `ai-service` in a follow-up PR.
