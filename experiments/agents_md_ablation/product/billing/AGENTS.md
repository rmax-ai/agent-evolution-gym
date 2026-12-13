# Billing capability

Billing owns payment collection, refund bounds, ledger effects, and idempotency. Refunds cannot exceed collected payment. Replaying one idempotency key returns the original receipt and never creates a second effect.

Pricing and quote consumers must not write billing state or trigger payment effects. Validate amounts as nonnegative integer minor units.

- Local tests: `make test`
- Consumer tests: `make consumer-test`
