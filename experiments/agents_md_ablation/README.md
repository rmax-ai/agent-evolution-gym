# AGENTS.md layout ablation

This directory contains an offline, scripted harness for a six-condition
instruction experiment on a small, runnable rental product. Scripted attempts
validate isolation, instruction discovery, and grading controls only. They are
not real-agent evidence and are never included in the results table.

## Commands

Run from the repository root:

```sh
make -C experiments/agents_md_ablation architecture-check
make -C experiments/agents_md_ablation swarm-plan
make -C experiments/agents_md_ablation verify-change
make -C experiments/agents_md_ablation demo
make -C experiments/agents_md_ablation freeze
make -C experiments/agents_md_ablation reproduce
make -C experiments/agents_md_ablation verify
```

The first three commands are also the public worker entry points. They run
offline and return a nonzero status when their checks fail. `verify` includes
the scripted pipeline and grader controls. `make ... real` is separate and is
never part of `verify`.

The product has six owners under `product/`: catalog, calendar, pricing,
booking, billing, and quotes. Product state uses SQLite; tests create fresh
in-memory databases. `capability.yaml` files are JSON documents, which are
valid YAML, so the public architecture check can validate them without an
external parser.

`make demo` creates a real SQLite file at `out/rental.sqlite`, seeds a product
and pricing version, then displays a quote. Remove or keep that generated
database according to the local experiment policy.

The frozen ticket fixture contains ten behavior-only prompts, including two
adversarial cases. The scripted schedule uses six conditions, ten tickets, and
two repeats. Every scripted receipt includes `scripted: true`.

## Baseline pin

No commit is made in the host worktree. The product baseline is pinned by a
deterministic SHA-256 file-tree digest in `fixtures/baseline.json`; its file
manifest makes the snapshot independently verifiable.
