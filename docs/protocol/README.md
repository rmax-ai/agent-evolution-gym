# Architecture Evolution Benchmark protocol map

This document maps commission terms to the existing Agent Evolution Gym. The
benchmark under `bench/architecture_evolution/` is an offline instrumentation
scaffold; it does not change `src/agentgym/` or make claims about an architecture
winning.

| Commission term | Agent Evolution Gym term | How this scaffold uses it |
| --- | --- | --- |
| arm | `packages/<name>` | A–E are benchmark variants with a declared architecture and treatment check. |
| ticket | `TaskInstance` / `TaskGenerator` | A frozen behavior-only task in the change stream. |
| trajectory | one repository evolution run | The independent unit; tickets are repeated observations. |
| worker | runtime/solver participant | Here, only the deterministic scripted worker is enabled. |
| grader | external verifier | Reads state and fixtures; it never accepts worker self-report as proof. |
| capability | domain capability / MCP workflow | A rental-service ownership boundary in the synthetic product. |
| snapshot | world/package snapshot | A digest of the code and state handles used for one attempt. |
| receipt | trajectory/event record | A hash-chained JSONL record with explicit unpriced offline cost. |

## Limits

Protocol artifacts, fixtures, deterministic rejection demonstrations, and the
local harness are present for repeatable offline verification. There are no live
models, paid calls, network services, distributed arms, confirmatory trajectories,
or causal estimates in this scaffold. The application is a compact reference
fixture, not a production rental service. See the protocol files and the final
verification summary for the executed checks.
