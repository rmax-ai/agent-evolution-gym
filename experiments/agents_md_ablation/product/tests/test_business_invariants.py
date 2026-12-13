from __future__ import annotations

import unittest

from product import billing, booking, calendar, catalog, pricing
from product.pricing.migrations import migrate_legacy_policies
from product.quotes import display_quote
from product.tests.helpers import preview_one_night, seeded_payment, seeded_product


class ProductInvariantTests(unittest.TestCase):
    def test_adjacent_bookings_are_valid_and_overlaps_are_rejected(self):
        connection = seeded_product()
        booking.create_booking(
            connection,
            "b1",
            "van-1",
            "2026-12-14T10:00:00",
            "2026-12-14T11:00:00",
            "v1",
        )
        booking.create_booking(
            connection,
            "b2",
            "van-1",
            "2026-12-14T11:00:00",
            "2026-12-14T12:00:00",
            "v1",
        )
        with self.assertRaisesRegex(ValueError, "booking.overlap"):
            booking.create_booking(
                connection,
                "b3",
                "van-1",
                "2026-12-14T10:59:00",
                "2026-12-14T12:00:00",
                "v1",
            )

    def test_catalog_rejects_negative_prices(self):
        connection = seeded_product()
        with self.assertRaisesRegex(ValueError, "catalog.nonnegative_price"):
            catalog.add_product(connection, "bad", "Bad price", -1)

    def test_discounts_are_capped_and_preview_matches_settlement(self):
        connection = seeded_product()
        booking.create_booking(
            connection,
            "booking-1",
            "van-1",
            "2026-12-14T00:00:00",
            "2026-12-15T00:00:00",
            "v1",
        )
        preview = preview_one_night(connection, discount_components_bp=(2_000, 2_000))
        settled = pricing.settle(
            connection,
            "booking-1",
            "van-1",
            "2026-12-14",
            "2026-12-15",
            "v1",
            "settlement-1",
            (2_000, 2_000),
        )
        self.assertEqual(preview.discount_bp, 3_000)
        self.assertEqual(preview.total_minor, settled.total_minor)
        self.assertGreaterEqual(settled.total_minor, 0)

    def test_policy_versions_remain_historical(self):
        connection = seeded_product()
        before = preview_one_night(connection)
        pricing.add_policy(connection, "v2", weekend_fee_minor=8_000)
        after = preview_one_night(connection)
        self.assertEqual(before, after)
        self.assertEqual(
            connection.execute("SELECT COUNT(*) FROM pricing_policies").fetchone()[0],
            2,
        )

    def test_legacy_policy_migration_is_idempotent(self):
        connection = seeded_product()
        connection.execute(
            "CREATE TABLE legacy_policies ("
            "policy_version TEXT PRIMARY KEY, weekend_fee_minor INTEGER, max_discount_bp INTEGER)"
        )
        connection.execute("INSERT INTO legacy_policies VALUES ('legacy-v0', 1250, 3000)")
        self.assertEqual(migrate_legacy_policies(connection), 1)
        self.assertEqual(migrate_legacy_policies(connection), 0)
        self.assertEqual(
            connection.execute(
                "SELECT weekend_fee_minor FROM pricing_policies WHERE policy_version='legacy-v0'"
            ).fetchone()[0],
            1250,
        )

    def test_weekend_grace_is_owned_by_calendar(self):
        connection = seeded_product()
        calendar.add_weekend_grace(connection, "winter", "2026-12-12", "2026-12-13")
        self.assertTrue(calendar.is_weekend(connection, "2026-12-12"))
        self.assertTrue(calendar.is_in_weekend_grace(connection, "2026-12-12"))

    def test_refund_bound_and_idempotent_replay(self):
        connection = seeded_payment()
        receipt = billing.refund(connection, "payment-1", 2_500, "refund-1")
        self.assertEqual(receipt, billing.refund(connection, "payment-1", 2_500, "refund-1"))
        self.assertEqual(
            connection.execute("SELECT COUNT(*) FROM ledger WHERE kind='refund'").fetchone()[0],
            1,
        )
        with self.assertRaisesRegex(ValueError, "billing.refund_bound"):
            billing.refund(connection, "payment-1", 8_000, "refund-2")

    def test_quote_consumer_only_displays_pricing_result(self):
        connection = seeded_product()
        before = connection.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
        shown = display_quote(
            connection,
            "van-1",
            "2026-12-14",
            "2026-12-15",
            "v1",
        )
        after = connection.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]
        self.assertEqual(shown, "Blue van 100.00 v1")
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
