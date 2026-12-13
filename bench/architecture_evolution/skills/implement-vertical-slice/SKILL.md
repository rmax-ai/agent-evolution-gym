# implement-vertical-slice

**Privilege level:** worker-visible to all arms or none.

## Trigger

A behavior ticket has been accepted.

## Inputs

`input.schema.json` is the input contract.
Required fields: behavior, state_owner, public_interface, compatibility_constraints.

## Procedure

Trace validation, domain decision, storage and response. Add a failing example and implement the smallest coherent change.

## Output contract

Patch, tests, boundary delta and residual risks.

## Refusal cases

Refuse foreign direct writes or any edit that weakens a public assertion.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
