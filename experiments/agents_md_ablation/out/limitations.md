# Limitations

The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` in every scripted receipt. It validates harness behavior only and is excluded from the results table.

The real Codex phase status is `partial`. It invoked 25 CLI process(es) and produced 25 scored attempt(s). Blocker: `token_cap`.
Stopped on token_cap after 25 attempts; consumed 2,548,605 against a soft budget of 2,500,000. The budget is checked before each attempt starts and after each attempt ends, so it cannot prevent the attempt already in flight from crossing: the observed overshoot was 48,605 tokens (1.94%), and no bound on overshoot is guaranteed. Observed per-attempt cost ranged 53,761-155,774 tokens (1.53x the 101,945 mean used as the reservation).
Credential isolation probe passed: `True`. The probe runs a non-secret canary read attempt under the same `codex exec --sandbox workspace-write` argv at the actual `$CODEX_HOME/auth.json`: the treatment withdraws the credential before any tool command and the read fails, while a negative control leaves it in place and the same read succeeds. Only canary outcomes and byte counts are recorded; credential content is never read or recorded. This is a boundary measurement for the harness, not a guarantee about every path a model may attempt.
Unmeasured metrics remain undefined. Keep the queue card open until the real paired phase completes.

The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. The task forbids `git commit` and writes to the worktree `.git`; this is the minimum adjustment that preserves an immutable baseline without touching Git metadata.
