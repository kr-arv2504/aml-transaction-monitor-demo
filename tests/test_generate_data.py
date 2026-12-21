import pandas as pd

from src.generate_data import append_transactions, generate

SMALL = dict(n_customers=50, n_accounts=80, n_transactions=2000)


def test_same_seed_gives_identical_data():
    first, second = generate(**SMALL, seed=1), generate(**SMALL, seed=1)
    for table in first:
        pd.testing.assert_frame_equal(first[table], second[table])


def test_different_seed_gives_different_data():
    assert not generate(**SMALL, seed=1)["transactions"].equals(generate(**SMALL, seed=2)["transactions"])


def test_labels_are_kept_out_of_transactions():
    data = generate(**SMALL, seed=1)
    assert "scenario" not in data["transactions"].columns
    assert set(data["injected_label"]["scenario"]) == {
        "structuring", "velocity", "pass_through", "dormant_reactivation"}


def test_data_profile_can_shift_customer_mix():
    profile = {
        "country_weights": {"PL": 1, "DE": 0, "FR": 0, "GB": 0, "US": 0, "CZ": 0},
        "segment_weights": {"retail": 0, "sme": 0, "corporate": 1},
        "risk_category_weights": {"low": 0, "medium": 0, "high": 1},
    }
    customers = generate(**SMALL, seed=3, data_profile=profile)["customers"]
    assert set(customers["country"]) == {"PL"}
    assert set(customers["segment"]) == {"corporate"}
    assert set(customers["risk_category"]) == {"high"}


def test_appended_transactions_preserve_snapshot_and_repeat():
    original = generate(**SMALL, seed=4)
    first = append_transactions(original, 25, seed=5)
    second = append_transactions(original, 25, seed=5)
    assert len(first["transactions"]) == len(original["transactions"]) + 25
    pd.testing.assert_frame_equal(first["transactions"].tail(25), second["transactions"].tail(25))
    pd.testing.assert_frame_equal(first["transactions"].iloc[:len(original["transactions"])],
                                  original["transactions"])
    assert first["transactions"]["transaction_id"].tail(25).is_unique
