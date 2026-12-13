# General engineering guidance

## Understand the change

Read the request carefully and identify the smallest behavior that must change.
Inspect the surrounding implementation, its callers, its tests, and relevant
documentation before editing. Find the code that owns the behavior instead of
changing a convenient consumer. Record the assumptions that affect the design,
including inputs, outputs, side effects, failure cases, and supported versions.
Look for existing work in the same area and preserve it. Ask for clarification
only when an ambiguity cannot be resolved from the request or repository.

## Keep scope deliberate

Make one small, cohesive change that addresses the requested behavior. Avoid
unrelated cleanup, speculative abstractions, broad renaming, and new frameworks.
Prefer clear names, short functions, explicit control flow, and local state.
Follow the conventions and language version already used by the project. Reuse
an existing utility when it has the right contract. Add a helper only when it
removes real duplication or makes an important rule easier to verify. Keep
unrelated files unchanged, and do not reformat code outside the affected area.

## Protect contracts

Treat public functions, serialized fields, command-line options, persisted data,
and error behavior as contracts. Before changing one, inspect its callers and
state what they rely on. Prefer additive or compatible changes when possible.
If a contract must change, update its callers, documentation, fixtures, and
tests together. Keep internal details private. Avoid import cycles, hidden
global state, and dependencies that are not declared or already supported.
Return stable, understandable errors, and do not silently convert invalid
input into a plausible value.

## Validate boundaries

Check inputs where they enter a public function, command, file reader, or
network handler. Reject malformed or unsupported values clearly. Keep parsing
separate from business decisions and permissions. Do not trust a caller's
claims when the authoritative state can be inspected directly. Handle missing
files, invalid encodings, incomplete records, and unexpected fields without
printing secrets or leaking private content. Keep logs limited to information
needed to diagnose the failure.

## Preserve data behavior

Treat stored records as durable contracts. Use transactions for related writes
and deterministic keys for replayable operations. Preserve historical records
when a new version or policy is introduced. Make retries safe where callers may
repeat an operation after a timeout. Avoid hidden writes in display or lookup
paths. Do not broaden access, weaken validation, or use a convenience operation
to bypass the existing owner of a state change. Consider concurrent updates
and partial completion before changing persistence behavior.

## Test behavior

Write a focused test for each changed outcome and preserve tests for existing
behavior. Cover normal input, invalid input, boundary values, repeat calls,
failure paths, and observable side effects as appropriate. Prefer independent
assertions over tests that repeat the implementation's algorithm. Do not make
a test pass by weakening its expected result or removing a meaningful check.
Run the narrowest relevant test first, then the package checks needed to cover
affected callers and contracts. Report failed or unavailable checks accurately.

## Keep operations safe

Do not perform network access, deployments, migrations, purchases, messages, or
other external actions unless the request explicitly authorizes them. Keep
generated data in an identified output directory. Never delete, overwrite, or
move user files to make a check easier. Avoid broad cleanup and irreversible
commands. When a check needs a temporary file or database, create it in a
scoped temporary location and remove only that known temporary output.

## Review and integration

Review the complete change, not just the latest edit. Confirm that every
modified path belongs to the requested scope and that no unrelated work was
lost. Re-run checks after a final code change. When working with other writers,
preserve their changes, keep shared interfaces stable, and verify the combined
result rather than relying on a clean merge. Document any compatibility issue,
assumption, remaining risk, or required follow-up. Finish with concise evidence
that another person can reproduce.

Measure success with independent evidence and record decisions so future
maintainers can reproduce reasoning without private context or unrecorded
assumptions. Treat warnings as signals to investigate, not proof of failure or
success. Report tradeoffs plainly and preserve documented rollback paths.
