"""Strict Pydantic v2 schemas for the versioned tool boundary."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Operation = Literal[
    "capability.inspect",
    "impact.scan",
    "boundary.check",
    "contract.diff",
    "slice.test",
    "compose.check",
    "replay.compare",
    "snapshot.capture",
    "worker.run",
    "grade.sealed",
    "state.resolve",
    "receipt.append",
    "report.build",
]

Status = Literal[
    "ok",
    "invalid",
    "denied",
    "conflict",
    "failed",
    "exhausted",
    "infrastructure_error",
]


class ToolRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]
    request_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    workspace_handle: str = Field(pattern=r"^ws_[A-Za-z0-9_-]{1,80}$")
    base_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    operation: Operation
    arguments: dict[str, object]
    deadline_ms: int = Field(gt=0, le=900_000)
    budget_handle: str = Field(pattern=r"^budget_[A-Za-z0-9_-]{1,80}$")


class ToolResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    status: Status
    result: dict[str, object] | None
    artifact_hashes: list[str]
    elapsed_ms: int = Field(ge=0)
    budget_delta: dict[str, int | float]
    diagnostics: list[str]
    retryable: bool


class _Arguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class CapabilityInspectArgs(_Arguments):
    capability_id: str


class ImpactScanArgs(_Arguments):
    changed_modules: list[str]


class BoundaryCheckArgs(_Arguments):
    arm: Literal["A", "B", "C", "D", "E"]
    imports: list[str] = Field(default_factory=list)
    foreign_writes: list[str] = Field(default_factory=list)


class ContractDiffArgs(_Arguments):
    old_contract: dict[str, object]
    new_contract: dict[str, object]


class SliceTestArgs(_Arguments):
    capability: str
    suite: Literal["public"]
    seed: int = Field(ge=0)


class ComposeCheckArgs(_Arguments):
    events: list[dict[str, object]]


class ReplayCompareArgs(_Arguments):
    incumbent: dict[str, object]
    candidate: dict[str, object]


class SnapshotCaptureArgs(_Arguments):
    state: dict[str, object]


class WorkerRunArgs(_Arguments):
    ticket_id: str
    seed: int = Field(ge=0)
    snapshot_id: str


class GradeSealedArgs(_Arguments):
    ticket_id: str
    submission_id: str


class StateResolveArgs(_Arguments):
    expected_head: str
    snapshot_id: str
    verdict_id: str


class ReceiptRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    run: str
    arm: Literal["A", "B", "C", "D", "E"]
    model_build: str
    replicate: int = Field(ge=1)
    position: int = Field(ge=1, le=100)
    ticket_id: str
    before_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    after_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    attempt: int = Field(ge=1)
    outcome: str
    worker_outcome: str | None = None
    gates: dict[str, object]
    elapsed_ms: int = Field(ge=0)
    cost: dict[str, object]
    cache_usage: dict[str, object]
    token_categories: dict[str, object]
    reads: list[str]
    writes: list[str]
    test_artifacts: list[str]
    previous_event_hash: str | None
    receipt_id: str | None = None
    pair_id: str | None = None
    event_hash: str | None = None
    worker_hash: str | None = None
    failure_gates: list[str] | None = None
    search_locality: str | None = None
    parallel_interference: str | None = None
    replacement_success: bool | None = None
    api_token: str | None = None
    private_reasoning: str | None = None


class ReceiptAppendArgs(_Arguments):
    previous_hash: str | None
    event: ReceiptRecord


class ReportBuildArgs(_Arguments):
    receipts: list[ReceiptRecord]


ARGUMENT_MODELS: dict[str, type[_Arguments]] = {
    "capability.inspect": CapabilityInspectArgs,
    "impact.scan": ImpactScanArgs,
    "boundary.check": BoundaryCheckArgs,
    "contract.diff": ContractDiffArgs,
    "slice.test": SliceTestArgs,
    "compose.check": ComposeCheckArgs,
    "replay.compare": ReplayCompareArgs,
    "snapshot.capture": SnapshotCaptureArgs,
    "worker.run": WorkerRunArgs,
    "grade.sealed": GradeSealedArgs,
    "state.resolve": StateResolveArgs,
    "receipt.append": ReceiptAppendArgs,
    "report.build": ReportBuildArgs,
}
