SELECT COALESCE(SUM(amount IS NULL OR amount = 0), 0) AS violations, COUNT(*) AS total
FROM transactions
