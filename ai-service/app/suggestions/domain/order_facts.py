"""Format allow-listed order facts and ISO 4217 currency amounts for LLM prompts (ADR-0041)."""

from datetime import UTC
from types import MappingProxyType

from app.drafting import OrderFact
from app.suggestions.domain.request import MoneyAmount, OrderFacts, OrderItemSummary

# ISO 4217 minor-unit exponents for supported currencies. Unsupported currency codes return None so
# an amount is safely omitted rather than mis-scaled (ADR-0041, statement 3).
_MINOR_UNIT_EXPONENTS: MappingProxyType[str, int] = MappingProxyType(
    {
        "AUD": 2,
        "BHD": 3,
        "BRL": 2,
        "CAD": 2,
        "CHF": 2,
        "CLP": 0,
        "CNY": 2,
        "CZK": 2,
        "DKK": 2,
        "EUR": 2,
        "GBP": 2,
        "HKD": 2,
        "HUF": 2,
        "IDR": 2,
        "INR": 2,
        "ISK": 0,
        "JOD": 3,
        "JPY": 0,
        "KRW": 0,
        "KWD": 3,
        "MXN": 2,
        "MYR": 2,
        "NOK": 2,
        "NZD": 2,
        "OMR": 3,
        "PHP": 2,
        "PLN": 2,
        "PYG": 0,
        "RWF": 0,
        "SEK": 2,
        "SGD": 2,
        "THB": 2,
        "TND": 3,
        "TWD": 2,
        "UGX": 0,
        "USD": 2,
        "VND": 0,
        "VUV": 0,
        "XAF": 0,
        "XOF": 0,
        "XPF": 0,
    }
)
_ZERO_DECIMAL_GROUPING_THRESHOLD = 1_000


def format_money_amount(amount: MoneyAmount) -> str | None:
    """Format a minor-unit amount into a canonical currency string using ISO 4217 exponents.

    Returns:
        A formatted string such as `22,000 VND` or `22.00 USD`, or None for unsupported currency
        codes.
    """
    exponent = _MINOR_UNIT_EXPONENTS.get(amount.currency)
    if exponent is None:
        return None
    if exponent == 0:
        return f"{amount.amount_minor:,} {amount.currency}"
    scale = 10**exponent
    major, minor = divmod(amount.amount_minor, scale)
    return f"{major:,}.{minor:0{exponent}d} {amount.currency}"


def build_order_facts(facts: OrderFacts | None, first_source: int) -> tuple[OrderFact, ...]:
    """Turn allow-listed `OrderFacts` into numbered `OrderFact` entries for drafting prompts.

    Args:
        facts: Allow-listed order context, or None when no order is attached.
        first_source: First numeric `S<n>` source ID after any retrieved KB policy sources.

    Returns:
        Numbered facts covering statuses, UTC dates, supported monetary totals, and order items.
    """
    if facts is None:
        return ()
    entries = [
        *_scalar_entries(facts),
        *_money_entries(facts),
        *_item_entries(facts.items),
    ]
    return tuple(
        OrderFact(
            source_id=f"S{first_source + index}",
            field=field,
            value=value,
            grounding_values=grounding_values,
        )
        for index, (field, value, grounding_values) in enumerate(entries)
    )


def _scalar_entries(facts: OrderFacts) -> list[tuple[str, str, tuple[str, ...]]]:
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
    entries = [(field, value, ()) for field, value in texts if value is not None]
    entries.extend(
        (field, moment.astimezone(UTC).date().isoformat(), ())
        for field, moment in dates
        if moment is not None
    )
    return entries


def _money_entries(facts: OrderFacts) -> list[tuple[str, str, tuple[str, ...]]]:
    amounts = (
        ("order_total", facts.order_total),
        ("shipping_cost", facts.shipping_cost),
        ("refund_amount", facts.refund_amount),
    )
    entries: list[tuple[str, str, tuple[str, ...]]] = []
    for field, amount in amounts:
        if amount is None:
            continue
        formatted = format_money_amount(amount)
        if formatted is None:
            continue
        entries.append((field, formatted, _money_grounding_values(amount, formatted)))
    return entries


def _money_grounding_values(amount: MoneyAmount, formatted: str) -> tuple[str, ...]:
    candidates = [formatted]
    if _MINOR_UNIT_EXPONENTS[amount.currency] == 0 and (
        amount.amount_minor >= _ZERO_DECIMAL_GROUPING_THRESHOLD
    ):
        candidates.append(f"{amount.amount_minor} {amount.currency}")
    if amount.currency == "USD":
        candidates.append(f"${formatted.removesuffix(' USD')}")
    return tuple(dict.fromkeys(candidates))


def _item_entries(items: tuple[OrderItemSummary, ...]) -> list[tuple[str, str, tuple[str, ...]]]:
    return [("order_items", _format_item(entry), (entry.product_name,)) for entry in items]


def _format_item(entry: OrderItemSummary) -> str:
    details = [f"qty: {entry.quantity}"]
    if entry.category is not None:
        details.append(f"category: {entry.category}")
    if entry.unit_price is not None:
        unit_price = format_money_amount(entry.unit_price)
        if unit_price is not None:
            details.append(f"unit price: {unit_price}")
    return f"{entry.product_name} ({', '.join(details)})"
