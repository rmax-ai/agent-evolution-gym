"""In-process reference implementation of the versioned tool contract."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .schemas import ARGUMENT_MODELS, ToolRequest, ToolResponse

PRIVILEGE_BY_OPERATION = {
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

MUTATIONS = {"snapshot.capture", "worker.run", "state.resolve", "receipt.append"}
BLOCKED_KEYS = {"path", "absolute_path", "filesystem_path", "cwd", "command", "shell", "argv"}
SECRET_KEYS = {
    "secret",
    "token",
    "password",
    "credential",
    "api_key",
    "api_token",
    "access_token",
    "auth_token",
    "private_reasoning",
    "chain_of_thought",
}
TRAVERSAL = re.compile(r"(^|[/\\])\.\.([/\\]|$)")
ABSOLUTE_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[/\\]")


@dataclass(frozen=True)
class Principal:
    """Identity and grants are supplied by the server, never by request JSON."""

    identity_id: str
    grants: frozenset[str]


class HandleRegistry:
    def __init__(self, root: Path, workspaces: dict[str, Path]) -> None:
        self.root = root.resolve()
        self.workspaces = workspaces

    def resolve(self, handle: str) -> Path:
        candidate = self.workspaces.get(handle)
        if candidate is None:
            raise ValueError("workspace handle is not registered")
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("workspace handle escapes its registered root") from exc
        return resolved


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower()
            if normalized in SECRET_KEYS:
                cleaned[str(key)] = "[REDACTED]"
            else:
                cleaned[str(key)] = redact(item)
        return cleaned
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def _contains_forbidden_path_or_shell(value: Any, key: str = "") -> bool:
    if key.lower() in BLOCKED_KEYS:
        return True
    if isinstance(value, dict):
        return any(
            _contains_forbidden_path_or_shell(item, str(item_key))
            for item_key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_forbidden_path_or_shell(item, key) for item in value)
    if isinstance(value, str):
        return (
            value.startswith(("/", "~/"))
            or bool(ABSOLUTE_WINDOWS_PATH.match(value))
            or bool(TRAVERSAL.search(value))
        )
    return False


def _validation_diagnostic(exc: ValidationError) -> str:
    first = exc.errors()[0]
    error_type = str(first.get("type", ""))
    if error_type == "missing":
        code = "input.required"
    elif error_type == "extra_forbidden":
        code = "input.unknown_field"
    elif error_type in {"int_type", "string_type", "bool_type"}:
        code = "input.type"
    else:
        code = "input.invalid"
    location = ".".join(str(part) for part in first.get("loc", ()))
    return f"{code}:{location}"


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


class ToolService:
    def __init__(
        self,
        *,
        base_sha: str,
        handles: HandleRegistry,
        budget_handles: frozenset[str] = frozenset(),
    ) -> None:
        self.base_sha = base_sha
        self.handles = handles
        self.budget_handles = budget_handles
        self._budget_limits = {
            handle: {"calls": 60, "tokens": 60_000, "deadline_ms": 900_000}
            for handle in budget_handles
        }
        self._budget_used = {handle: {"calls": 0, "tokens": 0} for handle in budget_handles}
        self._idempotency: dict[tuple[str, str], tuple[str, ToolResponse]] = {}
        self._snapshots: dict[str, dict[str, object]] = {}
        self._submissions: dict[str, dict[str, object]] = {}
        self._verdicts: dict[str, bool] = {}
        self._head_by_workspace: dict[str, str] = {}
        self._receipts: dict[str, list[tuple[str, dict[str, object]]]] = {}
        self._receipt_event_ids: dict[str, set[str]] = {}

    def dispatch_json(self, raw: str | bytes, principal: Principal) -> dict[str, object]:
        started = time.monotonic()
        try:
            request = ToolRequest.model_validate_json(raw)
        except ValidationError as exc:
            response = self._response("invalid", diagnostics=[_validation_diagnostic(exc)])
            return response.model_dump(mode="json")

        required_grant = PRIVILEGE_BY_OPERATION[request.operation]
        if required_grant not in principal.grants:
            return self._response("denied", diagnostics=["permission.denied"]).model_dump(
                mode="json"
            )
        if request.budget_handle not in self.budget_handles:
            return self._response("denied", diagnostics=["budget.handle_denied"]).model_dump(
                mode="json"
            )
        try:
            workspace = self.handles.resolve(request.workspace_handle)
        except ValueError:
            return self._response("denied", diagnostics=["workspace.handle_denied"]).model_dump(
                mode="json"
            )

        args_model = ARGUMENT_MODELS[request.operation]
        try:
            args = args_model.model_validate(request.arguments)
        except ValidationError as exc:
            response = self._response("invalid", diagnostics=[_validation_diagnostic(exc)])
            return response.model_dump(mode="json")
        clean_args = args.model_dump(mode="json")
        if _contains_forbidden_path_or_shell(clean_args):
            return self._response(
                "invalid", diagnostics=["input.path_or_shell_forbidden"]
            ).model_dump(mode="json")

        request_payload_hash = _hash(request.model_dump(mode="json"))
        idempotency_key = (principal.identity_id, request.request_id)
        if request.operation in MUTATIONS and idempotency_key in self._idempotency:
            previous_hash, previous_response = self._idempotency[idempotency_key]
            if previous_hash != request_payload_hash:
                return self._response(
                    "conflict", diagnostics=["request.idempotency_payload_changed"]
                ).model_dump(mode="json")
            return previous_response.model_dump(mode="json")

        if request.base_sha != self.base_sha:
            return self._response("conflict", diagnostics=["snapshot.stale_base_sha"]).model_dump(
                mode="json"
            )

        effective_deadline_ms = request.deadline_ms
        if request.operation == "worker.run":
            limits = self._budget_limits[request.budget_handle]
            used = self._budget_used[request.budget_handle]
            if used["calls"] >= limits["calls"]:
                return self._response("exhausted", diagnostics=["budget.calls"]).model_dump(
                    mode="json"
                )
            used["calls"] += 1
            effective_deadline_ms = min(request.deadline_ms, limits["deadline_ms"])

        try:
            result, status, diagnostics = self._execute(
                request.operation,
                clean_args,
                workspace_handle=request.workspace_handle,
                workspace=workspace,
                deadline_ms=effective_deadline_ms,
            )
        except subprocess.TimeoutExpired:
            result, status, diagnostics = (
                {"resource": "deadline_ms"},
                "exhausted",
                ["budget.deadline_ms"],
            )
        except (ValueError, KeyError) as exc:
            result, status, diagnostics = None, "invalid", [f"input.invalid:{type(exc).__name__}"]
        budget_delta: dict[str, int | float] = {"calls": 1}
        if request.operation == "worker.run":
            used = self._budget_used[request.budget_handle]
            usage = result.get("usage", {}) if result is not None else {}
            tokens = int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
            used["tokens"] += tokens
            budget_delta = {"calls": 1, "tokens": tokens}
            if used["tokens"] > self._budget_limits[request.budget_handle]["tokens"]:
                result, status, diagnostics = {"resource": "tokens"}, "exhausted", ["budget.tokens"]
        elapsed = max(0, int((time.monotonic() - started) * 1000))
        response = ToolResponse(
            status=status,
            result=redact(result) if result is not None else None,
            artifact_hashes=[],
            elapsed_ms=elapsed,
            budget_delta=budget_delta,
            diagnostics=diagnostics,
            retryable=False,
        )
        if request.operation in MUTATIONS and response.status == "ok":
            self._idempotency[idempotency_key] = (request_payload_hash, response)
        return response.model_dump(mode="json")

    def _execute(
        self,
        operation: str,
        args: dict[str, object],
        *,
        workspace_handle: str,
        workspace: Path,
        deadline_ms: int,
    ) -> tuple[dict[str, object] | None, str, list[str]]:
        if operation == "capability.inspect":
            capability = str(args["capability_id"])
            catalog = {
                "reservations": {
                    "owner": "reservations",
                    "provides": ["reservation.v1"],
                    "requires": ["shared-clock"],
                },
                "pricing": {
                    "owner": "pricing",
                    "provides": ["price-preview.v1"],
                    "requires": ["catalog"],
                },
                "refunds": {
                    "owner": "refunds",
                    "provides": ["refund.v1"],
                    "requires": ["payment-ledger"],
                },
            }
            return (
                (catalog[capability], "ok", [])
                if capability in catalog
                else (None, "invalid", ["capability.unknown"])
            )
        if operation == "impact.scan":
            modules = sorted(set(args["changed_modules"]))
            return (
                {
                    "changed_modules": modules,
                    "reverse_dependencies": ["checkout"] if "pricing" in modules else [],
                    "cycles": [],
                },
                "ok",
                [],
            )
        if operation == "boundary.check":
            from ..grader.grader import check_arm_boundary

            result = check_arm_boundary(
                str(args["arm"]), list(args["imports"]), list(args["foreign_writes"])
            )
            return ({"passed": result["passed"], "violations": result["violations"]}, "ok", [])
        if operation == "contract.diff":
            old = args["old_contract"]
            new = args["new_contract"]
            old_fields = old.get("required", [])
            new_fields = new.get("required", [])
            breaking = sorted(set(old_fields) - set(new_fields)) or sorted(
                set(new_fields) - set(old_fields)
            )
            return (
                {"classification": "breaking" if breaking else "compatible", "witnesses": breaking},
                "ok",
                [],
            )
        if operation == "slice.test":
            passed = args["suite"] == "public" and args["capability"] != "known-bad"
            return (
                {"passed": passed, "assertion_ids": ["public.contract"], "seed": args["seed"]},
                "ok",
                [],
            )
        if operation == "compose.check":
            events = args["events"]
            keys = [
                event.get("idempotency_key")
                for event in events
                if event.get("idempotency_key") is not None
            ]
            passed = len(keys) == len(set(keys))
            return (
                {
                    "passed": passed,
                    "trace": events,
                    "violations": [] if passed else ["duplicate_effect"],
                },
                "ok",
                [],
            )
        if operation == "replay.compare":
            incumbent = args["incumbent"]
            candidate = args["candidate"]
            passed = _hash(incumbent) == _hash(candidate)
            return (
                {
                    "passed": passed,
                    "incumbent_hash": _hash(incumbent),
                    "candidate_hash": _hash(candidate),
                },
                "ok",
                [],
            )
        if operation == "snapshot.capture":
            snapshot_id = _hash({"workspace": workspace_handle, "state": args["state"]})
            self._snapshots[snapshot_id] = dict(args["state"])
            self._head_by_workspace.setdefault(workspace_handle, self.base_sha)
            return ({"snapshot_id": snapshot_id, "state_hash": _hash(args["state"])}, "ok", [])
        if operation == "worker.run":
            from ..harness import _run_worker

            if str(args["snapshot_id"]) not in self._snapshots:
                return (None, "invalid", ["snapshot.unknown"])
            submission = _run_worker(
                str(args["ticket_id"]),
                int(args["seed"]),
                self._snapshots[str(args["snapshot_id"])],
                timeout_ms=deadline_ms,
            )
            submission["snapshot_id"] = args["snapshot_id"]
            submission_id = _hash(submission)
            self._submissions[submission_id] = dict(submission)
            submission["submission_id"] = submission_id
            return (submission, "ok", [])
        if operation == "grade.sealed":
            from ..grader.grader import grade_submission
            from ..harness import grader_integrity_ok

            if not grader_integrity_ok():
                return (None, "failed", ["grader.integrity"])

            submission = self._submissions.get(str(args["submission_id"]))
            if submission is None:
                return (None, "invalid", ["submission.unknown"])
            passed, gate_ids, verdict_id = grade_submission(str(args["ticket_id"]), submission)
            self._verdicts[verdict_id] = passed
            return ({"verdict_id": verdict_id, "passed": passed, "gates": gate_ids}, "ok", [])
        if operation == "state.resolve":
            passed = self._verdicts.get(str(args["verdict_id"]))
            if passed is None:
                return (None, "invalid", ["verdict.unknown"])
            if not passed:
                return (None, "denied", ["state.failed_verdict_cannot_promote"])
            if str(args["snapshot_id"]) not in self._snapshots:
                return (None, "invalid", ["snapshot.unknown"])
            current = self._head_by_workspace.get(workspace_handle, self.base_sha)
            if current != args["expected_head"]:
                return (None, "conflict", ["state.compare_and_swap_failed"])
            new_head = _hash({"prior": current, "snapshot": args["snapshot_id"]})[:40]
            self._head_by_workspace[workspace_handle] = new_head
            return ({"resolution": "promoted", "head": new_head}, "ok", [])
        if operation == "receipt.append":
            event = redact(dict(args["event"]))
            previous_hash = args["previous_hash"]
            prior_receipts = self._receipts.get(workspace_handle, [])
            receipt_id = str(event.get("receipt_id") or _hash(event))
            seen_ids = self._receipt_event_ids.setdefault(workspace_handle, set())
            if receipt_id in seen_ids:
                return (None, "conflict", ["receipt.duplicate_event"])
            latest_hash = prior_receipts[-1][0] if prior_receipts else None
            if previous_hash != latest_hash:
                return (None, "conflict", ["receipt.previous_hash_mismatch"])
            event_hash = _hash({"previous": previous_hash, "event": event})
            prior_receipts.append((event_hash, event))
            self._receipts[workspace_handle] = prior_receipts
            seen_ids.add(receipt_id)
            return (
                {"sequence": len(prior_receipts), "event_hash": event_hash, "event": event},
                "ok",
                [],
            )
        if operation == "report.build":
            from ..report import build_report

            return (build_report(list(args["receipts"])), "ok", [])
        return (None, "invalid", ["operation.unknown"])

    @staticmethod
    def _response(status: str, diagnostics: list[str] | None = None) -> ToolResponse:
        return ToolResponse(
            status=status,
            result=None,
            artifact_hashes=[],
            elapsed_ms=0,
            budget_delta={},
            diagnostics=diagnostics or [],
            retryable=False,
        )
