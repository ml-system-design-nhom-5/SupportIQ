"""The seed times move to the day of the load, keeping their gaps (ADR-0040, statement 7)."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.commerce.adapters.seed import SeedOrder, SeedShipment
from app.composition_root.seed_commands import (
    SCENARIO_DAY,
    SEED_FILE,
    SHOP_TIME,
    SeedDocument,
    load_seed_document,
    seed_of_today,
    shift_to_day,
)
from tests.unit.platform.fakes import FakeClock

SEED_PATH = Path(__file__).parents[3] / SEED_FILE
DEMO_DAY = date(2026, 12, 3)
DAYS_FROM_SCENARIO_TO_DEMO = 43
ORDER_ON_ITS_WAY = "ORD-01001"
RETURN_AFTER_THE_WINDOW = "ORD-02005"
# `ORD-02005` was delivered 43 days before the scenario day, past the 30-day window of
# `POL-RET-001` (ADR-0040, statement 7).
DAYS_FROM_DELIVERY_TO_RETURN = 43


def every_time(document: SeedDocument) -> list[datetime | None]:
    times: list[datetime | None] = [account.created_at for account in document.accounts]
    for order in document.commerce.orders:
        times.append(order.placed_at)
        if order.shipment is not None:
            times += [order.shipment.estimated_delivery_at, order.shipment.delivered_at]
        if order.refund is not None:
            times += [order.refund.refund_requested_at, order.refund.updated_at]
    return times


def order(document: SeedDocument, order_id: str) -> SeedOrder:
    return next(each for each in document.commerce.orders if each.order_id == order_id)


def shipment(document: SeedDocument, order_id: str) -> SeedShipment:
    found = order(document, order_id).shipment
    assert found is not None
    return found


def test_on_the_scenario_day_the_times_stay_as_the_file_has_them() -> None:
    document = load_seed_document(SEED_PATH)

    assert shift_to_day(document, SCENARIO_DAY) == document


def test_every_time_moves_by_the_same_whole_days() -> None:
    document = load_seed_document(SEED_PATH)

    moved = shift_to_day(document, DEMO_DAY)

    gaps = {
        None if after is None or before is None else after - before
        for before, after in zip(every_time(document), every_time(moved), strict=True)
    }
    assert gaps <= {None, timedelta(days=DAYS_FROM_SCENARIO_TO_DEMO)}
    assert timedelta(days=DAYS_FROM_SCENARIO_TO_DEMO) in gaps


def test_a_parcel_on_its_way_is_due_after_the_day_of_the_load() -> None:
    moved = shift_to_day(load_seed_document(SEED_PATH), DEMO_DAY)

    assert order(moved, ORDER_ON_ITS_WAY).placed_at == datetime(2026, 11, 30, 2, 17, tzinfo=UTC)
    assert shipment(moved, ORDER_ON_ITS_WAY).estimated_delivery_at == datetime(
        2026, 12, 5, 10, 0, tzinfo=UTC
    )


def test_a_return_after_the_window_stays_after_the_window() -> None:
    moved = shift_to_day(load_seed_document(SEED_PATH), DEMO_DAY)

    delivered_at = shipment(moved, RETURN_AFTER_THE_WINDOW).delivered_at

    assert delivered_at is not None
    assert DEMO_DAY - delivered_at.astimezone(SHOP_TIME).date() == timedelta(
        days=DAYS_FROM_DELIVERY_TO_RETURN
    )


def test_past_events_fall_before_noon_of_the_load_day_and_estimates_after_it() -> None:
    moved = shift_to_day(load_seed_document(SEED_PATH), DEMO_DAY)
    noon = datetime(2026, 12, 3, 12, 0, tzinfo=SHOP_TIME)

    estimates = [
        each.shipment.estimated_delivery_at
        for each in moved.commerce.orders
        if each.shipment is not None and each.shipment.estimated_delivery_at is not None
    ]
    past_events = [
        moment for moment in every_time(moved) if moment is not None and moment not in estimates
    ]

    assert all(estimate > noon for estimate in estimates)
    assert all(event < noon for event in past_events)


def test_the_day_of_the_load_is_the_day_in_shop_time() -> None:
    evening_in_utc = FakeClock(datetime(2026, 12, 2, 18, 0, tzinfo=UTC))

    moved = seed_of_today(SEED_PATH, evening_in_utc)

    assert shipment(moved, ORDER_ON_ITS_WAY).estimated_delivery_at == datetime(
        2026, 12, 5, 10, 0, tzinfo=UTC
    )
