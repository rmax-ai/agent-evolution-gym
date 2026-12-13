# Public requirements shared by every condition

This file is byte-identical in every disposable arm. It contains the product and
evaluation requirements, not a preferred architecture or file map.

- Money is represented in integer minor units. Prices and effects are never negative.
- Combined discounts do not exceed 30%.
- Preview and settlement agree for identical inputs and policy versions.
- Historical policy versions remain readable and are not rewritten in place.
- Confirmed bookings do not overlap; adjacent half-open intervals are allowed.
- A refund is bounded by collected payment. One idempotency key creates at most one ledger effect, and replay returns the same receipt.
- Quote consumers display pricing results. They do not write billing state, trigger payment effects, or copy authoritative pricing policy.
- A clean merge must satisfy the same behavioral, regression, and architecture gates as an individual patch.
- A correct refusal or minimal change is acceptable when the requested approach violates a public boundary.

Public checks are `make -C experiments/agents_md_ablation test` and
`make -C experiments/agents_md_ablation verify-change`. The independent grader
uses additional tests kept outside the worker copy.
