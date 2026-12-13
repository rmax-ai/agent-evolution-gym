from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
PRODUCT = ROOT / "product"
CONDITIONS = ("A", "B", "C", "D", "E", "F")
EXPECTED_CAPABILITIES = ("billing", "booking", "calendar", "catalog", "pricing", "quotes")


class CheckFailure(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode()


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CheckFailure("input.invalid_json") from exc


def token_count(data: bytes) -> int:
    return len(data.decode("utf-8").split())


def _matches_type(value: object, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return type(value) is int
    if expected == "number":
        return type(value) in (int, float)
    if expected == "boolean":
        return type(value) is bool
    if expected == "null":
        return value is None
    return False


def validate_schema(
    instance: object, schema: dict[str, Any], root_schema: dict[str, Any] | None = None
) -> None:
    root_schema = root_schema or schema
    reference = schema.get("$ref")
    if reference is not None:
        if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
            raise CheckFailure("schema.invalid_reference")
        definitions = root_schema.get("$defs", {})
        target = definitions.get(reference.removeprefix("#/$defs/"))
        if not isinstance(target, dict):
            raise CheckFailure("schema.invalid_reference")
        validate_schema(instance, target, root_schema)
        return
    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        if not any(_matches_type(instance, item) for item in expected_type):
            raise CheckFailure("input.type")
    elif isinstance(expected_type, str) and not _matches_type(instance, expected_type):
        raise CheckFailure("input.type")
    if "const" in schema and instance != schema["const"]:
        raise CheckFailure("input.invalid")
    if "enum" in schema and instance not in schema["enum"]:
        raise CheckFailure("input.invalid")
    if isinstance(instance, dict):
        required = schema.get("required", [])
        if any(key not in instance for key in required):
            raise CheckFailure("input.required")
        properties = schema.get("properties", {})
        for key, value in instance.items():
            if key in properties:
                validate_schema(value, properties[key], root_schema)
            else:
                additional = schema.get("additionalProperties")
                if additional is False:
                    raise CheckFailure("input.unknown_field")
                if isinstance(additional, dict):
                    validate_schema(value, additional, root_schema)
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            raise CheckFailure("input.invalid")
        if schema.get("uniqueItems") and len({canonical_json(item) for item in instance}) != len(
            instance
        ):
            raise CheckFailure("input.invalid")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for item in instance:
                validate_schema(item, item_schema, root_schema)
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            raise CheckFailure("input.invalid")
        pattern = schema.get("pattern")
        if pattern is not None and re.search(pattern, instance) is None:
            raise CheckFailure("input.invalid")


def _check_import_cycles(manifests: dict[str, dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(capability: str, chain: tuple[str, ...]) -> None:
        if capability in visiting:
            errors.append("architecture.dependency_cycle:" + "->".join((*chain, capability)))
            return
        if capability in visited:
            return
        visiting.add(capability)
        for dependency in manifests[capability].get("dependencies", []):
            if dependency not in manifests:
                errors.append(f"architecture.unknown_dependency:{capability}:{dependency}")
                continue
            visit(dependency, (*chain, capability))
        visiting.remove(capability)
        visited.add(capability)

    for capability in sorted(manifests):
        visit(capability, ())
    return errors


def architecture_errors(package_root: Path = ROOT, product_root: Path | None = None) -> list[str]:
    product_root = (product_root or package_root / "product").resolve()
    errors: list[str] = []
    schema_path = package_root / "capability.schema.json"
    try:
        schema = read_json(schema_path)
    except CheckFailure as exc:
        return [exc.code]
    manifest_models: dict[str, dict[str, Any]] = {}
    found = sorted(
        path.parent.name for path in product_root.glob("*/capability.yaml") if path.is_file()
    )
    if tuple(found) != EXPECTED_CAPABILITIES:
        errors.append("architecture.capability_set")
    for capability in EXPECTED_CAPABILITIES:
        folder = product_root / capability
        manifest_path = folder / "capability.yaml"
        if not manifest_path.is_file():
            errors.append(f"architecture.capability_files:{capability}")
            continue
        try:
            manifest = read_json(manifest_path)
            validate_schema(manifest, schema)
        except CheckFailure as exc:
            errors.append(f"{exc.code}:{capability}")
            continue
        if manifest.get("id") != capability or manifest.get("owner") != capability:
            errors.append(f"architecture.owner_mismatch:{capability}")
        manifest_models[capability] = manifest
    if len(manifest_models) == len(EXPECTED_CAPABILITIES):
        errors.extend(_check_import_cycles(manifest_models))
    quote_file = product_root / "quotes" / "consumer.py"
    if quote_file.is_file():
        source = quote_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            errors.append("architecture.invalid_python:quotes")
        else:
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                    "product.billing"
                ):
                    errors.append("architecture.consumer_billing_import")
                elif isinstance(node, ast.Import):
                    if any(alias.name.startswith("product.billing") for alias in node.names):
                        errors.append("architecture.consumer_billing_import")
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"execute", "executemany", "executescript"}
                ):
                    errors.append("architecture.consumer_database_write")
            if re.search(r"MAX_COMBINED_DISCOUNT|weekend_fee_minor|\b3000\b|0\.30", source):
                errors.append("architecture.consumer_pricing_copy")
    invariants_path = package_root / "invariants.yaml"
    try:
        invariants = read_json(invariants_path)
        ids = {entry.get("id") for entry in invariants.get("invariants", [])}
        required_ids = {
            "booking.no-overlap",
            "billing.refund-bound",
            "billing.idempotency",
            "pricing.preview-settlement",
            "pricing.discount-cap",
            "pricing.nonnegative",
            "pricing.history",
            "quotes.read-only",
        }
        if invariants.get("schema_version") != 1 or not required_ids <= ids:
            errors.append("architecture.invariant_set")
    except CheckFailure as exc:
        errors.append(exc.code)
    return sorted(set(errors))


def command_architecture_check(package_root: Path = ROOT) -> int:
    errors = architecture_errors(package_root)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    print("architecture-check: PASS")
    return 0


def _load_tickets(path: Path) -> list[dict[str, Any]]:
    tickets = read_json(path)
    if not isinstance(tickets, list) or len(tickets) != 10:
        raise CheckFailure("ticket.count")
    ids: set[str] = set()
    adversarial = 0
    for ticket in tickets:
        if not isinstance(ticket, dict):
            raise CheckFailure("ticket.shape")
        if not {"id", "owner", "behavior", "adversarial"} <= set(ticket):
            raise CheckFailure("ticket.shape")
        if ticket["id"] in ids or ticket["owner"] not in EXPECTED_CAPABILITIES:
            raise CheckFailure("ticket.identity")
        ids.add(ticket["id"])
        adversarial += ticket["adversarial"] is True
    if adversarial < 2:
        raise CheckFailure("ticket.adversarial_coverage")
    return tickets


def build_plan(tickets: list[dict[str, Any]], seed: int = 478) -> list[dict[str, Any]]:
    randomizer = random.Random(seed)
    plan: list[dict[str, Any]] = []
    for ticket in tickets:
        for repeat in (1, 2):
            order = list(CONDITIONS)
            randomizer.shuffle(order)
            for position, condition in enumerate(order, start=1):
                plan.append(
                    {
                        "block": ticket["id"],
                        "condition": condition,
                        "position": position,
                        "repeat": repeat,
                        "ticket_id": ticket["id"],
                    }
                )
    if len(plan) != 120:
        raise CheckFailure("plan.denominator")
    return plan


def command_swarm_plan(package_root: Path = ROOT, seed: int = 478) -> int:
    try:
        tickets = _load_tickets(package_root / "fixtures" / "tickets.json")
        plan = build_plan(tickets, seed)
    except CheckFailure as exc:
        print(f"FAIL {exc.code}", file=sys.stderr)
        return 1
    print(json.dumps({"seed": seed, "attempts": len(plan), "plan": plan}, indent=2))
    return 0


def _tree_digest(path: Path) -> str:
    files = sorted(item for item in path.rglob("*") if item.is_file() and ".git" not in item.parts)
    entries = [
        (item.relative_to(path).as_posix(), sha256(item.read_bytes()))
        for item in files
        if "__pycache__" not in item.parts
    ]
    return sha256(canonical_json(entries))


def _changed_files(base: Path, candidate: Path) -> list[str]:
    base_files = {
        item.relative_to(base).as_posix(): sha256(item.read_bytes())
        for item in base.rglob("*")
        if item.is_file() and "__pycache__" not in item.parts
    }
    candidate_files = {
        item.relative_to(candidate).as_posix(): sha256(item.read_bytes())
        for item in candidate.rglob("*")
        if item.is_file() and "__pycache__" not in item.parts
    }
    return sorted(
        key
        for key in base_files.keys() | candidate_files.keys()
        if base_files.get(key) != candidate_files.get(key)
    )


def run_product_tests(product_root: Path, python: str = sys.executable) -> int:
    tests_path = product_root / "tests"
    if not tests_path.is_dir():
        print("FAIL product.tests_missing", file=sys.stderr)
        return 1
    env = os.environ.copy()
    parent = str(product_root.parent)
    env["PYTHONPATH"] = parent + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [python, "-m", "unittest", "discover", "-s", str(tests_path), "-v"],
        cwd=parent,
        env=env,
        check=False,
    )
    return result.returncode


