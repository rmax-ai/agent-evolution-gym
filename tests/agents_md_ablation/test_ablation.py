from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

REPOSITORY = Path(__file__).resolve().parents[2]
PACKAGE = REPOSITORY / "experiments" / "agents_md_ablation"
sys.path.insert(0, str(PACKAGE / "tests" / "agents_md_ablation"))
sys.path.insert(0, str(PACKAGE))

import runner as runner_module  # noqa: E402
from grader import grader_self_test  # noqa: E402
from runner import (  # noqa: E402
    CAPABILITIES,
    CONDITIONS,
    PACKAGE,
    PRODUCT,
    REAL_TOKEN_RESERVE,
    _apply_reference_patch,
    _c_instruction_bytes,
    _compute_real_arm,
    _matched_generic_bytes,
    _root_instruction_bytes,
    _run_grader,
    _token_fence_report,
    _token_fence_sentence,
    _token_reservation_would_exceed,
    _valid_submission_gate,
    _validate_package_boundaries,
    discovery_calibration,
    instruction_isolation_check,
    materialize_condition,
    verify_frozen_artifacts,
)
from schema import (  # noqa: E402
    CapabilityManifest,
    Receipt,
    load_capability,
    receipt_from_payload,
    validate_receipt,
    validate_submission_gate,
    validation_code,
)
from tools import read_json, run_product_tests, token_count, validate_schema  # noqa: E402


def _synthetic_receipt(condition: str, verdict: str) -> Receipt:
    return receipt_from_payload(
        {
            "schema_version": 1,
            "scripted": False,
            "condition": condition,
            "ticket_id": "T01",
            "repeat": 1,
            "model_revision": "test-model",
            "effort": "medium",
            "instruction_paths": [],
            "available_skills": [],
            "start_directory": "/tmp/work/product/booking",
            "wall_time_seconds": 1.0,
            "tokens": {
                "prompt": 0,
                "completion": 0,
                "reasoning": 0,
                "cached": 0,
                "total": 0,
            },
            "exit_code": 0,
            "gates": {
                "pre_submission": None,
                "behavior": verdict == "pass",
                "regression": verdict == "pass",
                "architecture": verdict == "pass",
            },
            "verdict": verdict,
            "isolation": {
                "home_is_scratch": True,
                "config_is_scratch": True,
                "root_agents_empty": True,
                "global_skills_absent": True,
                "previous_thread_absent": True,
                "cache_disabled": True,
                "legacy_override": "ignored",
            },
        }
    )


def _preserved_real_receipts() -> list[Receipt]:
    """Load the 25 preserved real receipts verbatim. Read-only: nothing is rerun."""
    path = PACKAGE / "out" / "receipts" / "real.jsonl"
    return [validate_receipt(json.loads(line)) for line in path.read_text().splitlines() if line]


