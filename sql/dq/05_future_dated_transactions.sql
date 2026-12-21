SELECT COALESCE(SUM(date(ts) > :load_date), 0) AS violations, COUNT(*) AS total
FROM transactions
