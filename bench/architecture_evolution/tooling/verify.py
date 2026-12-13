"""Run and attest every offline gate; write the tree-hash summary last."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path

from .tree_hash import tree_sha256

BENCH_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BENCH_ROOT.parents[1]
SUMMARY_PATH = BENCH_ROOT / ".verify" / "summary.json"

CHECKS = [
    ("ruff", "uv run --no-sync ruff check .", 600),
    ("types", "uv run --no-sync ty check src", 600),
    ("existing_suite", "uv run --no-sync pytest -q tests --ignore=tests/bench", 1800),
    ("bench_suite", "uv run --no-sync pytest -q tests/bench", 1800),
    (
        "protocol_validate",
        "uv run --no-sync python -m bench.architecture_evolution.cli protocol.validate",
        60,
    ),
    (
        "reject_overlapping_booking",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo "
        "reject_overlapping_booking",
        60,
    ),
    (
        "reject_double_credit",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo reject_double_credit",
        60,
    ),
    (
        "reject_forbidden_cross_import_d",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo "
        "reject_forbidden_cross_import_d",
        60,
    ),
    (
        "allow_same_import_in_c",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo allow_same_import_in_c",
        60,
    ),
    (
        "reject_stale_migration",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo reject_stale_migration",
        60,
    ),
    (
        "reject_tampered_grader",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo reject_tampered_grader",
        60,
    ),
    (
        "reject_invalid_checkpoint",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo "
        "reject_invalid_checkpoint",
        60,
    ),
    (
        "seed_reproducibility",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo seed_reproducibility",
        60,
    ),
    (
        "no_network_egress",
        "uv run --no-sync python -m bench.architecture_evolution.cli demo no_network_egress",
        60,
    ),
]


def _run(command: str, timeout: int) -> dict[str, object]:
    print(command, flush=True)
    try:
        process = subprocess.run(
            shlex.split(command),
            cwd=REPO_ROOT,
            env=None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        sys.stdout.write(stdout)
        sys.stderr.write(stderr)
        return {"executed": True, "passed": False, "exit_code": 124, "output": "command timed out"}
    except OSError as exc:
        print(f"could not execute: {exc}", file=sys.stderr, flush=True)
        return {"executed": False, "passed": False, "exit_code": 127, "output": str(exc)}
    sys.stdout.write(process.stdout)
    sys.stdout.flush()
    sys.stderr.write(process.stderr)
    sys.stderr.flush()
    return {
        "executed": True,
        "passed": process.returncode == 0,
        "exit_code": process.returncode,
        "output": process.stdout + process.stderr,
    }


def main() -> int:
    check_results: list[dict[str, object]] = []
    overall_passed = True
    for check_id, command, timeout in CHECKS:
        result = _run(command, timeout)
        passed = result["passed"] is True
        overall_passed = overall_passed and passed and result["executed"] is True
        check_results.append(
            {
                "id": check_id,
                "executed": result["executed"],
                "passed": passed,
                "exit_code": result["exit_code"],
                "command": command,
            }
        )

    summary = {
        "schema_version": 1,
        "suite_sha256": tree_sha256(BENCH_ROOT),
        "checks": check_results,
    }
    SUMMARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = SUMMARY_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(SUMMARY_PATH)
    print(
        json.dumps(
            {"summary": str(SUMMARY_PATH.relative_to(REPO_ROOT)), "checks_passed": overall_passed},
            sort_keys=True,
        ),
        flush=True,
    )
    return 0 if overall_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
