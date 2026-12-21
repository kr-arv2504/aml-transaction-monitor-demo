import pytest

from src import dq_checks

from .conftest import add_accounts, add_transactions

# One hand-made dataset; every row except the first exists to break exactly the checks named next to it.
EXPECTED = {
    "duplicate_transaction_ids": 1,
    "missing_or_zero_amount": 2,
    "negative_credit_amount": 1,
    "orphan_transactions": 1,
    "future_dated_transactions": 1,
    "account_opened_after_first_transaction": 1,
    "nonstandard_currency": 1,
}


@pytest.fixture
def report(conn):
    add_accounts(conn, ("A1", "2020-01-01"), ("A2", "2025-06-01"))
    add_transactions(
        conn,
        ("T1", "A1", "2025-01-10 10:00:00", 100.0, "credit"),  # clean
        ("T1", "A1", "2025-01-10 10:00:00", 100.0, "credit"),  # duplicate id
        ("T2", "A1", "2025-02-01 10:00:00", None, "debit"),    # missing amount
        ("T3", "A1", "2025-02-02 10:00:00", 0.0, "debit"),     # zero amount
        ("T4", "A1", "2025-03-01 10:00:00", -50.0, "credit"),  # negative credit
        ("T5", "A9", "2025-03-02 10:00:00", 10.0, "debit"),    # orphan: no account A9
        ("T6", "A1", "2026-05-01 10:00:00", 10.0, "debit"),    # after load date
        ("T7", "A2", "2025-01-05 10:00:00", 10.0, "debit", "eur"),  # before A2 opened + bad currency
    )
    return dq_checks.run(conn, load_date="2025-12-31").set_index("check_name")


@pytest.mark.parametrize("check, violations", EXPECTED.items())
def test_check_counts_violations(report, check, violations):
    assert report.loc[check, "violations"] == violations


def test_every_sql_check_has_a_test(report):
    assert set(report.index) == set(EXPECTED)


def test_share_uses_the_right_denominator(report, conn):
    assert report.loc["duplicate_transaction_ids", "share"] == 1 / 8  # of transactions
    assert report.loc["account_opened_after_first_transaction", "share"] == 1 / 2  # of accounts
    assert conn.execute("SELECT COUNT(*) FROM dq_report").fetchone()[0] == len(EXPECTED)
