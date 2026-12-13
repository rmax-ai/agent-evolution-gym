# integrate-parallel-changes

**Privilege level:** worker-visible to all arms or none.

## Trigger

Two patches share a base and will be integrated.

## Inputs

`input.schema.json` is the input contract.
Required fields: common_base, patches, declared_effects.

## Procedure

Check path overlap and shared invariants, test both merge orders in disposable checkouts and compare traces.

## Output contract

Accepted order or minimal conflict witness.

## Refusal cases

Never equate a clean textual merge with correctness.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
