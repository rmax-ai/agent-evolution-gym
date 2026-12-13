from __future__ import annotations

import json
from pathlib import Path

from bench.architecture_evolution.tooling.dispatcher import HandleRegistry, Principal, ToolService

BASE_SHA = "1" * 40
WORKSPACE = "ws_test"
BUDGET = "budget_test"


def make_service(root: Path) -> ToolService:
    root.mkdir(parents=True, exist_ok=True)
    return ToolService(
        base_sha=BASE_SHA,
        handles=HandleRegistry(root, {WORKSPACE: root}),
        budget_handles=frozenset({BUDGET}),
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
            "budget_handle": BUDGET,
        }
    ).encode()


def principal(*grants: str, identity_id: str = "test-user") -> Principal:
    return Principal(identity_id, frozenset(grants))
