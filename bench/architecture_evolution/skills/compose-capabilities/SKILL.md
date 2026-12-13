# compose-capabilities

**Privilege level:** worker-visible to all arms or none.

## Trigger

A workflow composes provider and consumer capabilities.

## Inputs

`input.schema.json` is the input contract.
Required fields: provider_manifest, consumer_manifest, fault_schedule.

## Procedure

Check units, ordering, retries, nullability, errors, idempotency, deadlines and compensation ownership.

## Output contract

Composition graph and consumer tests.

## Refusal cases

Stop when effect or compensation ownership is ambiguous.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
