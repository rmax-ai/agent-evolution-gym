from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path

import pytest
from bench.architecture_evolution.tooling.protocol import EXPECTED_CATEGORIES, validate_protocol

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_ROOT = REPO_ROOT / "bench" / "architecture_evolution"


def _copy_validation_inputs(destination: Path) -> Path:
    root = destination / "protocol-fixtures"
    for name in ("protocol", "fixtures/protocol"):
        shutil.copytree(BENCH_ROOT / name, root / name)
    (root / "fixtures").mkdir(exist_ok=True)
    shutil.copy2(
        BENCH_ROOT / "fixtures" / "reference_patches.jsonl",
        root / "fixtures" / "reference_patches.jsonl",
    )
    shutil.copy2(BENCH_ROOT / "fixtures" / "mutants.jsonl", root / "fixtures" / "mutants.jsonl")
    shutil.copy2(
        BENCH_ROOT / "fixtures" / "requirements_ledger.jsonl",
        root / "fixtures" / "requirements_ledger.jsonl",
    )
    return root


def test_frozen_stream_has_ten_balanced_blocks_and_three_examples() -> None:
    stream = json.loads((BENCH_ROOT / "protocol" / "change_stream.yaml").read_text())
    assert len(stream["tasks"]) == 100
    assert {task["id"] for task in stream["tasks"]} >= {
        "t-adjacent-reservations",
        "t-late-return-fee",
        "t-legacy-refund-migration",
    }
    for block in range(1, 11):
        tasks = [task for task in stream["tasks"] if task["block"] == block]
        assert len(tasks) == 10
        assert Counter(task["category"] for task in tasks) == EXPECTED_CATEGORIES
    assert validate_protocol() == []


@pytest.mark.parametrize(
    ("case", "expected_error"),
    [
        ("unbalanced", "category counts are unbalanced"),
        ("undefined_arm", "contrast references undefined arm"),
        ("missing_patch", "lacks a reference patch"),
        ("missing_mutant", "lacks a failing mutant"),
        ("missing_seed", "references missing seed stream"),
    ],
)
def test_protocol_validate_rejects_broken_manifests(
    tmp_path: Path, case: str, expected_error: str
) -> None:
    root = _copy_validation_inputs(tmp_path)
    stream_path = root / "protocol" / "change_stream.yaml"
    protocol_path = root / "protocol" / "protocol.yaml"
    if case in {"unbalanced", "missing_patch", "missing_mutant", "missing_seed"}:
        stream = json.loads(stream_path.read_text())
        if case == "unbalanced":
            stream["tasks"][0]["category"] = "bug_repair"
        elif case == "missing_patch":
            patch_path = root / "fixtures" / "reference_patches.jsonl"
            rows = [json.loads(line) for line in patch_path.read_text().splitlines()]
            patch_path.write_text(
                "".join(
                    json.dumps(row) + "\n"
                    for row in rows
                    if row["ticket_id"] != "t-adjacent-reservations"
                )
            )
        elif case == "missing_mutant":
            mutant_path = root / "fixtures" / "mutants.jsonl"
            rows = [json.loads(line) for line in mutant_path.read_text().splitlines()]
            mutant_path.write_text(
                "".join(
                    json.dumps(row) + "\n"
                    for row in rows
                    if row["ticket_id"] != "t-adjacent-reservations"
                )
            )
        else:
            stream["tasks"][0]["seed_stream"] = "missing-seed"
        stream_path.write_text(json.dumps(stream))
    if case == "undefined_arm":
        protocol = json.loads(protocol_path.read_text())
        protocol["secondary_contrasts"][0] = "Z-A"
        protocol_path.write_text(json.dumps(protocol))
    errors = validate_protocol(root)
    assert any(expected_error in error for error in errors)


def test_protocol_metadata_covers_effect_estimand_analysis_and_all_tools() -> None:
    protocol = json.loads((BENCH_ROOT / "protocol" / "protocol.yaml").read_text())
    assert protocol["estimand"]["unit_of_independence"] == "one trajectory"
    assert protocol["estimand"]["observation"] == "one ticket"
    assert protocol["primary"]["smallest_useful_gain"] == 0.05
    assert protocol["analysis"]["bootstrap_resamples"] == 10000
    contracts = json.loads((BENCH_ROOT / "fixtures" / "protocol" / "contracts.json").read_text())
    assert len(contracts["operations"]) == 13
    assert set(contracts["statuses"]) == {
        "ok",
        "invalid",
        "denied",
        "conflict",
        "failed",
        "exhausted",
        "infrastructure_error",
    }
