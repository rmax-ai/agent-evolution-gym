# decide-share-or-copy

**Privilege level:** worker-visible to all arms or none.

## Trigger

Two capabilities may share an implementation.

## Inputs

`input.schema.json` is the input contract.
Required fields: implementations, history, invariant_owner.

## Procedure

Compare reasons to change, synchronization needs and divergence cost; record reversible alternatives.

## Output contract

Share/copy decision, rationale, extraction path and review trigger.

## Refusal cases

Never duplicate credential handling or authoritative ledger rules for locality.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
