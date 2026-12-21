"""Synthetic customers / accounts / transactions.

Two things are planted on purpose:
  * suspicious scenarios (labels go to a separate frame the rules never read);
  * data-quality defects for dq_checks to find.
Scenario parameters are deliberately wider than the rule thresholds in config.json,
so some planted cases are missed and recall is not a trivial 100%.
"""
import numpy as np
import pandas as pd

COUNTRY_CCY = {"PL": "PLN", "DE": "EUR", "FR": "EUR", "GB": "GBP", "US": "USD", "CZ": "CZK"}
SEGMENT_MU = {"retail": 5.5, "sme": 6.5, "corporate": 7.5}  # log-mean of transaction amount
DAY = 86400
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def _ids(prefix, n):
    return [f"{prefix}{i:05d}" for i in range(1, n + 1)]


def _dates(days_since_2015):
    return (pd.Timestamp("2015-01-01") + pd.to_timedelta(days_since_2015, unit="D")).strftime("%Y-%m-%d")


def _profile_weights(profile, key, categories, defaults):
    configured = profile.get(key)
    if configured is None:
        return [defaults[category] for category in categories]
    if set(configured) != set(categories):
        raise ValueError(f"{key} must specify exactly: {', '.join(categories)}")
    weights = [float(configured[category]) for category in categories]
    if any(weight < 0 for weight in weights) or not np.isclose(sum(weights), 1.0):
        raise ValueError(f"{key} weights must be non-negative and sum to 1")
    return weights


