"""Offline one-ticket trajectory harness with atomic promotion/restore semantics."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .grader.grader import grade_submission, verify_grader_integrity
from .workers.scripted_worker import normalized_hash

PROTECTED_GRADER_SHA256 = "9c50805ababb4afbfcd50122df1baa41101317e4866be054130d844d798ff127"


def canonical_hash(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def grader_path() -> Path:
    return Path(__file__).parent / "grader" / "grader.py"


def grader_integrity_ok() -> bool:
    return verify_grader_integrity(PROTECTED_GRADER_SHA256, grader_path().read_bytes())


def worker_import_probe() -> dict[str, object]:
    worker = Path(__file__).parent / "workers" / "scripted_worker.py"
    with tempfile.TemporaryDirectory(prefix="aeb-worker-probe-") as cwd:
        worker_copy = Path(cwd) / "worker.py"
        worker_copy.write_bytes(worker.read_bytes())
        proc = subprocess.run(
            [sys.executable, "-I", "-S", str(worker_copy), "--probe-protected-import"],
            cwd=cwd,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"isolated worker import probe failed: {proc.stdout}{proc.stderr}")
    result = json.loads(proc.stdout)
    if result.get("blocked") is not True:
        raise RuntimeError("isolated worker unexpectedly imported protected grader")
    return result


def _run_worker(
    ticket_id: str,
    seed: int,
    snapshot: object | None = None,
    timeout_ms: int = 10_000,
) -> dict[str, object]:
    worker = Path(__file__).parent / "workers" / "scripted_worker.py"
    with tempfile.TemporaryDirectory(prefix="aeb-worker-") as cwd:
        worker_copy = Path(cwd) / "worker.py"
        worker_copy.write_bytes(worker.read_bytes())
        request = json.dumps(
            {"ticket_id": ticket_id, "seed": seed, "snapshot": snapshot},
            separators=(",", ":"),
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-S", str(worker_copy)],
            input=request,
            cwd=cwd,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
            timeout=max(0.001, timeout_ms / 1000),
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"scripted worker failed: {proc.stdout}{proc.stderr}")
    return json.loads(proc.stdout)


def validate_parity(root: Path | None = None) -> tuple[bool, list[str]]:
    fixture_root = root or Path(__file__).parent / "fixtures" / "parity"
    errors: list[str] = []
    fixtures = sorted(fixture_root.glob("*.json"))
    if len(fixtures) != 5:
        return False, [f"expected five parity fixtures, found {len(fixtures)}"]
    expected_arms = {"A", "B", "C", "D", "E"}
    for path in fixtures:
        case = json.loads(path.read_text(encoding="utf-8"))
        outputs = case.get("arm_outputs", {})
        if set(outputs) != expected_arms:
            errors.append(f"{path.name}: arm set differs")
            continue
        if len({json.dumps(value, sort_keys=True) for value in outputs.values()}) != 1:
            errors.append(f"{path.name}: public response format or error code differs")
    return not errors, errors


@dataclass
class TrajectoryState:
    head: str
    data: dict[str, object] = field(default_factory=dict)
    transitions: list[dict[str, str]] = field(default_factory=list)
    terminal_receipts: dict[str, dict[str, object]] = field(default_factory=dict)


def run_ticket(
    *,
    state: TrajectoryState,
    ticket: dict[str, object],
    seed: int,
    run: str = "offline-run",
    arm: str = "C",
    replicate: int = 1,
    position: int = 1,
    receipt_path: Path | None = None,
    interrupt_after_grade: bool = False,
) -> dict[str, object]:
    """Run one behavior ticket; interruption after grading resolves as one restore."""
    ticket_id = str(ticket["id"])
    receipt_id = f"{run}:{arm}:{replicate}:{position}:{ticket_id}"
    prior = state.terminal_receipts.get(receipt_id)
    if prior is not None:
        return prior
    if not grader_integrity_ok():
        raise RuntimeError("protected grader hash check failed")
    parity_ok, parity_errors = validate_parity()
    if not parity_ok:
        raise RuntimeError(f"parity failed before worker launch: {parity_errors}")

    started = time.monotonic()
    before_hash = canonical_hash({"head": state.head, "data": state.data})
    submission = _run_worker(ticket_id, seed, {"head": state.head, "data": state.data})
    sealed_hash = normalized_hash(submission)
    passed, gates, _ = grade_submission(ticket_id, submission)
    interrupted = interrupt_after_grade
    promoted = passed and not interrupted
    old_head = state.head
    if promoted:
        state.head = canonical_hash({"prior": state.head, "submission": sealed_hash})[:40]
        state.data[ticket_id] = submission["patch"]
        action, outcome = "promote", "accepted"
    else:
        action = "restore"
        outcome = "interrupted" if interrupted else "rejected"
        state.head = old_head
    state.transitions.append(
        {"from": old_head, "to": state.head, "action": action, "receipt_id": receipt_id}
    )
    receipt: dict[str, object] = {
        "receipt_id": receipt_id,
        "run": run,
        "arm": arm,
        "model_build": "scripted-worker-v1",
        "replicate": replicate,
        "position": position,
        "ticket_id": ticket_id,
        "before_hash": before_hash,
        "after_hash": canonical_hash({"head": state.head, "data": state.data}),
        "attempt": 1,
        "outcome": outcome,
        "worker_outcome": submission["outcome"],
        "gates": {"parity": True, "ticket": passed, "accepted": promoted},
        "elapsed_ms": max(0, int((time.monotonic() - started) * 1000)),
        "cost": {"amount": 0, "currency": "USD", "priced": False},
        "cache_usage": {"reads": 0, "hits": 0},
        "token_categories": {"input": 0, "output": 0, "tool_output": 0},
        "reads": ["public_ticket", "snapshot"],
        "writes": [ticket_id] if promoted else [],
        "test_artifacts": ["public-fixtures", "sealed-grader-gates"],
        "previous_event_hash": None,
        "worker_hash": sealed_hash,
        "failure_gates": gates,
    }
    if receipt_path is not None:
        receipt["previous_event_hash"] = append_receipt(receipt_path, receipt)
    state.terminal_receipts[receipt_id] = receipt
    return receipt


def append_receipt(path: Path, receipt: dict[str, object]) -> str | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if path.exists()
        else []
    )
    for row in rows:
        if row.get("receipt_id") == receipt["receipt_id"]:
            return row.get("event_hash")
    previous_hash = rows[-1].get("event_hash") if rows else None
    to_hash = dict(receipt)
    to_hash["previous_event_hash"] = previous_hash
    event_hash = canonical_hash(to_hash)
    to_hash["event_hash"] = event_hash
    serialized = [json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows]
    serialized.append(json.dumps(to_hash, sort_keys=True, separators=(",", ":")))
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text("\n".join(serialized) + "\n", encoding="utf-8")
    temporary.replace(path)
    receipt["previous_event_hash"] = previous_hash
    receipt["event_hash"] = event_hash
    return previous_hash
