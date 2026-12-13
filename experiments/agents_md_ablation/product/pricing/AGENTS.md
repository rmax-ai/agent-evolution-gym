# Pricing capability

Pricing owns fees, discount composition, integer rounding, quote preview, settlement agreement, and immutable policy history. It reads product, customer, and calendar contracts. Use integer minor units, forbid negative prices, cap combined discounts at 30%, and make preview and settlement agree for identical inputs and policy versions. Preserve historical policy versions.

Do not write billing state, trigger payment effects, or copy pricing policy into consumers. The quote consumer must call the public pricing contract.

- Local tests: `make test`
- Consumer tests: `make consumer-test`
