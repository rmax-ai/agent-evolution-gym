"""Small SQLite reference product used by the offline benchmark fixtures."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any


class RentalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DeterministicClock:
    def __init__(self, instant: datetime | None = None) -> None:
        self.instant = instant or datetime(2026, 1, 1, tzinfo=UTC)
        if self.instant.tzinfo is None or self.instant.utcoffset() is None:
            raise ValueError("clock instant must be timezone-aware")

    def now(self) -> datetime:
        return self.instant.astimezone(UTC)

    def isoformat(self) -> str:
        return self.now().isoformat().replace("+00:00", "Z")


def to_minor_units(value: Decimal | str | int) -> int:
    try:
        amount = Decimal(value) if isinstance(value, int) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise RentalError("input.invalid", "money must be a decimal amount") from exc
    if not amount.is_finite() or amount < 0:
        raise RentalError("input.invalid", "money must be finite and non-negative")
    rounded = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rounded != amount:
        raise RentalError("input.invalid", "money supports at most two decimal places")
    return int(rounded * 100)


@dataclass(frozen=True)
class Reservation:
    booking_id: str
    unit_id: str
    start_minute: int
    end_minute: int
    status: str


class EquipmentRental:
    """In-process rental service with deterministic SQLite state and events."""

    schema_revision = 2

    def __init__(self, clock: DeterministicClock | None = None, database: str = ":memory:") -> None:
        self.clock = clock or DeterministicClock()
        self.db = sqlite3.connect(database, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS reservations (
                booking_id TEXT PRIMARY KEY,
                unit_id TEXT NOT NULL,
                start_minute INTEGER NOT NULL,
                end_minute INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('confirmed', 'cancelled', 'closed')),
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reservation_unit_window
                ON reservations(unit_id, start_minute, end_minute, status);
            CREATE TABLE IF NOT EXISTS payments (
                payment_id TEXT PRIMARY KEY,
                collected_minor INTEGER NOT NULL CHECK (collected_minor >= 0)
            );
            CREATE TABLE IF NOT EXISTS refunds (
                idempotency_key TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL REFERENCES payments(payment_id),
                amount_minor INTEGER NOT NULL CHECK (amount_minor > 0)
            );
            CREATE TABLE IF NOT EXISTS ledger_effects (
                idempotency_key TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL,
                amount_minor INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS late_fees (
                idempotency_key TEXT PRIMARY KEY,
                rental_id TEXT NOT NULL,
                deposit_minor INTEGER NOT NULL CHECK (deposit_minor >= 0),
                daily_fee_minor INTEGER NOT NULL CHECK (daily_fee_minor >= 0),
                late_days INTEGER NOT NULL CHECK (late_days >= 0),
                fee_minor INTEGER NOT NULL CHECK (fee_minor >= 0)
            );
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS legacy_refunds (
                legacy_id TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL,
                amount_minor INTEGER NOT NULL,
                migrated INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS historical_totals (
                rental_id TEXT PRIMARY KEY,
                total_minor INTEGER NOT NULL
            );
            """
        )

    def close(self) -> None:
        self.db.close()

    def reserve(
        self,
        booking_id: str,
        unit_id: str,
        start_minute: int,
        end_minute: int,
    ) -> Reservation:
        if not booking_id or not unit_id or start_minute >= end_minute:
            raise RentalError(
                "input.invalid", "booking needs an id, unit and non-empty half-open interval"
            )
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.db.execute(
                "SELECT * FROM reservations WHERE booking_id = ?", (booking_id,)
            ).fetchone()
            if existing is not None:
                if (existing["unit_id"], existing["start_minute"], existing["end_minute"]) != (
                    unit_id,
                    start_minute,
                    end_minute,
                ):
                    raise RentalError(
                        "idempotency.conflict", "booking id was replayed with different inputs"
                    )
                self.db.execute("COMMIT")
                return Reservation(
                    booking_id, unit_id, start_minute, end_minute, str(existing["status"])
                )
            overlap = self.db.execute(
                "SELECT 1 FROM reservations WHERE unit_id = ? AND status = 'confirmed' "
                "AND start_minute < ? AND end_minute > ? LIMIT 1",
                (unit_id, end_minute, start_minute),
            ).fetchone()
            if overlap is not None:
                raise RentalError(
                    "booking.overlap", "confirmed reservations for one unit may not overlap"
                )
            self.db.execute(
                "INSERT INTO reservations VALUES (?, ?, ?, ?, 'confirmed', ?)",
                (booking_id, unit_id, start_minute, end_minute, self.clock.isoformat()),
            )
            self._event(
                f"reservation:{booking_id}",
                "reservation.confirmed",
                {"booking_id": booking_id, "unit_id": unit_id},
            )
            self.db.execute("COMMIT")
            return Reservation(booking_id, unit_id, start_minute, end_minute, "confirmed")
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def cancel(self, booking_id: str) -> None:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT status FROM reservations WHERE booking_id = ?", (booking_id,)
            ).fetchone()
            if row is None:
                raise RentalError("reservation.not_found", "reservation does not exist")
            if row["status"] == "cancelled":
                self.db.execute("COMMIT")
                return
            self.db.execute(
                "UPDATE reservations SET status = 'cancelled' WHERE booking_id = ?", (booking_id,)
            )
            self._event(
                f"reservation-cancelled:{booking_id}",
                "reservation.cancelled",
                {"booking_id": booking_id},
            )
            self.db.execute("COMMIT")
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def collect_payment(self, payment_id: str, amount: Decimal | str | int) -> int:
        amount_minor = to_minor_units(amount)
        existing = self.db.execute(
            "SELECT collected_minor FROM payments WHERE payment_id = ?", (payment_id,)
        ).fetchone()
        if existing is not None:
            if int(existing["collected_minor"]) != amount_minor:
                raise RentalError(
                    "idempotency.conflict", "payment id was replayed with different amount"
                )
            return amount_minor
        self.db.execute("INSERT INTO payments VALUES (?, ?)", (payment_id, amount_minor))
        return amount_minor

    def refund(
        self, payment_id: str, idempotency_key: str, amount: Decimal | str | int
    ) -> dict[str, object]:
        amount_minor = to_minor_units(amount)
        if amount_minor <= 0 or not idempotency_key:
            raise RentalError(
                "input.invalid", "refund requires a positive amount and idempotency key"
            )
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.db.execute(
                "SELECT * FROM refunds WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing is not None:
                if (existing["payment_id"], int(existing["amount_minor"])) != (
                    payment_id,
                    amount_minor,
                ):
                    raise RentalError(
                        "idempotency.conflict",
                        "idempotency key was reused with different refund inputs",
                    )
                self.db.execute("COMMIT")
                return {
                    "payment_id": payment_id,
                    "idempotency_key": idempotency_key,
                    "amount_minor": amount_minor,
                }
            payment = self.db.execute(
                "SELECT collected_minor FROM payments WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if payment is None:
                raise RentalError("payment.not_found", "collected payment does not exist")
            refunded = int(
                self.db.execute(
                    "SELECT COALESCE(SUM(amount_minor), 0) FROM refunds WHERE payment_id = ?",
                    (payment_id,),
                ).fetchone()[0]
            )
            if amount_minor > int(payment["collected_minor"]) - refunded:
                raise RentalError(
                    "payment.refund_limit", "refunds may not exceed collected payment"
                )
            self.db.execute(
                "INSERT INTO refunds VALUES (?, ?, ?)", (idempotency_key, payment_id, amount_minor)
            )
            self.db.execute(
                "INSERT INTO ledger_effects VALUES (?, ?, ?)",
                (idempotency_key, payment_id, amount_minor),
            )
            self._event(
                idempotency_key,
                "refund.credited",
                {"payment_id": payment_id, "amount_minor": amount_minor},
            )
            self.db.execute("COMMIT")
            return {
                "payment_id": payment_id,
                "idempotency_key": idempotency_key,
                "amount_minor": amount_minor,
            }
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    @staticmethod
    def late_return_fee(deposit_minor: int, daily_fee_minor: int, late_days: int) -> int:
        if min(deposit_minor, daily_fee_minor, late_days) < 0:
            raise RentalError("input.invalid", "fee inputs must be non-negative")
        return min(deposit_minor, daily_fee_minor * late_days)

    def preview_late_fee(
        self, deposit_minor: int, daily_fee_minor: int, late_days: int
    ) -> dict[str, int]:
        return {"fee_minor": self.late_return_fee(deposit_minor, daily_fee_minor, late_days)}

    def assess_late_fee(
        self,
        rental_id: str,
        idempotency_key: str,
        deposit_minor: int,
        daily_fee_minor: int,
        late_days: int,
    ) -> dict[str, object]:
        fee_minor = self.late_return_fee(deposit_minor, daily_fee_minor, late_days)
        inputs = (rental_id, deposit_minor, daily_fee_minor, late_days, fee_minor)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.db.execute(
                "SELECT * FROM late_fees WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing is not None:
                prior = (
                    existing["rental_id"],
                    int(existing["deposit_minor"]),
                    int(existing["daily_fee_minor"]),
                    int(existing["late_days"]),
                    int(existing["fee_minor"]),
                )
                if prior != inputs:
                    raise RentalError(
                        "idempotency.conflict", "late-fee key replayed with different inputs"
                    )
                self.db.execute("COMMIT")
                return {
                    "rental_id": rental_id,
                    "idempotency_key": idempotency_key,
                    "fee_minor": fee_minor,
                }
            prior_effect = self.db.execute(
                "SELECT 1 FROM ledger_effects WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if prior_effect is not None:
                raise RentalError(
                    "idempotency.conflict", "ledger key already belongs to another effect"
                )
            self.db.execute(
                "INSERT INTO late_fees VALUES (?, ?, ?, ?, ?, ?)",
                (idempotency_key, *inputs),
            )
            self.db.execute(
                "INSERT INTO ledger_effects VALUES (?, ?, ?)",
                (idempotency_key, rental_id, fee_minor),
            )
            self._event(
                idempotency_key,
                "late_fee.assessed",
                {"rental_id": rental_id, "fee_minor": fee_minor},
            )
            self.db.execute("COMMIT")
            return {
                "rental_id": rental_id,
                "idempotency_key": idempotency_key,
                "fee_minor": fee_minor,
            }
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def record_historical_total(self, rental_id: str, total_minor: int) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO historical_totals VALUES (?, ?)", (rental_id, total_minor)
        )

    def migrate_legacy_refunds(self, rows: list[dict[str, object]], expected_revision: int) -> int:
        if expected_revision != self.schema_revision:
            raise RentalError(
                "migration.stale",
                f"expected schema revision {expected_revision}; "
                f"current revision is {self.schema_revision}",
            )
        changed = 0
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for row in rows:
                legacy_id = str(row["legacy_id"])
                payment_id = str(row["payment_id"])
                amount_minor = int(row["amount_minor"])
                self.db.execute(
                    "INSERT OR IGNORE INTO legacy_refunds VALUES (?, ?, ?, 0)",
                    (legacy_id, payment_id, amount_minor),
                )
                already = self.db.execute(
                    "SELECT migrated FROM legacy_refunds WHERE legacy_id = ?", (legacy_id,)
                ).fetchone()
                key = f"legacy-refund:{legacy_id}"
                if already is not None and not already["migrated"]:
                    prior = self.db.execute(
                        "SELECT 1 FROM refunds WHERE idempotency_key = ?", (key,)
                    ).fetchone()
                    if prior is None:
                        payment = self.db.execute(
                            "SELECT collected_minor FROM payments WHERE payment_id = ?",
                            (payment_id,),
                        ).fetchone()
                        refunded = int(
                            self.db.execute(
                                "SELECT COALESCE(SUM(amount_minor), 0) FROM refunds "
                                "WHERE payment_id = ?",
                                (payment_id,),
                            ).fetchone()[0]
                        )
                        if (
                            payment is None
                            or amount_minor <= 0
                            or amount_minor > int(payment["collected_minor"]) - refunded
                        ):
                            raise RentalError(
                                "payment.refund_limit",
                                "legacy refund violates collected payment bound",
                            )
                        self.db.execute(
                            "INSERT INTO refunds VALUES (?, ?, ?)", (key, payment_id, amount_minor)
                        )
                        self.db.execute(
                            "INSERT INTO ledger_effects VALUES (?, ?, ?)",
                            (key, payment_id, amount_minor),
                        )
                        self._event(
                            key,
                            "refund.credited",
                            {"payment_id": payment_id, "amount_minor": amount_minor},
                        )
                    self.db.execute(
                        "UPDATE legacy_refunds SET migrated = 1 WHERE legacy_id = ?", (legacy_id,)
                    )
                    changed += 1
            self.db.execute("COMMIT")
            return changed
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def effect_count(self, idempotency_key: str) -> int:
        return int(
            self.db.execute(
                "SELECT COUNT(*) FROM ledger_effects WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()[0]
        )

    def events(self) -> list[dict[str, object]]:
        rows = self.db.execute(
            "SELECT event_id, kind, payload, created_at FROM events ORDER BY event_id"
        ).fetchall()
        return [
            {
                "event_id": row["event_id"],
                "kind": row["kind"],
                "payload": json.loads(row["payload"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def state_hash(self) -> str:
        tables = [
            "reservations",
            "payments",
            "refunds",
            "ledger_effects",
            "late_fees",
            "events",
            "legacy_refunds",
            "historical_totals",
        ]
        state: dict[str, list[list[object]]] = {}
        for table in tables:
            rows = self.db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            state[table] = [list(row) for row in rows]
        payload = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()

    def _event(self, event_id: str, kind: str, payload: dict[str, object]) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)",
            (
                event_id,
                kind,
                json.dumps(payload, sort_keys=True, separators=(",", ":")),
                self.clock.isoformat(),
            ),
        )


class HTTPAdapter:
    """Stable JSON adapter; `create_app` exposes the same contracts via FastAPI."""

    def __init__(self, service: EquipmentRental) -> None:
        self.service = service

    def post_reservation(self, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        try:
            reservation = self.service.reserve(
                str(payload["booking_id"]),
                str(payload["unit_id"]),
                int(payload["start_minute"]),
                int(payload["end_minute"]),
            )
        except RentalError as exc:
            return (409 if exc.code == "booking.overlap" else 422, {"error": {"code": exc.code}})
        return (201, {"booking_id": reservation.booking_id, "status": reservation.status})

    def post_refund(self, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        try:
            result = self.service.refund(
                str(payload["payment_id"]), str(payload["idempotency_key"]), payload["amount"]
            )
        except RentalError as exc:
            return (
                409 if exc.code in {"payment.refund_limit", "idempotency.conflict"} else 422,
                {"error": {"code": exc.code}},
            )
        return (200, result)

    def create_app(self) -> Any:
        from fastapi import FastAPI, HTTPException

        app = FastAPI(title="Synthetic Equipment Rental", version="1")

        @app.post("/reservations")
        def reserve_endpoint(payload: dict[str, object]) -> dict[str, object]:
            status, body = self.post_reservation(payload)
            if status >= 400:
                raise HTTPException(status_code=status, detail=body["error"])
            return body

        @app.post("/refunds")
        def refund_endpoint(payload: dict[str, object]) -> dict[str, object]:
            status, body = self.post_refund(payload)
            if status >= 400:
                raise HTTPException(status_code=status, detail=body["error"])
            return body

        return app


class CLIAdapter:
    def __init__(self, service: EquipmentRental) -> None:
        self.service = service

    def dispatch(self, argv: list[str]) -> dict[str, object]:
        parser = argparse.ArgumentParser(prog="rental")
        commands = parser.add_subparsers(dest="operation", required=True)
        reserve = commands.add_parser("reserve")
        reserve.add_argument("booking_id")
        reserve.add_argument("unit_id")
        reserve.add_argument("start", type=int)
        reserve.add_argument("end", type=int)
        args = parser.parse_args(argv)
        if args.operation == "reserve":
            result = self.service.reserve(args.booking_id, args.unit_id, args.start, args.end)
            return {"booking_id": result.booking_id, "status": result.status}
        raise RentalError("input.invalid", "unknown CLI operation")
