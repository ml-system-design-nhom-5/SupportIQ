# ADR-0040: The shared order file as the source of the commerce seed

- **Status:** Proposed
- **Date:** 2026-12-03
- **Deciders:** Project lead
- **Related:** [requirements §8](../product/requirements.md#8-open-questions), [ADR-0010](0010-pseudonymization-and-egress-control.md#detection), [ADR-0013](0013-shop-demo-with-read-only-catalog.md), [ADR-0021](0021-repository-layout-and-ai-ml-migration.md#large-files-and-data), [ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main), [contracts v1 design](../design/contracts-v1.md#simulated-commerce-data-owned-by-backend), [backend foundation design](../design/backend-foundation.md#seed-and-reset), [KB v2.1](../../data/raw/kb/v2.1/README.md), [data and ML rules](../rules/data-and-ml.md) (DATA-03, DATA-04, DATA-06, DATA-09, DATA-23)

## Context

Groups 2 and 5 agreed on one shared order file, whose origin and approval are not confirmed ([requirements §8](../product/requirements.md#8-open-questions)). On 2026-11-05 the project lead decided that `backend` seeds its own `synthetic-dev-only` commerce model, and that adopting the shared file is a separate contract change ([contracts v1 design, Simulated commerce data](../design/contracts-v1.md#simulated-commerce-data-owned-by-backend)). On 2026-12-02 the project lead decided that the shared file becomes the source of the commerce data of `backend`, used in the shop, the console, and the order context.

No accepted ADR stands in the way. [ADR-0021](0021-repository-layout-and-ai-ml-migration.md#where-the-code-of-main-goes) said that the file "is not the commerce data of `backend`", but [ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md#passages-of-other-adrs-that-this-adr-replaces), item 1, replaced that table.

Checked on 2026-12-03 on `build/shared-orders` at `98c655a`:

- **The file.** [`data/knowledge/mock_orders.json`](../../data/knowledge/mock_orders.json): 74,532 bytes, CRLF line ends, SHA-256 `DBECDA05A6A05260BCC2B06E6373A0B22C7ABA431C6A603A3A82D16ACED643CB`, added to `main` by `e75638d` on 2026-11-04. It is a kept part of `main` ([ADR-0028, Kept parts of `main`](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main), statement 1) and keeps every byte ([ADR-0021, Large files and data](0021-repository-layout-and-ai-ml-migration.md#large-files-and-data), statement 3). Four manifests pin its path and SHA-256: `data/benchmarks/system/v1/`, `system/v2/acceptance/`, `system/v2/dev/`, and `autoeval/v1/`. Editing it would edit the input of frozen test sets ([DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol)).
- **What it holds.** 100 orders of 86 customer IDs: `demo-customer` owns 15 orders, and every other customer owns one. Each order has one product line, with a quantity of 1 or 2. The 100 product IDs name 15 products, and each product has one price. Amounts are whole VND. Statuses: `Shipping` 20, `In_Transit` 12, `Delivery_Delayed` 5, `Processing` 13, `Delivered` 10, `Returned` 13, `Cancelled` 12, `Payment_Failed` 15. The fields depend on the status.
- **What the seed model needs and the file does not give.** The seed model of [`seed.py`](../../backend/app/commerce/adapters/seed.py) and the formats of the [backend foundation design, Tables](../design/backend-foundation.md#tables):

  | Seed model | The file |
  |---|---|
  | `ORD-` and five digits | `ORD-1001`: four digits, 100 of 100 orders |
  | `TRK-` and ten digits on every shipment | `GIAO`, `TIKI`, `VIET`, or `NINJ` and eight digits, on the 25 `Shipping` and `Delivery_Delayed` orders only |
  | `TXN-` and eight digits on every order | `TIKI-TXN-` and seven digits, on the 15 `Payment_Failed` orders only |
  | Phone `+84 93 824 2854` | `0938.242.854`, 100 of 100 |
  | UUID `customer_id` | `demo-customer`, `cust-1002` |
  | `placed`, `processing`, `shipped`, `delivered`, `cancelled`; shipment and refund statuses apart | 8 order statuses in one field; refund status `Processing` only |
  | `placed_at`, `shipping_cost`, `shipping_address`, customer `email`, product `category` and `description` | Absent |
  | Times with a time zone | Text such as "Within 1-2 business days"; `delivery_date` without a time |

- **Contradictions inside the file.**
  - The 15 orders of `demo-customer` carry 15 names and 15 phones.
  - The 25 `Shipping` and `Delivery_Delayed` orders share one `shipping_timeline`, whose last event is "out for delivery" on 2026-10-21 at 08:15. On 17 of them, it names a Tiki courier although `carrier` is GHN Express, Viettel Post, or Ninja Van.
  - `ORD-1015` and `ORD-1025` are `Delivery_Delayed`, but their estimate is "Today, before 18:00 (TikiNOW)".
  - `ORD-1004`, `ORD-1005`, and `ORD-1017` are paid by card or e-wallet but are `Pending_COD`. The cash-on-delivery orders `ORD-1020`, `ORD-1022`, `ORD-1023`, `ORD-1026`, and `ORD-1034` are `Captured` before delivery.
  - The 12 `In_Transit` orders have no tracking code, although `POL-ORD-001` of KB v2.1 gives one in that status.
  - The 10 `Delivered` orders all say "18 days remaining", for delivery dates from 2026-10-10 to 2026-10-18, and all have the warranty end date 2027-10-15.
- **Gaps against the seed's own rule.** The seed covers every order, shipment, and refund status ([backend foundation design, Seed and reset](../design/backend-foundation.md#seed-and-reset)), and `test_seed_covers_every_order_shipment_and_refund_status` of [`test_seed.py`](../../backend/tests/integration/composition_root/test_seed.py) checks it. The file has no lost parcel and no refund that is `requested`, `under_review`, `rejected`, or `paid`. It also has no partial refund (`refund_amount` equals `total_amount` on 25 of 25 refunds), no delivered order outside the 30-day return window of `POL-RET-001`, and no order with two products.
- **Payment data.** `payment_method` holds the last four card digits on 34 orders. The seed model and `OrderContext` have no payment field, and [SEC-04](../rules/security-and-privacy.md#data-sent-to-llm-providers) forbids card digits in prompts ([contracts v1 design, Open questions](../design/contracts-v1.md#open-questions)).
- **Brand.** KB v2.1 renamed "Tiki" to "Demo Shop", and "Tiki Trading" to "Demo Shop" ([KB v2.1, The rules of the change](../../data/raw/kb/v2.1/README.md#the-rules-of-the-change), rule 2). The file still names Tiki in one product name, "Tiki Trading Premium Men's Polo Shirt", and in carrier, payment, and free-text fields.
- **Who reads the order IDs of the file.** The eval cases name 11 order IDs, from `ORD-1001` to `ORD-1100`, and use `ORD-1002` as the order of another customer. No code of `eval/` calls the API of `backend`: it calls only paths of `ai-service` (`/v1/analyses`, `/v1/drafts`, `/v1/manifest`, `/v1/asset-versions`, `/v1/kb-documents/…`), and each case that names an order carries its own order context.
- **Who reads the seed.** `backend seed` and `backend reset` load `SEED_FILE` of [`seed_commands.py`](../../backend/app/composition_root/seed_commands.py), [`synthetic-dev-only-v1.json`](../../backend/seed/synthetic-dev-only-v1.json). So do `test_seed.py` and `test_schemathesis.py`. `test_leak_forms_of_round_1.py` and the named-entity trial read the same file as a fixture; the frozen cases of the leak forms name its orders `ORD-20901` to `ORD-20904`. The format constants (`ORDER_ID_PATTERN`, `TRACKING_CODE_PATTERN`, `TRANSACTION_ID_PATTERN`) both validate the seed and drive step 3 of detection ([ADR-0010, Detection](0010-pseudonymization-and-egress-control.md#detection)).
- **Product names and the name rules.** A prototype of the conversion, run outside the tree on 2026-12-03 without the added orders of [Conversion rules](#conversion-rules), statement 9, passes the seed models of `backend` with its order IDs zero-prefixed for the check, and the checks of [Checks](#checks), statement 1, third item, find no problem in it. On its 15 product names, each as written, in title case, after a quantity, in a sentence, and shortened to two words in an English and a Vietnamese sentence, the name and address rules find nothing in 90 texts. Detections of those rules on a product name of the catalog are also dropped (`drop_product_names`).

## Decision drivers

1. **Safety:** the shared file and every frozen test set keep every byte ([DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol)); no card digits enter the seed; every identifier of the seed stays detectable without a change to a detector or an ID format.
2. **Correctness:** every seeded fact agrees with the shared file, with the rest of the seed, and with KB v2.1, so no contradiction reaches the console or the order context.
3. **Traceability:** each seeded value comes from a field of the shared file or from a named rule, and the app and the eval cases name the same orders.
4. **Coverage:** the seed still covers every order, shipment, and refund status.
5. **Cost:** no contract change, no change to security-sensitive code, and few test changes.

## Considered options

1. Convert the shared file into the current seed model, with zero-prefixed order IDs and six added orders.
2. Convert it as in option 1, but keep the four-digit order IDs and widen `ORDER_ID_PATTERN` to four or five digits.
3. Extend the contracts and the commerce model to hold every field of the shared file.
4. Keep the current seed, as decided on 2026-11-05.

## Decision

We adopt option 1. The statements below are normative.

```mermaid
flowchart LR
    S["data/knowledge/mock_orders.json<br/>frozen, SHA-256 pinned"] -->|"orders"| M["make_seed_v2.py"]
    A["seed-v2-additions.json"] -->|"catalog details, six orders"| M
    M -->|"SHA-256 differs, or a check fails"| X["stop; no file written"]
    M -->|"seed document"| V2["synthetic-dev-only-v2.json"]
    V2 -->|"loaded by"| C["backend seed and reset"]
    C -->|"invalid file"| E["SeedFileInvalidError; database unchanged"]
    C -->|"rows"| DB[("commerce tables")]
    V2 -->|"committed bytes"| F["freshness test in CI"]
    M -->|"regenerated bytes"| F
    F -->|"bytes differ"| CI["CI fails"]
    V1["synthetic-dev-only-v1.json<br/>fixture"] -->|"known values, product names"| T["leak-form tests and named-entity trial"]
```

### Source and files

1. `data/knowledge/mock_orders.json` is the source of the commerce data of `backend`. Nothing edits it, and the four manifests that pin it stay as they are.
2. `backend/seed/` gets four files:
   - `make_seed_v2.py`: the script that reads the shared file and the additions file and writes the seed. It checks the SHA-256 of the shared file before it reads it, applies only the rules of [Conversion rules](#conversion-rules), checks the result with the seed models of `backend` and the rules of [Checks](#checks), writes the same bytes on every run, and writes nothing when a check fails. It follows the Python rules, and `seed` joins `include` of `[tool.pyright]` in `backend/pyproject.toml`.
   - `seed-v2-additions.json`: what the shared file lacks: the category and description of each product, and the six orders of [Conversion rules](#conversion-rules), statement 9.
   - `synthetic-dev-only-v2.json`: the seed, labeled `synthetic-dev-only` ([DATA-03](../rules/data-and-ml.md#sources-and-acceptable-use)) with version `v2`, because the origin of the shared file is not confirmed and the seed adds values of its own.
   - `README.md`: the manifest of the folder ([DATA-09](../rules/data-and-ml.md#data-layout)): the source path and SHA-256, the SHA-256 and row counts of each file, the producing script, and the date. It states which file `backend seed` loads.
3. `SEED_FILE` names `seed/synthetic-dev-only-v2.json`. `synthetic-dev-only-v1.json` stays unchanged, as the fixture of `test_leak_forms_of_round_1.py` and the named-entity trial, whose frozen cases name its orders. Nothing else loads it.

### Conversion rules

1. **Order IDs.** A zero follows `ORD-`: `ORD-1001` becomes `ORD-01001`. The ID formats of the [backend foundation design, Tables](../design/backend-foundation.md#tables) do not change, so neither do the three format constants nor the detectors.
2. **Other identifiers keep their digits.**
   - Phone: `0938.242.854` becomes `+84 93 824 2854`.
   - Tracking code: `GIAO89254563` becomes `TRK-0089254563`. A shipment without one gets `TRK-1` and the order number in nine digits: `TRK-1000001040`.
   - Transaction ID: `TIKI-TXN-7296605` becomes `TXN-07296605`. An order without one gets `TXN-` and the order number in eight digits: `TXN-00001001`.
   - Customer ID: `10000000-0000-4000-8000-` and the customer number in twelve digits, where `demo-customer` is 1 and `cust-1002` is 1002. Shipment and refund IDs start with `30000000` and `40000000` and end with the order number, as in the current seed.
   - The script fails when two values of one kind are equal.
3. **Customers.** One customer per `customer_id` of the file. The name and the phone come from the first order of that customer in the file, so `demo-customer` is Bui Thi An, and the names and phones of its other 14 orders are not kept. The email is `<given name>.<family name>.<customer number>@example.test` in lowercase. Each customer has one address, made from a house number, a fictional street (Example Street, Sample Road, Placeholder Lane, Demo Avenue), and one of eight districts of Hanoi, Ho Chi Minh City, and Da Nang, all chosen by the customer number.
4. **Products.** One product per product name, `PRD-1001` to `PRD-1015` in the order of first appearance. The price comes from the file. The category and description come from the additions file. "Tiki Trading" becomes "Demo Shop", as in KB v2.1.
5. **Money.** The currency is VND, whose minor unit is the dong. `order_total` is `total_amount`. `shipping_cost` is `total_amount` minus the price times the quantity: 22,000 VND on the 25 `Shipping` and `Delivery_Delayed` orders and 0 on the others. Both fit `POL-SHIP-002`: intra-city fees of 18,000 to 25,000 VND, and Freeship vouchers from 149,000 VND. The refund amount is `refund_amount`.
6. **Statuses.**

   | Status in the file | `order_status` | `shipment_status` | Refund |
   |---|---|---|---|
   | `Processing` | `processing` | `not_shipped` | None |
   | `Shipping`, `In_Transit` | `shipped` | `in_transit` | None |
   | `Delivery_Delayed` | `shipped` | `delayed` | None |
   | `Delivered` | `delivered` | `delivered` | None |
   | `Returned` | `delivered` | `delivered` | `approved` |
   | `Cancelled` | `cancelled` | No shipment | `approved` |
   | `Payment_Failed` | `placed` | No shipment | None |

   The refund status `Processing` of the file becomes `approved`: approved and not paid yet.
7. **Times.** The seed describes the **scenario day**, 2026-10-21 in shop time (UTC+7), the day of the last event of the shared timeline. Every past event happens before noon of that day, and every estimate of a parcel on its way falls after noon. The seed stores the times in UTC. The hour of each event is set by the order number.

    | Status in the file | Placed | Estimate or delivery | Refund requested, then updated |
    |---|---|---|---|
    | `Processing` | The scenario day or the day before | None | — |
    | `Payment_Failed` | 0 to 2 days before the scenario day: the file's reconciliation takes 24 to 72 hours | None | — |
    | `Shipping` | 2026-10-18 | 18:00 on the scenario day when the file says "Today, before 18:00"; otherwise 2026-10-23 17:00, two business days later | — |
    | `In_Transit` | 2026-10-19 | 2026-10-23 17:00 | — |
    | `Delivery_Delayed` | 2026-10-17 | 2026-10-23 17:00, `ORD-1015` and `ORD-1025` included | — |
    | `Delivered` | 3 days before delivery | Delivered on `delivery_date` | — |
    | `Returned` | 3 days before delivery | Delivered from 2026-10-05 to 2026-10-09 | 5 days after delivery, within `POL-RET-001`; approved on the scenario day |
    | `Cancelled` | The day before the scenario day | None | 2 hours after placing; approved on the scenario day |

    Every refund of the file is approved on the morning of the scenario day, so each is still unpaid whatever the refund time of its payment method in `POL-REFUND-002`.
8. **Not kept**, because the seed model has no field for them: payment method and status, reconciliation text, carrier, shipping timeline, `can_cancel` and `cancel_note`, `eligible_for_return` and `return_deadline`, warranty, refund destination, and expected refund time. No card digits enter the seed. The rules on cancellation, returns, and refund times come from KB v2.1, which drafts cite (FR-03).
9. **Added orders.** Six orders, `ORD-02001` to `ORD-02006`, all of `cust-1003`, cover what the file lacks. Each line uses a product of statement 4. Times are in shop time.

    | Order | Lines and total | Statuses | Times | Covers |
    |---|---|---|---|---|
    | `ORD-02001` | Philips Digital Air Fryer 6.5L × 1; shipping 22,000; total 1,872,000 | `shipped`, shipment `lost`, refund `under_review` of 1,872,000 | Placed 2026-10-08; estimate 2026-10-11; refund requested 2026-10-16, updated 2026-10-17 | A lost parcel (`POL-SHIP-004`) |
    | `ORD-02002` | Panasonic Negative Ionic Hair Dryer × 1; total 680,000 | `delivered`, refund `requested` of 680,000 | Delivered 2026-10-16; refund requested the morning of the scenario day | A refund nobody has reviewed |
    | `ORD-02003` | Sony WF-1000XM5 Noise-Canceling Bluetooth Earbuds × 1; total 4,650,000 | `delivered`, refund `rejected` of 4,650,000 | Delivered 2026-10-02; refund requested 2026-10-06, updated 2026-10-12 | A refund refused after the warehouse inspection |
    | `ORD-02004` | Lock&Lock 304 Stainless Steel Vacuum Tumbler 800ml × 1; shipping 22,000; total 342,000 | `cancelled`, no shipment, refund `paid` of 342,000 | Placed and cancelled 2026-10-10; refund paid 2026-10-14 | A paid refund |
    | `ORD-02005` | Logitech MX Master 3S Wireless Mouse × 1; total 1,950,000 | `delivered`, no refund | Delivered 2026-09-08, 43 days before the scenario day | A return after the 30-day window of `POL-RET-001` |
    | `ORD-02006` | Premium Waterproof Laptop Backpack × 1 and Anker 20000mAh 65W Power Bank × 1; shipping 22,000; total 1,432,000 | `delivered`, refund `approved` of 520,000 | Delivered 2026-10-12; refund requested 2026-10-14, updated 2026-10-20 | Two products, one returned for change of mind: the refund leaves out the shipping fee (`POL-REFUND-001`) |

10. **Accounts.** The nine accounts keep their IDs, login names, roles, and creation times. `customer-1` belongs to `demo-customer`, `customer-2` to `cust-1002`, and `customer-3` to `cust-1003`, and each takes the name of its customer. The other 83 customers have no account. Their orders stay in the seed as the orders of other customers, for the permission checks: `ORD-01002` is not an order of `customer-1`.

### Checks

1. `backend` tests check the seed:
    - a unit test runs `make_seed_v2.py` into a temporary folder and compares its bytes with the committed `synthetic-dev-only-v2.json`;
    - `test_seed.py` keeps every test, with `ORD-01001` as its seeded order, so the seed still covers every order, shipment, and refund status;
    - a test checks the rules that hold for the whole seed: totals add up from the lines and the shipping cost; past events fall before noon of the scenario day, and estimates of parcels on their way after it; refund times follow delivery or placing; each identifier is unique; no value holds "Tiki"; and each customer account has its customer;
    - a unit test checks that the name and address rules find nothing in the product names of the seed: as written, in title case, after a quantity, and in a sentence.
2. `test_schemathesis.py` loads `SEED_FILE` instead of a path of its own.

### Changes to approved documents

These change in the commit that implements this ADR, after it is accepted:

| Document | Passage | Change |
|---|---|---|
| [Contracts v1 design](../design/contracts-v1.md#simulated-commerce-data-owned-by-backend) | Simulated commerce data, the bullet of 2026-11-05 | The seed of this model comes from the shared order file ([ADR-0040](0040-shared-order-file-as-the-source-of-the-commerce-seed.md)). Payment data still needs a contract change |
| [Contracts v1 design](../design/contracts-v1.md#open-questions) | Open questions, the first bullet | The gaps on statuses, missing fields, one customer ID with several names, and product IDs are closed by statements 3, 4, 6, and 7 of [Conversion rules](#conversion-rules). The gaps on payment data, the seller type, and the shared policy file stay open |
| [Backend foundation design](../design/backend-foundation.md#seed-and-reset) | Seed and reset, the first bullet | The file is `backend/seed/synthetic-dev-only-v2.json`, made by `make_seed_v2.py` ([ADR-0040](0040-shared-order-file-as-the-source-of-the-commerce-seed.md)) |
| [Requirements §8](../product/requirements.md#8-open-questions) | Simulated business data | The shared order file is the source of the seed. Its origin and approval are still not confirmed, and its payment data is not used |

## Consequences

### Positive

- The app and the eval cases name the same orders, with one zero apart.
- The seed agrees with KB v2.1: the brand, the shipping fees, the refund times, and the return window.
- No contract, detector, or ID format changes. The leak-form tests keep their frozen cases, and the new identifiers have the formats that those tests cover.
- The folder manifest gives the seed the dataset manifest that `TODO(#11)` of `seed_commands.py` asks for.
- The seed grows from 10 orders, 3 customers, and 8 products to 106 orders, 86 customers, and 15 products.

### Negative

- An order ID of the app differs from the file and the eval cases by one zero. A message that writes `ORD-1001` holds no order ID of the app, and step 3 of detection does not find it.
- The seed keeps no payment data, carrier, or shipping timeline, so a draft for `payment_issue` cites no payment fact of the order until a contract change adds one.
- The names and phones of 14 orders of `demo-customer` are dropped.
- The times, the emails, the addresses, the product details, and the six added orders are not in the shared file. They are `synthetic-dev-only` values of the seed.
- `backend/seed/` holds two seed files; only the README tells which one `backend seed` loads.
- The seed shows the state of 2026-10-21. A parcel "on its way" stays so on every later day, as the estimates of 2026-11 do in the current seed.
- `customer-1` to `customer-3` show new names: Bui Thi An, Phan Van An, and Vu Thanh Linh instead of Lan Tran, Minh Le, and Thu Hoang. Examples in design docs keep their own names.

### Follow-ups

- On this branch, after acceptance: the files of [Source and files](#source-and-files), statement 2, `SEED_FILE`, the tests of [Checks](#checks), the pyright `include`, the documents of [Changes to approved documents](#changes-to-approved-documents), and the removal of `TODO(#11)` from `seed_commands.py`.
- A note under the index of [decisions/README.md](README.md#index) when this ADR is accepted.
- The owner of the evaluation learns that the app's order IDs carry a zero.
- A contract change for the payment method type and the payment status, narrowed as [SEC-04](../rules/security-and-privacy.md#data-sent-to-llm-providers) requires, if `payment_issue` drafts are to cite payment facts.

## Pros and cons of the options

### Convert with zero-prefixed order IDs and six added orders

- Good, because no contract, detector, or format constant changes, and the leak-form tests keep their coverage.
- Good, because every seeded fact traces to the file or to a rule of this ADR, and the seed covers every status.
- Bad, because the app's order IDs differ from the file's by one zero, and payment data is not used.

### Convert and keep the four-digit order IDs

- Good, because the app, the file, and the eval cases use the same order IDs.
- Bad, because `ORDER_ID_PATTERN` also drives detection, so the change touches pseudonymization, a security-sensitive area that needs its own review ([SEC-35](../rules/security-and-privacy.md#security-review)), for IDs that no code of `eval/` sends to `backend`.

### Extend the contracts and the model to the whole file

- Good, because payment data, carriers, and timelines reach the console and the order context.
- Bad, because it changes both contracts, the model, the order context, and the prompts, with SEC-04 rules for payment data, and it still has to resolve the contradictions of the file.

### Keep the current seed

- Good, because nothing changes.
- Bad, because the app and the eval cases keep naming different orders, and the seed stays apart from the source that the lead chose.

## Validation

1. In CI, the freshness test of [Checks](#checks), statement 1, passes, and the SHA-256 that `make_seed_v2.py` checks equals the value pinned by the four manifests.
2. `test_seed.py` passes, every status included, and so do `test_schemathesis.py` and the leak-form tests.
3. `git diff --name-only main -- data/knowledge data/benchmarks backend/seed/synthetic-dev-only-v1.json` prints nothing.
4. A local run shows 15 orders for `customer-1`, 1 for `customer-2`, and 7 for `customer-3`, with VND prices and the 15 products in the shop.
5. Revisit when the groups publish a new version of the shared file or confirm its origin, when a contract change adds payment data, when code of `eval/` starts to call `backend`, or when the scenario day misleads a demo.
