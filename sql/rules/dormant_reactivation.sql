-- Dormant reactivation: a gap of :dormant_days without transactions (LAG),
-- then at least :min_count transactions within :burst_days.
WITH gaps AS (
    SELECT account_id, ts,
           julianday(ts) - julianday(LAG(ts) OVER (PARTITION BY account_id ORDER BY ts)) AS gap_days
    FROM clean_transactions
)
SELECT g.account_id, g.ts AS alert_ts, g.gap_days, COUNT(*) AS n_txn, ROUND(SUM(t.amount), 2) AS amount
FROM gaps g
JOIN clean_transactions t ON t.account_id = g.account_id
                         AND julianday(t.ts) BETWEEN julianday(g.ts) AND julianday(g.ts) + :burst_days
WHERE g.gap_days >= :dormant_days
GROUP BY g.account_id, g.ts
HAVING COUNT(*) >= :min_count
