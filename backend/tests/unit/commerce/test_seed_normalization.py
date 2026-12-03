"""Unit tests of deterministic `mock_orders.json` normalization and validation."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import TypeAdapter

from app.commerce.adapters.seed import (
    CatalogSeedSection,
    ConflictingProductAliasError,
    MissingDeliveryDateError,
    MockOrderRecord,
    NegativeShippingCostError,
    SeedProduct,
    UnknownSeedProductError,
    build_commerce_seed,
)
from app.commerce.domain import OrderStatus, PaymentStatus, RefundStatus, ShipmentStatus
from app.composition_root.seed_commands import SEED_FILE, load_seed_document

BACKEND_ROOT = Path(__file__).parents[3]
REPO_ROOT = BACKEND_ROOT.parent
SEED_PATH = BACKEND_ROOT / SEED_FILE
MOCK_ORDERS_PATH = REPO_ROOT / "data" / "knowledge" / "mock_orders.json"
CUSTOMER_1_ID = UUID("10000000-0000-4000-8000-000000000001")
CUSTOMER_2_ID = UUID("10000000-0000-4000-8000-000000000002")
CUSTOMER_3_ID = UUID("10000000-0000-4000-8000-000000000003")
EXPECTED_PRODUCT_COUNT = 15
EXPECTED_ORDER_COUNT = 100
EXPECTED_CUSTOMER_COUNT = 80
EXPECTED_SHIPPING_FEE_MINOR = 22_000


def test_real_seed_and_mock_orders_normalize_deterministically() -> None:
    first = load_seed_document(SEED_PATH, mock_orders_file=MOCK_ORDERS_PATH)
    second = load_seed_document(SEED_PATH, mock_orders_file=MOCK_ORDERS_PATH)

    assert first == second
    assert len(first.commerce.products) == EXPECTED_PRODUCT_COUNT
    assert len(first.commerce.orders) == EXPECTED_ORDER_COUNT
    assert len(first.commerce.product_aliases) == EXPECTED_ORDER_COUNT
    assert len(first.commerce.customers) == EXPECTED_CUSTOMER_COUNT


def test_customer_subsets_and_status_bands_map_as_designed() -> None:
    doc = load_seed_document(SEED_PATH, mock_orders_file=MOCK_ORDERS_PATH)
    orders = {order.order_id: order for order in doc.commerce.orders}

    assert orders["ORD-1001"].customer_id == CUSTOMER_1_ID
    assert orders["ORD-1002"].customer_id == CUSTOMER_2_ID
    assert orders["ORD-1007"].customer_id == CUSTOMER_3_ID
    assert orders["ORD-1001"].shipping_cost.amount_minor == EXPECTED_SHIPPING_FEE_MINOR
    assert orders["ORD-1026"].order_status is OrderStatus.PROCESSING
    assert orders["ORD-1026"].can_cancel is True
    assert orders["ORD-1072"].order_status is OrderStatus.CANCELLED
    assert orders["ORD-1072"].refund is not None
    assert orders["ORD-1072"].refund.refund_status is RefundStatus.PROCESSING
    assert orders["ORD-1073"].order_status is OrderStatus.RETURNED
    assert orders["ORD-1073"].shipment is None
    assert orders["ORD-1090"].order_status is OrderStatus.PAYMENT_FAILED
    assert orders["ORD-1090"].payment_status is PaymentStatus.FAILED_RECONCILING
    assert orders["ORD-1091"].order_status is OrderStatus.DELIVERED
    assert orders["ORD-1091"].shipment is not None
    assert orders["ORD-1091"].shipment.shipment_status is ShipmentStatus.DELIVERED


def test_timeline_timestamps_convert_ict_to_utc() -> None:
    doc = load_seed_document(SEED_PATH, mock_orders_file=MOCK_ORDERS_PATH)
    ord_1001 = next(order for order in doc.commerce.orders if order.order_id == "ORD-1001")

    assert ord_1001.shipment is not None
    assert ord_1001.shipment.events[0].occurred_at.isoformat() == "2026-10-19T07:00:00+00:00"
    assert ord_1001.placed_at.isoformat() == "2026-10-18T07:00:00+00:00"


def test_normalization_fails_closed_on_unknown_product_or_negative_shipping() -> None:
    catalog = CatalogSeedSection(
        customers=(),
        products=(
            SeedProduct.model_validate(
                {
                    "product_id": "prod-silk-bed-sheet",
                    "slug": "silk-bed-sheet",
                    "name": "Premium Silk Cotton Bed Sheet Set",
                    "description": "Bed sheet set.",
                    "category": "Home & Bedding",
                    "image_path": "/images/products/silk-bed-sheet.svg",
                    "price": {"amount_minor": 690000, "currency": "VND"},
                }
            ),
        ),
    )
    adapter = TypeAdapter(list[MockOrderRecord])
    raw = json.loads(MOCK_ORDERS_PATH.read_text(encoding="utf-8"))[:2]
    raw[1]["items"][0]["name"] = "Unknown Item"
    records = adapter.validate_python(raw)

    with pytest.raises(UnknownSeedProductError):
        build_commerce_seed(catalog, records)

    bad_total = json.loads(MOCK_ORDERS_PATH.read_text(encoding="utf-8"))[:1]
    bad_total[0]["total_amount"] = 100
    with pytest.raises(NegativeShippingCostError):
        build_commerce_seed(catalog, adapter.validate_python(bad_total))


def test_normalization_refuses_conflicting_aliases_and_delivered_without_date() -> None:
    catalog_data = json.loads(SEED_PATH.read_text(encoding="utf-8"))["commerce"]
    catalog = CatalogSeedSection.model_validate(catalog_data)
    adapter = TypeAdapter(list[MockOrderRecord])
    raw = json.loads(MOCK_ORDERS_PATH.read_text(encoding="utf-8"))[:2]
    raw[1]["items"][0]["product_id"] = raw[0]["items"][0]["product_id"]
    with pytest.raises(ConflictingProductAliasError):
        build_commerce_seed(catalog, adapter.validate_python(raw))

    delivered = json.loads(MOCK_ORDERS_PATH.read_text(encoding="utf-8"))[90:91]
    delivered[0]["delivery_date"] = None
    with pytest.raises(MissingDeliveryDateError):
        build_commerce_seed(catalog, adapter.validate_python(delivered))
