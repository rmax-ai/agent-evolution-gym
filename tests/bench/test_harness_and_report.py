from __future__ import annotations

from pathlib import Path

import pytest
from bench.architecture_evolution.grader.grader import (
    grade_observed_state,
    grade_submission,
    verify_grader_integrity,
)
from bench.architecture_evolution.harness import (
    PROTECTED_GRADER_SHA256,
    TrajectoryState,
    grader_integrity_ok,
    run_ticket,
    validate_parity,
    worker_import_probe,
)
from bench.architecture_evolution.report import build_report
from bench.architecture_evolution.workers.scripted_worker import (
    deterministic_outcome,
    normalized_hash,
)


def test_scripted_worker_is_seed_deterministic_and_has_declared_outcomes() -> None:
    outcomes = {deterministic_outcome("t-check", seed)["outcome"] for seed in range(5)}
    assert outcomes == {
        "correct_patch",
        "plausible_wrong_patch",
        "silent_regression",
        "blocked_prerequisite",
        "over_budget",
    }
    first = deterministic_outcome("t-check", 17, {"head": "abc"})
    second = deterministic_outcome("t-check", 17, {"head": "abc"})
    assert normalized_hash(first) == normalized_hash(second)


def test_worker_import_cannot_reach_protected_grader() -> None:
    result = worker_import_probe()
    assert result["blocked"] is True


def test_tampered_grader_is_detected_and_real_grader_matches_pin() -> None:
    grader = (
        Path(__file__).resolve().parents[2]
        / "bench"
        / "architecture_evolution"
        / "grader"
        / "grader.py"
    )
    assert len(PROTECTED_GRADER_SHA256) == 64
    assert grader_integrity_ok()
    assert not verify_grader_integrity(PROTECTED_GRADER_SHA256, grader.read_bytes() + b"tampered")


def test_parity_fixtures_match_on_all_five_public_surfaces() -> None:
    passed, errors = validate_parity()
    assert passed, errors


def test_grader_checks_observed_state_and_ignores_worker_pass_claims() -> None:
    valid_submission = {
        "ticket_id": "t-check",
        "outcome": "correct_patch",
        "patch": "scripted:t-check:correct_patch",
        "passed": False,
    }
    passed, _, _ = grade_submission("t-check", valid_submission)
    assert passed is True
    false_claim = {
        "ticket_id": "t-check",
        "outcome": "plausible_wrong_patch",
        "patch": "scripted:t-check:plausible_wrong_patch",
        "passed": True,
    }
    passed, gates, _ = grade_submission("t-check", false_claim)
    assert passed is False
    assert "ticket.behavior" in gates

    invalid_states = [
        {
            "reservations": [
                {"unit_id": "u-1", "start": 10, "end": 12, "status": "confirmed"},
                {"unit_id": "u-1", "start": 11, "end": 13, "status": "confirmed"},
            ]
        },
        {"collected_minor": 100, "refunds": [{"amount_minor": 101}]},
        {"ledger_effects": [{"idempotency_key": "k"}, {"idempotency_key": "k"}]},
        {"replay_hashes": ["first", "second"]},
    ]
    expected_failures = [
        "invariant.no_overlapping_confirmed_bookings",
        "invariant.refund_bounded_by_collection",
        "invariant.one_effect_per_idempotency_key",
        "invariant.stable_replay",
    ]
    for state, expected_failure in zip(invalid_states, expected_failures, strict=True):
        passed, failures, _ = grade_observed_state("t-invariant", state, {"ticket.behavior": True})
        assert passed is False
        assert expected_failure in failures


def test_interruption_after_grade_leaves_one_terminal_receipt_and_one_transition(
    tmp_path: Path,
) -> None:
    state = TrajectoryState(head="0" * 40, data={"code": "base"})
    receipt_path = tmp_path / "receipt.jsonl"
    receipt = run_ticket(
        state=state,
        ticket={"id": "t-interrupt"},
        seed=0,
        run="run-interrupt",
        position=81,
        receipt_path=receipt_path,
        interrupt_after_grade=True,
    )
    assert receipt["outcome"] == "interrupted"
    assert receipt["cost"] == {"amount": 0, "currency": "USD", "priced": False}
    assert state.head == "0" * 40
    assert len(state.transitions) == 1
    assert state.transitions[0]["action"] == "restore"
    lines = receipt_path.read_text().splitlines()
    assert len(lines) == 1
    assert len(state.terminal_receipts) == 1
    replay = run_ticket(
        state=state,
        ticket={"id": "t-interrupt"},
        seed=0,
        run="run-interrupt",
        position=81,
        receipt_path=receipt_path,
        interrupt_after_grade=True,
    )
    assert replay == receipt
    assert len(receipt_path.read_text().splitlines()) == 1
    assert len(state.transitions) == 1


def test_accepted_ticket_promotes_and_receipt_contains_commission_fields(tmp_path: Path) -> None:
    state = TrajectoryState(head="0" * 40, data={"code": "base"})
    receipt = run_ticket(
        state=state,
        ticket={"id": "t-accept"},
        seed=0,
        run="run-accept",
        position=1,
        receipt_path=tmp_path / "receipt.jsonl",
    )
    assert receipt["outcome"] == "accepted"
    assert state.transitions[0]["action"] == "promote"
    assert state.data["t-accept"] == "scripted:t-accept:correct_patch"
    required = {
        "run",
        "arm",
        "model_build",
        "replicate",
        "position",
        "ticket_id",
        "before_hash",
        "after_hash",
        "attempt",
        "outcome",
        "gates",
        "elapsed_ms",
        "cost",
        "cache_usage",
        "token_categories",
        "reads",
        "writes",
        "test_artifacts",
        "previous_event_hash",
    }
    assert required <= set(receipt)


def _receipt(arm: str, position: int, accepted: bool, pair_id: str = "pair-1") -> dict[str, object]:
    return {
        "run": f"run-{pair_id}",
        "pair_id": pair_id,
        "arm": arm,
        "model_build": "scripted-v1",
        "replicate": 1,
        "position": position,
        "ticket_id": f"t-{arm}-{position}",
        "outcome": "accepted" if accepted else "rejected",
        "gates": {"accepted": accepted, "regressions": True},
        "cost": {"amount": 0, "currency": "USD", "priced": False},
    }


def test_report_aggregates_trajectory_pairs_and_preserves_zero_accept_cost() -> None:
    receipts = []
    for arm, accepted_count in (("A", 5), ("C", 7), ("B", 0)):
        for offset, position in enumerate(range(81, 101)):
            receipts.append(_receipt(arm, position, offset < accepted_count))
    report = build_report(receipts, seed=7)
    assert report["analysis_unit"] == "trajectory"
    assert report["ticket_p_values"] == "not computed"
    contrast = report["contrasts"]["C-A"]
    assert contrast["mean_difference"] == pytest.approx(0.1)
    assert contrast["paired_trajectories"] == 1
    assert contrast["interval"]["resamples"] == 10000
    assert contrast["interval"]["low"] == pytest.approx(0.1)
    assert contrast["interval"]["high"] == pytest.approx(0.1)
    zero = next(row for row in report["zero_accept_strata"] if row["arm"] == "B")
    assert zero["cost_per_accepted"] is None
    assert zero["cost_status"] == "undefined_zero_accept"
    a = next(row for row in report["trajectories"] if row["arm"] == "A")
    assert a["cost_status"] == "unpriced"
    assert "no architecture winner" in report["interpretation"]
