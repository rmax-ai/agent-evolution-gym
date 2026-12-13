# Limitations

The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` in every scripted receipt. It validates harness behavior only and is excluded from the results table.

The real Codex phase status is `partial`. It invoked 25 CLI process(es) and produced 25 scored attempt(s). Blocker: `token_cap`.
Unmeasured metrics remain undefined. Keep the queue card open until the real paired phase completes.

The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. The task forbids `git commit` and writes to the worktree `.git`; this is the minimum adjustment that preserves an immutable baseline without touching Git metadata.
