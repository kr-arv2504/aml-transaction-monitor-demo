DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS accounts;
DROP TABLE IF EXISTS transactions;
DROP TABLE IF EXISTS injected_label;
DROP TABLE IF EXISTS dq_report;
DROP TABLE IF EXISTS alerts;

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY, country TEXT, segment TEXT, opened_date TEXT, risk_category TEXT
);
CREATE TABLE accounts (
    account_id TEXT PRIMARY KEY, customer_id TEXT REFERENCES customers, opened_date TEXT, status TEXT
);
-- Raw landing table: no keys or constraints on purpose, it has to accept dirty data
-- so the DQ checks can count the defects instead of the load failing on them.
CREATE TABLE transactions (
    transaction_id TEXT, account_id TEXT, ts TEXT, amount REAL,
    currency TEXT, type TEXT, counterparty_country TEXT
);
CREATE INDEX idx_tx_account ON transactions(account_id);

-- Ground truth of the generator. Only evaluate.py reads it; rules never do.
CREATE TABLE injected_label (transaction_id TEXT, account_id TEXT, scenario TEXT);

CREATE TABLE dq_report (check_name TEXT, violations INTEGER, total INTEGER, share REAL);
CREATE TABLE alerts (
    alert_id INTEGER PRIMARY KEY, rule TEXT, account_id TEXT, alert_ts TEXT, amount REAL, explanation TEXT
);
