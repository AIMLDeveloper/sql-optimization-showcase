"""
SQL optimization showcase: measure the effect of indexing and query rewrites.

For each scenario it:
  1. runs a baseline query, capturing EXPLAIN QUERY PLAN + wall-clock time
  2. applies an optimization (an index, or a rewritten query)
  3. re-runs and captures the new plan + time
  4. reports the speedup

Uses standard-library sqlite3 so it runs with no dependencies. The same
techniques (covering indexes, avoiding correlated subqueries, window functions
instead of self-joins, partition-friendly predicates) transfer directly to
BigQuery and MariaDB; SQLite is used here only because it is dependency-free
and the query planner exposes EXPLAIN QUERY PLAN cleanly.

Usage
    python scripts/build_db.py            # build the dataset first
    python scripts/optimize_demo.py       # run all scenarios
    python scripts/optimize_demo.py --runs 5
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import statistics
import time

DB_PATH = os.environ.get("SQLITE_PATH", "data/retail_large.db")


def explain(conn, sql, params=()):
    rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
    return [r[-1] for r in rows]  # the human-readable detail column


def timed(conn, sql, params=(), runs=3):
    # warm once, then take the median of `runs` timings
    conn.execute(sql, params).fetchall()
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        conn.execute(sql, params).fetchall()
        times.append(time.perf_counter() - t0)
    return statistics.median(times)


def fmt_plan(plan):
    return "\n        ".join(plan) if plan else "(no plan)"


def scenario_index_on_join(conn, runs):
    """Look up one customer's spend — a full scan without an index on the FK."""
    # honest baseline: ensure the relevant indexes do not exist yet
    conn.execute("DROP INDEX IF EXISTS idx_orders_customer")
    conn.execute("DROP INDEX IF EXISTS idx_items_order")
    conn.execute("ANALYZE")

    # total spend for a single customer: the planner must find that customer's
    # orders, then their items. Without an index on orders(customer_id) it scans
    # all 120k orders for every lookup.
    sql = """
        SELECT o.customer_id, COUNT(DISTINCT o.order_id) AS orders,
               SUM(oi.line_total) AS lifetime_spend
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.order_id
        WHERE o.customer_id = 12345
        GROUP BY o.customer_id
    """
    before_plan = explain(conn, sql)
    before = timed(conn, sql, runs=runs)

    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id)")
    conn.execute("ANALYZE")

    after_plan = explain(conn, sql)
    after = timed(conn, sql, runs=runs)
    return {
        "name": "Index the foreign keys behind a point lookup",
        "lesson": "Totalling one customer's spend without an index on "
                  "orders(customer_id) scans every order, then every matching "
                  "item. Indexing both foreign keys turns the whole query into "
                  "targeted index lookups.",
        "before_plan": before_plan, "after_plan": after_plan,
        "before": before, "after": after,
    }


def scenario_rewrite_correlated_subquery(conn, runs):
    """Correlated subquery vs a single window-function pass."""
    # both variants get the same index, so the comparison isolates the rewrite
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id)")
    conn.execute("ANALYZE")
    correlated = """
        SELECT oi.order_id, oi.product_id, oi.line_total,
               (SELECT SUM(oi2.line_total)
                  FROM order_items oi2
                 WHERE oi2.order_id = oi.order_id) AS order_total
        FROM order_items oi
        WHERE oi.order_id <= 2000
    """
    windowed = """
        SELECT order_id, product_id, line_total,
               SUM(line_total) OVER (PARTITION BY order_id) AS order_total
        FROM order_items
        WHERE order_id <= 2000
    """
    before_plan = explain(conn, correlated)
    before = timed(conn, correlated, runs=runs)
    after_plan = explain(conn, windowed)
    after = timed(conn, windowed, runs=runs)
    return {
        "name": "Replace a correlated subquery with a window function",
        "lesson": "The correlated subquery re-aggregates order_items once per "
                  "row. A single SUM(...) OVER (PARTITION BY order_id) computes "
                  "the same totals in one pass.",
        "before_plan": before_plan, "after_plan": after_plan,
        "before": before, "after": after,
    }


def scenario_covering_index(conn, runs):
    """A grouped aggregate that benefits from a covering index."""
    sql = """
        SELECT product_id, SUM(quantity) AS units, SUM(line_total) AS revenue
        FROM order_items
        GROUP BY product_id
    """
    before_plan = explain(conn, sql)
    before = timed(conn, sql, runs=runs)

    # covering index: planner can satisfy the query from the index alone
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_cover "
        "ON order_items(product_id, quantity, line_total)"
    )
    conn.execute("ANALYZE")
    after_plan = explain(conn, sql)
    after = timed(conn, sql, runs=runs)
    return {
        "name": "Add a covering index for a grouped aggregate",
        "lesson": "Grouping by product_id over the whole table scans every row. "
                  "A covering index on (product_id, quantity, line_total) lets "
                  "the planner aggregate straight from the index in order.",
        "before_plan": before_plan, "after_plan": after_plan,
        "before": before, "after": after,
    }


def write_report(results, path="results.md"):
    lines = ["# SQL optimization results\n"]
    lines.append(
        "_Generated by `scripts/optimize_demo.py`. Times are the median of "
        "several runs on the generated dataset; absolute numbers vary by "
        "machine, but the plan changes and relative speedups are the point._\n"
    )
    for i, r in enumerate(results, 1):
        speedup = r["before"] / r["after"] if r["after"] > 0 else float("inf")
        lines.append(f"## {i}. {r['name']}\n")
        lines.append(f"{r['lesson']}\n")
        lines.append(f"**Before — {r['before'] * 1000:.2f} ms**\n")
        lines.append("```\n" + "\n".join(r["before_plan"]) + "\n```\n")
        lines.append(f"**After — {r['after'] * 1000:.2f} ms**\n")
        lines.append("```\n" + "\n".join(r["after_plan"]) + "\n```\n")
        lines.append(f"**Result: {speedup:.1f}x faster**\n")
    with open(path, "w") as fh:
        fh.write("\n".join(lines))
    print(f"\nWrote {path}")


def run_all(runs):
    if not os.path.exists(DB_PATH):
        raise SystemExit(
            f"{DB_PATH} not found — build it first: python scripts/build_db.py"
        )
    conn = sqlite3.connect(DB_PATH)

    scenarios = [
        scenario_index_on_join,
        scenario_rewrite_correlated_subquery,
        scenario_covering_index,
    ]
    results = [s(conn, runs) for s in scenarios]
    conn.close()

    print("=" * 74)
    print("SQL OPTIMIZATION SHOWCASE".center(74))
    print("=" * 74)
    for i, r in enumerate(results, 1):
        speedup = r["before"] / r["after"] if r["after"] > 0 else float("inf")
        print(f"\n[{i}] {r['name']}")
        print(f"    {r['lesson']}")
        print(f"\n    BEFORE  ({r['before'] * 1000:8.2f} ms)")
        print(f"        {fmt_plan(r['before_plan'])}")
        print(f"\n    AFTER   ({r['after'] * 1000:8.2f} ms)")
        print(f"        {fmt_plan(r['after_plan'])}")
        print(f"\n    => {speedup:.1f}x faster")
        print("-" * 74)
    write_report(results)
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3, help="timed runs per query (median)")
    args = ap.parse_args()
    run_all(args.runs)
