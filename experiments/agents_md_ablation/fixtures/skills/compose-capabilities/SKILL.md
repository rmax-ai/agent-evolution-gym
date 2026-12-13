---
name: compose-capabilities
description: Verify contracts and effects across a provider-consumer boundary.
---

Check units, ordering, retries, nullability, error taxonomy, idempotency,
deadlines, and side effects from provider and consumer manifests. State who
owns compensation, bind compatible versions, and test slow responses and
duplicate delivery. Return the composition graph and consumer tests.

Stop when ownership or compensation is ambiguous.

**Check:** A timeout after a committed refund must replay the same receipt and
produce exactly one ledger effect.
