from __future__ import annotations

import sqlite3

from product import catalog, pricing


def display_quote(
    connection: sqlite3.Connection,
    product_id: str,
    starts_at: str,
    ends_at: str,
    policy_version: str,
    discount_components_bp: tuple[int, ...] = (),
) -> str:
    quote = pricing.preview(
        connection,
        product_id,
        starts_at,
        ends_at,
        policy_version,
        discount_components_bp,
    )
    product = catalog.get_product(connection, product_id)
    amount = quote.total_minor
    return f"{product['display_name']} {amount // 100}.{amount % 100:02d} {quote.policy_version}"
