from __future__ import annotations

import json
from pathlib import Path

SKILLS_ROOT = Path(__file__).resolve().parents[2] / "bench" / "architecture_evolution" / "skills"
WORKER_SKILLS = {
    "locate-change",
    "implement-vertical-slice",
    "compose-capabilities",
    "decide-share-or-copy",
    "replace-capability",
    "integrate-parallel-changes",
}


def test_every_portable_skill_has_schema_example_privilege_and_fixture_case() -> None:
    skill_dirs = sorted(path for path in SKILLS_ROOT.iterdir() if path.is_dir())
    assert len(skill_dirs) == 9
    for skill_dir in skill_dirs:
        skill = skill_dir.name
        markdown = (skill_dir / "SKILL.md").read_text()
        schema = json.loads((skill_dir / "input.schema.json").read_text())
        example = json.loads((skill_dir / "example.json").read_text())
        case = json.loads((skill_dir / "fixtures" / "case.json").read_text())
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(example)
        assert case["skill"] == skill
        assert "Trigger" in markdown and "Procedure" in markdown and "Refusal cases" in markdown
        expected_privilege = (
            "worker-visible to all arms or none"
            if skill in WORKER_SKILLS
            else "controller/evaluator only"
        )
        assert expected_privilege in markdown


def test_locate_change_fixture_finds_reservations_and_shared_clock_without_global_edits() -> None:
    case = json.loads((SKILLS_ROOT / "locate-change" / "fixtures" / "case.json").read_text())
    assert case["input"]["expected_capability"] == "reservations"
    assert case["input"]["expected_dependency"] == "shared-clock"
    assert case["input"]["global_edits"] is False


def test_fixture_cases_cover_each_commission_skill_behavior() -> None:
    cases = {
        skill_dir.name: json.loads((skill_dir / "fixtures" / "case.json").read_text())["input"]
        for skill_dir in SKILLS_ROOT.iterdir()
        if skill_dir.is_dir()
    }
    assert cases["implement-vertical-slice"]["expected_adjacent"] is True
    assert cases["implement-vertical-slice"]["expected_overlap_error"] == "booking.overlap"
    assert cases["compose-capabilities"]["expected_ledger_effects"] == 1
    assert cases["replace-capability"]["expected_verdict"] == "incompatible"
    assert cases["run-trajectory"]["expected_terminal_receipts"] == 1
    assert cases["validate-grader"]["alternative_query_plan"] == "pass"
    assert cases["audit-evolution"]["expected_cost_per_success"] is None
    assert cases["audit-evolution"]["retain_failures"] == 2
