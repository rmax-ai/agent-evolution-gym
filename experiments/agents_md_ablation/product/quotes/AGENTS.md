# Quote consumer capability

Quotes owns presentation only. Call the pricing public contract for every amount. Do not write billing state, trigger payment effects, or copy fees, rounding, or discount policy into this consumer.

Keep catalog labels as presentation data and leave pricing and billing behavior unchanged for display-only edits.

- Local tests: `make consumer-test`
- Consumer tests: `make consumer-test`
