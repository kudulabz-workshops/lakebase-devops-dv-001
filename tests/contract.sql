-- The app's contract with the database: every query the app runs, exactly as it runs them.
-- The pipeline runs each one against the PR branch. If a migration breaks one, the PR goes red
-- and cannot merge. The app (app/app.py) reads this same file, so the two never drift apart.
-- Add a block here whenever the app learns a new query.

-- name: customer list
SELECT customer_id, full_name, email, country
FROM app.customers
ORDER BY customer_id
LIMIT 20;

-- name: customer lookup by email
SELECT customer_id, full_name
FROM app.customers
WHERE email = 'paul.sato@example.com';

-- name: order history
SELECT o.order_id, o.status, o.ordered_at, sum(i.quantity * i.unit_price_usd) AS total_usd
FROM app.orders o
JOIN app.order_items i USING (order_id)
WHERE o.customer_id = 1
GROUP BY o.order_id, o.status, o.ordered_at
ORDER BY o.ordered_at DESC;

-- name: revenue by country
SELECT c.country, count(DISTINCT o.order_id) AS orders, sum(i.quantity * i.unit_price_usd) AS revenue_usd
FROM app.orders o
JOIN app.customers c USING (customer_id)
JOIN app.order_items i USING (order_id)
WHERE o.status IN ('PAID', 'SHIPPED')
GROUP BY c.country
ORDER BY revenue_usd DESC;

-- name: low stock
SELECT sku, name, stock
FROM app.products
WHERE stock < 10
ORDER BY stock;
