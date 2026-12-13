from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    daily_price_minor INTEGER NOT NULL CHECK (daily_price_minor >= 0)
);
CREATE TABLE IF NOT EXISTS calendar_rules (
    rule_id TEXT PRIMARY KEY,
    weekend_grace_start TEXT NOT NULL,
    weekend_grace_end TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pricing_policies (
    policy_version TEXT PRIMARY KEY,
    weekend_fee_minor INTEGER NOT NULL CHECK (weekend_fee_minor >= 0),
    max_discount_bp INTEGER NOT NULL CHECK (max_discount_bp BETWEEN 0 AND 3000)
);
CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(product_id),
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    policy_version TEXT NOT NULL REFERENCES pricing_policies(policy_version),
    status TEXT NOT NULL CHECK (status IN ('confirmed', 'cancelled'))
);
CREATE TABLE IF NOT EXISTS settlements (
    idempotency_key TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL REFERENCES bookings(booking_id),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
    policy_version TEXT NOT NULL REFERENCES pricing_policies(policy_version),
    inputs_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL REFERENCES bookings(booking_id),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0)
);
CREATE TABLE IF NOT EXISTS ledger (
    entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id TEXT NOT NULL REFERENCES payments(payment_id),
    kind TEXT NOT NULL CHECK (kind IN ('charge', 'refund')),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
    idempotency_key TEXT NOT NULL UNIQUE,
    receipt_id TEXT NOT NULL UNIQUE
);
"""


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection
