SELECT COALESCE(SUM(type = 'credit' AND amount < 0), 0) AS violations, COUNT(*) AS total
FROM transactions
