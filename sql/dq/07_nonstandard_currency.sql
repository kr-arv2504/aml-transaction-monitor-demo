-- Currency code outside the reference list (wrong case, free text, empty).
SELECT COALESCE(SUM(currency IS NULL OR currency NOT IN ('PLN', 'EUR', 'USD', 'GBP', 'CZK')), 0) AS violations,
       COUNT(*) AS total
FROM transactions