def generate(n_customers=2000, n_accounts=3000, n_transactions=100_000, seed=42, data_profile=None):
    """Return dict of DataFrames: customers, accounts, transactions, injected_label."""
    rng = np.random.default_rng(seed)
    data_profile = data_profile or {}
    countries = list(COUNTRY_CCY)
    segments = list(SEGMENT_MU)
    risk_categories = ["low", "medium", "high"]
    country_weights = _profile_weights(
        data_profile, "country_weights", countries, {country: 1 / len(countries) for country in countries})
    segment_weights = _profile_weights(
        data_profile, "segment_weights", segments, {"retail": 0.7, "sme": 0.2, "corporate": 0.1})
    risk_weights = _profile_weights(
        data_profile, "risk_category_weights", risk_categories, {"low": 0.7, "medium": 0.25, "high": 0.05})

    cust_open = rng.integers(0, 3600, n_customers)
    customers = pd.DataFrame({
        "customer_id": _ids("C", n_customers),
        "country": rng.choice(countries, n_customers,
                               p=None if np.allclose(country_weights, 1 / len(countries)) else country_weights),
        "segment": rng.choice(segments, n_customers, p=segment_weights),
        "opened_date": _dates(cust_open),
        "risk_category": rng.choice(risk_categories, n_customers, p=risk_weights),
    })

    owner = rng.integers(0, n_customers, n_accounts)
    # account opens after its customer, before the transaction year (2025)
    acc_open = cust_open[owner] + (rng.random(n_accounts) * (3650 - cust_open[owner])).astype(int)
    accounts = pd.DataFrame({
        "account_id": _ids("A", n_accounts),
        "customer_id": customers["customer_id"].to_numpy()[owner],
        "opened_date": _dates(acc_open),
        "status": rng.choice(["active", "closed"], n_accounts, p=[0.95, 0.05]),
    })
    mu = customers["segment"].map(SEGMENT_MU).to_numpy(dtype=float)[owner]
    home_ccy = customers["country"].map(COUNTRY_CCY).to_numpy(dtype=object)[owner]

    # --- normal activity: a few very busy accounts, many quiet ones
    weights = rng.pareto(2.0, n_accounts) + 0.1
    acc = rng.choice(n_accounts, n_transactions, p=weights / weights.sum())
    tx = pd.DataFrame({
        "acc": acc,
        "sec": rng.integers(0, 365 * DAY, n_transactions),  # seconds since 2025-01-01
        "amount": rng.lognormal(mu[acc], 1.0),
        "type": rng.choice(["credit", "debit"], n_transactions).astype(object),
        "scenario": None,
    })

    # --- planted scenarios, each on its own set of accounts
    spare = iter(rng.permutation(n_accounts))

    def take(share):
        return [int(next(spare)) for _ in range(max(2, round(n_transactions * share)))]

    def side():
        return str(rng.choice(["credit", "debit"]))

    rows = []
    for a in take(0.0006):  # 2-6 credits at 90-99.9% of 10 000 within 3 days
        start = rng.integers(0, 360 * DAY)
        for _ in range(rng.integers(2, 7)):
            rows.append((a, start + rng.integers(0, 3 * DAY), rng.uniform(9000, 9990), "credit", "structuring"))
    for a in take(0.0004):  # 6-25 ordinary-sized transactions in one day
        day = rng.integers(180, 365)
        for _ in range(rng.integers(6, 26)):
            rows.append((a, day * DAY + rng.integers(0, DAY), rng.lognormal(mu[a], 1.0), side(), "velocity"))
    for a in take(0.0008):  # large credit, 90-100% of it leaves 1-35 hours later
        t, amount = rng.integers(0, 363 * DAY), rng.uniform(20_000, 80_000)
        rows.append((a, t, amount, "credit", "pass_through"))
        rows.append((a, t + rng.integers(1, 36) * 3600, amount * rng.uniform(0.90, 1.0), "debit", "pass_through"))
    dormant = take(0.0004)
    for a in dormant:  # silent since March, then 3-10 transactions within 5 days
        start = rng.integers(250, 355) * DAY
        for _ in range(rng.integers(3, 11)):
            rows.append((a, start + rng.integers(0, 5 * DAY), rng.lognormal(mu[a], 1.0), side(),
                         "dormant_reactivation"))

    tx = pd.concat([tx, pd.DataFrame(rows, columns=tx.columns)], ignore_index=True)
    went_quiet = tx["acc"].isin(dormant) & tx["scenario"].isna() & (tx["sec"] >= 60 * DAY)
    tx = tx[~went_quiet].sort_values(["sec", "acc"], kind="stable").reset_index(drop=True)

    n = len(tx)
    acc = tx["acc"].to_numpy(dtype=int)
    stamps = pd.Timestamp("2025-01-01") + pd.to_timedelta(tx["sec"].to_numpy(dtype="int64"), unit="s")
    transactions = pd.DataFrame({
        "transaction_id": [f"T{i:07d}" for i in range(1, n + 1)],
        "account_id": accounts["account_id"].to_numpy(dtype=object)[acc],
        "ts": list(stamps.strftime(TS_FORMAT)),
        "amount": tx["amount"].to_numpy(dtype=float).round(2),
        "currency": np.where(rng.random(n) < 0.9, home_ccy[acc], "EUR"),
        "type": tx["type"].to_numpy(dtype=object),
        "counterparty_country": rng.choice(list(COUNTRY_CCY), n),
    })
    planted = tx["scenario"].notna().to_numpy()
    injected_label = transactions.loc[planted, ["transaction_id", "account_id"]].assign(
        scenario=tx.loc[planted, "scenario"].to_numpy()).reset_index(drop=True)

    # --- data-quality defects, each on its own random rows
    dirty = iter(rng.permutation(n))

    def pick(share):
        return [int(next(dirty)) for _ in range(max(1, int(n * share)))]

    transactions.loc[pick(0.0015), "amount"] = np.nan
    transactions.loc[pick(0.0015), "amount"] = 0.0
    i = pick(0.002)
    transactions.loc[i, "amount"] = -transactions.loc[i, "amount"]
    transactions.loc[i, "type"] = "credit"
    transactions.loc[pick(0.002), "account_id"] = "A99999"  # no such account
    i = pick(0.001)
    future = pd.Timestamp("2026-01-02") + pd.to_timedelta(rng.integers(0, 60 * DAY, len(i)), unit="s")
    transactions.loc[i, "ts"] = list(future.strftime(TS_FORMAT))
    i = pick(0.005)
    transactions.loc[i, "currency"] = rng.choice(["eur", "EURO", "US$", "pln", ""], len(i))
    transactions = pd.concat([transactions, transactions.loc[pick(0.002)]], ignore_index=True)

    late = rng.choice(n_accounts, max(1, n_accounts // 100), replace=False)
    accounts.loc[late, "opened_date"] = "2025-07-01"  # later than the account's first transaction

    return {"customers": customers, "accounts": accounts,
            "transactions": transactions, "injected_label": injected_label}


def append_transactions(frames, count, seed=43):
    """Append valid ordinary transactions while preserving the original snapshot rows."""
    if count < 0:
        raise ValueError("count must be non-negative")
    if count == 0:
        return frames

    rng = np.random.default_rng(seed)
    customers = frames["customers"].set_index("customer_id")
    account_data = frames["accounts"].copy()
    account_data["country"] = account_data["customer_id"].map(customers["country"])
    account_data["segment"] = account_data["customer_id"].map(customers["segment"])
    selected = rng.integers(0, len(account_data), count)
    chosen = account_data.iloc[selected].reset_index(drop=True)
    segment_mu = chosen["segment"].map(SEGMENT_MU).to_numpy(dtype=float)
    home_currency = chosen["country"].map(COUNTRY_CCY).to_numpy(dtype=object)
    seconds = rng.integers(0, 365 * DAY, count)
    timestamps = pd.Timestamp("2025-01-01") + pd.to_timedelta(seconds, unit="s")
    existing_ids = frames["transactions"]["transaction_id"].dropna().astype(str)
    last_id = max((int(value[1:]) for value in existing_ids if value.startswith("T") and value[1:].isdigit()),
                  default=0)
    extra = pd.DataFrame({
        "transaction_id": [f"T{i:07d}" for i in range(last_id + 1, last_id + count + 1)],
        "account_id": chosen["account_id"].to_numpy(),
        "ts": timestamps.strftime(TS_FORMAT),
        "amount": np.round(rng.lognormal(segment_mu, 1.0), 2),
        "currency": np.where(rng.random(count) < 0.9, home_currency, "EUR"),
        "type": rng.choice(["credit", "debit"], count),
        "counterparty_country": rng.choice(list(COUNTRY_CCY), count),
    })
    result = dict(frames)
    result["transactions"] = pd.concat([frames["transactions"], extra], ignore_index=True)
    return result
