from __future__ import annotations

import sqlite3
from datetime import datetime


def create_booking(
    connection: sqlite3.Connection,
    booking_id: str,
    product_id: str,
    starts_at: str,
    ends_at: str,
    policy_version: str,
) -> None:
    start = datetime.fromisoformat(starts_at)
    end = datetime.fromisoformat(ends_at)
    if end <= start:
        raise ValueError("booking.invalid_interval")
    overlap = connection.execute(
        "SELECT 1 FROM bookings WHERE product_id = ? AND status = 'confirmed' "
        "AND starts_at < ? AND ends_at > ? LIMIT 1",
        (product_id, end.isoformat(), start.isoformat()),
    ).fetchone()
    if overlap is not None:
        raise ValueError("booking.overlap")
    connection.execute(
        "INSERT INTO bookings "
        "(booking_id, product_id, starts_at, ends_at, policy_version, status) "
        "VALUES (?, ?, ?, ?, ?, 'confirmed')",
        (booking_id, product_id, start.isoformat(), end.isoformat(), policy_version),
    )
