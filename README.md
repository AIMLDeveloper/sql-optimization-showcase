# SQL Optimization Showcase

**Measurable query optimization: EXPLAIN plans and timings, before and after.**

This project builds a realistic retail dataset (~120k orders, ~360k line items)
and demonstrates three core optimization techniques on it, each with the
execution plan and wall-clock time *before* and *after* the change. It also
ships a reference set of analytical queries (window functions, CTEs, ranking)
of the kind reporting work depends on.

It uses only the Python standard library, so it builds and runs with **no
installs**.

> The techniques shown — covering indexes, indexing foreign keys behind
> lookups, and replacing correlated subqueries with window functions — transfer
> directly to BigQuery and MariaDB. SQLite is used here purely because it is
> dependency-free and exposes `EXPLAIN QUERY PLAN` cleanly.

---

## What it demonstrates

Representative results from one run (`results.md` is regenerated each time;
absolute times vary by machine, but the plan changes and relative speedups are
the point):

| # | Optimization | Plan change | Speedup |
|---|--------------|-------------|---------|
| 1 | Index the foreign keys behind a point lookup | full scan of all orders → covering-index lookup | ~1500x |
| 2 | Replace a correlated subquery with a window function | per-row re-aggregation → single partitioned pass | plan simplified |
| 3 | Add a covering index for a grouped aggregate | table scan + temp B-tree → aggregate straight from the index | ~5x |

The dramatic case (1) is the everyday one: totalling a single customer's spend
without an index on `orders(customer_id)` scans every order in the table. With
the index, the planner goes straight to that customer's rows. The plan shifts
from `SCAN` to `SEARCH ... USING INDEX`, and the query goes from tens of
milliseconds to effectively instant.

---

## Quickstart

```bash
# 1. build the dataset (standard library only)
python scripts/build_db.py            # ~120k orders; --orders to change size

# 2. run the optimization demo (prints plans + timings, writes results.md)
python scripts/optimize_demo.py       # --runs N to average more timings

# 3. run the reference analytical queries
sqlite3 data/retail_large.db < sql/analytical_queries.sql
```

### Tests

```bash
python scripts/test_optimizations.py   # or: pytest -q
```

The tests assert the important property of any optimization: it changes the
*plan* (verified against `EXPLAIN QUERY PLAN`) **without changing the result**.

---

## The optimizations, explained

**1. Index the foreign keys behind a point lookup.** A query filtering
`orders` by `customer_id` with no index must scan the whole table, then look up
each matching order's items. Indexing `orders(customer_id)` and
`order_items(order_id)` turns both steps into targeted lookups. This is the
single highest-leverage fix in most schemas: index the columns you filter and
join on.

**2. Replace a correlated subquery with a window function.** Computing an
order-level total *per line* via a correlated subquery re-runs the aggregation
once for every row. `SUM(line_total) OVER (PARTITION BY order_id)` computes the
same totals in one pass over the data. The result is identical (the test proves
it); the work is not.

**3. Add a covering index for a grouped aggregate.** `GROUP BY product_id` over
the whole table scans every row and builds a temporary B-tree to group. A
covering index on `(product_id, quantity, line_total)` holds everything the
query needs, in order, so the planner aggregates straight from the index — no
table access, no temp structure.

---

## Reference analytical queries (`sql/analytical_queries.sql`)

Portable SQL demonstrating common reporting patterns:

1. **Monthly revenue with month-over-month growth** — `LAG` window
2. **Top 3 products per category** — `RANK() OVER (PARTITION BY ...)`
3. **Customer lifetime-value deciles** — `NTILE(10)`
4. **Running cumulative revenue** — windowed `SUM` with an explicit frame
5. **Each segment's share of total revenue** — window aggregate over grouped totals

All are written so they run unchanged on BigQuery and MariaDB.

---

## Project layout

```
scripts/
  build_db.py            build + populate the (initially un-indexed) dataset
  optimize_demo.py       run all scenarios, print plans + timings, write results.md
  test_optimizations.py  assert each optimization changes the plan, not the result
sql/
  analytical_queries.sql reference window-function / CTE queries
```

## Notes

- The dataset is generated, so it contains no real or sensitive data.
- SQLite's planner is simpler than BigQuery's or MariaDB's, so the *shape* of
  the win (scan → index, subquery → single pass) is the transferable lesson
  rather than the exact multipliers. On a columnar warehouse the same
  principles show up as partition pruning and avoiding repeated scans.
