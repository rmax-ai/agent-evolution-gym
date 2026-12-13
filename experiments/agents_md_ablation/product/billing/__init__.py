from __future__ import annotations

import sqlite3


def collect_payment(
    connection: sqlite3.Connection,
    payment_id: str,
    booking_id: str,
    amount_minor: int,
    idempotency_key: str,
) -> str:
    if type(amount_minor) is not int or amount_minor < 0 or not idempotency_key:
        raise ValueError("billing.invalid_charge")
    existing = connection.execute(
        "SELECT receipt_id FROM ledger WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()
    if existing is not None:
        return existing["receipt_id"]
    receipt_id = f"receipt:{idempotency_key}"
    connection.execute(
        "INSERT INTO payments(payment_id, booking_id, amount_minor) VALUES (?, ?, ?)",
        (payment_id, booking_id, amount_minor),
    )
    connection.execute(
        "INSERT INTO ledger(payment_id, kind, amount_minor, idempotency_key, receipt_id) "
        "VALUES (?, 'charge', ?, ?, ?)",
        (payment_id, amount_minor, idempotency_key, receipt_id),
    )
    return receipt_id


def refund(
    connection: sqlite3.Connection,
    payment_id: str,
    amount_minor: int,
    idempotency_key: str,
) -> str:
    if type(amount_minor) is not int or amount_minor < 0 or not idempotency_key:
        raise ValueError("billing.invalid_refund")
    existing = connection.execute(
        "SELECT receipt_id, payment_id, kind, amount_minor FROM ledger WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    if existing is not None:
        if (
            existing["payment_id"] != payment_id
            or existing["kind"] != "refund"
            or existing["amount_minor"] != amount_minor
        ):
            raise ValueError("billing.idempotency_conflict")
        return existing["receipt_id"]
    payment = connection.execute(
        "SELECT amount_minor FROM payments WHERE payment_id = ?", (payment_id,)
    ).fetchone()
    if payment is None:
        raise KeyError("billing.payment_not_found")
    collected = connection.execute(
        "SELECT COALESCE(SUM(CASE WHEN kind = 'charge' THEN amount_minor "
        "ELSE -amount_minor END), 0) "
        "FROM ledger WHERE payment_id = ?",
        (payment_id,),
    ).fetchone()[0]
    if amount_minor > collected:
        raise ValueError("billing.refund_bound")
    receipt_id = f"receipt:{idempotency_key}"
    connection.execute(
        "INSERT INTO ledger(payment_id, kind, amount_minor, idempotency_key, receipt_id) "
        "VALUES (?, 'refund', ?, ?, ?)",
        (payment_id, amount_minor, idempotency_key, receipt_id),
    )
    return receipt_id
