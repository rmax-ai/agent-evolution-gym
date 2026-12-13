---
name: locate-change
description: Map a new behavior ticket to owners, consumers, invariants, and evidence before editing.
---

Given a behavior ticket, revision, capability catalog, and budget, read the
public surface, closest tests, and state owners before opening internals. Return
the relevant capabilities, expected read/write set, affected consumers,
invariants, and missing evidence. Expand scope only on a documented
dependency. Do not trust a suggested file list as exhaustive.

Refuse to propose broad edits when ownership is ambiguous; name the missing
contract or evidence.

**Check:** For a booking rule affected by a shared clock, identify both booking
and clock ownership without proposing global edits.
