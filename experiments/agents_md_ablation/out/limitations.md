# Limitations

The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` in every scripted receipt. It validates harness behavior only and is excluded from the results table.

The real Codex phase is not measured. All six arms have 20 scheduled attempts and zero scored attempts; real success rates, paired contrasts, token use, wall time, integration metrics, and uncertainty are undefined. Keep the queue card open until real receipts exist.

The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. The task forbids `git commit` and writes to the worktree `.git`; this is the minimum adjustment that preserves an immutable baseline without touching Git metadata.
