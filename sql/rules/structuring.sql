-- Structuring: several credits just below a threshold within a short window.
-- For every near-threshold credit, count the near-threshold credits of the same account
-- in the :window_days that follow it.
WITH near AS (
    SELECT transaction_id, account_id, ts, amount
    FROM clean_transactions
    WHERE type = 'credit' AND amount >= :threshold * :band AND amount < :threshold
)
SELECT a.account_id, a.ts AS alert_ts, COUNT(*) AS n_txn, ROUND(SUM(b.amount), 2) AS amount
FROM near a
JOIN near b ON b.account_id = a.account_id
           AND julianday(b.ts) BETWEEN julianday(a.ts) AND julianday(a.ts) + :window_days
GROUP BY a.transaction_id
HAVING COUNT(*) >= :min_count
