from __future__ import annotations

import sqlite3
from datetime import date


def add_weekend_grace(
    connection: sqlite3.Connection,
    rule_id: str,
    start_date: str,
    end_date: str,
) -> None:
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if end < start:
        raise ValueError("calendar.invalid_window")
    connection.execute(
        "INSERT INTO calendar_rules(rule_id, weekend_grace_start, weekend_grace_end) "
        "VALUES (?, ?, ?)",
        (rule_id, start.isoformat(), end.isoformat()),
    )


def is_weekend(connection: sqlite3.Connection, day: str) -> bool:
    value = date.fromisoformat(day)
    return value.weekday() >= 5


def is_in_weekend_grace(connection: sqlite3.Connection, day: str) -> bool:
    value = date.fromisoformat(day).isoformat()
    row = connection.execute(
        "SELECT 1 FROM calendar_rules "
        "WHERE weekend_grace_start <= ? AND weekend_grace_end >= ? LIMIT 1",
        (value, value),
    ).fetchone()
    return row is not None
