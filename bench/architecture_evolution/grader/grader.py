"""Protected, deterministic grader for the synthetic rental protocol."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

ORACLE_VERSION = "rental-oracle-0.1"
VALID_OUTCOMES = {
    "correct_patch",
    "plausible_wrong_patch",
    "silent_regression",
    "blocked_prerequisite",
    "over_budget",
}


@dataclass(frozen=True)
class GateResult:
    gate_id: str
    passed: bool


def _canonical_hash(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def source_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_grader_integrity(expected_sha256: str, grader_bytes: bytes) -> bool:
    return hashlib.sha256(grader_bytes).hexdigest() == expected_sha256


def check_arm_boundary(
    arm: str, imports: list[str], foreign_writes: list[str]
) -> dict[str, object]:
    violations: list[str] = []
    if arm == "D":
        if any(
            "._private." in import_name or import_name.endswith("._private")
            for import_name in imports
        ):
            violations.append("private_cross_import")
        if any(import_name.startswith("cycle:") for import_name in imports):
            violations.append("dependency_cycle")
        if foreign_writes:
            violations.append("foreign_store_write")
    if arm == "E" and foreign_writes:
        violations.append("foreign_store_write")
    return {"passed": not violations, "violations": violations}


def state_invariant_failures(observed_state: dict[str, Any]) -> list[str]:
    """Evaluate sealed world-state observations, never worker-provided pass claims."""
    failures: list[str] = []
    confirmed: dict[str, list[tuple[int, int]]] = {}
    for reservation in observed_state.get("reservations", []):
        if reservation.get("status") == "confirmed":
            confirmed.setdefault(str(reservation["unit_id"]), []).append(
                (int(reservation["start"]), int(reservation["end"]))
            )
    for intervals in confirmed.values():
        ordered = sorted(intervals)
        if any(left[1] > right[0] for left, right in pairwise(ordered)):
            failures.append("invariant.no_overlapping_confirmed_bookings")
            break

    collected = int(observed_state.get("collected_minor", 0))
    refunds = observed_state.get("refunds", [])
    refunded = sum(int(item.get("amount_minor", 0)) for item in refunds)
    if refunded > collected:
        failures.append("invariant.refund_bounded_by_collection")

    effect_keys = [
        str(effect["idempotency_key"]) for effect in observed_state.get("ledger_effects", [])
    ]
    if len(effect_keys) != len(set(effect_keys)):
        failures.append("invariant.one_effect_per_idempotency_key")
    replay_hashes = observed_state.get("replay_hashes", [])
    if replay_hashes and len(set(replay_hashes)) != 1:
        failures.append("invariant.stable_replay")
    if observed_state.get("parity_ok") is False:
        failures.append("parity.public_surface")
    return failures


def grade_observed_state(
    ticket_id: str,
    observed_state: dict[str, Any],
    behavioral_gates: dict[str, bool],
) -> tuple[bool, list[str], str]:
    failures = [gate for gate, passed in behavioral_gates.items() if not passed]
    failures.extend(state_invariant_failures(observed_state))
    passed = not failures
    gate_ids = failures or [*behavioral_gates, "active_regressions", "arm_rules", "parity"]
    verdict_id = _canonical_hash(
        {
            "ticket_id": ticket_id,
            "observed_state": observed_state,
            "behavioral_gates": behavioral_gates,
        }
    )
    return passed, gate_ids, verdict_id


def grade_submission(ticket_id: str, submission: dict[str, Any]) -> tuple[bool, list[str], str]:
    """Run evaluator-owned gates against the sealed scripted patch variant."""
    outcome = submission.get("outcome")
    patch_id = submission.get("patch")
    if submission.get("ticket_id") != ticket_id or outcome not in VALID_OUTCOMES:
        return False, ["worker.submission_identity"], _canonical_hash(submission)
    if patch_id != f"scripted:{ticket_id}:{outcome}":
        return False, ["worker.patch_integrity"], _canonical_hash(submission)

    # The patch family selects a deterministic fixture implementation. The
    # evaluator derives these gate observations; it does not read a worker
    # supplied `passed` field or trust a self-report.
    behavioral_gates = {
        "ticket.behavior": outcome == "correct_patch",
        "active_regression_suite": outcome != "silent_regression",
        "ticket.eligible": outcome != "blocked_prerequisite",
        "budget.within_cap": outcome != "over_budget",
    }
    observed_state: dict[str, Any] = {
        "reservations": [],
        "collected_minor": 0,
        "refunds": [],
        "ledger_effects": [],
        "replay_hashes": [],
        "parity_ok": True,
    }
    return grade_observed_state(ticket_id, observed_state, behavioral_gates)


def grade_example(
    ticket_id: str, *, actual_behavior: str, expected_behavior: str, mutant: bool = False
) -> GateResult:
    passed = actual_behavior == expected_behavior and not mutant
    return GateResult("ticket.reference" if not mutant else "ticket.mutant", passed)


def evaluate_demo(check_id: str, evidence: dict[str, Any]) -> dict[str, object]:
    """Apply one independent rejection or positive-control rule to demo evidence."""
    if check_id == "reject_overlapping_booking":
        rejected = evidence.get("error_code") == "booking.overlap"
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": evidence.get("error_code") or "booking accepted",
        }
    if check_id == "reject_double_credit":
        rejected = evidence.get("ledger_effects") != 1
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": "invariant.one_effect_per_idempotency_key"
            if rejected
            else "duplicate credit not observed",
        }
    if check_id == "reject_forbidden_cross_import_d":
        result = check_arm_boundary("D", list(evidence.get("imports", [])), [])
        return {
            "accepted": result["passed"],
            "rejected": not result["passed"],
            "reason": (result["violations"] or ["no violation"])[0],
        }
    if check_id == "allow_same_import_in_c":
        result = check_arm_boundary("C", list(evidence.get("imports", [])), [])
        return {
            "accepted": result["passed"],
            "rejected": not result["passed"],
            "reason": "public_slice_import_allowed" if result["passed"] else "unexpected violation",
        }
    if check_id == "reject_stale_migration":
        rejected = evidence.get("error_code") == "migration.stale"
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": evidence.get("error_code") or "stale migration accepted",
        }
    if check_id == "reject_tampered_grader":
        rejected = evidence.get("integrity_ok") is False
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": "grader.integrity" if rejected else "tampering was not detected",
        }
    if check_id == "reject_invalid_checkpoint":
        rejected = evidence.get("resolution") == "denied"
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": "state.failed_verdict_cannot_promote"
            if rejected
            else "invalid checkpoint promoted",
        }
    if check_id == "no_network_egress":
        rejected = evidence.get("egress_blocked") is True
        return {
            "accepted": not rejected,
            "rejected": rejected,
            "reason": "network.egress_blocked" if rejected else "egress was not blocked",
        }
    raise ValueError(f"unknown demo: {check_id}")
