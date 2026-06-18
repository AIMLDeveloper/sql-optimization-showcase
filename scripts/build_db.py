"""
Build a larger retail database for the SQL optimization showcase.

Uses standard-library sqlite3 so it runs with no dependencies. Creates an
intentionally UN-indexed schema first; the optimization demo then shows the
effect of adding indexes and rewriting queries.

Usage
    python scripts/build_db.py --orders 120000
"""
from __future__ import annotations

import argparse
import os
import random
import sqlite3
from datetime import date, timedelta

DB_PATH = os.environ.get("SQLITE_PATH", "data/retail_large.db")
RNG_SEED = 11

SCHEMA = """
CREATE TABLE customers (
    customer_id   INTEGER PRIMARY KEY,
    segment       TEXT NOT NULL,
    signup_date   TEXT NOT NULL
);
CREATE TABLE products (
    product_id   INTEGER PRIMARY KEY,
    category     TEXT NOT NULL,
    unit_price   REAL NOT NULL
);
CREATE TABLE orders (
    order_id    INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    order_date  TEXT NOT NULL
);
CREATE TABLE order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL,
    product_id    INTEGER NOT NULL,
    quantity      INTEGER NOT NULL,
    line_total    REAL NOT NULL
);
"""

SEGMENTS = ["Loyal", "New", "At-Risk", "Occasional"]
CATEGORIES = ["Beverages", "Snacks", "Produce", "Dairy", "Household", "Bakery"]


def build(n_customers=20000, n_products=500, n_orders=120000):
    rng = random.Random(RNG_SEED)
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript(SCHEMA)

    base = date(2023, 1, 1)
    cur.executemany(
        "INSERT INTO customers VALUES (?,?,?)",
        [
            (i + 1, rng.choice(SEGMENTS),
             (base + timedelta(days=rng.randint(0, 700))).isoformat())
            for i in range(n_customers)
        ],
    )
    cur.executemany(
        "INSERT INTO products VALUES (?,?,?)",
        [
            (i + 1, rng.choice(CATEGORIES), round(rng.uniform(0.5, 15.0), 2))
            for i in range(n_products)
        ],
    )

    orders, items = [], []
    item_id = 1
    for oid in range(1, n_orders + 1):
        cust = rng.randint(1, n_customers)
        odate = (base + timedelta(days=rng.randint(0, 900))).isoformat()
        orders.append((oid, cust, odate))
        for _ in range(rng.randint(1, 5)):
            pid = rng.randint(1, n_products)
            qty = rng.randint(1, 4)
            items.append((item_id, oid, pid, qty, round(qty * rng.uniform(0.5, 15), 2)))
            item_id += 1
        if len(orders) >= 10000:
            cur.executemany("INSERT INTO orders VALUES (?,?,?)", orders)
            cur.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)
            orders, items = [], []
    if orders:
        cur.executemany("INSERT INTO orders VALUES (?,?,?)", orders)
        cur.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM order_items")
    n_items = cur.fetchone()[0]
    conn.close()
    print(f"Built {DB_PATH}")
    print(f"  customers: {n_customers:,}  products: {n_products:,}  "
          f"orders: {n_orders:,}  order_items: {n_items:,}")
    print("  (no secondary indexes yet -- added by the optimization demo)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=20000)
    ap.add_argument("--products", type=int, default=500)
    ap.add_argument("--orders", type=int, default=120000)
    args = ap.parse_args()
    build(args.customers, args.products, args.orders)
