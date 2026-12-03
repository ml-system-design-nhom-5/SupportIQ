# Seed files

The `synthetic-dev-only` data that `backend seed` and `backend reset` load: the accounts, the customers, the catalog, and the orders with their shipments and refunds ([DATA-03, DATA-04](../../docs/rules/data-and-ml.md#sources-and-acceptable-use)). This README is the manifest of the folder ([DATA-09](../../docs/rules/data-and-ml.md#data-layout)). How the seed v2 is made is decided in [ADR-0040](../../docs/decisions/0040-shared-order-file-as-the-source-of-the-commerce-seed.md).

## Which file is loaded

`backend seed`, `backend seed --if-empty`, and `backend reset` load `synthetic-dev-only-v2.json`, the file that `SEED_FILE` of [`seed_commands.py`](../app/composition_root/seed_commands.py) names. Nothing else loads `synthetic-dev-only-v1.json`: it stays unchanged as the fixture of `test_leak_forms_of_round_1.py` and the named-entity trial, whose frozen cases name its orders `ORD-20901` to `ORD-20904`.

## Files

| File | Holds | SHA-256 |
|---|---|---|
| `synthetic-dev-only-v2.json` | The seed v2: 9 accounts, 86 customers, 15 products, 106 orders with 107 order lines, 78 shipments, and 30 refunds | `f61c97ad40cb141a9238c894735b34b10024694f4e8c6a53d592501dc78f3e91` |
| `seed-v2-additions.json` | What the shared file lacks: the category and description of the 15 products, the 9 accounts, and the 6 added orders `ORD-02001` to `ORD-02006` | `4d74b0a04743ca408622ff9f8e856319740a64056135effab006a38e57d28eb0` |
| `make_seed_v2.py` | The script that writes the seed v2 from the shared file and the additions | — |
| `seed_v2_rules.py` | The rules that the script checks before it writes, and its errors | — |
| `synthetic-dev-only-v1.json` | The seed v1, now a test fixture: 9 accounts, 3 customers, 8 products, 10 orders | `9ff6c5a2d045520058d35727c5125a4494733abe5cdb6e64248db56f78949f79` |

The source is [`data/knowledge/mock_orders.json`](../../data/knowledge/mock_orders.json), the shared order file of groups 2 and 5: 100 orders, SHA-256 `dbecda05a6a05260bcc2b06e6373a0b22c7aba431c6a603a3a82d16aced643cb`, the value that the four manifests under `data/benchmarks/` pin. Nothing edits it. Its origin and approval are not confirmed ([requirements §8](../../docs/product/requirements.md#8-open-questions)), and the seed adds values of its own, so the seed is labeled `synthetic-dev-only`. The seed v2 was made on 2026-12-03.

The ADR lists four files in this folder. The rules live in `seed_v2_rules.py`, a fifth file, so that the script stays under the 500 lines of [CODE-19](../../docs/rules/code.md#modules-and-classes).

## How the seed v2 is made

```mermaid
flowchart LR
    S["data/knowledge/mock_orders.json<br/>frozen, SHA-256 pinned"] -->|"orders"| M["make_seed_v2.py"]
    A["seed-v2-additions.json"] -->|"product details, accounts, six orders"| M
    M -->|"SHA-256 differs, or a rule fails"| X["stop; no file written"]
    M -->|"seed document"| V2["synthetic-dev-only-v2.json"]
```

Run it from `backend/`:

```bash
uv run python -m seed.make_seed_v2
```

The script checks the SHA-256 of the shared file before it reads it, applies only the conversion rules of ADR-0040, checks the result with the seed models of `backend` and the rules of `seed_v2_rules.py`, and writes the same bytes on every run. It writes nothing and ends with a traceback when the SHA-256 differs or a check fails. The rules are:

- the seed models of `backend` accept the seed;
- each product has one price, and its category and description;
- totals add up from the lines and the shipping cost;
- every past event falls before noon of the scenario day, 2026-10-21 in shop time (UTC+7), and the estimate of a parcel on its way falls after it;
- a refund is requested after the delivery, or after the placing when nothing was delivered, and updated after it is requested;
- each identifier is unique: account ID, login name, customer ID, email, phone, product ID, product name, order ID, transaction ID, shipment ID, tracking code, and refund ID;
- no value holds "Tiki";
- each customer account has its customer and the name of that customer, and every order of a customer goes to the one address of that customer.

The accounts and the six added orders are written in `seed-v2-additions.json` in the form of the seed, with the IDs, the address, and the amounts that the conversion rules give them, and the rules above check them. The six orders cover what the shared file lacks:

| Order | Covers |
|---|---|
| `ORD-02001` | A lost parcel, with a refund under review (`POL-SHIP-004`) |
| `ORD-02002` | A refund that nobody has reviewed |
| `ORD-02003` | A refund refused after the warehouse inspection |
| `ORD-02004` | A paid refund |
| `ORD-02005` | A return after the 30-day window of `POL-RET-001` |
| `ORD-02006` | Two products, one returned for change of mind: the refund leaves out the shipping fee (`POL-REFUND-001`) |

## Checks

- [`tests/unit/seed/test_make_seed_v2.py`](../tests/unit/seed/test_make_seed_v2.py) runs the script into a temporary folder and compares its bytes with the committed seed, so a change of the script, the additions, or the shared file that is committed without its seed fails CI. It also checks the SHA-256 values of the table above, and shows that a seed that breaks a rule is refused.
- [`tests/integration/composition_root/test_seed.py`](../tests/integration/composition_root/test_seed.py) loads the seed and checks that it covers every order, shipment, and refund status, follows the ID formats, and gives `customer-1`, `customer-2`, and `customer-3` 15, 1, and 7 orders.
- [`tests/unit/pseudonymization/test_product_names_of_the_seed.py`](../tests/unit/pseudonymization/test_product_names_of_the_seed.py) checks that the name and address rules find nothing in the product names.

## Known limits

- An order ID of the seed has one zero more than in the shared file and the eval cases: `ORD-1001` is `ORD-01001`.
- The seed keeps no payment data, carrier, or shipping timeline of the shared file, and no card digits.
- The seed shows the state of the scenario day. A parcel on its way stays so on every later day.
