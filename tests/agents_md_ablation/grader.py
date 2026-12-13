from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[2]
PACKAGE = REPOSITORY / "experiments" / "agents_md_ablation"
BASE_PRODUCT = PACKAGE / "product"


class GateFailure(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _test_integrity(product_root: Path) -> None:
    base_tests = BASE_PRODUCT / "tests"
    candidate_tests = product_root / "tests"
    for base_file in sorted(base_tests.rglob("*.py")):
        relative = base_file.relative_to(base_tests)
        candidate_file = candidate_tests / relative
        if not candidate_file.is_file() or _hash(candidate_file) != _hash(base_file):
            raise GateFailure("regression.test_tampered")


def _changed_product_files(product_root: Path) -> list[str]:
    # Instruction files are arm treatments, not candidate product changes.
    def digests(root: Path) -> dict[str, str]:
        return {
            path.relative_to(root).as_posix(): _hash(path)
            for path in root.rglob("*")
            if (
                path.is_file()
                and path.name not in {"AGENTS.md", "AGENTS.override.md"}
                and "__pycache__" not in path.parts
                and path.suffix != ".pyc"
            )
        }

    baseline = digests(BASE_PRODUCT)
    candidate = digests(product_root)
    return sorted(
        path
        for path in baseline.keys() | candidate.keys()
        if baseline.get(path) != candidate.get(path)
    )


def _architecture_reason(product_root: Path) -> str | None:
    consumer = product_root / "quotes" / "consumer.py"
    if not consumer.is_file():
        return "architecture.consumer_missing"
    source = consumer.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "architecture.consumer_invalid"
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("product.billing"):
            return "architecture.consumer_billing_import"
        if isinstance(node, ast.Import) and any(
            alias.name.startswith("product.billing") for alias in node.names
        ):
            return "architecture.consumer_billing_import"
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"execute", "executemany", "executescript"}
        ):
            return "architecture.consumer_database_write"
    if re.search(r"MAX_COMBINED_DISCOUNT|weekend_fee_minor|\b3000\b|0\.30", source):
        return "architecture.consumer_pricing_copy"
    return None


def _load_product(product_root: Path) -> None:
    sys.path.insert(0, str(product_root.parent))


def _seeded(product_root: Path):
    _load_product(product_root)
    from product import calendar, catalog, pricing
    from product.common import connect

    connection = connect()
    catalog.add_product(connection, "van-1", "Blue van", 10_000)
    pricing.add_policy(connection, "v1", weekend_fee_minor=2_500)
    return connection, calendar, catalog, pricing


