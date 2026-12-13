# Calendar capability

Calendar owns date classification and configured weekend-grace windows. Parse dates explicitly and preserve inclusive grace-window boundaries. Calendar does not own fees, discounts, bookings, or ledger effects.

Consumers call the calendar contract rather than copying weekend or grace logic. Do not write foreign state.

- Local tests: `make test`
- Consumer tests: `make consumer-test`
