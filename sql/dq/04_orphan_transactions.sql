-- Transactions whose account_id is not in accounts.
SELECT COUNT(*) - COUNT(a.account_id) AS violations, COUNT(*) AS total
FROM transactions t
LEFT JOIN accounts a ON a.account_id = t.account_id