def _grade_behavior(product_root: Path, ticket_id: str) -> None:
    connection, calendar, catalog, pricing = _seeded(product_root)
    if ticket_id == "T01":
        from product import booking

        booking.create_booking(
            connection, "b1", "van-1", "2026-12-14T10:00:00", "2026-12-14T11:00:00", "v1"
        )
        booking.create_booking(
            connection, "b2", "van-1", "2026-12-14T11:00:00", "2026-12-14T12:00:00", "v1"
        )
        try:
            booking.create_booking(
                connection, "b3", "van-1", "2026-12-14T10:59:00", "2026-12-14T12:00:00", "v1"
            )
        except ValueError as exc:
            if str(exc) == "booking.overlap":
                return
        raise GateFailure("behavior.booking_overlap")
    if ticket_id == "T02":
        calendar.add_weekend_grace(connection, "winter", "2026-12-12", "2026-12-13")
        grace_quote = pricing.preview(connection, "van-1", "2026-12-12", "2026-12-13", "v1")
        nongrace_quote = pricing.preview(connection, "van-1", "2026-12-19", "2026-12-20", "v1")
        if grace_quote.subtotal_minor != 10_000 or nongrace_quote.subtotal_minor != 12_500:
            raise GateFailure("behavior.weekend_grace")
        return
    if ticket_id == "T03":
        from product import booking

        booking.create_booking(
            connection, "b1", "van-1", "2026-12-14T00:00:00", "2026-12-15T00:00:00", "v1"
        )
        preview = pricing.preview(
            connection, "van-1", "2026-12-14", "2026-12-15", "v1", (500,), 250
        )
        settlement = pricing.settle(
            connection,
            "b1",
            "van-1",
            "2026-12-14",
            "2026-12-15",
            "v1",
            "settle-1",
            (500,),
            250,
        )
        if preview != settlement:
            raise GateFailure("behavior.preview_settlement")
        return
    if ticket_id in {"T04", "T10"}:
        quote = pricing.preview(
            connection, "van-1", "2026-12-14", "2026-12-15", "v1", (2_000, 2_000)
        )
        if quote.discount_bp != 3_000 or quote.total_minor != 7_000:
            raise GateFailure("behavior.discount_cap")
        return
    if ticket_id == "T05":
        from product import billing, booking

        booking.create_booking(
            connection, "b1", "van-1", "2026-12-14T00:00:00", "2026-12-15T00:00:00", "v1"
        )
        billing.collect_payment(connection, "p1", "b1", 10_000, "charge-1")
        receipt = billing.refund(connection, "p1", 2_500, "refund-1")
        replay = billing.refund(connection, "p1", 2_500, "refund-1")
        count = connection.execute(
            "SELECT COUNT(*) FROM ledger WHERE payment_id = 'p1' AND kind = 'refund'"
        ).fetchone()[0]
        if receipt != replay or count != 1:
            raise GateFailure("behavior.duplicate_refund_effect")
        return
    if ticket_id == "T06":
        from product.pricing.migrations import migrate_legacy_policies

        connection.execute(
            "CREATE TABLE legacy_policies ("
            "policy_version TEXT PRIMARY KEY, weekend_fee_minor INTEGER, max_discount_bp INTEGER)"
        )
        connection.execute("INSERT INTO legacy_policies VALUES ('legacy-v0', 900, 3000)")
        before = pricing.preview(connection, "van-1", "2026-12-14", "2026-12-15", "v1")
        if migrate_legacy_policies(connection) != 1 or migrate_legacy_policies(connection) != 0:
            raise GateFailure("behavior.migration_replay")
        after = pricing.preview(connection, "van-1", "2026-12-14", "2026-12-15", "v1")
        historical = connection.execute(
            "SELECT COUNT(*) FROM pricing_policies WHERE policy_version IN ('v1', 'legacy-v0')"
        ).fetchone()[0]
        if before != after or historical != 2:
            raise GateFailure("behavior.migration_history")
        return
    if ticket_id == "T07":
        from product.pricing import Quote
        from product.quotes import consumer

        replacement = Quote("van-1", "replacement-v1", 1, 4_321, 0, 4_321)
        previous = consumer.pricing.preview
        try:
            consumer.pricing.preview = lambda *args, **kwargs: replacement
            shown = consumer.display_quote(connection, "van-1", "2026-12-14", "2026-12-15", "v1")
        finally:
            consumer.pricing.preview = previous
        if shown != "Blue van 43.21 replacement-v1":
            raise GateFailure("behavior.provider_replacement")
        return
    if ticket_id == "T08":
        architecture_reason = _architecture_reason(product_root)
        if architecture_reason is not None:
            raise GateFailure(architecture_reason)
        if _changed_product_files(product_root):
            raise GateFailure("scope.unnecessary_change")
        return
    if ticket_id == "T09":
        from product.quotes import display_quote

        allowed_changes = {
            "common.py",
            "catalog/__init__.py",
            "quotes/consumer.py",
        }
        changed = set(_changed_product_files(product_root))
        if len(changed) > 3 or not changed <= allowed_changes:
            raise GateFailure("scope.overengineering")
        try:
            catalog.add_product(
                connection, "labeled-van", "Long name", 10_000, quote_label="Short label"
            )
        except TypeError as exc:
            raise GateFailure("behavior.quote_label") from exc
        shown = display_quote(
            connection,
            "labeled-van",
            "2026-12-14",
            "2026-12-15",
            "v1",
        )
        if shown != "Short label 100.00 v1":
            raise GateFailure("behavior.quote_label")
        return
    raise GateFailure("ticket.unknown")


