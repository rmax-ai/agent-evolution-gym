# replace-capability

**Privilege level:** worker-visible to all arms or none.

## Trigger

A capability implementation is replaced.

## Inputs

`input.schema.json` is the input contract.
Required fields: contract, allowed_paths, historical_fixtures, migration, rollback_constraints.

## Procedure

Build behind a switch, replay with fake effects, compare normalized state and events, rehearse cutover and restore.

## Output contract

Mismatch report, consumer diff, migration and rollback evidence.

## Refusal cases

Stop if an irreversible migration has no safe recovery plan.

## Minimal example and fixture test

Use `example.json` for the minimum input shape. `fixtures/case.json` is the executable case consumed by `tests/bench/test_skills.py`.
