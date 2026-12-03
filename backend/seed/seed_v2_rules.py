"""The rules that the commerce seed v2 follows, and its errors (ADR-0040, Checks).

`make_seed_v2` checks every rule before it writes the seed, and writes nothing when one fails.
The rules live in their own module so that the script stays within the module size of CODE-19.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum

from app.commerce import ShipmentStatus
from app.commerce.adapters.seed import SeedOrder
from app.composition_root.seed_commands import SeedDocument
from app.platform import BackendError

# The scenario day (glossary; ADR-0040, Conversion rules, statement 7).
SHOP_TIME = timezone(timedelta(hours=7))
SCENARIO_DAY = date(2026, 10, 21)
SCENARIO_NOON = datetime.combine(SCENARIO_DAY, time(12), SHOP_TIME)
# The shipment statuses of a parcel on its way, whose estimate falls after noon.
ON_ITS_WAY = frozenset({ShipmentStatus.IN_TRANSIT, ShipmentStatus.DELAYED})
BRAND = "tiki"


class SeedRule(StrEnum):
    """The rules that the seed follows (ADR-0040, Conversion rules and Checks)."""

    MODELS = "the seed models of backend accept the seed"
    ONE_PRICE = "each product has one price"
    PRODUCT_DETAILS = "each product has its category and description"
    REFUND_FIELDS = "each returned or cancelled order has its refund amount and status"
    DELIVERY_DATE = "each delivered order has its delivery date"
    TOTALS = "totals add up from the lines and the shipping cost"
    PAST_EVENTS = "past events fall before noon of the scenario day"
    ESTIMATES = "estimates of parcels on their way fall after noon of the scenario day"
    REFUND_TIMES = "refund times follow delivery or placing, and updates follow requests"
    UNIQUE_IDENTIFIERS = "each identifier is unique"
    NO_BRAND = 'no value holds "Tiki"'
    ACCOUNTS = "each customer account has its customer and its name"
    ADDRESSES = "every order of a customer goes to the one address of that customer"


class SeedSourceError(BackendError):
    """The seed v2 cannot be written, so nothing is written."""


class SourceChecksumError(SeedSourceError):
    """The shared order file is not the file that the manifests pin."""

    def __init__(self) -> None:
        """Build the error; it names no value of the file."""
        super().__init__("The shared order file differs from its pinned SHA-256.")


class SourceFormatError(SeedSourceError):
    """An input file lacks a field or a format that the conversion reads."""

    def __init__(self, file_name: str) -> None:
        """Build the error from the name of the file, never from its values."""
        super().__init__(f"{file_name} lacks a field or a format that the conversion reads.")


class SeedRuleError(SeedSourceError):
    """The seed would break a rule of ADR-0040."""

    def __init__(self, rule: SeedRule) -> None:
        """Build the error from the rule, never from a value of the seed."""
        super().__init__(f"The seed breaks the rule: {rule}.")
        self.rule = rule


def validate_seed(document: SeedDocument) -> None:
    """Check the rules that hold for the whole seed (ADR-0040, Checks, statement 1).

    Raises:
        SeedRuleError: The first rule that the seed breaks.
    """
    commerce = document.commerce
    price_by_id = {product.product_id: product.price.amount_minor for product in commerce.products}
    for order in commerce.orders:
        lines_total = sum(price_by_id[line.product_id] * line.quantity for line in order.lines)
        if order.order_total.amount_minor != lines_total + order.shipping_cost.amount_minor:
            raise SeedRuleError(SeedRule.TOTALS)
        _validate_times(order)
    _validate_unique_identifiers(document)
    _validate_customers(document)
    if BRAND in document.model_dump_json().lower():
        raise SeedRuleError(SeedRule.NO_BRAND)


def _validate_times(order: SeedOrder) -> None:
    shipment, refund = order.shipment, order.refund
    delivered_at = shipment.delivered_at if shipment is not None else None
    past_events = [order.placed_at, *([delivered_at] if delivered_at else [])]
    if refund is not None:
        past_events += [refund.refund_requested_at, refund.updated_at]
    if any(event >= SCENARIO_NOON for event in past_events):
        raise SeedRuleError(SeedRule.PAST_EVENTS)
    if shipment is not None and shipment.shipment_status in ON_ITS_WAY:
        estimate = shipment.estimated_delivery_at
        if estimate is None or estimate <= SCENARIO_NOON:
            raise SeedRuleError(SeedRule.ESTIMATES)
    if refund is not None and not (
        (delivered_at or order.placed_at) <= refund.refund_requested_at <= refund.updated_at
    ):
        raise SeedRuleError(SeedRule.REFUND_TIMES)


def _validate_unique_identifiers(document: SeedDocument) -> None:
    accounts, commerce = document.accounts, document.commerce
    shipments = [order.shipment for order in commerce.orders if order.shipment is not None]
    refunds = [order.refund for order in commerce.orders if order.refund is not None]
    identifiers_of_each_kind: Sequence[Sequence[object]] = (
        [account.account_id for account in accounts],
        [account.login_name for account in accounts],
        [customer.customer_id for customer in commerce.customers],
        [customer.email for customer in commerce.customers],
        [customer.phone for customer in commerce.customers],
        [product.product_id for product in commerce.products],
        [product.name for product in commerce.products],
        [order.order_id for order in commerce.orders],
        [order.transaction_id for order in commerce.orders],
        [shipment.shipment_id for shipment in shipments],
        [shipment.tracking_code for shipment in shipments],
        [refund.refund_id for refund in refunds],
    )
    for identifiers in identifiers_of_each_kind:
        if max(Counter(identifiers).values(), default=1) > 1:
            raise SeedRuleError(SeedRule.UNIQUE_IDENTIFIERS)


def _validate_customers(document: SeedDocument) -> None:
    commerce = document.commerce
    name_by_customer = {
        customer.customer_id: customer.display_name for customer in commerce.customers
    }
    for account in document.accounts:
        is_customer_role = account.role == "customer"
        customer_name = name_by_customer.get(account.customer_id) if account.customer_id else None
        if is_customer_role != (customer_name is not None):
            raise SeedRuleError(SeedRule.ACCOUNTS)
        if is_customer_role and customer_name != account.display_name:
            raise SeedRuleError(SeedRule.ACCOUNTS)
    addresses_by_customer = {
        customer_id: {
            order.shipping_address for order in commerce.orders if order.customer_id == customer_id
        }
        for customer_id in name_by_customer
    }
    if any(len(addresses) > 1 for addresses in addresses_by_customer.values()):
        raise SeedRuleError(SeedRule.ADDRESSES)
