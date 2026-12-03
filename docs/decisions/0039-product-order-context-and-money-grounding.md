# ADR-0039: Order line product facts and currency-formatted amounts in `OrderContext`

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Team (approved on 2026-12-03)
- **Related:** [Requirements](../product/requirements.md) (FR-02, FR-03, FR-09, NFR-04, NFR-06, ESC-04), [ADR-0010](0010-pseudonymization-and-egress-control.md), [ADR-0014](0014-citations-to-order-context.md), [ADR-0038](0038-shop-demo-cart-ordering-and-mock-orders-schema.md), [security rules](../rules/security-and-privacy.md#data-sent-to-llm-providers), [testing rules](../rules/testing.md#guardrail-tests), [design doc](../design/product-context-retry-draft-and-staff-recovery.md)

## Context

- Under [SEC-05](../rules/security-and-privacy.md#data-sent-to-llm-providers) and [`OrderContext.yaml`](../../contracts/schemas/OrderContext.yaml), `backend` sends `ai-service` at most ten scalar order-level fields (`order_status`, `placed_at`, `order_total`, `shipping_cost`, `shipment_status`, `estimated_delivery_at`, `delivered_at`, `refund_status`, `refund_amount`, `refund_requested_at`) with `additionalProperties: false` and explicitly excludes order line items (`order_lines`).
- Furthermore, `ai-service` strips all three monetary fields (`order_total`, `shipping_cost`, `refund_amount`) before building LLM prompt facts ([`ai-service` README](../../ai-service/README.md)), because `Money` encodes `amount_minor` in ISO 4217 minor units and no currency exponent table was included in a release yet.
- As observed in live testing, when a customer asks about the specific shipping cost of their order (`TCK-1001`) or about the product(s) inside their order (`TCK-1002`), Gemini receives neither the ordered items nor the `shipping_cost` amount and therefore falls back to generic KB policy ranges or cannot cite order product facts.
- At the same time, [FR-09](../product/requirements.md#4-functional-requirements), [NFR-06](../product/requirements.md#5-quality-requirements), and [SEC-04](../rules/security-and-privacy.md#data-sent-to-llm-providers) strictly forbid sending customer or personal data (`display_name`, `email`, `phone`, `shipping_address`, `recipient_name`, `recipient_phone`, `customer_id`, `order_id`, `product_id`, `tracking_code`, `transaction_id`, `destination`) to `ai-service` or external LLM providers.
- Catalog `Product` records (`name`, `category`, `price`) are classified as `Public` in [ADR-0038](0038-shop-demo-cart-ordering-and-mock-orders-schema.md) and [contracts v1](../design/contracts-v1.md#simulated-commerce-data-owned-by-backend), and [ADR-0010](0010-pseudonymization-and-egress-control.md#detection) already excludes catalog product names from NER pseudonymization.

## Decision drivers

1. **Privacy and safety:** zero customer PII, personal identifiers, addresses, or internal IDs leave `backend` to `ai-service` or the LLM provider (`FR-09`, `NFR-06`, `SEC-04`).
2. **Traceability and groundedness:** every order product fact or monetary fact stated in a draft must carry a verifiable [ADR-0014](0014-citations-to-order-context.md) `order_context` citation checked deterministically (`FR-03`, `TEST-26`).
3. **Contract compatibility and clarity:** additive, backward-compatible changes under `CON-19` and `CON-22` with explicit data classes (`SEC-03`).
4. **Latency and token cost:** bounded item metadata so prompt size and p95 latency stay within `NFR-08`.

## Considered options

1. Keep `OrderContext` unchanged (ten scalar fields, no line items, and amounts dropped in `ai-service`).
2. Extend `OrderContext` with non-identifying product line summaries (`items`), add an ISO 4217 currency minor-unit formatting table in `ai-service` for monetary `OrderContext` fields (`order_total`, `shipping_cost`, `refund_amount`, item `unit_price`), and add `order_items` to `OrderContextField` while keeping all user information excluded.
3. Forward the customer profile and full order record (including IDs, addresses, and user profile fields, with or without placeholders) to `ai-service`.

## Decision

We will adopt option 2. The statements below take effect once accepted:

```mermaid
flowchart LR
    BE["backend Order + Catalog"] -->|"SEC-04 / SEC-05 filter"| OC["OrderContext (no PII, no IDs)"]
    OC -->|"items + Money + statuses + dates"| AI["ai-service prompt builder"]
    AI -->|"ISO 4217 table formats Money"| OF["OrderFacts: S_n order_items, shipping_cost, ..."]
    OF -->|"Gemini draft + [S_n]"| GC{"ADR-0014 grounding check"}
    GC -->|"value matches item or amount"| OUT["DraftReady with order_context citations"]
    GC -->|"mismatch"| FAIL["NoDraft: grounding_failed"]
```

1. **No user information or identifiers in `OrderContext` (`SEC-04`, `SEC-05`).** Customer names, emails, phones, addresses, payment transaction IDs, tracking codes, order IDs, customer IDs, and `product_id` values MUST NOT be added to `OrderContext`. Requests must never embed user profile data (neither raw nor pseudonymized).
2. **Non-identifying product lines in `OrderContext`.** `OrderContext` gains an optional `items` array (maximum 50 items, matching `MAX_CART_DISTINCT_ITEMS`). Each item carries `product_name` (required, string, Confidential in order context though derived from a Public catalog name), `quantity` (required integer >= 1, Confidential), and optional `category` (string, Public) and `unit_price` ([`Money.yaml`](../../contracts/schemas/Money.yaml), Confidential). `product_id` and `image_path` are excluded. Note that `OrderContext.minProperties: 1` remains intact; empty orders omit `items`.
3. **Currency-formatted monetary amounts in `ai-service`.** `ai-service` introduces a versioned or code-pinned ISO 4217 minor-unit exponent mapping for supported currencies (including `VND` exponent `0` and `USD`/`EUR`/`GBP`/`SGD` exponent `2`) so `shipping_cost`, `order_total`, `refund_amount`, and item `unit_price` format deterministically into human-readable amount strings (for example `22,000 VND` and `$22.00`). Unsupported currency codes are omitted from prompt `order_facts` safely rather than mis-scaled.
4. **Grounded `order_items` and money citations (`ADR-0014`).** [`OrderContextField.yaml`](../../contracts/schemas/OrderContextField.yaml) adds `order_items`.
   - `ai-service` exposes one `OrderFact` entry (`field="order_items"`) per item in `OrderContext.items` (carrying `product_name`, `quantity`, optional `category`, and formatted `unit_price`) and passes formatted `order_total`, `shipping_cost`, and `refund_amount` facts using their existing `OrderContextField` names.
   - The `ai-service` grounding check verifies that any segment citing an `order_items` `source_id` states that item's `product_name` (and if citing a numeric amount for `shipping_cost`, `order_total`, or `refund_amount`, matches the formatted or minor-unit-canonical amount).
   - In `backend`, `CitationView` continues to return `value: string | Money` (`CON-19` compatible): for `order_items`, `backend` populates `value` as a deterministic summary string of the sent `items` (for example `"Mini Rechargeable Desktop Fan x 1 (210,000 VND)"`), never exposing `product_id`.
5. **KB routing remains governed by `ESC-04` ([ADR-0014](0014-citations-to-order-context.md), statement 3).** Neither `order_items` nor formatted monetary facts count as policy evidence for routing. Questions whose retrieved KB documents are missing, expired, or conflicting, or whose active intent is outside the 12 in-scope intents (`ESC-02`), still abstain or abstain into manual handling.

## Consequences

### Positive

- Drafts for in-scope questions (`shipping_costs`, `track_order`, `return_product`, `cancel_order`, `request_refund`) can accurately name purchased products, quantities, unit prices, and exact `shipping_cost` / `order_total` / `refund_amount` values with verifiable `order_context` citations.
- Zero user PII or internal identifiers cross into `ai-service` or external LLM payloads (`FR-09`, `NFR-06`).
- `CitationView` preserves its existing union type `string | Money`, avoiding breaking changes in `frontend` consumers (`CON-22`).

### Negative

- **Grounded prompt compatibility (`DATA-38`, `DATA-56`):** The active prompt `grounded-v4` reads `order_facts` dynamically (`{source_id, field, value}`), so `order_items` and formatted amounts work cleanly with the pinned `release-2026-12-01-01` archive without invalidating its SHA-256 manifest, while prompt text refinements can follow in a future release manifest.
- A PR changing prompt source files (`grounded-v5`+) still requires a new candidate release through the offline evaluation gate (`DATA-56`, `DATA-57`).
- Orders with unsupported currency codes still omit monetary facts until added to the ISO 4217 exponent map.
- Prompt token count increases slightly with item count (`<= 50` items), requiring NFR-08 latency and cost re-measurement.

### Follow-ups

- Create and approve the [design doc](../design/product-context-retry-draft-and-staff-recovery.md).
- Execute `CON-01` contract changes (`ai-service.openapi.yaml`, `backend.openapi.yaml`, `OrderContext.yaml`, `OrderContextField.yaml`, examples, and `CHANGELOG.md`).
- Update [SEC-05](../rules/security-and-privacy.md#data-sent-to-llm-providers), [contracts v1](../design/contracts-v1.md), and [`ai-service` README](../../ai-service/README.md) when accepted and implemented.

## Pros and cons of the options

### Option 1: Keep `OrderContext` unchanged

- Good, because no contract, grounding, or release manifest work is needed.
- Bad, because the AI cannot name ordered products or state order-specific `shipping_cost` and `order_total` facts, forcing manual lookup on routine inquiries.

### Option 2: Non-identifying `items`, currency exponent table, and `order_items` citations

- Good, because it answers product-specific and shipping-cost questions with `ADR-0014` grounded citations while keeping user PII 100% inside `backend`.
- Bad, because it spans `contracts/`, `backend/`, `ai-service/`, and a release gate run, and adds minor prompt tokens per line item.

### Option 3: Forward customer profile and raw order data

- Good, because `ai-service` would have every database column at hand.
- Bad, because it directly violates `FR-09`, `NFR-06`, `SEC-04`, and `SEC-05`, and sending masked user PII (`[NAME_1]`, `[ADDRESS_1]`) adds zero factual value while increasing leakage risk.

## Validation

- Guardrail tests (`TEST-26`): capture requests sent by `backend` to `ai-service` and payloads sent by `ai-service` to the fake Gemini client for orders containing seeded customer names, emails, phones, addresses, `order_id`, and `product_id`; assert zero raw PII or IDs appear.
- Unit and grounding tests: verify `ai-service` rejects drafts citing an `order_items` or `shipping_cost` source whose text contradicts the item product name or amount (`grounding_failed`), and accepts valid citations for both `VND` (exponent 0) and `USD` (exponent 2) amounts.
- Contract tests (`pnpm run check`, `pnpm run check:mock`) and offline evaluation gate (`NFR-03`, `NFR-04`, `NFR-06`, `NFR-08`) pass on the new candidate release before publishing.
- Revisit if orders commonly carry product attributes beyond name/category/quantity/unit price (such as variant SKU options) or unsupported currencies.
