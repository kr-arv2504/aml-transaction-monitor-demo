-- Unit here is the account, not the transaction.
SELECT COALESCE(SUM(a.opened_date > (SELECT MIN(date(t.ts)) FROM transactions t
                                     WHERE t.account_id = a.account_id)), 0) AS violations,
       COUNT(*) AS total
FROM accounts a
