# Limitations

The offline pipeline uses deterministic scripted workers and is labelled `scripted: true` in every scripted receipt. It validates harness behavior only and is excluded from the results table.

The real Codex phase status is `partial`. It invoked 25 CLI process(es) and produced 25 scored attempt(s). Blocker: `token_cap`.
Stopped on token_cap after 25 attempts; consumed 2,548,605 against a hard cap of 2,500,000; the attempt-boundary fence permitted a bounded one-attempt overshoot of 48,605 tokens (1.94%).
Credential isolation probe passed: `True`; the probe used an empty synthetic auth file and did not read or record credential content.
Unmeasured metrics remain undefined. Keep the queue card open until the real paired phase completes.

The baseline is a content-addressed SHA-256 tree snapshot rather than a Git commit. The task forbids `git commit` and writes to the worktree `.git`; this is the minimum adjustment that preserves an immutable baseline without touching Git metadata.