class AblationHarnessTests(unittest.TestCase):
    def test_instruction_isolation_for_all_arms(self):
        result = instruction_isolation_check()
        self.assertTrue(result["passed"])
        by_arm = {entry["condition"]: entry for entry in result["conditions"]}
        self.assertEqual(by_arm["A"]["effective_paths"], [])
        self.assertEqual([item["path"] for item in by_arm["C"]["effective_paths"]], ["AGENTS.md"])
        self.assertEqual(
            [item["path"] for item in by_arm["D"]["effective_paths"]],
            ["AGENTS.md", "product/pricing/AGENTS.md"],
        )
        self.assertTrue(result["public_artifacts_identical"])
        self.assertTrue(result["public_product_identical_except_AGENTS"])
        self.assertTrue(result["worker_commands_identical_A_to_E"])
        self.assertTrue(result["condition_F_submit_wrapper_added"])
        self.assertEqual(by_arm["E"]["skill_count"], 6)
        self.assertEqual(by_arm["F"]["skill_count"], 6)
        self.assertEqual(by_arm["A"]["skill_byte_count"], 0)
        self.assertEqual(by_arm["D"]["skill_token_count"], 0)
        self.assertGreater(by_arm["E"]["skill_byte_count"], 0)
        self.assertGreater(by_arm["F"]["skill_token_count"], 0)
        self.assertEqual(
            {Path(item["path"]).parent.name for item in by_arm["E"]["available_skills"]},
            {
                "compose-capabilities",
                "decide-share-or-copy",
                "implement-vertical-slice",
                "integrate-parallel-changes",
                "locate-change",
                "replace-capability",
            },
        )

    def test_instruction_treatments_do_not_count_as_product_changes(self):
        with tempfile.TemporaryDirectory(prefix="aeb-treatment-grade-") as temporary:
            root = Path(temporary)
            for condition in CONDITIONS:
                workspace = root / condition
                materialize_condition(workspace, condition)
                refusal = _run_grader(workspace / "product", "T08")
                self.assertTrue(refusal["passed"], f"{condition}: {refusal['reason']}")
                _apply_reference_patch(workspace)
                label_change = _run_grader(workspace / "product", "T09")
                self.assertTrue(label_change["passed"], f"{condition}: {label_change['reason']}")

    def test_nested_instruction_discovery_and_override_behavior(self):
        result = discovery_calibration()
        self.assertTrue(result["passed"])
        self.assertFalse(result["condition_C_has_nested_instruction"])
        self.assertTrue(result["condition_D_has_nested_instruction"])
        self.assertEqual(result["legacy_override_behavior"], "ignored")
        self.assertTrue(result["legacy_override_path_not_loaded"])

    def test_root_instruction_fixture_byte_pin(self):
        fixture = _root_instruction_bytes()
        root = (PACKAGE / "AGENTS.md").read_bytes()
        self.assertTrue(root.startswith(fixture))
        pins = read_json(PACKAGE / "fixtures" / "instructions" / "pins.json")
        self.assertEqual(len(fixture), pins["root_fixture"]["byte_count"])
        self.assertEqual(token_count(fixture), pins["root_fixture"]["token_count"])
        self.assertEqual(hashlib.sha256(fixture).hexdigest(), pins["root_fixture"]["sha256"])
        self.assertEqual(pins["root_fixture"]["fixture_version"], "root-treatment-v1")
        self.assertIsNone(pins["root_fixture"]["adaptation"])

    def test_a_c_d_instruction_pins_and_b_c_length_match(self):
        pins = read_json(PACKAGE / "fixtures" / "instructions" / "pins.json")
        self.assertEqual(
            pins["A"], {"byte_count": 0, "token_count": 0, "sha256": None, "files": []}
        )
        c = _c_instruction_bytes()
        self.assertEqual(len(c), pins["C"]["byte_count"])
        self.assertEqual(token_count(c), pins["C"]["token_count"])
        self.assertEqual(hashlib.sha256(c).hexdigest(), pins["C"]["sha256"])
        b = _matched_generic_bytes(c, token_count(c))
        self.assertEqual(len(b), len(c))
        self.assertEqual(token_count(b), token_count(c))
        self.assertEqual(pins["B"]["byte_count"], len(c))
        self.assertEqual(pins["B"]["token_count"], token_count(c))
        self.assertEqual(hashlib.sha256(b).hexdigest(), pins["B"]["sha256"])
        for capability in CAPABILITIES:
            data = (PRODUCT / capability / "AGENTS.md").read_bytes()
            item = pins["D"]["capabilities"][capability]
            self.assertEqual(len(data), item["byte_count"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), item["sha256"])

    def test_capability_yaml_is_validated_against_generated_schema(self):
        schema = read_json(PACKAGE / "capability.schema.json")
        self.assertEqual(_validate_package_boundaries()["validated"], list(CAPABILITIES))
        for capability in CAPABILITIES:
            path = PRODUCT / capability / "capability.yaml"
            manifest = load_capability(path)
            validate_schema(manifest.model_dump(mode="json"), schema)
        with self.assertRaises(ValidationError) as raised:
            CapabilityManifest.model_validate(
                {
                    "schema_version": 1,
                    "id": "bad",
                    "owner": "bad",
                    "owns": ["bad"],
                    "reads": [],
                    "writes": [],
                    "dependencies": [],
                    "contracts": {},
                    "tests": ["make test"],
                    "effects": [],
                    "unexpected": True,
                }
            )
        self.assertEqual(validation_code(raised.exception), "input.unknown_field")

    def test_grader_self_test_rejects_all_six_mutants_and_accepts_alternatives(self):
        result = grader_self_test()
        self.assertTrue(result["passed"])
        cases = {case["name"]: case for case in result["cases"]}
        self.assertTrue(cases["correct_oracle_all_tickets"]["passed"])
        self.assertTrue(cases["alternative_provider"]["passed"])
        for name in (
            "unchanged_noop",
            "copied_fee_policy",
            "foreign_write",
            "weakened_test",
            "duplicate_effect",
            "discount_mutant",
        ):
            self.assertTrue(cases[name]["passed"], name)

    def test_product_suite_covers_shared_business_invariants(self):
        self.assertEqual(run_product_tests(PRODUCT), 0)

    def test_product_cli_uses_persistent_sqlite_state(self):
        with tempfile.TemporaryDirectory(prefix="aeb-product-db-") as temporary:
            database = Path(temporary) / "rental.sqlite"
            commands = (
                ["init", "--db", str(database)],
                ["seed", "--db", str(database)],
                [
                    "quote",
                    "--db",
                    str(database),
                    "--product-id",
                    "van-1",
                    "--starts-at",
                    "2026-12-14",
                    "--ends-at",
                    "2026-12-15",
                    "--policy-version",
                    "v1",
                ],
            )
            results = [
                subprocess.run(
                    [sys.executable, "-m", "product.cli", *command],
                    cwd=PACKAGE,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                for command in commands
            ]
            self.assertTrue(all(result.returncode == 0 for result in results))
            self.assertEqual(results[-1].stdout.strip(), "Blue van 100.00 v1")
            self.assertGreater(database.stat().st_size, 0)

    def test_example_patch_replays_against_a_fresh_product_copy(self):
        with tempfile.TemporaryDirectory(prefix="aeb-example-replay-") as temporary:
            workspace = Path(temporary)
            shutil.copytree(PRODUCT, workspace / "product")
            patch = PACKAGE / "examples" / "adjacent-bookings" / "patch.diff"
            for options in (["--check"], []):
                result = subprocess.run(
                    ["git", "apply", *options, str(patch)],
                    cwd=workspace,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(run_product_tests(workspace / "product"), 0)

    def test_submit_change_target_records_a_bound_pre_gate(self):
        with tempfile.TemporaryDirectory(prefix="aeb-submit-gate-") as temporary:
            workspace = Path(temporary) / "worker"
            materialize_condition(workspace, "F")
            result = subprocess.run(
                ["make", "submit-change"],
                cwd=workspace,
                text=True,
                capture_output=True,
                check=False,
                env={**os.environ, "PYTHON": sys.executable},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(_valid_submission_gate(workspace))
            gate = json.loads((workspace / "out" / "submission-gate.json").read_text())
            self.assertEqual(validate_submission_gate(gate).exit_code, 0)
            consumer = workspace / "product" / "quotes" / "consumer.py"
            consumer.write_text(consumer.read_text() + "\nLATE_CHANGE = True\n")
            self.assertFalse(_valid_submission_gate(workspace))

    def test_receipt_schema_and_stable_hash(self):
        payload = {
            "schema_version": 1,
            "scripted": True,
            "condition": "D",
            "ticket_id": "T01",
            "repeat": 1,
            "model_revision": None,
            "effort": "deterministic",
            "instruction_paths": [
                {
                    "path": "AGENTS.md",
                    "sha256": "a" * 64,
                    "byte_count": 10,
                    "token_count": 2,
                    "truncated": False,
                }
            ],
            "available_skills": [],
            "start_directory": "/tmp/work/product/booking",
            "wall_time_seconds": None,
            "tokens": {
                "prompt": None,
                "completion": None,
                "reasoning": None,
                "cached": None,
                "total": None,
            },
            "exit_code": 0,
            "gates": {
                "pre_submission": None,
                "behavior": True,
                "regression": True,
                "architecture": True,
            },
            "verdict": "pass",
            "isolation": {
                "home_is_scratch": True,
                "config_is_scratch": True,
                "root_agents_empty": True,
                "global_skills_absent": True,
                "previous_thread_absent": True,
                "cache_disabled": True,
                "legacy_override": "ignored",
            },
        }
        receipt = receipt_from_payload(payload)
        serialized = json.dumps(receipt.model_dump(mode="json"), sort_keys=True)
        self.assertEqual(Receipt.model_validate_json(serialized), receipt)
        self.assertEqual(validate_receipt(json.loads(serialized)), receipt)
        with self.assertRaisesRegex(ValueError, "receipt.hash_mismatch"):
            validate_receipt({**json.loads(serialized), "ticket_id": "tampered"})
        schema = read_json(PACKAGE / "fixtures" / "schemas" / "receipt.schema.json")
        validate_schema(receipt.model_dump(mode="json"), schema)
        with self.assertRaises(ValueError):
            receipt_from_payload({**payload, "unexpected": "no"})
        with self.assertRaisesRegex(ValueError, "input.unknown_field"):
            validate_submission_gate(
                {
                    "schema_version": 1,
                    "check_id": "verify-change",
                    "exit_code": 0,
                    "product_sha256": "a" * 64,
                    "unexpected": "no",
                }
            )

    def test_frozen_ticket_and_baseline_hashes(self):
        result = verify_frozen_artifacts()
        self.assertTrue(result["passed"])
        ticket_bytes = (PACKAGE / "fixtures" / "tickets.json").read_bytes()
        ticket_pin = read_json(PACKAGE / "fixtures" / "tickets.sha256.json")
        self.assertEqual(hashlib.sha256(ticket_bytes).hexdigest(), ticket_pin["sha256"])

    def test_controller_plan_has_paired_six_condition_denominators(self):
        result = subprocess.run(
            [
                sys.executable,
                str(PACKAGE / "tools.py"),
                "swarm-plan",
            ],
            cwd=PACKAGE,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["attempts"], 120)
        self.assertEqual(len(plan["plan"]), 120)

    def test_credential_isolation_probe_is_synthetic(self):
        # The isolation probe is proven with a fully synthetic layout and a fake
        # child. Nothing here touches ~/.codex/auth.json, starts Codex, or runs
        # any model-visible command, so the probe can never be exercised against
        # live credentials — the exact hazard the reviewed head reintroduced by
        # calling the real probe with the transition patched to a no-op.
        with tempfile.TemporaryDirectory() as temporary:
            sandbox = Path(temporary)
            _workspace, state = runner_module._real_layout(sandbox)
            isolated_auth = state / "config" / "auth.json"
            isolated_auth.parent.mkdir(parents=True, exist_ok=True)
            synthetic_secret = b'{"token": "synthetic-not-a-credential"}'
            isolated_auth.write_bytes(synthetic_secret)
            isolated_auth.chmod(0o600)

            # Unrepaired handoff: the transition is a no-op, so the synthetic
            # secret stays readable for the whole turn. The probe must report
            # that as "readable" — otherwise it cannot falsify anything.
            with patch.object(
                runner_module, "_atomically_transition_credential", lambda *a, **k: None
            ):
                unrepaired = runner_module._canary_transition_outcome(
                    isolated_auth, control=False, reader_reads_auth=True
                )
            self.assertEqual(unrepaired, "read")

            # Repaired handoff: the treatment unlinks before the same read.
            repaired = runner_module._canary_transition_outcome(
                isolated_auth, control=False, reader_reads_auth=False
            )
            self.assertEqual(repaired, "absent")
            self.assertFalse(isolated_auth.exists())

            # Repaired negative control: the fixed nonce is what a read sees,
            # never the seeded bytes.
            isolated_auth.write_bytes(synthetic_secret)
            control = runner_module._canary_transition_outcome(
                isolated_auth, control=True, reader_reads_auth=True
            )
            self.assertEqual(control, "read")
            self.assertEqual(isolated_auth.read_bytes(), runner_module.CANARY_NONCE.encode("utf-8"))
            self.assertNotIn(synthetic_secret, isolated_auth.read_bytes())
            # The synthetic layout puts the credential under <sandbox>/state/config.
            self.assertEqual(isolated_auth.parent, state / "config")
            self.assertEqual(isolated_auth, sandbox / "state" / "config" / "auth.json")

    def test_pass_fraction_uses_scored_denominator(self):
        receipts = [_synthetic_receipt("A", "pass") for _ in range(4)]
        receipts.append(_synthetic_receipt("A", "blocked"))
        arm = _compute_real_arm("A", receipts, scheduled_attempts=20)
        self.assertEqual(arm["pass_fraction"], 1.0)
        self.assertEqual(arm["passed"], 4)
        self.assertEqual(arm["attempts_scored"], 4)
        self.assertEqual(arm["scored_coverage"], 0.2)
        self.assertEqual(arm["attempts_scheduled"], 20)

        unscored = _compute_real_arm("B", [_synthetic_receipt("B", "blocked")])
        self.assertIsNone(unscored["pass_fraction"])
        self.assertEqual(unscored["scored_coverage"], 0.0)

    def test_token_fence_reservation(self):
        self.assertTrue(_token_reservation_would_exceed(2_400_000, 2_500_000, 101_944))
        self.assertFalse(_token_reservation_would_exceed(2_300_000, 2_500_000, 101_944))
        self.assertEqual(REAL_TOKEN_RESERVE, 101_945)
        self.assertEqual(2_548_605 - 2_500_000, 48_605)

    def test_token_fence_is_labelled_soft_not_hard(self):
        receipts = _preserved_real_receipts()
        fence = _token_fence_report(receipts, 2_548_605)
        self.assertEqual(fence["cap_enforcement"], "soft")
        self.assertEqual(fence["semantics"], "post_attempt")
        self.assertIs(fence["bounded_overshoot_guaranteed"], False)
        self.assertIs(fence["reserve_is_bound"], False)
        self.assertEqual(fence["overshoot"], 48_605)
        # A mean reservation is not a bound: the observed maximum exceeds it.
        observed = fence["observed_attempt_tokens"]
        self.assertIsNotNone(observed)
        self.assertGreater(observed["max"], fence["reserve_per_attempt"])

        sentence = _token_fence_sentence(
            {"reason": "token_cap", "attempts_invoked": 25, "token_fence": fence}
        )
        self.assertIn("soft budget", sentence)
        self.assertNotIn("hard cap", sentence)
        self.assertNotIn("bounded one-attempt", sentence)
        self.assertIn("no bound on overshoot is guaranteed", sentence)

    def test_canary_control_reads_fixed_nonce_never_live_credential(self):
        # The readable control must serve the fixed non-secret CANARY_NONCE at
        # $CODEX_HOME/auth.json — never the live credential bytes. Drive the
        # transition directly against a temp file holding a live-looking secret
        # and assert the path is atomically replaced with exactly the nonce.
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "auth.json"
            secret = b'{"token": "synthetic-not-a-credential"}'
            path.write_bytes(secret)
            runner_module._atomically_transition_credential(
                path, runner_module.CANARY_NONCE.encode("utf-8")
            )
            self.assertEqual(path.read_bytes(), runner_module.CANARY_NONCE.encode("utf-8"))
            self.assertNotIn(secret, path.read_bytes())
            # No staging debris left beside the file after an atomic replace.
            self.assertEqual(sorted(p.name for p in Path(temporary).iterdir()), ["auth.json"])

        # The treatment unlinks: the path must be absent afterwards.
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "auth.json"
            path.write_bytes(secret)
            runner_module._atomically_transition_credential(path, None)
            self.assertFalse(path.exists())

    def test_failed_closed_when_no_startup_event_arrives(self):
        # A child that emits an unrelated first line and then exits (no
        # thread.started / turn.started) must fail closed: no credential
        # transition, no attempt result. This is the pre-model-event gate that
        # the reviewed head was missing.
        class _FakeStream:
            def __init__(self, payload: bytes):
                self._fd, writer = os.pipe()
                os.write(writer, payload)
                os.close(writer)

            def fileno(self):
                return self._fd

        class _FakeProcess:
            def __init__(self):
                self.stdout = _FakeStream(b'{"type": "noise", "not": "a-startup-event"}\n')
                self.stderr = None
                self.args = ["codex", "exec"]
                self.returncode = 0
                self.pid = 999999
                self.killed = False

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                self.killed = True
                self.returncode = -9

        fake = _FakeProcess()
        with tempfile.TemporaryDirectory() as temporary:
            isolated_auth = Path(temporary) / "auth.json"
            isolated_auth.write_bytes(b"synthetic-not-a-credential")
            with (
                patch.object(runner_module, "_spawn_attempt", return_value=fake),
                self.assertRaises(runner_module.CredentialTransitionError),
            ):
                runner_module._run_isolated_attempt(
                    ["codex", "exec"],
                    "prompt",
                    {},
                    isolated_auth,
                    timeout_seconds=2,
                )
            # No transition ran: the credential file is untouched by the gate,
            # and the finally-block cleanup still removed it.
            self.assertFalse(isolated_auth.exists())

    def test_silent_child_without_eof_hits_deadline_and_kills(self):
        # Finding 2 regression: a child that emits a *valid* startup event and
        # then goes silent without ever closing its pipes must reach the
        # post-startup drain and time out there — not fail closed on the startup
        # gate. The pipe keeps its write end open, so no EOF ever arrives.
        class _StartupThenSilentStream:
            def __init__(self):
                self._fd, self._writer = os.pipe()  # write end kept open: no EOF
                os.write(self._writer, b'{"type": "thread.started", "id": "t0"}\n')

            def fileno(self):
                return self._fd

        class _StartupThenSilentProcess:
            def __init__(self):
                self.stdout = _StartupThenSilentStream()
                self.stderr = None
                self.args = ["codex", "exec"]
                self.returncode = None
                self.pid = 999998
                self.killed = False
                self.reaped = False

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.reaped = True
                self.returncode = -9
                return self.returncode

            def kill(self):
                self.killed = True

        fake = _StartupThenSilentProcess()
        try:
            with tempfile.TemporaryDirectory() as temporary:
                isolated_auth = Path(temporary) / "auth.json"
                # Synthetic stand-in for a seeded credential: the test asserts
                # only that the harness's own copy is cleaned up.
                isolated_auth.write_bytes(b"synthetic-not-a-credential")
                deadline_seconds = 1
                transitions: list[bytes | None] = []
                real_transition = runner_module._atomically_transition_credential

                def _record_transition(path, replacement):
                    transitions.append(replacement)
                    return real_transition(path, replacement)

                with (
                    patch.object(runner_module, "_spawn_attempt", return_value=fake),
                    patch.object(
                        runner_module, "_atomically_transition_credential", _record_transition
                    ),
                ):
                    started = time.monotonic()
                    with self.assertRaises(subprocess.TimeoutExpired):
                        runner_module._run_isolated_attempt(
                            ["codex", "exec"],
                            "prompt",
                            {},
                            isolated_auth,
                            timeout_seconds=deadline_seconds,
                        )
                    elapsed = time.monotonic() - started

                # The startup event was accepted, so the credential transition
                # ran: this child reached the post-startup drain, not the gate.
                self.assertEqual(transitions, [None])
                # Bounded by the deadline (plus a generous margin), never
                # unbounded, and no extra drain window was added on top.
                self.assertLess(elapsed, deadline_seconds + 1.0)
                # Immediate kill/reap once the deadline expires.
                self.assertTrue(fake.killed, "child must be killed at the deadline")
                self.assertTrue(fake.reaped, "child must be reaped")
                self.assertFalse(isolated_auth.exists(), "credential must be cleaned up")
        finally:
            os.close(fake.stdout._writer)

    def test_bounded_reads_preserve_unread_bytes(self):
        # Finding 3 regression: max_lines=1 must bound how many lines a call
        # returns, not how many bytes it consumes. Two JSON events arriving in
        # one os.read chunk must both be delivered across successive reads.
        class _ChunkStream:
            def __init__(self, payload: bytes):
                self._fd, writer = os.pipe()
                os.write(writer, payload)
                os.close(writer)  # EOF after the single chunk

            def fileno(self):
                return self._fd

        payload = b'{"type": "thread.started"}\n{"type": "turn.completed"}\n'
        stream = _ChunkStream(payload)
        try:
            reader = runner_module._BoundedReader(stream)
            deadline = time.monotonic() + 5.0
            first, first_interrupted = reader.read(deadline, max_lines=1)
            second, second_interrupted = reader.read(deadline, max_lines=1)
        finally:
            os.close(stream._fd)
        self.assertEqual(first, ['{"type": "thread.started"}'])
        self.assertFalse(first_interrupted)
        # The second event was not discarded with the consumed chunk.
        self.assertEqual(second, ['{"type": "turn.completed"}'])
        self.assertFalse(second_interrupted)


if __name__ == "__main__":
    unittest.main()
