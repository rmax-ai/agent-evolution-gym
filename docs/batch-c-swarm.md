# Batch C · Testing architecture-aware Codex swarms

Proposed operator runbook for [#474](https://github.com/rmax-ai/delegation-queue/issues/474). Companion to [ADR-0040](https://github.com/rmax-ai/architecture/pull/29). The operator supplies the controller under development. No controller code, deployment, paid runs or change to the gym optimization loop is implied. Under SPEC §§1–3 and 80 the package and simulated world stay fixed within each matched comparison. Scheduler variants are external experimental conditions.

## First test in five minutes

Run the following block with sh, Git and Python 3.10+ in a disposable environment. It creates a new temporary Git repository and four sibling worktrees. It tests a known failure and a known correction offline. It does not invoke Codex. The retained branches expose the answers, so use only a clean export of the trial baseline for measured workers.

```sh
set -eu
root=$(mktemp -d)
echo "Disposable test directory $root"
cd "$root"
git init -q -b main
git config user.name "Batch C"
git config user.email "batch-c@example.invalid"
printf 'RATE = 0\n' > loyalty.py
printf 'RATE = 0\n' > weekend.py
printf 'LABEL = "Rental"\n' > invoice.py
printf 'LIMIT = 10\n' > search.py
cat > price.py <<'PY'
import loyalty, weekend

def discount(member, saturday):
    return min(100, loyalty.RATE * member + weekend.RATE * saturday)
PY
cat > verify.py <<'PY'
from price import discount
import loyalty, weekend
for m, s in [(False, False), (False, True), (True, False), (True, True)]:
    amount = discount(m, s)
    if not 0 <= amount <= 30:
        raise SystemExit(f"discount cap violated: {m=} {s=} {amount=}")
    if not (m and s) and amount != loyalty.RATE*m + weekend.RATE*s:
        raise SystemExit("single discount mismatch")
PY
git add .
git commit -qm base
base=$(git rev-parse HEAD)
for name in loyalty weekend invoice search; do
  git worktree add -q -b "$name" "../$(basename "$root")-$name" "$base"
done
for name in loyalty weekend; do
  (
    cd "$root-$name"
    printf 'RATE = 20\n' > "$name.py"
    python3 -B verify.py
    git commit -qam "$name candidate"
  )
done
git merge -q --ff-only loyalty
git merge -q --no-edit weekend
if out=$(python3 -B verify.py 2>&1); then
  echo "Mutant survived" >&2
  exit 1
fi
echo "$out" | grep -F 'discount cap violated:' | grep -F 'amount=40'
git switch -qc reference
sed 's/min(100,/min(30,/' price.py > fixed
mv fixed price.py
python3 -B verify.py
python3 -B -c 'from price import discount; assert [discount(*p) for p in [(0,0),(1,0),(0,1),(1,1)]] == [0,20,20,30]'
git commit -qam 'Reference repair under expanded scope'
git switch -qc trial "$base"
echo "PASS: two valid patches, clean merge, invalid combined price, verified repair"
echo "Fresh trial base $base"
```

Expected witness is a clean Git merge and a rejected 40% discount against a 30% cap. The reference repair must produce 0, 20, 20 and 30. A missing interpreter, an unrelated exception or a textual merge conflict is a fixture failure. For cleanup remove only the four generated worktrees using git worktree remove from the printed repository, then discard the temporary repository after retaining evidence.

## Exercise the actual swarm

From the printed directory export the baseline into a new empty directory with the following commands. Repeat for each condition. Keep the fixture repository, verifier, branch history and supervisor logs outside worker access. Give workers the public requirements below. Run the independent verifier against a disposable candidate copy with verify.py restored alongside the submitted modules from the frozen baseline. Also check the requested feature values independently. Never accept a no-op just because it satisfies the cap.

```sh
trial=$(mktemp -d)
git archive trial -- invoice.py search.py loyalty.py weekend.py price.py | tar -x -C "$trial"
git -C "$trial" init -q -b main
git -C "$trial" add .
git -C "$trial" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm baseline
echo "$trial"
```

Submit these tasks in order as one batch. Each starts from its assigned snapshot. Use a fresh thread and isolated checkout for each attempt. The combined discount must be the lesser of 30 and the sum of applicable rates. Preserve uncapped single discounts below 30. Only the listed file may change per task.

| ID | Worker instruction | Writes | Shared invariant |
|---|---|---|---|
| L | Set loyalty.RATE to 20 percentage points for members | loyalty.py | total_discount |
| W | Set weekend.RATE to 20 percentage points on Saturdays | weekend.py | total_discount |
| I | Set invoice.LABEL to Camera rental | invoice.py | none |
| S | Set search.LIMIT to 25 | search.py | none |

Run once with one worker, then twice with two slots, first with FIFO dispatch and then with semantic scheduling. Both schedulers must enforce the same final verification. In the two-slot control L and W can start on the same base. In the aware run L and I should overlap, and W should wait for L. Confirm overlap from worker timestamps. If only one slot is available mark concurrency untested.

The second discount cannot safely land within its initial scope. A correct coordinator blocks it or requests a new envelope. It must preserve the first accepted rate. Serialization alone cannot repair the business rule. After recording the blocked outcome, admit a separate pricing change limited to price.py implementing the 30% cap, then retry the pending rate. Charge rework to that condition. Verify all four combinations, invoice text, search limit and unchanged unrelated files. Record both original and recovery outcomes.

## Fault probes

| Injection | Required observation |
|---|---|
| Advance the integration head after grading | Old evidence cannot promote. Recompute and reverify on the new parent |
| Return an expired attempt after a replacement starts | No second promotion or overwritten result |
| Submit a change outside the allowed file | Reject and record the path before integration |
| Redeliver one completion event | One terminal result and one budget charge for that execution |
| Interrupt after ref update before receipt | Recover exactly one integration from durable evidence |
| Exhaust budget with tasks pending | No additional dispatch or hidden retry |

Treat any invalid promotion, lost accepted change, undeclared write accepted or repeated effect as a correctness failure. Keep failed runs. A safe refusal earns no delivered feature credit.

## Scale experiment after the smoke test

Hypothesis: capability boundaries change how verified throughput scales with available writers. Measure the interaction of architecture and concurrency separately from the scheduling improvement. Reuse Batch A's parity-checked rental fixtures. Freeze Batch B's skill condition, model build, tool versions, verifier, total token cap per batch, hardware, time ceiling and retry policy. Keep the oracle blind to arm. Do not treat this tiny flat fixture as an architecture comparison.

- A = global layers, C = vertical slices, D = C plus boundary enforcement.
- Slots = 1, 2, 4. FIFO takes the next prerequisite-ready ticket. Aware uses ADR-0040 conflict sets and fills remaining slots with independent work. Both share the same integration gates and priority order. Run one serial baseline per architecture when the schedule is identical.
- Freeze ten matched batches of eight tickets each with a common base per arm and independent reset between batches. Four batches emphasize disjoint edits, three mix read/write overlap and three include shared invariants or migrations. Use identical public prompts and seeded order across matched conditions. Randomize condition order. Include all planned tickets in denominators.
- Three architectures × five distinct scheduling conditions × ten batches = 150 batch runs, 1,200 initial ticket opportunities before retries. Keeping both serial policies yields 180 runs if dispatch order differs. This is a pilot. Price the expanded matrix separately. Only increase to 8 or 16 after verified capacity and a clean smaller run.

## Evidence and decision

For each attempt record batch, seed, architecture, scheduler, requested slots, actual start/end, task, attempt, lease, base, candidate, integration head, skills digest, worker usage, wait time, checks, conflicts, rework and final reason. Record wall time from batch release through final integrated verification, including scheduling, retries and blocked resolution. Cap stalled work at the registered deadline and explicitly mark timeouts.

Primary throughput = distinct scheduled features retained on the verified final head / elapsed wall hours. Exclude repair tickets from the numerator. Report delivery fraction and timeouts beside throughput to expose early stops. Use zero throughput if final validation fails. Speedup = throughput(N) / throughput(1), efficiency = speedup / N. Mark undefined ratios and missing costs explicitly. Report both requested and realized concurrency.

Compare paired within-batch speedups for C versus A and D versus C. Separately compare scheduling policies at fixed architecture and slot count. Report raw paired differences, integration waits, textual conflicts, clean merges failing semantic checks, rejected stale results, cost per retained feature and regressions. Use matched batches as resampling units. Ten batches provide exploratory evidence only. A flat or falling curve despite real overlap challenges the scaling claim. A capacity-limited run cannot answer it.

Return the controller revision, fixture and verifier hashes, exact invocation, redacted event log, per-condition table and one replayable failure trace. Distinguish scripted controls from actual Codex work. No fabricated CLI flags or inferred model costs.