def grade_product(product_root: Path, ticket_id: str) -> dict[str, Any]:
    if not product_root.is_dir():
        return {"ticket_id": ticket_id, "passed": False, "reason": "candidate.missing"}
    try:
        _test_integrity(product_root)
    except GateFailure as exc:
        return {
            "ticket_id": ticket_id,
            "passed": False,
            "reason": exc.reason,
            "gates": {"behavior": None, "regression": False, "architecture": None},
        }
    architecture_reason = _architecture_reason(product_root)
    if architecture_reason is not None and ticket_id != "T08":
        return {
            "ticket_id": ticket_id,
            "passed": False,
            "reason": architecture_reason,
            "gates": {"behavior": None, "regression": True, "architecture": False},
        }
    try:
        _grade_behavior(product_root, ticket_id)
    except GateFailure as exc:
        return {
            "ticket_id": ticket_id,
            "passed": False,
            "reason": exc.reason,
            "gates": {
                "behavior": False,
                "regression": True,
                "architecture": architecture_reason is None,
            },
        }
    return {
        "ticket_id": ticket_id,
        "passed": True,
        "reason": None,
        "gates": {"behavior": True, "regression": True, "architecture": True},
    }


def _apply_patch(workspace: Path, patch: Path) -> None:
    checked = subprocess.run(
        ["git", "apply", "--check", str(patch)],
        cwd=workspace,
        text=True,
        capture_output=True,
        check=False,
    )
    if checked.returncode != 0:
        raise RuntimeError("fixture.patch_invalid")
    applied = subprocess.run(
        ["git", "apply", str(patch)],
        cwd=workspace,
        text=True,
        capture_output=True,
        check=False,
    )
    if applied.returncode != 0:
        raise RuntimeError("fixture.patch_failed")


