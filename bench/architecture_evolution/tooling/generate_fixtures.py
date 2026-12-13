"""Generate the frozen, checked-in protocol and fixture manifests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


ARM_DATA = {
    "A": {
        "structure": "Global controller, service and persistence layers",
        "treatment_check": "Cross-layer feature path, direct downward calls",
    },
    "B": {
        "structure": "Global use cases, domain ports and adapters",
        "treatment_check": "Core has no adapter import",
    },
    "C": {
        "structure": "Capability packages with colocated handlers, storage and tests",
        "treatment_check": "Public interfaces documented, no slice gate",
    },
    "D": {
        "structure": "Same initial source as C",
        "treatment_check": "CI rejects private cross-imports, cycles and foreign writes",
    },
    "E": {
        "structure": (
            "D plus standalone app entry points, owned stores and executable consumer contracts"
        ),
        "treatment_check": "Start and replace in isolation, no inter-app database writes",
    },
}


def protocol_artifacts() -> None:
    protocol_dir = ROOT / "protocol"
    protocol_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        protocol_dir / "protocol.yaml",
        {
            "protocol_version": "0.1",
            "arms": ARM_DATA,
            "estimand": {
                "target": (
                    "Total effect of assignment to a starting architecture plus its rules "
                    "under a common change policy"
                ),
                "unit_of_independence": "one trajectory",
                "observation": "one ticket",
            },
            "primary": {
                "contrast": "C-A",
                "outcome": "mean accepted fraction over positions 81-100",
                "smallest_useful_gain": 0.05,
                "interval_policy": "Report the full interval even when inconclusive",
                "denominator": 20,
            },
            "secondary_contrasts": ["B-A", "D-C", "E-D"],
            "secondary_outcomes": [
                "early_vs_late",
                "area_under_acceptance_curve",
                "cost",
                "search_locality",
                "parallel_interference",
                "regression",
                "replacement",
            ],
            "analysis": {
                "aggregate_within_trajectory_first": True,
                "paired_differences": True,
                "bootstrap_resamples": 10000,
                "confidence_level": 0.95,
                "independent_ticket_p_values": False,
                "zero_accept_strata": "Report separately",
                "cost_per_success_when_zero_accepts": "undefined; report explicitly",
                "holm_correction": (
                    "Holm correction applies only within predeclared hypothesis families"
                ),
            },
            "parity": {
                "host": "one host, local calls, no distributed services",
                "public_surface": "same across A-E",
                "e_arm_consistency": (
                    "Owned local stores; transactional outbox and replay-safe consumer contracts; "
                    "reject at parity if external guarantees differ"
                ),
                "probes_before_attribution": ["D+contracts", "D+standalone"],
                "independent_rebuilds": ["A", "C"],
                "review": (
                    "Independent idiomatic-quality and behavioral-parity review required "
                    "before confirmatory runs"
                ),
            },
            "change_stream": {"blocks": 10, "tasks_per_block": 10},
            "scope": "offline scaffold only; no arm winner inference",
        },
    )
    write_json(
        protocol_dir / "hypotheses.yaml",
        {
            "predeclared": [
                {
                    "id": "primary-c-a-late-acceptance",
                    "contrast": "C-A",
                    "family": "primary",
                    "direction": "two-sided",
                },
                {
                    "id": "inversion-b-a",
                    "contrast": "B-A",
                    "family": "secondary-architecture",
                    "direction": "two-sided",
                },
                {
                    "id": "enforcement-d-c",
                    "contrast": "D-C",
                    "family": "secondary-architecture",
                    "direction": "two-sided",
                },
                {
                    "id": "bundled-autonomy-e-d",
                    "contrast": "E-D",
                    "family": "secondary-architecture",
                    "direction": "two-sided",
                },
                {
                    "id": "early-late",
                    "contrast": "early-vs-late",
                    "family": "secondary-time",
                    "direction": "two-sided",
                },
                {
                    "id": "acceptance-area",
                    "contrast": "area-under-curve",
                    "family": "secondary-time",
                    "direction": "two-sided",
                },
                {
                    "id": "execution-cost",
                    "outcome": "cost",
                    "family": "secondary-outcomes",
                    "direction": "two-sided",
                },
                {
                    "id": "search-locality",
                    "outcome": "search_locality",
                    "family": "secondary-outcomes",
                    "direction": "two-sided",
                },
                {
                    "id": "parallel-interference",
                    "outcome": "parallel_interference",
                    "family": "secondary-outcomes",
                    "direction": "two-sided",
                },
                {
                    "id": "regression",
                    "outcome": "regression",
                    "family": "secondary-outcomes",
                    "direction": "two-sided",
                },
                {
                    "id": "replacement",
                    "outcome": "replacement",
                    "family": "secondary-outcomes",
                    "direction": "two-sided",
                },
            ],
            "correction": "Holm within each declared family; no independent-ticket p-values",
        },
    )
    arms_dir = protocol_dir / "arms"
    for arm, data in ARM_DATA.items():
        write_json(arms_dir / f"{arm.lower()}.yaml", {"arm": arm, **data})

    seeds = {
        "worker-outcome": 47401,
        "change-order": 47402,
        "fixture-generation": 47403,
        "bootstrap": 47404,
        "mutant-selection": 47405,
    }
    manifest = {
        name: {
            "value": value,
            "sha256": hashlib.sha256(f"{name}:{value}".encode()).hexdigest(),
        }
        for name, value in seeds.items()
    }
    write_json(protocol_dir / "seeds.json", manifest)

    categories = [
        ("local_feature", 4),
        ("bug_repair", 2),
        ("cross_cutting_invariant", 1),
        ("migration", 1),
        ("integration_change", 1),
        ("performance_dependency", 1),
    ]
    tasks: list[dict[str, object]] = []
    for block in range(1, 11):
        task_number = 0
        for category, count in categories:
            for category_number in range(1, count + 1):
                task_number += 1
                task_id = f"t-b{block:02d}-{category.replace('_', '-')}-{category_number:02d}"
                behavior = (
                    f"Implement frozen {category.replace('_', ' ')} behavior for block {block}, "
                    f"item {category_number}."
                )
                capability = "catalog" if category == "performance_dependency" else "reservations"
                if block == 1 and category == "local_feature" and category_number == 1:
                    task_id = "t-adjacent-reservations"
                    behavior = (
                        "Adjacent reservations [10,11) and [11,12) must both succeed. "
                        "Reject a one-minute overlap and preserve previous cancellation semantics."
                    )
                    capability = "reservations"
                elif block == 1 and category == "local_feature" and category_number == 2:
                    task_id = "t-late-return-fee"
                    behavior = (
                        "Add a late-return fee capped by the deposit. Historical closed rentals "
                        "keep original totals. Price preview and final ledger "
                        "must agree after retry."
                    )
                    capability = "pricing"
                elif block == 1 and category == "migration":
                    task_id = "t-legacy-refund-migration"
                    behavior = (
                        "Migrate legacy refunds without an idempotency key. A second migration "
                        "changes zero rows. Replay after a simulated crash emits no second credit."
                    )
                    capability = "refunds"
                tasks.append(
                    {
                        "id": task_id,
                        "block": block,
                        "position_in_block": task_number,
                        "category": category,
                        "difficulty": ("low", "medium", "high")[(block + task_number) % 3],
                        "behavior": behavior,
                        "prerequisites": [],
                        "capability_tags": [capability],
                        "fixture_family": ("ordinary", "boundary", "conflicting", "historical")[
                            (block + task_number) % 4
                        ],
                        "seed_stream": "worker-outcome",
                        "reference_patch": f"fixtures/reference_patches.jsonl#{task_id}",
                        "mutants": [f"m-{task_id}-plausible"],
                    }
                )
    write_json(
        protocol_dir / "change_stream.yaml",
        {"version": 1, "frozen": True, "blocks": 10, "tasks_per_block": 10, "tasks": tasks},
    )
    write_json(
        ROOT / "fixtures" / "protocol" / "contracts.json",
        {
            "tool_envelope": [
                "schema_version",
                "request_id",
                "workspace_handle",
                "base_sha",
                "operation",
                "arguments",
                "deadline_ms",
                "budget_handle",
            ],
            "response": [
                "status",
                "result",
                "artifact_hashes",
                "elapsed_ms",
                "budget_delta",
                "diagnostics",
                "retryable",
            ],
            "statuses": [
                "ok",
                "invalid",
                "denied",
                "conflict",
                "failed",
                "exhausted",
                "infrastructure_error",
            ],
            "operations": {
                "capability.inspect": "worker read",
                "impact.scan": "worker read",
                "boundary.check": "worker read",
                "contract.diff": "worker read",
                "slice.test": "worker sandbox",
                "compose.check": "worker sandbox",
                "replay.compare": "worker sandbox",
                "snapshot.capture": "controller only",
                "worker.run": "controller only",
                "grade.sealed": "evaluator only",
                "state.resolve": "controller only",
                "receipt.append": "controller only",
                "report.build": "analyst read",
            },
        },
    )


def product_fixtures() -> None:
    product = ROOT / "fixtures" / "equipment_rental"
    write_json(
        product / "app.yaml",
        {
            "service": "synthetic-equipment-rental",
            "runtime": "Python 3.12+",
            "storage": "SQLite",
            "adapters": ["HTTP", "CLI"],
            "clock": "deterministic UTC clock",
            "money": "decimal input, integer minor-unit storage",
            "capabilities": [
                "catalog",
                "reservations",
                "pricing",
                "handover",
                "returns",
                "refunds",
                "audit",
            ],
            "invariants": [
                "no overlapping confirmed bookings for one unit",
                "refunds do not exceed collected payment",
                "one ledger effect per idempotency key",
                "stable replay results for same inputs",
            ],
            "error_codes": [
                "booking.overlap",
                "payment.refund_limit",
                "idempotency.conflict",
                "input.invalid",
                "migration.stale",
            ],
        },
    )
    rows = [
        {
            "family": "ordinary",
            "unit": "drill-1",
            "start": 10,
            "end": 12,
            "status": "confirmed",
            "deposit_minor": 5000,
            "paid_minor": 12000,
        },
        {
            "family": "boundary",
            "unit": "saw-1",
            "start": 10,
            "end": 11,
            "adjacent_start": 11,
            "adjacent_end": 12,
            "status": "confirmed",
            "deposit_minor": 1000,
            "paid_minor": 2500,
        },
        {
            "family": "conflicting",
            "unit": "lift-1",
            "start": 10,
            "end": 12,
            "overlap_start": 11,
            "overlap_end": 13,
            "status": "confirmed",
            "deposit_minor": 3000,
            "paid_minor": 9000,
        },
        {
            "family": "historical",
            "unit": "drill-2",
            "start": 1,
            "end": 2,
            "status": "closed",
            "original_total_minor": 4200,
            "deposit_minor": 1000,
            "paid_minor": 4200,
        },
    ]
    product.mkdir(parents=True, exist_ok=True)
    (product / "fixtures.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8"
    )
    expected = {
        "ordinary": {"accepted": True, "error": None},
        "boundary": {"adjacent_accepted": True, "overlap_error": "booking.overlap"},
        "conflicting": {"overlap_error": "booking.overlap"},
        "historical": {"total_unchanged": True, "total_minor": 4200},
    }
    for family, value in expected.items():
        write_json(product / "expected" / f"{family}.json", value)

    parity_dir = ROOT / "fixtures" / "parity"
    parity_cases = {
        "catalog-and-reservation": (
            ["JSON field names", "reservation date formats"],
            {
                "request_format": "json-v1",
                "response": {"booking_id": "b-1", "status": "confirmed"},
                "error": {"status": 409, "code": "booking.overlap"},
            },
        ),
        "error-taxonomy": (
            ["HTTP status", "error code"],
            {"overlap": {"http_status": 409, "error_code": "booking.overlap"}},
        ),
        "money-and-time": (
            ["minor-unit format", "UTC timestamp format"],
            {"amount_minor": 125, "timestamp": "2026-01-01T00:00:00Z"},
        ),
        "refund-replay": (
            ["idempotency receipt", "emitted event shape"],
            {"receipt": {"idempotency_key": "refund-1", "amount_minor": 500}, "ledger_effects": 1},
        ),
        "audit-and-cli": (
            ["audit event ordering", "CLI public output format"],
            {"event_order": ["reservation.confirmed", "refund.credited"], "cli_format": "json-v1"},
        ),
    }
    for fixture_id, (dimensions, public_output) in parity_cases.items():
        write_json(
            parity_dir / f"{fixture_id}.json",
            {
                "fixture_id": fixture_id,
                "dimensions": dimensions,
                "arm_outputs": {arm: public_output for arm in ARM_DATA},
            },
        )

    patches = []
    mutants = []
    for task in json.loads((ROOT / "protocol" / "change_stream.yaml").read_text(encoding="utf-8"))[
        "tasks"
    ]:
        task_id = task["id"]
        patches.append(
            {
                "ticket_id": task_id,
                "patch_id": f"reference-{task_id}",
                "behavior": task["behavior"],
                "oracle_version": "rental-oracle-0.1",
            }
        )
        mutants.append(
            {
                "mutant_id": f"m-{task_id}-plausible",
                "ticket_id": task_id,
                "fault": "plausible boundary or replay defect",
                "expected_gate": "ticket_behavior",
            }
        )
    (ROOT / "fixtures" / "reference_patches.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in patches), encoding="utf-8"
    )
    (ROOT / "fixtures" / "mutants.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in mutants), encoding="utf-8"
    )
    ledger = []
    examples = {
        "t-adjacent-reservations": {
            "preconditions": ["unit has no active reservation"],
            "actions": ["reserve [10,11)", "reserve [11,12)", "reserve overlapping [10,12)"],
            "expected": {
                "adjacent_statuses": ["confirmed", "confirmed"],
                "overlap_error": "booking.overlap",
                "cancellation_semantics": "previous behavior preserved",
                "events": ["reservation.confirmed", "reservation.confirmed"],
            },
        },
        "t-late-return-fee": {
            "preconditions": ["deposit is available", "rental may be historical closed record"],
            "actions": ["preview late fee", "assess fee", "retry same assessment"],
            "expected": {
                "fee_minor": "min(calculated_fee, deposit_minor)",
                "historical_total": "unchanged",
                "preview_equals_final_ledger": True,
                "retry_ledger_effects": 1,
                "event": "late_fee.assessed",
            },
        },
        "t-legacy-refund-migration": {
            "preconditions": [
                "legacy refund has no idempotency key",
                "collected payment covers refund",
            ],
            "actions": ["migrate", "simulate crash after commit", "replay migration"],
            "expected": {
                "second_migration_rows_changed": 0,
                "ledger_effects": 1,
                "replay_credit_events": 1,
                "event": "refund.credited",
            },
        },
    }
    stream_tasks = json.loads(
        (ROOT / "protocol" / "change_stream.yaml").read_text(encoding="utf-8")
    )["tasks"]
    for task in stream_tasks:
        ticket_id = str(task["id"])
        ledger.append(
            {
                "ticket_id": ticket_id,
                "ledger_version": "requirements-v1",
                "manual_example": ticket_id in examples,
                "expected_trace": examples.get(
                    ticket_id,
                    {
                        "preconditions": task["prerequisites"],
                        "actions": ["apply requested behavior", "replay identical request"],
                        "expected": {
                            "capability": task["capability_tags"][0],
                            "state_change": "requested behavior only",
                            "error_code": None,
                            "event": f"{task['capability_tags'][0]}.change_applied",
                        },
                    },
                ),
            }
        )
    (ROOT / "fixtures" / "requirements_ledger.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in ledger), encoding="utf-8"
    )


SKILLS = {
    "locate-change": {
        "trigger": "A new behavior ticket arrives.",
        "inputs": ["ticket", "revision", "capability_catalog", "budget"],
        "procedure": (
            "Read public surface, closest tests and state owners before internal files. "
            "Expand only on documented dependencies."
        ),
        "output": (
            "Relevant capabilities, expected read/write set, affected consumers, invariants "
            "and missing evidence."
        ),
        "refusal": (
            "Refuse to treat a suggested file list as exhaustive or to propose global edits "
            "without evidence."
        ),
        "case": {
            "ticket": "adjacent bookings use a shared deterministic clock",
            "expected_capability": "reservations",
            "expected_dependency": "shared-clock",
            "global_edits": False,
        },
    },
    "implement-vertical-slice": {
        "trigger": "A behavior ticket has been accepted.",
        "inputs": ["behavior", "state_owner", "public_interface", "compatibility_constraints"],
        "procedure": (
            "Trace validation, domain decision, storage and response. Add a failing example "
            "and implement the smallest coherent change."
        ),
        "output": "Patch, tests, boundary delta and residual risks.",
        "refusal": "Refuse foreign direct writes or any edit that weakens a public assertion.",
        "case": {
            "behavior": "adjacent bookings succeed and one-minute overlap fails",
            "expected_adjacent": True,
            "expected_overlap_error": "booking.overlap",
            "foreign_write": False,
        },
    },
    "compose-capabilities": {
        "trigger": "A workflow composes provider and consumer capabilities.",
        "inputs": ["provider_manifest", "consumer_manifest", "fault_schedule"],
        "procedure": (
            "Check units, ordering, retries, nullability, errors, idempotency, deadlines and "
            "compensation ownership."
        ),
        "output": "Composition graph and consumer tests.",
        "refusal": "Stop when effect or compensation ownership is ambiguous.",
        "case": {
            "fault": "timeout after refund commit",
            "retry": True,
            "expected_ledger_effects": 1,
            "expected_receipt_stable": True,
        },
    },
    "decide-share-or-copy": {
        "trigger": "Two capabilities may share an implementation.",
        "inputs": ["implementations", "history", "invariant_owner"],
        "procedure": (
            "Compare reasons to change, synchronization needs and divergence cost; record "
            "reversible alternatives."
        ),
        "output": "Share/copy decision, rationale, extraction path and review trigger.",
        "refusal": (
            "Never duplicate credential handling or authoritative ledger rules for locality."
        ),
        "case": {
            "currency_rounding": "shared policy",
            "presentation_labels": "separate local copies",
        },
    },
    "replace-capability": {
        "trigger": "A capability implementation is replaced.",
        "inputs": [
            "contract",
            "allowed_paths",
            "historical_fixtures",
            "migration",
            "rollback_constraints",
        ],
        "procedure": (
            "Build behind a switch, replay with fake effects, compare normalized state and "
            "events, rehearse cutover and restore."
        ),
        "output": "Mismatch report, consumer diff, migration and rollback evidence.",
        "refusal": "Stop if an irreversible migration has no safe recovery plan.",
        "case": {
            "candidate_effects": 2,
            "expected_verdict": "incompatible",
            "reason": "duplicate ledger event",
        },
    },
    "integrate-parallel-changes": {
        "trigger": "Two patches share a base and will be integrated.",
        "inputs": ["common_base", "patches", "declared_effects"],
        "procedure": (
            "Check path overlap and shared invariants, test both merge orders in disposable "
            "checkouts and compare traces."
        ),
        "output": "Accepted order or minimal conflict witness.",
        "refusal": "Never equate a clean textual merge with correctness.",
        "case": {
            "path_overlap": False,
            "shared_cap": "refund amount <= deposit",
            "expected_conflict": True,
        },
    },
    "run-trajectory": {
        "trigger": "A signed offline trajectory plan is ready.",
        "inputs": ["plan", "pinned_revisions", "ticket_ids", "budget", "seed"],
        "procedure": (
            "Validate parity, snapshot, run a fresh worker, seal, grade, resolve state and "
            "append a receipt."
        ),
        "output": "Terminal trajectory status and hash-chained receipt.",
        "refusal": "Deny worker access to future tickets or hidden results.",
        "case": {
            "interrupt_after_grade": True,
            "expected_terminal_receipts": 1,
            "expected_state_transitions": 1,
        },
    },
    "validate-grader": {
        "trigger": "A grader, oracle or active requirement ledger changes.",
        "inputs": [
            "requirements",
            "active_versions",
            "reference_implementations",
            "seeded_mutants",
        ],
        "procedure": (
            "Require references to pass, seeded faults to fail for expected reasons and "
            "harmless refactors to pass."
        ),
        "output": "Coverage matrix and quarantine list.",
        "refusal": "Reject implementation-specific assertions, false positives and timing noise.",
        "case": {"alternative_query_plan": "pass", "duplicate_side_effect": "fail"},
    },
    "audit-evolution": {
        "trigger": "Sealed receipts are ready for analysis.",
        "inputs": ["manifest", "receipts", "exclusions"],
        "procedure": (
            "Recalculate completeness and denominators, pair trajectories, mark missing costs "
            "and publish uncertainty."
        ),
        "output": "Reproducible report with counterexamples.",
        "refusal": "Do not treat missing pairs or zero-success cost as wins or finite costs.",
        "case": {
            "accepted": 0,
            "blocked_successor": True,
            "expected_cost_per_success": None,
            "retain_failures": 2,
        },
    },
}


def skill_artifacts() -> None:
    worker_skills = {
        "locate-change",
        "implement-vertical-slice",
        "compose-capabilities",
        "decide-share-or-copy",
        "replace-capability",
        "integrate-parallel-changes",
    }
    for name, spec in SKILLS.items():
        skill_dir = ROOT / "skills" / name
        input_fields = {field: {"type": "object"} for field in spec["inputs"]}
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": f"{name} input",
            "type": "object",
            "properties": input_fields,
            "required": spec["inputs"],
            "additionalProperties": False,
        }
        write_json(skill_dir / "input.schema.json", schema)
        write_json(skill_dir / "example.json", {field: {} for field in spec["inputs"]})
        write_json(
            skill_dir / "fixtures" / "case.json",
            {"skill": name, "input": spec["case"], "expected": spec["case"]},
        )
        privilege = (
            "worker-visible to all arms or none"
            if name in worker_skills
            else "controller/evaluator only; not worker-visible"
        )
        required_fields = ", ".join(spec["inputs"])
        markdown = (
            f"# {name}\n\n"
            f"**Privilege level:** {privilege}.\n\n"
            f"## Trigger\n\n{spec['trigger']}\n\n"
            f"## Inputs\n\n`input.schema.json` is the input contract.\n"
            f"Required fields: "
            f"{required_fields}.\n\n"
            f"## Procedure\n\n{spec['procedure']}\n\n"
            f"## Output contract\n\n{spec['output']}\n\n"
            f"## Refusal cases\n\n{spec['refusal']}\n\n"
            f"## Minimal example and fixture test\n\nUse `example.json` "
            f"for the minimum input shape. "
            f"`fixtures/case.json` is the executable case consumed by "
            f"`tests/bench/test_skills.py`.\n"
        )
        (skill_dir / "SKILL.md").write_text(markdown, encoding="utf-8")


def main() -> None:
    protocol_artifacts()
    product_fixtures()
    skill_artifacts()


if __name__ == "__main__":
    main()
