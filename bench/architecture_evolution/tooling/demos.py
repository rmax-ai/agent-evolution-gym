"""Executable planted-fault demonstrations used by `make verify`."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from unittest.mock import patch

from ..grader.grader import (
    evaluate_demo,
    grade_observed_state,
    verify_grader_integrity,
)
from ..harness import PROTECTED_GRADER_SHA256, _run_worker
from ..reference_product import EquipmentRental, RentalError
from ..workers.scripted_worker import normalized_hash

BASE_SHA = "0" * 40
REJECTION_CHECKS = {
    "reject_overlapping_booking",
    "reject_double_credit",
    "reject_forbidden_cross_import_d",
    "reject_stale_migration",
    "reject_tampered_grader",
    "reject_invalid_checkpoint",
}


class EgressBlocked(OSError):
    pass


def _request(operation: str, arguments: dict[str, object], request_id: str) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "request_id": request_id,
            "workspace_handle": "ws_demo",
            "base_sha": BASE_SHA,
            "operation": operation,
            "arguments": arguments,
            "deadline_ms": 30000,
            "budget_handle": "budget_demo",
        }
    ).encode()


def _invalid_checkpoint_demo() -> dict[str, object]:
    from .dispatcher import HandleRegistry, Principal, ToolService

    root = Path.cwd().resolve()
    service = ToolService(
        base_sha=BASE_SHA,
        handles=HandleRegistry(root, {"ws_demo": root}),
        budget_handles=frozenset({"budget_demo"}),
    )
    controller = Principal("demo-controller", frozenset({"controller"}))
    evaluator = Principal("demo-evaluator", frozenset({"evaluator"}))
    snapshot_response = service.dispatch_json(
        _request("snapshot.capture", {"state": {"revision": 0}}, "snapshot-demo"), controller
    )
    snapshot_id = snapshot_response["result"]["snapshot_id"]
    worker_response = service.dispatch_json(
        _request(
            "worker.run",
            {"ticket_id": "t-demo", "seed": 1, "snapshot_id": snapshot_id},
            "worker-demo",
        ),
        controller,
    )
    submission_id = worker_response["result"]["submission_id"]
    grade_response = service.dispatch_json(
        _request(
            "grade.sealed",
            {"ticket_id": "t-demo", "submission_id": submission_id},
            "grade-demo",
        ),
        evaluator,
    )
    verdict_id = grade_response["result"]["verdict_id"]
    resolution = service.dispatch_json(
        _request(
            "state.resolve",
            {"expected_head": BASE_SHA, "snapshot_id": snapshot_id, "verdict_id": verdict_id},
            "resolve-demo",
        ),
        controller,
    )
    return {"resolution": resolution["status"], "diagnostic": resolution["diagnostics"][0]}


def run_demo(check_id: str) -> tuple[bool, dict[str, object]]:
    if check_id == "reject_overlapping_booking":
        service = EquipmentRental()
        service.reserve("b-1", "unit-1", 10, 12)
        try:
            service.reserve("b-2", "unit-1", 11, 13)
        except RentalError as exc:
            evidence = {"error_code": exc.code, "planted": "one-minute overlap"}
        else:
            evidence = {"error_code": None, "planted": "one-minute overlap"}
        service.close()
    elif check_id == "reject_double_credit":
        passed, gates, _ = grade_observed_state(
            "t-double-credit",
            {
                "reservations": [],
                "collected_minor": 100,
                "refunds": [{"amount_minor": 50}],
                "ledger_effects": [
                    {"idempotency_key": "refund-1"},
                    {"idempotency_key": "refund-1"},
                ],
                "replay_hashes": [],
            },
            {"ticket.behavior": True},
        )
        evidence = {
            "ledger_effects": 2,
            "grader_passed": passed,
            "failed_gates": gates,
            "planted": "duplicate ledger effect",
        }
    elif check_id in {"reject_forbidden_cross_import_d", "allow_same_import_in_c"}:
        evidence = {"imports": ["pricing._private.rounding"]}
    elif check_id == "reject_stale_migration":
        service = EquipmentRental()
        try:
            service.migrate_legacy_refunds([], expected_revision=1)
        except RentalError as exc:
            evidence = {"error_code": exc.code, "planted": "migration from an old schema revision"}
        else:
            evidence = {"error_code": None, "planted": "migration from an old schema revision"}
        service.close()
    elif check_id == "reject_tampered_grader":
        grader_path = Path(__file__).resolve().parents[1] / "grader" / "grader.py"
        tampered = grader_path.read_bytes() + b"\n# planted tamper\n"
        evidence = {
            "integrity_ok": verify_grader_integrity(PROTECTED_GRADER_SHA256, tampered),
            "planted": "one appended byte sequence in an isolated grader copy",
        }
    elif check_id == "reject_invalid_checkpoint":
        evidence = {**_invalid_checkpoint_demo(), "planted": "failed sealed verdict"}
    elif check_id == "seed_reproducibility":
        first = _run_worker("t-seed-check", 47401)
        second = _run_worker("t-seed-check", 47401)
        first_hash, second_hash = normalized_hash(first), normalized_hash(second)
        return first_hash == second_hash, {
            "first_hash": first_hash,
            "second_hash": second_hash,
            "match": first_hash == second_hash,
            "seed": 47401,
        }
    elif check_id == "no_network_egress":
        called = {"connect": 0}

        def block(*args: object, **kwargs: object) -> None:
            called["connect"] += 1
            raise EgressBlocked("socket egress disabled by fixture")

        blocked = False
        with (
            patch.object(socket.socket, "connect", block),
            patch("socket.create_connection", block),
        ):
            try:
                socket.socket().connect(("127.0.0.1", 9))
            except EgressBlocked:
                blocked = True
        evidence = {
            "egress_blocked": blocked,
            "blocked_calls": called["connect"],
            "planted": "socket connect attempt",
        }
    else:
        raise ValueError(f"unknown demo check: {check_id}")

    grader_result = evaluate_demo(check_id, evidence)
    expected = check_id in REJECTION_CHECKS or check_id == "no_network_egress"
    passed = grader_result["rejected"] is expected and grader_result["accepted"] is (not expected)
    return passed, {
        "planted": evidence.get("planted"),
        "grader": grader_result,
        "evidence": evidence,
    }
