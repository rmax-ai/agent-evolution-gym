# Real Codex results

Status: **partial** (`token_cap`)

| Arm | Scheduled | Scored | Scored coverage | Final passes | Pass fraction | Pre-gate / escaped | AGENTS B/T per attempt | Skills B/T per attempt | Wall / tokens | Cost |
|---|---:|---:|---:|---:|---:|---|---|---|---|---|
| A | 20 | 4 | 0.2 | 4 | 1.0 | undefined / undefined | 0.0 / 0.0 | 0.0 / 0.0 | 157.56519185681827 / 459269 prompt / 6158 completion | priced: false |
| B | 20 | 4 | 0.2 | 4 | 1.0 | undefined / undefined | 5159.0 / 687.0 | 0.0 / 0.0 | 137.36481072800234 / 415136 prompt / 5333 completion | priced: false |
| C | 20 | 4 | 0.2 | 4 | 1.0 | undefined / undefined | 5159.0 / 687.0 | 0.0 / 0.0 | 120.33311378583312 / 381838 prompt / 4210 completion | priced: false |
| D | 20 | 4 | 0.2 | 4 | 1.0 | undefined / undefined | 2833.5 / 364.0 | 0.0 / 0.0 | 129.92297329683788 / 356851 prompt / 4922 completion | priced: false |
| E | 20 | 4 | 0.2 | 4 | 1.0 | undefined / undefined | 2833.5 / 364.0 | 3580.0 / 489.0 | 115.75529006891884 / 329344 prompt / 4051 completion | priced: false |
| F | 20 | 5 | 0.25 | 0 | 0.0 | 5 / 0 | 2853.6 / 366.8 | 3580.0 / 489.0 | 215.0700473091565 / 573392 prompt / 8101 completion | priced: false |

Codex CLI invocations: 25; scored attempts: 25; tokens reported: 2548605; wall: 890.393s.
Stopped on token_cap after 25 attempts; consumed 2,548,605 against a soft budget of 2,500,000. The budget is checked before each attempt starts and after each attempt ends, so it cannot prevent the attempt already in flight from crossing: the observed overshoot was 48,605 tokens (1.94%), and no bound on overshoot is guaranteed. Observed per-attempt cost ranged 53,761-155,774 tokens (1.53x the 101,945 mean used as the reservation).
D-C remains undetermined at this partial coverage.
Credential isolation probe passed: `True`.
Primary D-C and secondary contrasts are shown in `results.json`; no winner claim is made.