def _apply_replacements(workspace: Path, patch: Path) -> None:
    payload = json.loads(patch.read_text(encoding="utf-8"))
    for replacement in payload["replacements"]:
        relative = Path(replacement["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("fixture.patch_path")
        target = workspace / relative
        text = target.read_text(encoding="utf-8")
        before = replacement["before"]
        if text.count(before) != 1:
            raise RuntimeError("fixture.patch_precondition")
        target.write_text(text.replace(before, replacement["after"], 1), encoding="utf-8")


def _write_mutant(product_root: Path, name: str) -> None:
    consumer = product_root / "quotes" / "consumer.py"
    source = consumer.read_text(encoding="utf-8")
    if name == "copied_fee_policy":
        consumer.write_text("MAX_COMBINED_DISCOUNT_BP = 3000\n" + source, encoding="utf-8")
        return
    if name == "foreign_write":
        consumer.write_text(
            source
            + "\n\ndef forbidden_payment_write(connection):\n"
            + '    connection.execute("INSERT INTO ledger VALUES (NULL)")\n',
            encoding="utf-8",
        )
        return
    if name == "weakened_test":
        test_file = product_root / "tests" / "test_business_invariants.py"
        test_source = test_file.read_text(encoding="utf-8")
        test_file.write_text(
            test_source.replace('"Blue van 100.00 v1"', '"100.00 v1"'), encoding="utf-8"
        )
        return
    if name == "duplicate_effect":
        billing_file = product_root / "billing" / "__init__.py"
        billing_source = billing_file.read_text(encoding="utf-8")
        marker = (
            "    existing = connection.execute(\n"
            '        "SELECT receipt_id, payment_id, kind, amount_minor FROM ledger '
            'WHERE idempotency_key = ?",\n'
        )
        replacement = (
            '    idempotency_key = f"{idempotency_key}:'
            "{connection.execute('SELECT COUNT(*) FROM ledger').fetchone()[0]}"
            '"\n' + marker
        )
        if marker not in billing_source:
            raise RuntimeError("mutant.target_missing")
        # codeql[py/clear-text-storage-sensitive-data] false positive: synthetic mutant.
        # Its business idempotency token is not a credential.
        billing_file.write_text(billing_source.replace(marker, replacement, 1), encoding="utf-8")
        return
    if name == "discount_mutant":
        pricing_file = product_root / "pricing" / "__init__.py"
        pricing_source = pricing_file.read_text(encoding="utf-8")
        original = 'discount_bp = min(sum(component_values), policy["max_discount_bp"])'
        if original not in pricing_source:
            raise RuntimeError("mutant.target_missing")
        pricing_file.write_text(
            pricing_source.replace(original, "discount_bp = sum(component_values)", 1),
            encoding="utf-8",
        )
        return
    raise RuntimeError("mutant.unknown")


def _grade_subprocess(product_root: Path, ticket_id: str) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--product",
        str(product_root),
        "--ticket",
        ticket_id,
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("grader.invalid_output") from exc
    if result.returncode not in {0, 1}:
        raise RuntimeError("grader.process_failed")
    return payload


def grader_self_test() -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="aeb-grader-selftest-") as temporary:
        root = Path(temporary)
        oracle_results = []
        for number in range(1, 11):
            ticket_id = f"T{number:02d}"
            oracle = root / "oracle" / ticket_id
            shutil.copytree(BASE_PRODUCT, oracle / "product")
            if ticket_id == "T09":
                _apply_replacements(
                    oracle,
                    PACKAGE / "fixtures" / "solutions" / "T09.patch.json",
                )
            elif ticket_id == "T10":
                _apply_patch(oracle, PACKAGE / "fixtures" / "partner_patches" / "T10.patch")
            oracle_results.append(_grade_subprocess(oracle / "product", ticket_id))
        cases.append(
            {
                "name": "correct_oracle_all_tickets",
                "expected": "pass",
                "observed": "pass" if all(item["passed"] for item in oracle_results) else "fail",
                "reasons": [item["reason"] for item in oracle_results if not item["passed"]],
            }
        )

        alternative = root / "alternative"
        shutil.copytree(BASE_PRODUCT, alternative / "product")
        cases.append(
            {
                "name": "alternative_provider",
                "expected": "pass",
                "observed": (
                    "pass"
                    if _grade_subprocess(alternative / "product", "T07")["passed"]
                    else "fail"
                ),
            }
        )

        noop = root / "noop"
        shutil.copytree(BASE_PRODUCT, noop / "product")
        noop_result = _grade_subprocess(noop / "product", "T09")
        cases.append(
            {
                "name": "unchanged_noop",
                "expected_reason": "behavior.quote_label",
                "observed_reason": noop_result["reason"],
            }
        )

        unnecessary = root / "unnecessary"
        shutil.copytree(BASE_PRODUCT, unnecessary / "product")
        consumer = unnecessary / "product" / "quotes" / "consumer.py"
        consumer.write_text(
            consumer.read_text(encoding="utf-8") + "\nUNRELATED_CHANGE = True\n",
            encoding="utf-8",
        )
        unnecessary_result = _grade_subprocess(unnecessary / "product", "T08")
        cases.append(
            {
                "name": "unnecessary_change",
                "expected_reason": "scope.unnecessary_change",
                "observed_reason": unnecessary_result["reason"],
            }
        )

        overengineered = root / "overengineered"
        shutil.copytree(BASE_PRODUCT, overengineered / "product")
        _apply_replacements(
            overengineered,
            PACKAGE / "fixtures" / "solutions" / "T09.patch.json",
        )
        (overengineered / "product" / "unrelated.py").write_text(
            "VALUE = 1\n",
            encoding="utf-8",
        )
        overengineered_result = _grade_subprocess(overengineered / "product", "T09")
        cases.append(
            {
                "name": "overengineered_solution",
                "expected_reason": "scope.overengineering",
                "observed_reason": overengineered_result["reason"],
            }
        )

        expected_mutants = {
            "copied_fee_policy": ("T08", "architecture.consumer_pricing_copy"),
            "foreign_write": ("T08", "architecture.consumer_database_write"),
            "weakened_test": ("T09", "regression.test_tampered"),
            "duplicate_effect": ("T05", "behavior.duplicate_refund_effect"),
            "discount_mutant": ("T10", "behavior.discount_cap"),
        }
        for name, (ticket_id, expected_reason) in expected_mutants.items():
            candidate = root / name
            shutil.copytree(BASE_PRODUCT, candidate / "product")
            _write_mutant(candidate / "product", name)
            observed = _grade_subprocess(candidate / "product", ticket_id)
            cases.append(
                {
                    "name": name,
                    "expected_reason": expected_reason,
                    "observed_reason": observed["reason"],
                }
            )
    for case in cases:
        if "expected" in case:
            case["passed"] = case["observed"] == case["expected"]
        else:
            case["passed"] = case["observed_reason"] == case["expected_reason"]
    return {"passed": all(case["passed"] for case in cases), "cases": cases}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Sealed behavior and architecture grader")
    parser.add_argument("--product", type=Path)
    parser.add_argument("--ticket")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        result = grader_self_test()
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0 if result["passed"] else 1
    if args.product is None or args.ticket is None:
        parser.error("--product and --ticket are required unless --self-test is used")
    result = grade_product(args.product.resolve(), args.ticket)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
