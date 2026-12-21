import sqlite3

import pytest

from src.load_db import create_schema


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    yield connection
    connection.close()


def add_accounts(conn, *accounts):
    """accounts: (account_id, opened_date)"""
    conn.executemany("INSERT INTO accounts VALUES (?, 'C1', ?, 'active')", accounts)


def add_transactions(conn, *transactions):
    """transactions: (transaction_id, account_id, ts, amount, type) or the same + currency"""
    rows = [t if len(t) == 6 else (*t, "PLN") for t in transactions]
    conn.executemany(
        "INSERT INTO transactions (transaction_id, account_id, ts, amount, type, currency) VALUES (?, ?, ?, ?, ?, ?)",
        rows)
