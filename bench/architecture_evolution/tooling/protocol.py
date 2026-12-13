"""Scripted protocol validation for frozen stream, seed and oracle manifests."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_CATEGORIES = Counter(
    {
        "local_feature": 4,
        "bug_repair": 2,
        "cross_cutting_invariant": 1,
        "migration": 1,
        "integration_change": 1,
        "performance_dependency": 1,
    }
)


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_protocol(root: Path | None = None) -> list[str]:
    root = root or ROOT
    protocol_dir = root / "protocol"
    errors: list[str] = []
    protocol = _read_json(protocol_dir / "protocol.yaml")
    stream = _read_json(protocol_dir / "change_stream.yaml")
    seeds = _read_json(protocol_dir / "seeds.json")
    contracts = _read_json(root / "fixtures" / "protocol" / "contracts.json")
    arm_ids = set(protocol["arms"])
    tasks = stream["tasks"]
    if len(tasks) != 100 or stream.get("blocks") != 10 or stream.get("tasks_per_block") != 10:
        errors.append("change stream must contain ten blocks of ten tasks")
    by_block: dict[int, list[dict[str, object]]] = {}
    for task in tasks:
        by_block.setdefault(int(task["block"]), []).append(task)
    for block in range(1, 11):
        block_tasks = by_block.get(block, [])
        counts = Counter(task["category"] for task in block_tasks)
        if len(block_tasks) != 10 or counts != EXPECTED_CATEGORIES:
            errors.append(f"block {block} category counts are unbalanced: {dict(counts)}")

    patch_path = root / "fixtures" / "reference_patches.jsonl"
    mutant_path = root / "fixtures" / "mutants.jsonl"
    patches = {row["ticket_id"] for row in _read_jsonl(patch_path)}
    mutants: dict[str, set[str]] = {}
    for row in _read_jsonl(mutant_path):
        mutants.setdefault(str(row["ticket_id"]), set()).add(str(row["mutant_id"]))
    ticket_ids = {str(task["id"]) for task in tasks}
    ledger_rows = _read_jsonl(root / "fixtures" / "requirements_ledger.jsonl")
    ledger_by_ticket = {str(row["ticket_id"]): row for row in ledger_rows}
    if set(ledger_by_ticket) != ticket_ids:
        errors.append("requirements ledger must contain exactly one entry per ticket")
    for task in tasks:
        task_id = str(task["id"])
        if task_id not in patches or not task.get("reference_patch"):
            errors.append(f"ticket {task_id} lacks a reference patch")
        if (
            not task.get("mutants")
            or task_id not in mutants
            or not set(task["mutants"]).issubset(mutants[task_id])
        ):
            errors.append(f"ticket {task_id} lacks a failing mutant")
        if task.get("seed_stream") not in seeds:
            errors.append(f"ticket {task_id} references missing seed stream")
        if task_id not in ledger_by_ticket or not ledger_by_ticket[task_id].get("expected_trace"):
            errors.append(f"ticket {task_id} lacks a versioned expected trace")
    for example_id in ("t-adjacent-reservations", "t-late-return-fee", "t-legacy-refund-migration"):
        if example_id not in ticket_ids:
            errors.append(f"required example ticket missing: {example_id}")
        elif not ledger_by_ticket.get(example_id, {}).get("manual_example"):
            errors.append(
                f"required example ticket lacks a manually declared oracle trace: {example_id}"
            )

    for contrast in [protocol["primary"]["contrast"], *protocol["secondary_contrasts"]]:
        left, right = contrast.split("-")
        if left not in arm_ids or right not in arm_ids:
            errors.append(f"contrast references undefined arm: {contrast}")
    for name, entry in seeds.items():
        expected = hashlib.sha256(f"{name}:{entry['value']}".encode()).hexdigest()
        if entry.get("sha256") != expected:
            errors.append(f"seed {name} has a missing or incorrect digest")
    for operation in contracts.get("operations", {}):
        if not contracts["operations"][operation]:
            errors.append(f"operation {operation} lacks a privilege class")
    return errors


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
