# Architecture Evolution Benchmark · protocol 0.1

This directory is an **offline instrumentation scaffold** for the architecture
evolution study. Its outputs are deterministic fixtures, gate results and receipts;
they do not measure the research question and cannot establish a winning arm.
`protocol/` is the frozen machine-readable plan, and
`tooling/protocol.py` implements `protocol.validate`.

## Repository vocabulary

| Commission term | Agent Evolution Gym term | Scaffold mapping |
| --- | --- | --- |
| arm | `packages/<name>` | A–E architecture variants and treatment checks. |
| ticket | `TaskInstance` / `TaskGenerator` | Behavior-only item in the 100-task change stream. |
| trajectory | one repository evolution run | Independent unit; tickets are repeated observations. |
| worker | runtime/solver participant | Deterministic scripted worker only. |
| grader | external verifier | Protected evaluator that checks state and declared gates. |
| capability | domain capability / MCP workflow | Synthetic rental-service ownership boundary. |
| snapshot | package/world snapshot | Digest of the state supplied to one attempt. |
| receipt | trajectory/event record | Hash-chained JSONL record with offline cost marked unpriced. |

The longer mapping and the boundary with the existing Gym live in
[`docs/protocol/README.md`](../../docs/protocol/README.md).

## Arms and treatment checks

| Arm | Required structure | Treatment check |
| --- | --- | --- |
| A | Global controller, service and persistence layers | Cross-layer feature path, direct downward calls |
| B | Global use cases, domain ports and adapters | Core has no adapter import |
| C | Capability packages with colocated handlers, storage and tests | Public interfaces documented, no slice gate |
| D | Same initial source as C | CI rejects private cross-imports, cycles and foreign writes |
| E | D plus standalone app entry points, owned stores and executable consumer contracts | Start and replace in isolation, no inter-app database writes |

Every arm uses the same public acceptance surface and one host with local calls.
E's declared consistency strategy is owned local stores with a transactional
outbox and replay-safe consumer contracts. D+contracts and D+standalone probes
are required before attributing E's bundled changes. Parity is checked across
five fixtures before a trajectory runs.

## Estimand and analysis plan

The estimand is the total effect of assignment to a starting architecture plus
its rules under a common change policy. One trajectory is the unit of
independence; one ticket is an observation. The primary contrast is C−A in mean
accepted fraction over positions 81–100, with 20 scheduled tickets per
trajectory and a predeclared 5 percentage point smallest useful gain. The full
interval is reported even when inconclusive.

Secondary contrasts are B−A (inversion), D−C (enforcement), and E−D (bundled
autonomy), plus early versus late acceptance and area under the acceptance
curve. Cost, search locality, parallel interference, regression and replacement
remain separate outcomes. Analysis aggregates within trajectory first, computes
paired differences, and bootstraps independent paired trajectories 10,000 times
for 95% intervals. It computes no independent-ticket p-values. Zero-accept
strata are separate, and cost per success is explicitly undefined when a
trajectory has no accepted change. Unpriced offline costs are never imputed.

The frozen stream contains ten blocks of ten tasks: four local features, two bug
repairs, one cross-cutting invariant, one migration, one integration change and
one performance/dependency task per block. It includes the three commissioned
examples: adjacent reservations, capped late-return fees and idempotent legacy
refund migration. Every task has a reference-patch record and a plausible mutant
record. `seeds.json` freezes and hashes the worker, ordering, fixture, bootstrap
and mutant streams.

## Reference product and tools

The small SQLite reference fixture uses a deterministic UTC clock, Decimal input
converted to integer minor units, stable JSON adapters, and catalog, reservation,
pricing, handover, return, refund and audit capability names. The four fixture
families are ordinary, boundary, conflicting and historical. The grader checks
non-overlapping confirmed bookings, refund bounds, one ledger effect per
idempotency key and stable replay results. This is a compact test fixture, not a
production rental application.

`tooling/schemas.py` and `tooling/dispatcher.py` define the 13-operation,
versioned JSON interface, strict Pydantic boundaries, server-side identity and
handle checks, idempotency and privilege enforcement. Use
`python -m bench.architecture_evolution.cli tool` for one JSON request on stdin
and one response on stdout; the local CLI's server identity comes from its
`AEB_TOOL_ROLE` environment configuration, never the request payload.

Nine portable skill packages live under `skills/`. Six worker skills are marked
for all arms or none; three controller/evaluator skills are not worker-visible.
Each includes `SKILL.md`, an input schema, a minimal example and a fixture case
consumed by `tests/bench/test_skills.py`.

## Running and limits

```bash
python -m bench.architecture_evolution.cli --help
python -m bench.architecture_evolution.cli protocol.validate
make verify
```

`make verify` runs lint, type checks, the pre-existing suite, the bench suite,
six rejection demonstrations, the Arm C positive control, same-seed
reproducibility and a socket-blocking egress check. It writes
`.verify/summary.json` last; the tree hash excludes `.verify/`, `__pycache__` and
`.pyc` files.

No live model or paid inference is enabled. No confirmatory trajectories,
independent arm rebuilds, reviewer panel, price ledger, replacement study, or
parallel-work study runs here. The scaffold's deterministic worker, single-host
fixtures and compact product implementation prove only that the apparatus and
offline gates execute; they provide no estimate of the research effect.
