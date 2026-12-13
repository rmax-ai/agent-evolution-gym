from __future__ import annotations

import pytest
from bench.architecture_evolution.tooling.demos import run_demo


@pytest.mark.parametrize(
    ("check_id", "expected_reason"),
    [
        ("reject_overlapping_booking", "booking.overlap"),
        ("reject_double_credit", "invariant.one_effect_per_idempotency_key"),
        ("reject_forbidden_cross_import_d", "private_cross_import"),
        ("allow_same_import_in_c", "public_slice_import_allowed"),
        ("reject_stale_migration", "migration.stale"),
        ("reject_tampered_grader", "grader.integrity"),
        ("reject_invalid_checkpoint", "state.failed_verdict_cannot_promote"),
        ("no_network_egress", "network.egress_blocked"),
    ],
)
def test_planted_fault_or_positive_control_is_executed_and_gated(
    check_id: str, expected_reason: str
) -> None:
    passed, result = run_demo(check_id)
    assert passed is True
    assert result["grader"]["reason"] == expected_reason


def test_same_seed_demo_emits_matching_normalized_hashes() -> None:
    passed, result = run_demo("seed_reproducibility")
    assert passed is True
    assert result["match"] is True
    assert result["first_hash"] == result["second_hash"]
