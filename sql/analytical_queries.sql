-- analytical_queries.sql
-- A reference set of analytical SQL against the showcase schema
-- (customers, products, orders, order_items). These demonstrate the
-- window-function / CTE patterns that real reporting work relies on.
-- Run any of them with: sqlite3 data/retail_large.db < analytical_queries.sql
-- (or paste individually). They are written in portable SQL; the same
-- patterns run on BigQuery and MariaDB.

-- 1. Monthly revenue with month-over-month growth (window LAG)
WITH monthly AS (
    SELECT substr(o.order_date, 1, 7) AS month,
           SUM(oi.line_total)         AS revenue
    FROM orders o
    JOIN order_items oi ON oi.order_id = o.order_id
    GROUP BY month
)
SELECT month,
       ROUND(revenue, 2) AS revenue,
       ROUND(revenue - LAG(revenue) OVER (ORDER BY month), 2) AS mom_change,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
             / LAG(revenue) OVER (ORDER BY month), 1) AS mom_pct
FROM monthly
ORDER BY month;

-- 2. Top 3 products by revenue within each category (ranked window)
WITH product_rev AS (
    SELECT p.category,
           p.product_id,
           SUM(oi.line_total) AS revenue
    FROM products p
    JOIN order_items oi ON oi.product_id = p.product_id
    GROUP BY p.category, p.product_id
)
SELECT category, product_id, ROUND(revenue, 2) AS revenue, rnk
FROM (
    SELECT category, product_id, revenue,
           RANK() OVER (PARTITION BY category ORDER BY revenue DESC) AS rnk
    FROM product_rev
)
WHERE rnk <= 3
ORDER BY category, rnk;

-- 3. Customer spend deciles (NTILE) — segment customers by lifetime value
WITH spend AS (
    SELECT o.customer_id, SUM(oi.line_total) AS lifetime_spend
    FROM orders o
    JOIN order_items oi ON oi.order_id = o.order_id
    GROUP BY o.customer_id
)
SELECT customer_id,
       ROUND(lifetime_spend, 2) AS lifetime_spend,
       NTILE(10) OVER (ORDER BY lifetime_spend DESC) AS spend_decile
FROM spend
ORDER BY lifetime_spend DESC
LIMIT 20;

-- 4. Running cumulative revenue over time (window SUM with frame)
WITH daily AS (
    SELECT o.order_date AS day, SUM(oi.line_total) AS revenue
    FROM orders o
    JOIN order_items oi ON oi.order_id = o.order_id
    GROUP BY o.order_date
)
SELECT day,
       ROUND(revenue, 2) AS revenue,
       ROUND(SUM(revenue) OVER (ORDER BY day
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 2) AS cumulative
FROM daily
ORDER BY day
LIMIT 30;

-- 5. Each segment's share of total revenue (window over grouped totals)
WITH seg AS (
    SELECT c.segment, SUM(oi.line_total) AS revenue
    FROM customers c
    JOIN orders o      ON o.customer_id = c.customer_id
    JOIN order_items oi ON oi.order_id = o.order_id
    GROUP BY c.segment
)
SELECT segment,
       ROUND(revenue, 2) AS revenue,
       ROUND(100.0 * revenue / SUM(revenue) OVER (), 1) AS pct_of_total
FROM seg
ORDER BY revenue DESC;
