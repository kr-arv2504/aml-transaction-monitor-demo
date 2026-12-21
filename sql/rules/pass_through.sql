-- Pass-through: a large credit and a debit of almost the same amount within :window_hours.
SELECT c.account_id, c.ts AS alert_ts, c.amount, d.amount AS amount_out,
       (julianday(d.ts) - julianday(c.ts)) * 24 AS hours
FROM clean_transactions c
JOIN clean_transactions d ON d.account_id = c.account_id
                         AND d.type = 'debit'
                         AND julianday(d.ts) > julianday(c.ts)
                         AND julianday(d.ts) <= julianday(c.ts) + :window_hours / 24.0
                         AND d.amount BETWEEN c.amount * (1 - :tolerance) AND c.amount
WHERE c.type = 'credit' AND c.amount >= :min_amount
