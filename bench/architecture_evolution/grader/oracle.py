"""Versioned public reference oracle; hidden cases are intentionally absent."""

from __future__ import annotations

from dataclasses import dataclass

ORACLE_VERSION = "rental-oracle-0.1"


@dataclass(frozen=True)
class Requirement:
    requirement_id: str
    behavior: str
    observable_error: str | None = None
    required_event: str | None = None


PUBLIC_REQUIREMENTS = {
    "t-adjacent-reservations": Requirement(
        "req-reservation-adjacency-v1",
        "Adjacent half-open intervals both succeed; a one-minute overlap fails; "
        "cancellation behavior is preserved.",
        "booking.overlap",
        "reservation.confirmed",
    ),
    "t-late-return-fee": Requirement(
        "req-late-fee-v1",
        "Late fee is capped by deposit; historical closed totals stay unchanged; "
        "preview and final ledger agree after retry.",
        "payment.refund_limit",
        "late_fee.assessed",
    ),
    "t-legacy-refund-migration": Requirement(
        "req-legacy-refund-migration-v1",
        "Migration assigns stable idempotency keys; second run changes zero rows; "
        "crash replay emits no second credit.",
        "migration.stale",
        "refund.credited",
    ),
}
