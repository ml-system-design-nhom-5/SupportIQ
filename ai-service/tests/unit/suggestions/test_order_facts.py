"""Order context fields become sources in the one text form that a draft repeats (ADR-0014)."""

from datetime import UTC, datetime

import pytest

from app.suggestions.application.order_facts import format_money, order_facts
from app.suggestions.domain import MoneyAmount, OrderFacts


@pytest.mark.parametrize(
    ("amount_minor", "currency", "expected"),
    [
        (2550, "USD", "$25.50"),
        (2500, "USD", "$25.00"),
        (123456, "USD", "$1,234.56"),
        (500000, "VND", "500,000 VND"),
        (2550, "EUR", "25.50 EUR"),
        (1999, "GBP", "19.99 GBP"),
        (1500, "JPY", "1,500 JPY"),
    ],
)
def test_an_amount_is_stated_in_the_minor_unit_of_its_currency(
    amount_minor: int, currency: str, expected: str
) -> None:
    assert format_money(MoneyAmount(amount_minor=amount_minor, currency=currency)) == expected


def test_an_amount_in_a_currency_without_a_known_minor_unit_is_not_stated() -> None:
    assert format_money(MoneyAmount(amount_minor=1000, currency="KWD")) is None


def test_the_fields_with_values_become_numbered_sources() -> None:
    facts = OrderFacts(
        order_status="delivered",
        delivered_at=datetime(2026, 11, 20, 23, 30, tzinfo=UTC),
        order_total=MoneyAmount(amount_minor=2550, currency="USD"),
        refund_amount=MoneyAmount(amount_minor=1000, currency="KWD"),
    )

    sources = order_facts(facts, first_source=3)

    assert [(fact.source_id, fact.field, fact.value) for fact in sources] == [
        ("S3", "order_status", "delivered"),
        ("S4", "delivered_at", "2026-11-20"),
        ("S5", "order_total", "$25.50"),
    ]


def test_a_request_without_order_context_has_no_order_sources() -> None:
    assert order_facts(None, first_source=1) == ()
