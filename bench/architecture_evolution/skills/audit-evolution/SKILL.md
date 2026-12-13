# audit-evolution

**Privilege level:** controller/evaluator only; not worker-visible.

## Trigger

Sealed receipts are ready for analysis.

## Inputs

`input.schema.json` is the input contract.
Required fields: manifest, receipts, exclusions.

## Procedure

Recalculate completeness and denominators, pair trajectories, mark missing costs and publish uncertainty.

## Output contract

Reproducible report with counterexamples.

## Refusal cases

Do not treat missing pairs or zero-success cost as wins or finite costs.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
