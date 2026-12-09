-- Data checks: each query returns ONE number, the count of bad rows. Anything but 0 fails the PR.

-- name: every order has a customer
SELECT count(*) FROM app.orders o
WHERE NOT EXISTS (SELECT 1 FROM app.customers c WHERE c.customer_id = o.customer_id);

-- name: every order has at least one item
SELECT count(*) FROM app.orders o
WHERE NOT EXISTS (SELECT 1 FROM app.order_items i WHERE i.order_id = o.order_id);

-- name: prices are positive
SELECT count(*) FROM app.products WHERE price_usd <= 0;

-- name: no customers lost
SELECT CASE WHEN count(*) >= 500 THEN 0 ELSE 500 - count(*) END FROM app.customers;
