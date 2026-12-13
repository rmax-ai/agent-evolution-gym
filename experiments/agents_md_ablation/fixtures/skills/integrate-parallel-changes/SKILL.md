---
name: integrate-parallel-changes
description: Validate patches together against shared invariants in both merge orders.
---

Check path overlap and shared invariants for patches from a common base. Test
both merge orders in disposable checkouts and compare traces. Return an
accepted order or a minimal conflict witness. A clean textual merge is not
proof of behavioral correctness.

**Check:** Independent 20% discounts must not exceed the combined 30% cap when
merged.
