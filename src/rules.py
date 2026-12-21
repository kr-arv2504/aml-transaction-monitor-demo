"""Monitoring rules. Each rule = a query in sql/rules/ + thresholds from config.json.

Every rule function returns a frame with account_id, alert_ts, amount, explanation.
"""
import pandas as pd

from .load_db import sql

ALERT_COLUMNS = ["rule", "account_id", "alert_ts", "amount", "explanation"]


def build_clean(conn, load_date):
    """(Re)build clean_transactions, the only transaction table the rules read."""
    conn.execute("DROP TABLE IF EXISTS clean_transactions")
    conn.execute("CREATE TABLE clean_transactions AS " + sql("clean_transactions"), {"load_date": load_date})
    conn.execute("CREATE INDEX idx_clean_account_ts ON clean_transactions(account_id, ts)")


def _query(conn, rule, params):
    return pd.read_sql(sql(f"rules/{rule}"), conn, params=params)


def structuring(conn, p):
    df = _query(conn, "structuring", p)
    df["explanation"] = [
        f"{r.n_txn} credits at {p['band']:.0%}-100% of the {p['threshold']:,.0f} threshold "
        f"within {p['window_days']} days, total {r.amount:,.2f}" for r in df.itertuples()]
    return df


def velocity(conn, p):
    df = _query(conn, "velocity", {})
    by_account = df.groupby("account_id")

    def own_median(column):  # median of the account's previous active days, current day excluded
        return by_account[column].transform(
            lambda s: s.shift(1).rolling(p["history_days"], min_periods=1).median())

    df["median_n"], df["median_total"] = own_median("n_txn"), own_median("total")
    by_count = (df["n_txn"] >= p["min_count"]) & (df["n_txn"] >= p["count_multiplier"] * df["median_n"])
    by_amount = (df["total"] >= p["min_amount"]) & (df["total"] >= p["amount_multiplier"] * df["median_total"])
    df["trigger"] = by_count.map({True: "count", False: "amount"})
    df = df[(by_count | by_amount) & (df["prior_days"] >= p["min_history_days"])].copy()
    df["explanation"] = [
        f"{r.n_txn} txns / {r.total:,.2f} in one day vs own median "
        f"{r.median_n:.0f} txns / {r.median_total:,.2f} per active day (trigger: {r.trigger})"
        for r in df.itertuples()]
    return df.rename(columns={"day": "alert_ts", "total": "amount"})


def pass_through(conn, p):
    df = _query(conn, "pass_through", p)
    df["explanation"] = [
        f"credit {r.amount:,.2f} followed by debit {r.amount_out:,.2f} "
        f"({r.amount_out / r.amount:.0%}) after {r.hours:.1f} h" for r in df.itertuples()]
    return df


def dormant_reactivation(conn, p):
    df = _query(conn, "dormant_reactivation", p)
    df["explanation"] = [
        f"{r.n_txn} txns within {p['burst_days']} days after {r.gap_days:.0f} days of inactivity"
        for r in df.itertuples()]
    return df


RULES = {"structuring": structuring, "velocity": velocity,
         "pass_through": pass_through, "dormant_reactivation": dormant_reactivation}


def run(conn, config, clean_ready=False):
    """Run every rule and store alerts: one per (rule, account), the hit with the largest amount."""
    if not clean_ready:
        build_clean(conn, config["load_date"])
    frames = []
    for name, rule in RULES.items():
        hits = rule(conn, config["rules"][name]).assign(rule=name)
        frames.append(hits.sort_values("amount", ascending=False).drop_duplicates("account_id")[ALERT_COLUMNS])
    alerts = pd.concat(frames, ignore_index=True)
    conn.execute("DELETE FROM alerts")
    alerts.to_sql("alerts", conn, if_exists="append", index=False)
    conn.commit()
    return alerts
