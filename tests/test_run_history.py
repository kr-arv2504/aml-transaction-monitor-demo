import json

import pandas as pd
import pytest

from src.generate_data import generate
from src.run_all import main
from src.run_history import (
    compare_customer_attributes,
    compare_runs,
    frames_sha256,
    load_snapshot,
    save_snapshot,
)


def test_snapshot_round_trip_and_hash_validation(tmp_path):
    frames = generate(n_customers=30, n_accounts=40, n_transactions=1000, seed=12)
    snapshot = tmp_path / "snapshot"
    manifest = save_snapshot(frames, snapshot, {"seed": 12})

    loaded, loaded_manifest = load_snapshot(snapshot)
    assert loaded_manifest == manifest
    assert frames_sha256(loaded) == manifest["dataset_sha256"]
    for table in frames:
        pd.testing.assert_frame_equal(loaded[table], frames[table], check_dtype=False)

    with (snapshot / "customers.csv").open("a", encoding="utf-8") as file:
        file.write("tampered,row\n")
    with pytest.raises(ValueError, match="hash"):
        load_snapshot(snapshot)


def test_compare_runs_reports_alert_delta_config_and_evidence_gaps():
    baseline = {
        "run_id": "before",
        "dataset_sha256": "same",
        "config": {
            "data_profile": {"segment_weights": {"retail": 0.7}},
            "reference_data": {"blacklist": {"version": "synthetic-watchlist-v1"}},
            "rules": {"velocity": {"multiplier": 5}},
        },
        "summary": {
            "alert_total": 10,
            "alerts_by_rule": {"velocity": 10},
            "alerts_by_customer_profile": [
                {"segment": "retail", "country": "PL", "risk_category": "low", "alerts": 10}],
            "transactions_by_customer_profile": [
                {"segment": "retail", "country": "PL", "risk_category": "low", "transactions": 95}],
            "raw_transactions": 100,
            "clean_transactions": 95,
            "dq_violations_total": 5,
            "dq_violations_by_check": {"bad_amount": 5},
            "customers_by_segment": {"retail": 8, "sme": 2},
            "customers_by_country": {"PL": 8},
            "customers_by_risk_category": {"low": 8},
        },
    }
    current = {
        "run_id": "after",
        "dataset_sha256": "same",
        "config": {
            "data_profile": {"segment_weights": {"retail": 0.5}},
            "reference_data": {"blacklist": {"version": "synthetic-watchlist-v2"}},
            "rules": {"velocity": {"multiplier": 4}},
        },
        "summary": {
            "alert_total": 12,
            "alerts_by_rule": {"velocity": 12},
            "alerts_by_customer_profile": [
                {"segment": "retail", "country": "PL", "risk_category": "low", "alerts": 12}],
            "transactions_by_customer_profile": [
                {"segment": "retail", "country": "PL", "risk_category": "low", "transactions": 95}],
            "raw_transactions": 100,
            "clean_transactions": 95,
            "dq_violations_total": 5,
            "dq_violations_by_check": {"bad_amount": 5},
            "customers_by_segment": {"retail": 6, "sme": 4},
            "customers_by_country": {"PL": 8},
            "customers_by_risk_category": {"low": 8},
        },
    }

    comparison = compare_runs(baseline, current)
    assert comparison["alerts"]["change"] == 2
    assert comparison["alerts"]["change_percent"] == 20.0
    assert comparison["transactions"]["dataset_identical"] is True
    assert comparison["configuration_changes"] == [
        {"parameter": "data_profile.segment_weights.retail", "before": 0.7, "after": 0.5},
        {"parameter": "reference_data.blacklist.version", "before": "synthetic-watchlist-v1",
         "after": "synthetic-watchlist-v2"},
        {"parameter": "rules.velocity.multiplier", "before": 5, "after": 4}]
    assert comparison["rule_changes"] == [comparison["configuration_changes"][-1]]
    assert comparison["reference_data_changes"] == [comparison["configuration_changes"][1]]
    baseline_without_reference = {
        **baseline,
        "config": {key: value for key, value in baseline["config"].items()
                   if key != "reference_data"},
    }
    added_reference = compare_runs(baseline_without_reference, current)
    assert added_reference["reference_data_changes"] == [{
        "parameter": "reference_data",
        "before": None,
        "after": current["config"]["reference_data"],
    }]
    retail_mix = next(
        row for row in comparison["customer_mix"]["distribution_changes"]["segment"]
        if row["category"] == "retail")
    assert retail_mix["category"] == "retail"
    assert retail_mix["change"] == -2
    assert retail_mix["share_change_percentage_points"] == -20.0
    assert comparison["not_available_in_this_demo"]


def test_compare_customer_attributes_reports_segment_and_rating_transitions():
    before = pd.DataFrame([
        {"customer_id": "C1", "country": "PL", "segment": "retail", "risk_category": "low"},
        {"customer_id": "C2", "country": "DE", "segment": "sme", "risk_category": "medium"},
    ])
    after = pd.DataFrame([
        {"customer_id": "C1", "country": "US", "segment": "corporate", "risk_category": "high"},
        {"customer_id": "C2", "country": "DE", "segment": "sme", "risk_category": "medium"},
        {"customer_id": "C3", "country": "FR", "segment": "retail", "risk_category": "low"},
    ])

    changes = compare_customer_attributes(before, after)

    assert changes["matched_customers"] == 2
    assert changes["added_customers"] == 1
    assert changes["removed_customers"] == 0
    assert changes["by_attribute"]["segment"]["changed_customers"] == 1
    assert changes["by_attribute"]["segment"]["transitions"] == [
        {"before": "retail", "after": "corporate", "customers": 1}]
    assert changes["by_attribute"]["risk_category"]["changed_customers"] == 1


def test_pipeline_keeps_all_run_outputs_together_and_reuses_input(tmp_path):
    output = tmp_path / "output"
    main(["--out", str(output), "--run-id", "baseline", "--customers", "40",
            "--accounts", "80", "--transactions", "2000"])
    main(["--out", str(output), "--run-id", "volume", "--compare", "baseline",
            "--append-transactions", "25"])

    baseline_dir = output / "baseline"
    volume_dir = output / "volume"
    baseline = json.loads((baseline_dir / "run_log.json").read_text(encoding="utf-8"))
    volume = json.loads((volume_dir / "run_log.json").read_text(encoding="utf-8"))
    comparison = json.loads((volume_dir / "comparison.json").read_text(encoding="utf-8"))

    assert (baseline_dir / "input" / "transactions.csv").exists()
    assert (baseline_dir / "clean_transactions.csv").exists()
    assert (baseline_dir / "transactions_daily.csv").exists()
    assert (baseline_dir / "aml.db").exists()
    assert baseline["summary"]["raw_transactions_by_day"]
    assert baseline["summary"]["clean_transactions_by_day"]
    assert "run_log.json" in baseline["artifacts"]
    assert volume["summary"]["raw_transactions"] == baseline["summary"]["raw_transactions"] + 25
    assert volume["snapshot"]["base_dataset_sha256"] == baseline["dataset_sha256"]
    assert comparison["configuration_changes"] == []
    assert comparison["transactions"]["dataset_identical"] is False