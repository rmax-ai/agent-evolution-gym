from __future__ import annotations

import pytest
from bench.architecture_evolution.reference_product import (
    CLIAdapter,
    DeterministicClock,
    EquipmentRental,
    HTTPAdapter,
    RentalError,
    to_minor_units,
)


def test_half_open_reservations_allow_adjacency_reject_overlap_and_preserve_cancel() -> None:
    service = EquipmentRental()
    service.reserve("b-1", "unit-1", 10, 11)
    service.reserve("b-2", "unit-1", 11, 12)
    with pytest.raises(RentalError, match="confirmed reservations") as exc:
        service.reserve("b-overlap", "unit-1", 10, 12)
    assert exc.value.code == "booking.overlap"
    service.cancel("b-1")
    service.cancel("b-1")
    service.reserve("b-after-cancel", "unit-1", 10, 11)
    service.close()


def test_refunds_are_bounded_and_exactly_once_per_idempotency_key() -> None:
    service = EquipmentRental()
    service.collect_payment("p-1", "25.00")
    first = service.refund("p-1", "refund-1", "10.00")
    replay = service.refund("p-1", "refund-1", "10.00")
    assert first == replay
    assert service.effect_count("refund-1") == 1
    with pytest.raises(RentalError) as exc:
        service.refund("p-1", "refund-2", "16.00")
    assert exc.value.code == "payment.refund_limit"
    with pytest.raises(RentalError) as conflict:
        service.refund("p-1", "refund-1", "11.00")
    assert conflict.value.code == "idempotency.conflict"
    service.close()


def test_replay_has_identical_persisted_state_and_emitted_events() -> None:
    observations = []
    for _ in range(2):
        service = EquipmentRental(DeterministicClock())
        service.reserve("b-1", "unit-1", 10, 11)
        service.collect_payment("p-1", "25.00")
        service.refund("p-1", "refund-1", "10.00")
        service.refund("p-1", "refund-1", "10.00")
        observations.append((service.state_hash(), service.events()))
        service.close()
    assert observations[0] == observations[1]


def test_late_fee_is_capped_and_historical_total_is_unchanged() -> None:
    service = EquipmentRental()
    service.record_historical_total("old-rental", 4200)
    assert service.late_return_fee(1000, 400, 5) == 1000
    preview = service.preview_late_fee(1000, 400, 5)
    final = service.assess_late_fee("new-rental", "late-fee-1", 1000, 400, 5)
    retry = service.assess_late_fee("new-rental", "late-fee-1", 1000, 400, 5)
    assert preview["fee_minor"] == final["fee_minor"] == retry["fee_minor"] == 1000
    assert service.effect_count("late-fee-1") == 1
    assert [event["kind"] for event in service.events()] == ["late_fee.assessed"]
    assert (
        service.db.execute(
            "SELECT total_minor FROM historical_totals WHERE rental_id='old-rental'"
        ).fetchone()[0]
        == 4200
    )
    service.close()


def test_legacy_refund_migration_is_idempotent_and_rejects_stale_revision() -> None:
    service = EquipmentRental()
    service.collect_payment("p-1", "12.00")
    legacy = [{"legacy_id": "old-1", "payment_id": "p-1", "amount_minor": 700}]
    assert service.migrate_legacy_refunds(legacy, expected_revision=2) == 1
    assert service.migrate_legacy_refunds(legacy, expected_revision=2) == 0
    assert service.effect_count("legacy-refund:old-1") == 1
    with pytest.raises(RentalError) as exc:
        service.migrate_legacy_refunds([], expected_revision=1)
    assert exc.value.code == "migration.stale"
    service.close()


def test_money_utc_and_http_cli_adapters_keep_public_shapes() -> None:
    assert to_minor_units("1.25") == 125
    clock = DeterministicClock()
    assert clock.isoformat() == "2026-01-01T00:00:00Z"
    service = EquipmentRental(clock)
    http = HTTPAdapter(service)
    status, body = http.post_reservation(
        {"booking_id": "b-1", "unit_id": "u-1", "start_minute": 1, "end_minute": 2}
    )
    assert (status, body) == (201, {"booking_id": "b-1", "status": "confirmed"})
    status, body = http.post_reservation(
        {"booking_id": "b-2", "unit_id": "u-1", "start_minute": 1, "end_minute": 3}
    )
    assert status == 409
    assert body == {"error": {"code": "booking.overlap"}}
    assert CLIAdapter(service).dispatch(["reserve", "b-3", "u-2", "5", "6"]) == {
        "booking_id": "b-3",
        "status": "confirmed",
    }
    service.close()
