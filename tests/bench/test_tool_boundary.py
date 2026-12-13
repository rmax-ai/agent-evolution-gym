from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from bench.architecture_evolution.tooling.dispatcher import (
    PRIVILEGE_BY_OPERATION,
    HandleRegistry,
    Principal,
    ToolService,
)
from bench.architecture_evolution.tooling.schemas import ToolResponse
from pydantic import ValidationError

BASE_SHA = "1" * 40
WORKSPACE = "ws_test"


def make_service(root: Path) -> ToolService:
    root.mkdir(parents=True, exist_ok=True)
    return ToolService(
        base_sha=BASE_SHA,
        handles=HandleRegistry(root, {WORKSPACE: root}),
        budget_handles=frozenset({"budget_test"}),
    )


def request(
    operation: str,
    arguments: dict[str, object],
    request_id: str = "request-1",
    *,
    base_sha: str = BASE_SHA,
) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "request_id": request_id,
            "workspace_handle": WORKSPACE,
            "base_sha": base_sha,
            "operation": operation,
            "arguments": arguments,
            "deadline_ms": 30000,
            "budget_handle": "budget_test",
        }
    ).encode()


def principal(*grants: str, identity_id: str = "test-user") -> Principal:
    return Principal(identity_id, frozenset(grants))


def test_envelope_and_operation_arguments_reject_unknown_fields(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    valid = json.loads(request("capability.inspect", {"capability_id": "reservations"}))
    valid["unexpected"] = True
    assert service.dispatch_json(json.dumps(valid), principal("worker_read"))["status"] == "invalid"
    assert (
        service.dispatch_json(
            request("capability.inspect", {"capability_id": "reservations", "debug": True}),
            principal("worker_read"),
        )["status"]
        == "invalid"
    )


def test_server_binds_identity_and_permissions_and_grade_is_evaluator_only(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    worker = principal("worker_read", "worker_sandbox")
    denied = service.dispatch_json(
        request("grade.sealed", {"ticket_id": "t-1", "submission_id": "sub-1"}), worker
    )
    assert denied["status"] == "denied"
    assert denied["diagnostics"] == ["permission.denied"]
    raw_with_role = json.loads(request("capability.inspect", {"capability_id": "reservations"}))
    raw_with_role["identity"] = {"grants": ["evaluator"]}
    assert service.dispatch_json(json.dumps(raw_with_role), worker)["status"] == "invalid"


@pytest.mark.parametrize(
    "nested_value",
    [
        {"path": "/etc/passwd"},
        {"shell": "echo unsafe"},
        {"filename": "fixtures/../../private.json"},
    ],
)
def test_handles_only_no_absolute_paths_shell_or_traversal(
    tmp_path: Path, nested_value: dict[str, str]
) -> None:
    service = make_service(tmp_path)
    response = service.dispatch_json(
        request("snapshot.capture", {"state": nested_value}), principal("controller")
    )
    assert response["status"] == "invalid"
    assert response["diagnostics"] == ["input.path_or_shell_forbidden"]


def test_workspace_handle_cannot_resolve_through_symlink_escape(tmp_path: Path) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace_root / "escape"
    link.symlink_to(outside, target_is_directory=True)
    service = ToolService(
        base_sha=BASE_SHA,
        handles=HandleRegistry(workspace_root, {WORKSPACE: link}),
        budget_handles=frozenset({"budget_test"}),
    )
    response = service.dispatch_json(
        request("capability.inspect", {"capability_id": "reservations"}), principal("worker_read")
    )
    assert response["status"] == "denied"
    assert response["diagnostics"] == ["workspace.handle_denied"]


def test_stale_base_sha_is_rejected_as_conflict(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    response = service.dispatch_json(
        request("capability.inspect", {"capability_id": "reservations"}, base_sha="2" * 40),
        principal("worker_read"),
    )
    assert response["status"] == "conflict"
    assert response["diagnostics"] == ["snapshot.stale_base_sha"]


def test_budget_handle_is_resolved_server_side(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    payload = json.loads(request("capability.inspect", {"capability_id": "reservations"}))
    payload["budget_handle"] = "budget_unregistered"
    response = service.dispatch_json(json.dumps(payload), principal("worker_read"))
    assert response["status"] == "denied"
    assert response["diagnostics"] == ["budget.handle_denied"]


def test_worker_run_enforces_server_call_cap_and_deadline(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    controller = principal("controller")
    snapshot = service.dispatch_json(
        request("snapshot.capture", {"state": {"revision": 0}}, "snapshot-worker"),
        controller,
    )["result"]["snapshot_id"]
    service._budget_limits["budget_test"]["calls"] = 0
    exhausted = service.dispatch_json(
        request(
            "worker.run",
            {"ticket_id": "t-budget", "seed": 0, "snapshot_id": snapshot},
            "worker-call-cap",
        ),
        controller,
    )
    assert exhausted["status"] == "exhausted"
    assert exhausted["diagnostics"] == ["budget.calls"]

    service._budget_limits["budget_test"]["calls"] = 60
    with patch(
        "bench.architecture_evolution.harness._run_worker",
        side_effect=subprocess.TimeoutExpired("scripted-worker", 0.01),
    ):
        timed_out = service.dispatch_json(
            request(
                "worker.run",
                {"ticket_id": "t-budget", "seed": 0, "snapshot_id": snapshot},
                "worker-deadline",
            ),
            controller,
        )
    assert timed_out["status"] == "exhausted"
    assert timed_out["diagnostics"] == ["budget.deadline_ms"]

    service._budget_limits["budget_test"]["tokens"] = 0
    with patch(
        "bench.architecture_evolution.harness._run_worker",
        return_value={
            "ticket_id": "t-budget",
            "outcome": "correct_patch",
            "patch": "scripted:t-budget:correct_patch",
            "usage": {"input_tokens": 1, "output_tokens": 0},
        },
    ):
        token_exhausted = service.dispatch_json(
            request(
                "worker.run",
                {"ticket_id": "t-budget", "seed": 0, "snapshot_id": snapshot},
                "worker-token-cap",
            ),
            controller,
        )
    assert token_exhausted["status"] == "exhausted"
    assert token_exhausted["diagnostics"] == ["budget.tokens"]


def test_mutation_idempotency_replays_original_and_conflicts_on_changed_payload(
    tmp_path: Path,
) -> None:
    service = make_service(tmp_path)
    controller = principal("controller")
    first = service.dispatch_json(
        request("snapshot.capture", {"state": {"revision": 1}}, "capture-1"), controller
    )
    replay = service.dispatch_json(
        request("snapshot.capture", {"state": {"revision": 1}}, "capture-1"), controller
    )
    changed = service.dispatch_json(
        request("snapshot.capture", {"state": {"revision": 2}}, "capture-1"), controller
    )
    assert replay == first
    assert changed["status"] == "conflict"
    assert changed["diagnostics"] == ["request.idempotency_payload_changed"]


def test_receipt_redacts_secrets_and_never_persists_private_reasoning(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    response = service.dispatch_json(
        request(
            "receipt.append",
            {
                "previous_hash": None,
                "event": {
                    "run": "test-run",
                    "arm": "C",
                    "model_build": "scripted-v1",
                    "replicate": 1,
                    "position": 1,
                    "ticket_id": "t-redaction",
                    "before_hash": "0" * 64,
                    "after_hash": "1" * 64,
                    "attempt": 1,
                    "outcome": "rejected",
                    "gates": {},
                    "elapsed_ms": 0,
                    "cost": {"amount": 0, "priced": False},
                    "cache_usage": {},
                    "token_categories": {},
                    "reads": [],
                    "writes": [],
                    "test_artifacts": [],
                    "previous_event_hash": None,
                    "api_token": "secret-value",
                    "private_reasoning": "never persist this reasoning",
                },
            },
            "receipt-1",
        ),
        principal("controller"),
    )
    assert response["status"] == "ok"
    encoded = json.dumps(service._receipts)
    assert "secret-value" not in encoded
    assert "never persist" not in encoded
    assert response["result"]["event"]["api_token"] == "[REDACTED]"
    assert response["result"]["event"]["private_reasoning"] == "[REDACTED]"
    assert response["result"]["event"]["ticket_id"] == "t-redaction"
    duplicate = service.dispatch_json(
        request(
            "receipt.append",
            {"previous_hash": None, "event": response["result"]["event"]},
            "receipt-2",
        ),
        principal("controller"),
    )
    assert duplicate["status"] == "conflict", duplicate["diagnostics"]
    assert duplicate["diagnostics"] == ["receipt.duplicate_event"]
    fork_event = {**response["result"]["event"], "receipt_id": "second-event"}
    fork = service.dispatch_json(
        request(
            "receipt.append",
            {"previous_hash": None, "event": fork_event},
            "receipt-3",
        ),
        principal("controller"),
    )
    assert fork["status"] == "conflict"
    assert fork["diagnostics"] == ["receipt.previous_hash_mismatch"]


def test_failed_assertion_is_inside_successful_transport_result(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    response = service.dispatch_json(
        request("slice.test", {"capability": "known-bad", "suite": "public", "seed": 7}),
        principal("worker_sandbox"),
    )
    assert response["status"] == "ok"
    assert response["result"]["passed"] is False


def test_failed_sealed_verdict_cannot_promote_state(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    controller = principal("controller")
    evaluator = principal("evaluator")
    snapshot = service.dispatch_json(
        request("snapshot.capture", {"state": {"revision": 1}}, "snapshot-1"), controller
    )["result"]["snapshot_id"]
    submission = service.dispatch_json(
        request(
            "worker.run",
            {"ticket_id": "t-1", "seed": 1, "snapshot_id": snapshot},
            "worker-1",
        ),
        controller,
    )["result"]["submission_id"]
    verdict = service.dispatch_json(
        request("grade.sealed", {"ticket_id": "t-1", "submission_id": submission}, "grade-1"),
        evaluator,
    )["result"]["verdict_id"]
    response = service.dispatch_json(
        request(
            "state.resolve",
            {"expected_head": BASE_SHA, "snapshot_id": snapshot, "verdict_id": verdict},
            "resolve-1",
        ),
        controller,
    )
    assert response["status"] == "denied"
    assert response["diagnostics"] == ["state.failed_verdict_cannot_promote"]


def test_all_thirteen_operations_have_exact_privilege_classes() -> None:
    assert PRIVILEGE_BY_OPERATION == {
        "capability.inspect": "worker_read",
        "impact.scan": "worker_read",
        "boundary.check": "worker_read",
        "contract.diff": "worker_read",
        "slice.test": "worker_sandbox",
        "compose.check": "worker_sandbox",
        "replay.compare": "worker_sandbox",
        "snapshot.capture": "controller",
        "worker.run": "controller",
        "grade.sealed": "evaluator",
        "state.resolve": "controller",
        "receipt.append": "controller",
        "report.build": "analyst",
    }


def test_transport_status_schema_rejects_non_contract_status() -> None:
    with pytest.raises(ValidationError):
        ToolResponse(
            status="success",
            result=None,
            artifact_hashes=[],
            elapsed_ms=0,
            budget_delta={},
            diagnostics=[],
            retryable=False,
        )


def test_stdin_stdout_cli_uses_server_configured_identity_and_handles() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout.strip()
    payload = json.dumps(
        {
            "schema_version": 1,
            "request_id": "cli-inspect",
            "workspace_handle": "ws_cli",
            "base_sha": head,
            "operation": "capability.inspect",
            "arguments": {"capability_id": "reservations"},
            "deadline_ms": 30000,
            "budget_handle": "budget_cli",
        }
    )
    env = dict(os.environ, AEB_TOOL_ROLE="worker")
    proc = subprocess.run(
        [sys.executable, "-m", "bench.architecture_evolution.cli", "tool"],
        cwd=repo_root,
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    response = json.loads(proc.stdout)
    assert response["status"] == "ok"
    assert response["result"]["owner"] == "reservations"
