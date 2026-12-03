"""Unit tests of `build_known_values` with nullable fields and mock-order recipient data."""

from app.commerce import OrderId, OrderReferences
from app.pseudonymization.application.pseudonymize import build_known_values
from app.pseudonymization.domain import KnownValue, PseudonymType
from tests.unit.pseudonymization.fakes import CONTACT


def test_build_known_values_handles_nullable_address_and_transaction_id() -> None:
    references = OrderReferences(
        order_id=OrderId("ORD-1001"),
        tracking_code="GIAO89254563",
        transaction_id=None,
        shipping_address=None,
        recipient_name="Hoang Van Yen",
        recipient_phone="0945.146.155",
    )

    known = build_known_values(CONTACT, references)

    assert KnownValue(PseudonymType.ORDER_ID, "ORD-1001") in known
    assert KnownValue(PseudonymType.TRACKING_ID, "GIAO89254563") in known
    assert KnownValue(PseudonymType.NAME, "Hoang Van Yen") in known
    assert KnownValue(PseudonymType.NAME, "Hoang") in known
    assert KnownValue(PseudonymType.NAME, "Van") in known
    assert KnownValue(PseudonymType.NAME, "Yen") in known
    assert KnownValue(PseudonymType.PHONE, "0945.146.155") in known
    assert all(item.pseudonym_type is not PseudonymType.ADDRESS for item in known)
    assert all(item.pseudonym_type is not PseudonymType.TRANSACTION_ID for item in known)
