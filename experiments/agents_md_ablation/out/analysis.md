# Analysis

Real-phase status: `partial`. - D-C: paired success-rate difference 0.000, with 0 left-only and 0 right-only discordances; interval unavailable until all ten ticket blocks are complete.
- B-A: paired success-rate difference 0.000, with 0 left-only and 0 right-only discordances; interval unavailable until all ten ticket blocks are complete.
- C-B: paired success-rate difference 0.000, with 0 left-only and 0 right-only discordances; interval unavailable until all ten ticket blocks are complete.
- E-D: paired success-rate difference 0.000, with 0 left-only and 0 right-only discordances; interval unavailable until all ten ticket blocks are complete.
- F-E: paired success-rate difference -1.000, with 4 left-only and 0 right-only discordances; interval unavailable until all ten ticket blocks are complete.

D-C remains undetermined at this partial coverage.

Stopped on token_cap after 25 attempts; consumed 2,548,605 against a hard cap of 2,500,000; the attempt-boundary fence permitted a bounded one-attempt overshoot of 48,605 tokens (1.94%).

Credential isolation probe passed: `True`.

## What each contrast isolates

- **D-C, primary:** hierarchical capability-local instructions versus the same root treatment with every capability rule appended at the root. Interpret this as a layout-and-applicability contrast, not a pure wording contrast.
- **B-A:** length-matched generic guidance versus no project-specific instructions.
- **C-B:** specific capability guidance versus generic guidance at matched byte and whitespace-token counts. `out/instruction_counts.json` records the match.
- **E-D:** six available procedural skills added to the hierarchical instructions. Receipts list their hashes and counts as available skills, not as proof that a skill was invoked.
- **F-E:** the visible `make submit-change` wrapper added to the same skills and instructions. A valid pre-gate marker must match the final product tree.

## Guardrails and costs

Final behavior, regression, and architecture gates are independent of worker reports. The F pre-gate records whether the public check ran on the final product tree; an escaped failure is a candidate that passed that pre-gate but failed a final gate. Instruction and skill bytes/tokens are reported per attempt so quality changes can be weighed against documentation overhead. Prompt, completion, reasoning, cached tokens, and wall time are reported when Codex exposes them. Costs are not priced.

## Interpretation limits

The study has ten fixed ticket blocks and two repeats per arm. Confidence intervals resample ticket blocks, not individual turns. A single rental product and model revision cannot establish a general winner. Avoid ranking one instruction layout globally; report task slices, discordances, and uncertainty. Integration conflict rates, retained-change cost, abstraction growth, replacement without consumer edits, and justified replans remain unmeasured. Keep the queue card open until the capped real phase and required integration observations are complete.
