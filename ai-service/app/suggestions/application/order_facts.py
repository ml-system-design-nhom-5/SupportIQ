"""The order context fields of a request as the sources that a draft cites (SEC-05, ADR-0014).

Each field becomes one source in the one text form that a draft repeats: a status as it is, a
time as its date in UTC, and an amount in the minor unit of its currency (`Money`, CON-16).
"""

from datetime import UTC

from app.drafting import OrderFact
from app.suggestions.domain import MoneyAmount, OrderFacts

# The digits after the decimal point that ISO 4217 defines for each listed currency. The
# simulated data holds `USD` and `VND`. An amount in a currency that is not listed is left out
# of the sources, so no draft can state it (FR-03): a guessed minor unit could state an amount
# a hundred times too large or too small.
_MINOR_UNIT_DIGITS: dict[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "AUD": 2,
    "CAD": 2,
    "SGD": 2,
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
}
_DOLLAR_SIGN_CURRENCY = "USD"


def format_money(money: MoneyAmount) -> str | None:
    """Return an amount as a draft states it, or None for a currency without a known minor unit.

    Args:
        money: The amount in minor units.

    Returns:
        `$25.50` for `USD`, `500,000 VND` or `1,234.50 EUR` for other known currencies, or None.
    """
    digits = _MINOR_UNIT_DIGITS.get(money.currency)
    if digits is None:
        return None
    major = money.amount_minor / 10**digits
    amount = f"{major:,.{digits}f}"
    if money.currency == _DOLLAR_SIGN_CURRENCY:
        return f"${amount}"
    return f"{amount} {money.currency}"


def order_facts(facts: OrderFacts | None, first_source: int) -> tuple[OrderFact, ...]:
    """Return the order context fields that the prompt needs, numbered from `first_source`.

    Args:
        facts: The order context of the request, or None when it has none.
        first_source: The number of the first source, after the policy sources.

    Returns:
        One source per field that has a value, `S<first_source>` first.
    """
    if facts is None:
        return ()
    texts = (
        ("order_status", facts.order_status),
        ("shipment_status", facts.shipment_status),
        ("refund_status", facts.refund_status),
    )
    dates = (
        ("placed_at", facts.placed_at),
        ("estimated_delivery_at", facts.estimated_delivery_at),
        ("delivered_at", facts.delivered_at),
        ("refund_requested_at", facts.refund_requested_at),
    )
    moneys = (
        ("order_total", facts.order_total),
        ("shipping_cost", facts.shipping_cost),
        ("refund_amount", facts.refund_amount),
    )
    formatted_moneys = [
        (field, format_money(amount)) for field, amount in moneys if amount is not None
    ]
    values = (
        [(field, value) for field, value in texts if value is not None]
        + [
            (field, moment.astimezone(UTC).date().isoformat())
            for field, moment in dates
            if moment is not None
        ]
        + [(field, text) for field, text in formatted_moneys if text is not None]
    )
    return tuple(
        OrderFact(source_id=f"S{first_source + index}", field=field, value=value)
        for index, (field, value) in enumerate(values)
    )
