"""Each rule on a tiny hand-made set: A1 must fire, A2 is a near miss and must not.

Thresholds are written out here (not read from config.json) so retuning the config cannot break the tests.
"""
from src import evaluate, rules

from .conftest import add_accounts, add_transactions


def alerted(conn, rule, params, *transactions):
    add_accounts(conn, ("A1", "2020-01-01"), ("A2", "2020-01-01"))
    add_transactions(conn, *transactions)
    rules.build_clean(conn, load_date="2025-12-31")
    return set(rule(conn, params)["account_id"])


def test_structuring(conn):
    params = {"threshold": 10000, "band": 0.9, "window_days": 3, "min_count": 3}
    assert alerted(
        conn, rules.structuring, params,
        ("T1", "A1", "2025-03-01 10:00:00", 9500.0, "credit"),
        ("T2", "A1", "2025-03-02 10:00:00", 9500.0, "credit"),
        ("T3", "A1", "2025-03-03 10:00:00", 9500.0, "credit"),
        ("T4", "A2", "2025-03-01 10:00:00", 9500.0, "credit"),
        ("T5", "A2", "2025-03-02 10:00:00", 9500.0, "credit"),
        ("T6", "A2", "2025-03-12 10:00:00", 9500.0, "credit"),  # third one is outside the window
    ) == {"A1"}


def test_velocity(conn):
    params = {"history_days": 30, "min_history_days": 5, "count_multiplier": 5, "min_count": 8,
              "amount_multiplier": 20, "min_amount": 5000}
    quiet_days = [(f"Q{acc}{d}", acc, f"2025-03-0{d} 10:00:00", 100.0, "debit")
                  for acc in ("A1", "A2") for d in range(1, 6)]
    burst = [(f"B{i}", "A1", f"2025-03-06 10:{i:02d}:00", 100.0, "debit") for i in range(10)]
    assert alerted(
        conn, rules.velocity, params, *quiet_days, *burst,
        ("N1", "A2", "2025-03-06 10:00:00", 100.0, "debit"),  # A2 just keeps its usual 1 a day
    ) == {"A1"}


def test_pass_through(conn):
    params = {"min_amount": 10000, "window_hours": 24, "tolerance": 0.05}
    assert alerted(
        conn, rules.pass_through, params,
        ("T1", "A1", "2025-03-01 10:00:00", 50000.0, "credit"),
        ("T2", "A1", "2025-03-01 15:00:00", 49000.0, "debit"),
        ("T3", "A2", "2025-03-01 10:00:00", 50000.0, "credit"),
        ("T4", "A2", "2025-03-04 10:00:00", 49000.0, "debit"),  # three days later
    ) == {"A1"}


def test_dormant_reactivation(conn):
    params = {"dormant_days": 180, "burst_days": 7, "min_count": 5}
    burst = [(f"B{d}", "A1", f"2025-09-0{d} 10:00:00", 100.0, "debit") for d in range(1, 6)]
    assert alerted(
        conn, rules.dormant_reactivation, params,
        ("T1", "A1", "2025-01-01 10:00:00", 100.0, "debit"), *burst,
        ("T2", "A2", "2025-01-01 10:00:00", 100.0, "debit"),
        ("T3", "A2", "2025-09-01 10:00:00", 100.0, "debit"),  # wakes up with a single transaction
    ) == {"A1"}


def test_rules_ignore_dirty_rows(conn):
    """Duplicate, orphan, negative and future rows must not reach the rules."""
    add_accounts(conn, ("A1", "2020-01-01"))
    add_transactions(
        conn,
        ("T1", "A1", "2025-03-01 10:00:00", 100.0, "credit"),
        ("T1", "A1", "2025-03-01 10:00:00", 100.0, "credit"),
        ("T2", "A9", "2025-03-01 10:00:00", 100.0, "credit"),
        ("T3", "A1", "2025-03-01 10:00:00", -100.0, "credit"),
        ("T4", "A1", "2026-03-01 10:00:00", 100.0, "credit"),
    )
    rules.build_clean(conn, load_date="2025-12-31")
    assert conn.execute("SELECT transaction_id FROM clean_transactions").fetchall() == [("T1",)]


def test_evaluate_precision_recall(conn):
    conn.executemany("INSERT INTO alerts (rule, account_id) VALUES ('structuring', ?)", [("A1",), ("A2",)])
    conn.executemany("INSERT INTO injected_label VALUES ('T', ?, 'structuring')", [("A1",), ("A3",)])
    row = evaluate.run(conn).iloc[0]
    assert (row["true_positives"], row["false_positives"], row["missed"]) == (1, 1, 1)
    assert row["precision"] == 0.5 and row["recall"] == 0.5
