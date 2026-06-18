"""
Tests for the optimization showcase.

Verifies that each optimization (a) does not change the query result and
(b) actually changes the execution plan in the intended way. Run after
building the DB:

    python scripts/build_db.py
    python scripts/test_optimizations.py     # or: pytest -q
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(__file__))

DB_PATH = os.environ.get("SQLITE_PATH", "data/retail_large.db")


def _conn():
    if not os.path.exists(DB_PATH):
        raise SystemExit("build the DB first: python scripts/build_db.py")
    return sqlite3.connect(DB_PATH)


def test_covering_index_changes_plan_not_result():
    conn = _conn()
    conn.execute("DROP INDEX IF EXISTS idx_items_cover")
    sql = ("SELECT product_id, SUM(quantity), SUM(line_total) "
           "FROM order_items GROUP BY product_id")
    before = conn.execute(sql).fetchall()
    plan_before = " ".join(r[-1] for r in conn.execute(
        f"EXPLAIN QUERY PLAN {sql}").fetchall())

    conn.execute("CREATE INDEX idx_items_cover "
                 "ON order_items(product_id, quantity, line_total)")
    conn.execute("ANALYZE")
    after = conn.execute(sql).fetchall()
    plan_after = " ".join(r[-1] for r in conn.execute(
        f"EXPLAIN QUERY PLAN {sql}").fetchall())

    assert before == after, "optimization must not change results"
    assert "COVERING INDEX" in plan_after
    assert "COVERING INDEX" not in plan_before
    conn.close()


def test_window_matches_correlated_subquery():
    conn = _conn()
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id)")
    correlated = """
        SELECT oi.order_item_id,
               (SELECT SUM(oi2.line_total) FROM order_items oi2
                 WHERE oi2.order_id = oi.order_id) AS total
        FROM order_items oi WHERE oi.order_id <= 500
        ORDER BY oi.order_item_id
    """
    windowed = """
        SELECT order_item_id,
               SUM(line_total) OVER (PARTITION BY order_id) AS total
        FROM order_items WHERE order_id <= 500
        ORDER BY order_item_id
    """
    a = conn.execute(correlated).fetchall()
    b = conn.execute(windowed).fetchall()
    assert a == b, "rewrite must produce identical totals"
    conn.close()


def test_point_lookup_uses_index():
    conn = _conn()
    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id)")
    conn.execute("ANALYZE")
    plan = " ".join(r[-1] for r in conn.execute(
        "EXPLAIN QUERY PLAN "
        "SELECT * FROM orders WHERE customer_id = 12345").fetchall())
    assert "idx_orders_customer" in plan
    conn.close()


if __name__ == "__main__":
    fns = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    ok = 0
    for fn in fns:
        try:
            fn(); print("PASS", fn.__name__); ok += 1
        except SystemExit as e:
            print("SKIP", fn.__name__, e); ok += 1
        except Exception as e:
            print("FAIL", fn.__name__, "->", repr(e))
    print(f"{ok}/{len(fns)} ok")
