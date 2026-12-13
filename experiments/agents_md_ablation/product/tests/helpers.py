from __future__ import annotations

from product import billing, catalog, pricing
from product.common import connect


def seeded_product():
    connection = connect()
    catalog.add_product(connection, "van-1", "Blue van", 10_000)
    pricing.add_policy(connection, "v1", weekend_fee_minor=2_500)
    return connection


def seeded_payment():
    connection = seeded_product()
    connection.execute(
        "INSERT INTO bookings "
        "(booking_id, product_id, starts_at, ends_at, policy_version, status) "
        "VALUES ('booking-1', 'van-1', '2026-12-12T10:00:00', "
        "'2026-12-13T10:00:00', 'v1', 'confirmed')"
    )
    billing.collect_payment(connection, "payment-1", "booking-1", 10_000, "charge-1")
    return connection


def preview_one_night(connection, **overrides):
    values = {
        "product_id": "van-1",
        "starts_at": "2026-12-14",
        "ends_at": "2026-12-15",
        "policy_version": "v1",
        "discount_components_bp": (),
    }
    values.update(overrides)
    return pricing.preview(connection, **values)
