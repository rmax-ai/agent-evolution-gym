# locate-change

**Privilege level:** worker-visible to all arms or none.

## Trigger

A new behavior ticket arrives.

## Inputs

`input.schema.json` is the input contract.
Required fields: ticket, revision, capability_catalog, budget.

## Procedure

Read public surface, closest tests and state owners before internal files. Expand only on documented dependencies.

## Output contract

Relevant capabilities, expected read/write set, affected consumers, invariants and missing evidence.

## Refusal cases

Refuse to treat a suggested file list as exhaustive or to propose global edits without evidence.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
