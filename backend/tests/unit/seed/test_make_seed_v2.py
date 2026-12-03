"""The script that writes the commerce seed v2 from the shared order file (ADR-0040).

The freshness test regenerates the seed and compares its bytes with the committed file, so a
change of the script, the additions, or the shared file that is not committed with its seed fails
CI. The other tests state the conversion rules and show that a seed which breaks a rule is
refused before anything is written. Every value is synthetic (TEST-18).
"""

import hashlib
import json
import operator
from datetime import date
from functools import reduce
from pathlib import Path

import pytest

from app.composition_root.seed_commands import SeedDocument
from seed.make_seed_v2 import (
    ADDITIONS_FILE,
    OUTPUT_FILE,
    SEED_FOLDER,
    SOURCE_FILE,
    SOURCE_SHA256,
    TODAY_ESTIMATE,
    TWO_BUSINESS_DAYS_ESTIMATE,
    SourceOrder,
    build_timeline,
    convert_phone,
    convert_tracking_code,
    convert_transaction_id,
    rename_brand,
    write_seed,
)
from seed.seed_v2_rules import (
    SeedRule,
    SeedRuleError,
    SourceChecksumError,
    validate_seed,
)

# Positions in the committed seed, whose orders follow the order of the shared file.
FIRST_ORDER = 0
SECOND_ORDER = 1
FIFTH_ORDER = 4
RETURNED_ORDER = 50
AFTER_NOON_OF_THE_SCENARIO_DAY = "2026-10-21T06:00:00Z"
BEFORE_NOON_OF_THE_SCENARIO_DAY = "2026-10-21T04:00:00Z"
BEFORE_ANY_DELIVERY = "2026-09-01T01:00:00Z"


def shared_order(**fields: object) -> SourceOrder:
    order: dict[str, object] = {
        "order_id": "ORD-1001",
        "customer_id": "demo-customer",
        "customer_name": "Bui Thi An",
        "phone": "0938.242.854",
        "order_status": "Shipping",
        "total_amount": 690_000,
        "items": [{"name": "Premium Silk Cotton Bed Sheet Set", "price": 690_000, "quantity": 1}],
    }
    return SourceOrder.model_validate(order | fields)


def test_written_seed_matches_the_committed_seed(tmp_path: Path) -> None:
    output = tmp_path / "synthetic-dev-only-v2.json"

    write_seed(output)

    assert output.read_bytes() == OUTPUT_FILE.read_bytes()


@pytest.mark.parametrize(
    "data_file",
    [OUTPUT_FILE, ADDITIONS_FILE, SEED_FOLDER / "synthetic-dev-only-v1.json"],
    ids=["seed-v2", "additions", "seed-v1"],
)
def test_the_folder_manifest_records_the_sha256_of_each_data_file(data_file: Path) -> None:
    manifest = (SEED_FOLDER / "README.md").read_text(encoding="utf-8")

    assert f"`{hashlib.sha256(data_file.read_bytes()).hexdigest()}`" in manifest


def test_the_folder_manifest_records_the_pinned_sha256_of_the_shared_file() -> None:
    manifest = (SEED_FOLDER / "README.md").read_text(encoding="utf-8")

    assert f"SHA-256 `{SOURCE_SHA256}`" in manifest


def test_a_shared_file_with_another_checksum_is_refused_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    source = tmp_path / "mock_orders.json"
    source.write_bytes(SOURCE_FILE.read_bytes() + b" ")
    output = tmp_path / "synthetic-dev-only-v2.json"

    with pytest.raises(SourceChecksumError):
        write_seed(output, source=source)

    assert not output.exists()


def test_additions_without_the_details_of_a_product_are_refused_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    additions = json.loads(ADDITIONS_FILE.read_text(encoding="utf-8"))
    additions["products"] = additions["products"][1:]
    additions_file = tmp_path / "seed-v2-additions.json"
    additions_file.write_text(json.dumps(additions), encoding="utf-8")
    output = tmp_path / "synthetic-dev-only-v2.json"

    with pytest.raises(SeedRuleError) as caught:
        write_seed(output, additions_file=additions_file)

    assert caught.value.rule == SeedRule.PRODUCT_DETAILS
    assert not output.exists()


