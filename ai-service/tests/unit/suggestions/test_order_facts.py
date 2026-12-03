"""Order facts formatting, ISO 4217 currency scaling, and boundary item parsing (ADR-0041)."""

from datetime import UTC, datetime

from app.generated import (
    Money,
    OrderContext,
    OrderContextItem,
    OrderStatus,
    PseudonymizedText,
    SuggestionRequest,
)
from app.suggestions.api.requests import suggestion_input
from app.suggestions.domain import (
    MoneyAmount,
    OrderFacts,
    OrderItemSummary,
    build_order_facts,
    format_money_amount,
)

AS_OF = "2026-12-03T09:00:00Z"


def test_format_money_amount_uses_iso_4217_minor_unit_exponents() -> None:
    assert format_money_amount(MoneyAmount(22_000, "VND")) == "22,000 VND"
    assert format_money_amount(MoneyAmount(0, "VND")) == "0 VND"
    assert format_money_amount(MoneyAmount(2_200, "USD")) == "22.00 USD"
    assert format_money_amount(MoneyAmount(1_950, "EUR")) == "19.50 EUR"
    assert format_money_amount(MoneyAmount(1_250, "BHD")) == "1.250 BHD"
    assert format_money_amount(MoneyAmount(500, "ZZZ")) is None


def test_build_order_facts_formats_amounts_and_order_items_and_skips_unsupported_currency() -> None:
    facts = OrderFacts(
        order_status="processing",
        placed_at=datetime(2026, 12, 3, 8, 30, tzinfo=UTC),
        order_total=MoneyAmount(232_000, "VND"),
        shipping_cost=MoneyAmount(22_000, "VND"),
        refund_amount=MoneyAmount(999, "ZZZ"),
        items=(
            OrderItemSummary(
                product_name="Mini Rechargeable Desktop Fan",
                quantity=1,
                category="Small Appliances",
                unit_price=MoneyAmount(210_000, "VND"),
            ),
            OrderItemSummary(product_name="Anker Power Bank", quantity=2),
        ),
    )

    built = build_order_facts(facts, first_source=2)

    assert [(entry.source_id, entry.field, entry.value) for entry in built] == [
        ("S2", "order_status", "processing"),
        ("S3", "placed_at", "2026-12-03"),
        ("S4", "order_total", "232,000 VND"),
        ("S5", "shipping_cost", "22,000 VND"),
        (
            "S6",
            "order_items",
            "Mini Rechargeable Desktop Fan "
            "(qty: 1, category: Small Appliances, unit price: 210,000 VND)",
        ),
        ("S7", "order_items", "Anker Power Bank (qty: 2)"),
    ]
    assert built[3].grounding_values == ("22,000 VND", "22000 VND")
    assert built[4].grounding_values == ("Mini Rechargeable Desktop Fan",)


def test_suggestion_input_maps_order_context_items() -> None:
    request = SuggestionRequest(
        message=PseudonymizedText("What is included in this order?"),
        as_of=AS_OF,
        order_context=OrderContext(
            order_status=OrderStatus.processing,
            items=[
                OrderContextItem(
                    product_name="Mini Rechargeable Desktop Fan",
                    category="Small Appliances",
                    quantity=1,
                    unit_price=Money(amount_minor=210_000, currency="VND"),
                )
            ],
        ),
    )

    domain_input = suggestion_input(request)

    assert domain_input.order_facts == OrderFacts(
        order_status="processing",
        items=(
            OrderItemSummary(
                product_name="Mini Rechargeable Desktop Fan",
                quantity=1,
                category="Small Appliances",
                unit_price=MoneyAmount(210_000, "VND"),
            ),
        ),
    )


def test_build_order_facts_without_order_returns_empty_tuple() -> None:
    assert build_order_facts(None, first_source=1) == ()
