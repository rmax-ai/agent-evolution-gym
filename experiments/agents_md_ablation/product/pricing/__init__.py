from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date

from product import calendar, catalog

MAX_COMBINED_DISCOUNT_BP = 3000


@dataclass(frozen=True)
class Quote:
    product_id: str
    policy_version: str
    nights: int
    subtotal_minor: int
    discount_bp: int
    total_minor: int


def add_policy(
    connection: sqlite3.Connection,
    policy_version: str,
    weekend_fee_minor: int,
    max_discount_bp: int = MAX_COMBINED_DISCOUNT_BP,
) -> None:
    if not policy_version:
        raise ValueError("pricing.policy_version_required")
    if type(weekend_fee_minor) is not int or weekend_fee_minor < 0:
        raise ValueError("pricing.nonnegative_fee")
    if type(max_discount_bp) is not int or not 0 <= max_discount_bp <= MAX_COMBINED_DISCOUNT_BP:
        raise ValueError("pricing.discount_cap")
    connection.execute(
        "INSERT INTO pricing_policies(policy_version, weekend_fee_minor, max_discount_bp) "
        "VALUES (?, ?, ?)",
        (policy_version, weekend_fee_minor, max_discount_bp),
    )


def _policy(connection: sqlite3.Connection, policy_version: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT policy_version, weekend_fee_minor, max_discount_bp "
        "FROM pricing_policies WHERE policy_version = ?",
        (policy_version,),
    ).fetchone()
    if row is None:
        raise KeyError("pricing.policy_not_found")
    return row


def preview(
    connection: sqlite3.Connection,
    product_id: str,
    starts_at: str,
    ends_at: str,
    policy_version: str,
    discount_components_bp: Iterable[int] = (),
    customer_discount_bp: int = 0,
) -> Quote:
    start = date.fromisoformat(starts_at[:10])
    end = date.fromisoformat(ends_at[:10])
    if end <= start:
        raise ValueError("pricing.invalid_interval")
    policy = _policy(connection, policy_version)
    product = catalog.get_product(connection, product_id)
    nights = (end - start).days
    subtotal = product["daily_price_minor"] * nights
    if calendar.is_weekend(connection, start.isoformat()) and not calendar.is_in_weekend_grace(
        connection, start.isoformat()
    ):
        subtotal += policy["weekend_fee_minor"]
    component_values = (*tuple(discount_components_bp), customer_discount_bp)
    if any(type(value) is not int or value < 0 for value in component_values):
        raise ValueError("pricing.invalid_discount")
    discount_bp = min(sum(component_values), policy["max_discount_bp"])
    total = (subtotal * (10_000 - discount_bp) + 5_000) // 10_000
    return Quote(
        product_id=product_id,
        policy_version=policy_version,
        nights=nights,
        subtotal_minor=subtotal,
        discount_bp=discount_bp,
        total_minor=total,
    )


def settle(
    connection: sqlite3.Connection,
    booking_id: str,
    product_id: str,
    starts_at: str,
    ends_at: str,
    policy_version: str,
    idempotency_key: str,
    discount_components_bp: Iterable[int] = (),
    customer_discount_bp: int = 0,
) -> Quote:
    if not idempotency_key:
        raise ValueError("pricing.idempotency_key_required")
    existing = connection.execute(
        "SELECT amount_minor, policy_version, inputs_json FROM settlements "
        "WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    inputs = {
        "booking_id": booking_id,
        "product_id": product_id,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "policy_version": policy_version,
        "discount_components_bp": list(discount_components_bp),
        "customer_discount_bp": customer_discount_bp,
    }
    encoded_inputs = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    if existing is not None:
        if existing["inputs_json"] != encoded_inputs:
            raise ValueError("pricing.idempotency_conflict")
        return preview(
            connection,
            product_id,
            starts_at,
            ends_at,
            policy_version,
            inputs["discount_components_bp"],
            inputs["customer_discount_bp"],
        )
    quote = preview(
        connection,
        product_id,
        starts_at,
        ends_at,
        policy_version,
        inputs["discount_components_bp"],
        inputs["customer_discount_bp"],
    )
    connection.execute(
        "INSERT INTO settlements "
        "(idempotency_key, booking_id, amount_minor, policy_version, inputs_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (idempotency_key, booking_id, quote.total_minor, policy_version, encoded_inputs),
    )
    return quote


def quote_payload(quote: Quote) -> dict[str, object]:
    return asdict(quote)
