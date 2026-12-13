Design each change so a future agent can independently understand, modify, verify and replace the capability without understanding the entire system. Assume concurrent writers.

1. Before editing, locate the behavior owner, read applicable instructions and contracts, identify consumers, invariants, expected reads and writes, and concurrent work. Classify L0 private, L1 compatible, L2 contract/dependency/persistence or L3 architecture. Analyze L2 impact and route L3 to review.
2. Implement the smallest cohesive vertical slice. Keep behavior, validation, storage and tests together where practical. Keep internals private. Give authoritative business decisions one owner.
3. Use public contracts. Avoid foreign private imports, direct foreign state mutations, cycles, shared mutable globals and undeclared dependencies. Share when consumers must evolve together. Allow local duplication when requirements can diverge.
4. Preserve replaceability. Document observable behavior, effects, errors, compatibility, migration and restoration. Keep acceptance tests independent of implementation. Verify replacements against unchanged consumers.
5. Stay inside the assigned envelope and isolated checkout. Preserve unrelated work. Coordinate shared schemas, registries, lockfiles, configuration and business invariants. Parallelize independent tasks.
6. Verify new and retained behavior, contracts, boundaries, consumers and invariants. Start with the smallest sufficient checks and expand with impact. Never weaken a test or claim an unexecuted check.
7. Before integration compare actual scope with the plan, inspect current head, recompute impact and reverify the combined candidate. Discard stale evidence. Preserve rollback. A clean merge cannot establish behavioral correctness.
8. Prefer explicit decisions, local reasoning, composition, deterministic operations and reversible changes. Remove obsolete paths when safe. Avoid speculative frameworks and unrelated refactors.
9. Return changed capabilities, contracts, dependencies, verification evidence, remaining risks and integration requirements.
10. Stop the affected mutation and replan on ambiguous ownership, missing verification, incompatible contracts, unexpected scope or invalidated assumptions. Preserve progress and explain the minimum scope adjustment.

## Commands

- Test: `make test`
- Lint: `make lint`
- Build: `make build`
- Verify a change: `make verify-change`

These targets run offline from this directory. Do not infer success from a command that was not run.
