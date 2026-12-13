"""Repository-root CLI for offline protocol validation and demonstrations."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TextIO

from .harness import TrajectoryState, run_ticket
from .report import build_report
from .tooling.demos import run_demo
from .tooling.dispatcher import HandleRegistry, Principal, ToolService
from .tooling.protocol import validate_protocol
from .tooling.schemas import ReceiptRecord


def _read_receipts(stream: TextIO) -> list[dict[str, object]]:
    lines = stream.read().splitlines()
    return [
        ReceiptRecord.model_validate_json(line).model_dump(mode="json", exclude_none=True)
        for line in lines
        if line.strip()
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.architecture_evolution.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("protocol.validate", help="validate frozen protocol and ticket manifests")
    demo_parser = subparsers.add_parser(
        "demo", help="run one planted rejection or positive-control check"
    )
    demo_parser.add_argument(
        "check_id",
        choices=[
            "reject_overlapping_booking",
            "reject_double_credit",
            "reject_forbidden_cross_import_d",
            "allow_same_import_in_c",
            "reject_stale_migration",
            "reject_tampered_grader",
            "reject_invalid_checkpoint",
            "seed_reproducibility",
            "no_network_egress",
        ],
    )
    subparsers.add_parser("report", help="build a report from receipt JSONL on stdin")
    subparsers.add_parser("tool", help="dispatch one versioned JSON tool request from stdin")
    ticket_parser = subparsers.add_parser(
        "run-ticket", help="run one scripted ticket from stdin-free defaults"
    )
    ticket_parser.add_argument("ticket_id")
    ticket_parser.add_argument("--seed", type=int, default=47401)
    ticket_parser.add_argument("--interrupt-after-grade", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "protocol.validate":
        errors = validate_protocol()
        print(json.dumps({"valid": not errors, "errors": errors}, sort_keys=True))
        return 0 if not errors else 1
    if args.command == "demo":
        passed, result = run_demo(args.check_id)
        print(json.dumps({"check": args.check_id, "passed": passed, **result}, sort_keys=True))
        return 0 if passed else 1
    if args.command == "report":
        report = build_report(_read_receipts(sys.stdin))
        print(json.dumps(report, sort_keys=True, separators=(",", ":")))
        return 0
    if args.command == "tool":
        role_grants = {
            "worker": frozenset({"worker_read", "worker_sandbox"}),
            "controller": frozenset({"controller"}),
            "evaluator": frozenset({"evaluator"}),
            "analyst": frozenset({"analyst"}),
        }
        role = os.environ.get("AEB_TOOL_ROLE", "worker")
        grants = role_grants.get(role)
        if grants is None:
            print(
                json.dumps(
                    {"status": "denied", "diagnostics": ["server.identity_unconfigured"]},
                    sort_keys=True,
                )
            )
            return 0
        root = Path.cwd().resolve()
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        service = ToolService(
            base_sha=head,
            handles=HandleRegistry(root, {"ws_cli": root}),
            budget_handles=frozenset({"budget_cli"}),
        )
        identity = Principal(f"offline-{role}", grants)
        response = service.dispatch_json(sys.stdin.buffer.read(), identity)
        print(json.dumps(response, sort_keys=True, separators=(",", ":")))
        return 0
    if args.command == "run-ticket":
        state = TrajectoryState(head="0" * 40, data={"base": "offline"})
        receipt = run_ticket(
            state=state,
            ticket={"id": args.ticket_id},
            seed=args.seed,
            receipt_path=Path("receipt.jsonl"),
            interrupt_after_grade=args.interrupt_after_grade,
        )
        print(
            json.dumps(
                {"receipt": receipt, "head": state.head, "transitions": state.transitions},
                sort_keys=True,
            )
        )
        return 0
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