@pytest.mark.parametrize(
    ("path_to_value", "value", "rule"),
    [
        (("commerce", "orders", FIRST_ORDER, "order_total", "amount_minor"), 1, SeedRule.TOTALS),
        (
            ("commerce", "orders", FIRST_ORDER, "placed_at"),
            AFTER_NOON_OF_THE_SCENARIO_DAY,
            SeedRule.PAST_EVENTS,
        ),
        (
            ("commerce", "orders", FIRST_ORDER, "shipment", "estimated_delivery_at"),
            BEFORE_NOON_OF_THE_SCENARIO_DAY,
            SeedRule.ESTIMATES,
        ),
        (
            ("commerce", "orders", RETURNED_ORDER, "refund", "refund_requested_at"),
            BEFORE_ANY_DELIVERY,
            SeedRule.REFUND_TIMES,
        ),
        (
            ("commerce", "orders", SECOND_ORDER, "transaction_id"),
            "TXN-00001001",
            SeedRule.UNIQUE_IDENTIFIERS,
        ),
        (("accounts", 0, "display_name"), "Another Name", SeedRule.ACCOUNTS),
        (
            ("commerce", "orders", FIFTH_ORDER, "shipping_address"),
            "1 Other Street, Ba Dinh, Hanoi",
            SeedRule.ADDRESSES,
        ),
        (("commerce", "products", 0, "name"), "Tiki Bed Sheet Set", SeedRule.NO_BRAND),
    ],
    ids=[
        "total",
        "past-event-after-noon",
        "estimate-before-noon",
        "refund-before-delivery",
        "duplicate-transaction-id",
        "customer-account-name",
        "second-address",
        "brand",
    ],
)
def test_a_seed_that_breaks_a_rule_is_refused(
    path_to_value: tuple[str | int, ...], value: object, rule: SeedRule
) -> None:
    document = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
    parent = reduce(operator.getitem, path_to_value[:-1], document)
    parent[path_to_value[-1]] = value

    with pytest.raises(SeedRuleError) as caught:
        validate_seed(SeedDocument.model_validate(document))

    assert caught.value.rule == rule


def test_the_committed_seed_follows_every_rule() -> None:
    document = SeedDocument.model_validate_json(OUTPUT_FILE.read_bytes())

    validate_seed(document)

    assert document.version == "v2"


@pytest.mark.parametrize(
    ("phone", "expected"),
    [("0938.242.854", "+84 93 824 2854"), ("0914.954.478", "+84 91 495 4478")],
)
def test_convert_phone_keeps_the_digits_in_the_seed_format(phone: str, expected: str) -> None:
    assert convert_phone(phone) == expected


@pytest.mark.parametrize(
    ("tracking_code", "expected"),
    [
        ("GIAO89254563", "TRK-0089254563"),
        ("NINJ00000001", "TRK-0000000001"),
        (None, "TRK-1000001040"),
    ],
    ids=["giao", "ninj", "missing"],
)
def test_convert_tracking_code_keeps_the_digits_or_uses_the_order_number(
    tracking_code: str | None, expected: str
) -> None:
    assert convert_tracking_code(tracking_code, 1040) == expected


@pytest.mark.parametrize(
    ("transaction_id", "expected"),
    [("TIKI-TXN-7296605", "TXN-07296605"), (None, "TXN-00001001")],
    ids=["shared", "missing"],
)
def test_convert_transaction_id_keeps_the_digits_or_uses_the_order_number(
    transaction_id: str | None, expected: str
) -> None:
    assert convert_transaction_id(transaction_id, 1001) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Tiki Trading Premium Men's Polo Shirt", "Demo Shop Premium Men's Polo Shirt"),
        ("Tiki Bed Sheet Set", "Demo Shop Bed Sheet Set"),
        ("Philips Digital Air Fryer 6.5L", "Philips Digital Air Fryer 6.5L"),
    ],
)
def test_rename_brand_follows_rule_2_of_kb_v2_1(name: str, expected: str) -> None:
    assert rename_brand(name) == expected


@pytest.mark.parametrize(
    ("estimated_delivery", "expected"),
    [
        ("Today, before 18:00 (TikiNOW)", TODAY_ESTIMATE),
        ("Within 1-2 business days", TWO_BUSINESS_DAYS_ESTIMATE),
    ],
    ids=["today", "two-business-days"],
)
def test_a_shipping_order_is_expected_today_only_when_the_file_says_today(
    estimated_delivery: str, expected: object
) -> None:
    timeline = build_timeline(shared_order(estimated_delivery=estimated_delivery))

    assert timeline.estimated_delivery_at == expected


def test_a_delayed_order_is_expected_two_business_days_later_even_when_the_file_says_today() -> (
    None
):
    order = shared_order(
        order_status="Delivery_Delayed", estimated_delivery="Today, before 18:00 (TikiNOW)"
    )

    assert build_timeline(order).estimated_delivery_at == TWO_BUSINESS_DAYS_ESTIMATE


def test_a_delivered_order_is_placed_three_days_before_its_delivery_date() -> None:
    timeline = build_timeline(shared_order(order_status="Delivered", delivery_date="2026-10-18"))

    assert timeline.delivered_at is not None
    assert timeline.delivered_at.date() == date(2026, 10, 18)
    assert timeline.placed_at.date() == date(2026, 10, 15)


def test_a_delivered_order_without_a_delivery_date_is_refused() -> None:
    with pytest.raises(SeedRuleError) as caught:
        build_timeline(shared_order(order_status="Delivered"))

    assert caught.value.rule == SeedRule.DELIVERY_DATE
