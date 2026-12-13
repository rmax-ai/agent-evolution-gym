from __future__ import annotations

import sqlite3


def add_product(
    connection: sqlite3.Connection,
    product_id: str,
    display_name: str,
    daily_price_minor: int,
) -> None:
    if not product_id or not display_name:
        raise ValueError("catalog.required")
    if type(daily_price_minor) is not int or daily_price_minor < 0:
        raise ValueError("catalog.nonnegative_price")
    connection.execute(
        "INSERT INTO products(product_id, display_name, daily_price_minor) VALUES (?, ?, ?)",
        (product_id, display_name, daily_price_minor),
    )


def get_product(connection: sqlite3.Connection, product_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT product_id, display_name, daily_price_minor FROM products WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    if row is None:
        raise KeyError("catalog.not_found")
    return row
