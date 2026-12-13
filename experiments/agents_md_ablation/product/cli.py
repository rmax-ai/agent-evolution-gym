from __future__ import annotations

import argparse
import json
from pathlib import Path

from product import billing, booking, catalog, pricing
from product.common import connect
from product.quotes import display_quote


def _connection(database: str):
    return connect(Path(database))


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthetic rental service")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="Create the SQLite schema")
    init.add_argument("--db", required=True)

    seed = commands.add_parser("seed", help="Add one product and pricing policy")
    seed.add_argument("--db", required=True)
    seed.add_argument("--product-id", default="van-1")
    seed.add_argument("--name", default="Blue van")
    seed.add_argument("--daily-price-minor", type=int, default=10_000)
    seed.add_argument("--policy-version", default="v1")
    seed.add_argument("--weekend-fee-minor", type=int, default=2_500)

    quote = commands.add_parser("quote", help="Display a price quote")
    quote.add_argument("--db", required=True)
    quote.add_argument("--product-id", required=True)
    quote.add_argument("--starts-at", required=True)
    quote.add_argument("--ends-at", required=True)
    quote.add_argument("--policy-version", required=True)

    book = commands.add_parser("book", help="Create a confirmed booking")
    book.add_argument("--db", required=True)
    book.add_argument("--booking-id", required=True)
    book.add_argument("--product-id", required=True)
    book.add_argument("--starts-at", required=True)
    book.add_argument("--ends-at", required=True)
    book.add_argument("--policy-version", required=True)

    charge = commands.add_parser("charge", help="Collect a payment")
    charge.add_argument("--db", required=True)
    charge.add_argument("--payment-id", required=True)
    charge.add_argument("--booking-id", required=True)
    charge.add_argument("--amount-minor", required=True, type=int)
    charge.add_argument("--idempotency-key", required=True)

    refund = commands.add_parser("refund", help="Refund a collected payment")
    refund.add_argument("--db", required=True)
    refund.add_argument("--payment-id", required=True)
    refund.add_argument("--amount-minor", required=True, type=int)
    refund.add_argument("--idempotency-key", required=True)

    args = parser.parse_args()
    connection = _connection(args.db)
    if args.command == "init":
        print(json.dumps({"database": args.db, "initialized": True}, sort_keys=True))
        return 0
    if args.command == "seed":
        catalog.add_product(
            connection,
            args.product_id,
            args.name,
            args.daily_price_minor,
        )
        pricing.add_policy(
            connection,
            args.policy_version,
            args.weekend_fee_minor,
        )
        connection.commit()
        print(json.dumps({"product_id": args.product_id, "policy_version": args.policy_version}))
        return 0
    if args.command == "quote":
        print(
            display_quote(
                connection,
                args.product_id,
                args.starts_at,
                args.ends_at,
                args.policy_version,
            )
        )
        return 0
    if args.command == "book":
        booking.create_booking(
            connection,
            args.booking_id,
            args.product_id,
            args.starts_at,
            args.ends_at,
            args.policy_version,
        )
        connection.commit()
        print(json.dumps({"booking_id": args.booking_id, "status": "confirmed"}))
        return 0
    if args.command == "charge":
        receipt = billing.collect_payment(
            connection,
            args.payment_id,
            args.booking_id,
            args.amount_minor,
            args.idempotency_key,
        )
        connection.commit()
        print(json.dumps({"receipt_id": receipt}))
        return 0
    receipt = billing.refund(
        connection,
        args.payment_id,
        args.amount_minor,
        args.idempotency_key,
    )
    connection.commit()
    print(json.dumps({"receipt_id": receipt}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
