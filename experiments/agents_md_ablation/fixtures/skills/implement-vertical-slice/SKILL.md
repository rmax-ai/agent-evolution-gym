---
name: implement-vertical-slice
description: Change one behavior through its owned state and public response.
---

Trace the accepted behavior through validation, domain decision, storage, and
observable response. Add a failing example, implement the smallest coherent
change, and run local tests. Keep local layers when useful. Use public calls
for foreign state. Return the patch, tests, boundary delta, and residual risks.

Refuse direct foreign writes or an edited public test that weakens its
assertion.

**Check:** Adjacent bookings succeed; a positive overlap fails. The patch must
not update another capability's table directly.
