-- Input for the monitoring rules: raw transactions minus rows the DQ checks flag as unusable.
-- Duplicates keep their first copy; missing/zero/negative amounts, orphans and future dates are dropped.
SELECT t.*
FROM transactions t
JOIN accounts a ON a.account_id = t.account_id
WHERE t.rowid IN (SELECT MIN(rowid) FROM transactions GROUP BY transaction_id)
  AND t.amount > 0
  AND date(t.ts) <= :load_date
