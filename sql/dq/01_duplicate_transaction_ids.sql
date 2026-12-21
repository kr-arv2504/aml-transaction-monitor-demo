-- Extra rows sharing a transaction_id (a triple counts as 2 violations).
SELECT COUNT(*) - COUNT(DISTINCT transaction_id) AS violations, COUNT(*) AS total
FROM transactions