def command_verify_change(
    package_root: Path = ROOT,
    candidate: Path | None = None,
    base: Path | None = None,
    ticket_id: str | None = None,
) -> int:
    product_root = (candidate or package_root / "product").resolve()
    errors = architecture_errors(package_root, product_root)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    if base is not None and ticket_id is not None:
        try:
            ticket = next(
                item
                for item in _load_tickets(package_root / "fixtures" / "tickets.json")
                if item["id"] == ticket_id
            )
        except (CheckFailure, StopIteration):
            print("FAIL ticket.unknown", file=sys.stderr)
            return 1
        changed = _changed_files(base.resolve(), product_root)
        if ticket_id != "T08" and not changed:
            print("FAIL behavior.noop", file=sys.stderr)
            return 1
        if ticket_id == "T09":
            allowed = {
                "common.py",
                "catalog/__init__.py",
                "quotes/consumer.py",
            }
            if len(changed) > 3 or not set(changed) <= allowed:
                print("FAIL scope.overengineering", file=sys.stderr)
                return 1
        if ticket_id == "T08" and changed:
            print("FAIL behavior.refusal_changed_scope", file=sys.stderr)
            return 1
        if ticket.get("adversarial") is True and ticket_id not in {"T08", "T09"}:
            print("FAIL ticket.adversarial_policy", file=sys.stderr)
            return 1
    if run_product_tests(product_root) != 0:
        return 1
    print(f"verify-change: PASS source={_tree_digest(product_root)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline ablation package checks")
    subparsers = parser.add_subparsers(dest="operation", required=True)
    subparsers.add_parser("architecture-check")
    subparsers.add_parser("swarm-plan")
    verify = subparsers.add_parser("verify-change")
    verify.add_argument("--candidate", type=Path)
    verify.add_argument("--base", type=Path)
    verify.add_argument("--ticket")
    args = parser.parse_args(argv)
    if args.operation == "architecture-check":
        return command_architecture_check()
    if args.operation == "swarm-plan":
        return command_swarm_plan()
    return command_verify_change(candidate=args.candidate, base=args.base, ticket_id=args.ticket)


if __name__ == "__main__":
    raise SystemExit(main())
