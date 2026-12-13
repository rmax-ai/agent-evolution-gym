# run-trajectory

**Privilege level:** controller/evaluator only; not worker-visible.

## Trigger

A signed offline trajectory plan is ready.

## Inputs

`input.schema.json` is the input contract.
Required fields: plan, pinned_revisions, ticket_ids, budget, seed.

## Procedure

Validate parity, snapshot, run a fresh worker, seal, grade, resolve state and append a receipt.

## Output contract

Terminal trajectory status and hash-chained receipt.

## Refusal cases

Deny worker access to future tickets or hidden results.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
