from __future__ import annotations

import sqlite3


def migrate_legacy_policies(connection: sqlite3.Connection) -> int:
    legacy_table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'legacy_policies'"
    ).fetchone()
    if legacy_table is None:
        return 0
    legacy_rows = connection.execute(
        "SELECT policy_version, weekend_fee_minor, max_discount_bp "
        "FROM legacy_policies ORDER BY policy_version"
    ).fetchall()
    inserted = 0
    for row in legacy_rows:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO pricing_policies "
            "(policy_version, weekend_fee_minor, max_discount_bp) VALUES (?, ?, ?)",
            (row["policy_version"], row["weekend_fee_minor"], row["max_discount_bp"]),
        )
        inserted += cursor.rowcount
    return inserted
