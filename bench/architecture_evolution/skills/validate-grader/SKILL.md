# validate-grader

**Privilege level:** controller/evaluator only; not worker-visible.

## Trigger

A grader, oracle or active requirement ledger changes.

## Inputs

`input.schema.json` is the input contract.
Required fields: requirements, active_versions, reference_implementations, seeded_mutants.

## Procedure

Require references to pass, seeded faults to fail for expected reasons and harmless refactors to pass.

## Output contract

Coverage matrix and quarantine list.

## Refusal cases

Reject implementation-specific assertions, false positives and timing noise.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
