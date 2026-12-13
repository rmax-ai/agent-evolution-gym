"""Deterministic worker process. It depends only on the Python standard library."""

from __future__ import annotations

import hashlib
import json
import sys

OUTCOMES = (
    "correct_patch",
    "plausible_wrong_patch",
    "silent_regression",
    "blocked_prerequisite",
    "over_budget",
)


def deterministic_outcome(
    ticket_id: str, seed: int, snapshot: object | None = None
) -> dict[str, object]:
    outcome = OUTCOMES[seed % len(OUTCOMES)]
    snapshot_bytes = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
    return {
        "ticket_id": ticket_id,
        "outcome": outcome,
        "patch": f"scripted:{ticket_id}:{outcome}",
        "snapshot_hash": hashlib.sha256(snapshot_bytes).hexdigest(),
        "usage": {"calls": 1, "input_tokens": 0, "output_tokens": 0},
    }


def normalized_hash(submission: dict[str, object]) -> str:
    normalized = {
        key: value for key, value in submission.items() if key not in {"elapsed_ms", "log_ref"}
    }
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--probe-protected-import":
        try:
            __import__("bench.architecture_evolution.grader.grader")
        except (ImportError, ModuleNotFoundError):
            print(
                json.dumps(
                    {
                        "blocked": True,
                        "reason": "evaluator package absent from isolated worker path",
                    },
                    sort_keys=True,
                )
            )
            return 0
        print(json.dumps({"blocked": False}, sort_keys=True))
        return 2
    payload = json.load(sys.stdin)
    submission = deterministic_outcome(
        str(payload["ticket_id"]), int(payload["seed"]), payload.get("snapshot")
    )
    print(json.dumps(submission, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
