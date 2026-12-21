-- Velocity: daily activity per account. prior_days = how many active days the account
-- had before this one (window function); the rolling median itself is computed in pandas
-- because SQLite has no MEDIAN.
WITH daily AS (
    SELECT account_id, date(ts) AS day, COUNT(*) AS n_txn, ROUND(SUM(amount), 2) AS total
    FROM clean_transactions
    GROUP BY account_id, date(ts)
)
SELECT *, ROW_NUMBER() OVER (PARTITION BY account_id ORDER BY day) - 1 AS prior_days
FROM daily
ORDER BY account_id, day
