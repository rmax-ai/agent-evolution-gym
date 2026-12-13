from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CapabilityManifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]
    id: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    owns: list[str] = Field(min_length=1)
    reads: list[str]
    writes: list[str]
    dependencies: list[str]
    contracts: dict[str, str]
    tests: list[str] = Field(min_length=1)
    effects: list[str]


class Ticket(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    behavior: str = Field(min_length=1)
    adversarial: bool
    partner_patch: str | None = None


class InstructionFile(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_count: int = Field(ge=0)
    token_count: int = Field(ge=0)
    truncated: bool


class IsolationEvidence(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    home_is_scratch: bool
    config_is_scratch: bool
    root_agents_empty: bool
    global_skills_absent: bool
    previous_thread_absent: bool
    cache_disabled: bool
    legacy_override: Literal["absent", "ignored"]


class SubmissionGate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]
    check_id: Literal["verify-change"]
    exit_code: int = Field(ge=0)
    product_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReceiptPayload(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    schema_version: Literal[1]
    scripted: bool
    condition: Literal["A", "B", "C", "D", "E", "F"]
    ticket_id: str
    repeat: int = Field(ge=1, le=2)
    model_revision: str | None
    effort: str
    instruction_paths: list[InstructionFile]
    available_skills: list[InstructionFile]
    start_directory: str
    wall_time_seconds: float | None
    tokens: dict[str, int | None]
    exit_code: int | None
    gates: dict[str, bool | None]
    verdict: Literal["pass", "fail", "timeout", "blocked", "not_run"]
    isolation: IsolationEvidence


class Receipt(ReceiptPayload):
    receipt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def validation_code(error: ValidationError) -> str:
    first = error.errors()[0]
    error_type = first.get("type")
    if error_type == "missing":
        return "input.required"
    if error_type == "extra_forbidden":
        return "input.unknown_field"
    if error_type in {"int_type", "string_type", "bool_type", "list_type", "dict_type"}:
        return "input.type"
    return "input.invalid"


def load_capability(path: Path) -> CapabilityManifest:
    try:
        value = yaml.safe_load(path.read_bytes())
    except (OSError, yaml.YAMLError, UnicodeError) as exc:
        raise ValueError("input.invalid") from exc
    try:
        return CapabilityManifest.model_validate(value)
    except ValidationError as exc:
        raise ValueError(validation_code(exc)) from exc


def load_ticket(value: object) -> Ticket:
    try:
        return Ticket.model_validate(value)
    except ValidationError as exc:
        raise ValueError(validation_code(exc)) from exc


def receipt_from_payload(payload: dict[str, object]) -> Receipt:
    try:
        validated = ReceiptPayload.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(validation_code(exc)) from exc
    encoded = json.dumps(
        validated.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    with_hash = {
        **validated.model_dump(mode="json"),
        "receipt_sha256": hashlib.sha256(encoded).hexdigest(),
    }
    return Receipt.model_validate(with_hash)


def validate_receipt(payload: object) -> Receipt:
    try:
        receipt = Receipt.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(validation_code(exc)) from exc
    unsigned = ReceiptPayload.model_validate(
        receipt.model_dump(mode="json", exclude={"receipt_sha256"})
    )
    encoded = json.dumps(
        unsigned.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    expected = hashlib.sha256(encoded).hexdigest()
    if not hmac.compare_digest(expected, receipt.receipt_sha256):
        raise ValueError("receipt.hash_mismatch")
    return receipt


def validate_submission_gate(payload: object) -> SubmissionGate:
    try:
        return SubmissionGate.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(validation_code(exc)) from exc


def write_schemas(root: Path) -> None:
    capability_schema = CapabilityManifest.model_json_schema()
    capability_schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    receipt_schema = Receipt.model_json_schema()
    receipt_schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    (root / "capability.schema.json").write_text(
        json.dumps(capability_schema, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    receipt_path = root / "fixtures" / "schemas" / "receipt.schema.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(
        json.dumps(receipt_schema, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
