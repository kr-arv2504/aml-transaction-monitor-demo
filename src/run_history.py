"""Persist synthetic input snapshots and auditable run/comparison summaries."""
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SNAPSHOT_TABLES = ("customers", "accounts", "transactions", "injected_label")
SNAPSHOT_DTYPES = {
    "customers": {column: str for column in
                   ("customer_id", "country", "segment", "opened_date", "risk_category")},
    "accounts": {column: str for column in
                  ("account_id", "customer_id", "opened_date", "status")},
    "transactions": {column: str for column in
                      ("transaction_id", "account_id", "ts", "currency", "type", "counterparty_country")},
    "injected_label": {column: str for column in ("transaction_id", "account_id", "scenario")},
}


def frames_sha256(frames):
    digest = hashlib.sha256()
    for name in SNAPSHOT_TABLES:
        digest.update(name.encode("utf-8"))
        digest.update(frames[name].to_csv(index=False, lineterminator="\n").encode("utf-8"))
    return digest.hexdigest()


def save_snapshot(frames, snapshot_dir, metadata):
    snapshot_dir = Path(snapshot_dir)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    for name in SNAPSHOT_TABLES:
        frames[name].to_csv(snapshot_dir / f"{name}.csv", index=False, na_rep="__NULL__")
    manifest = {
        **metadata,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_sha256": frames_sha256(frames),
        "row_counts": {name: len(frames[name]) for name in SNAPSHOT_TABLES},
    }
    (snapshot_dir / "snapshot_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def load_snapshot(snapshot_dir):
    snapshot_dir = Path(snapshot_dir)
    manifest_path = snapshot_dir / "snapshot_manifest.json"
    if not manifest_path.exists():
        if snapshot_dir.exists() and any(snapshot_dir.iterdir()):
            raise ValueError(f"Snapshot directory is incomplete: {snapshot_dir}")
        return None, None

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    frames = {}
    for name in SNAPSHOT_TABLES:
        csv_path = snapshot_dir / f"{name}.csv"
        if not csv_path.exists():
            raise ValueError(f"Snapshot is missing {csv_path.name}")
        dtypes = SNAPSHOT_DTYPES[name].copy()
        if name == "transactions":
            dtypes["amount"] = float
        frames[name] = pd.read_csv(csv_path, dtype=dtypes, keep_default_na=False, na_values=["__NULL__"])

    actual_hash = frames_sha256(frames)
    if actual_hash != manifest.get("dataset_sha256"):
        raise ValueError("Snapshot data hash does not match snapshot_manifest.json")
    return frames, manifest


def git_commit(root):
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True,
            capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def git_branch(root):
    try:
        return subprocess.run(
            ["git", "branch", "--show-current"], cwd=root, check=True,
            capture_output=True, text=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def source_worktree_dirty(root):
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, check=True,
            capture_output=True, text=True)
        return bool(result.stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return None


def value_counts(frame, column):
    return {str(key): int(value) for key, value in
            frame[column].value_counts(dropna=False).sort_index().items()}


def collect_summary(conn, frames):
    raw = conn.execute("SELECT COUNT(*), ROUND(COALESCE(SUM(amount), 0), 2) FROM transactions").fetchone()
    clean = conn.execute(
        "SELECT COUNT(*), ROUND(COALESCE(SUM(amount), 0), 2) FROM clean_transactions").fetchone()
    dq_rows = conn.execute("SELECT check_name, violations FROM dq_report ORDER BY check_name").fetchall()
    rule_rows = conn.execute("SELECT rule, COUNT(*) FROM alerts GROUP BY rule ORDER BY rule").fetchall()
    raw_daily_rows = conn.execute(
        "SELECT COALESCE(date(ts), 'invalid'), COALESCE(type, 'missing'), COUNT(*), "
        "ROUND(COALESCE(SUM(amount), 0), 2) FROM transactions "
        "GROUP BY COALESCE(date(ts), 'invalid'), COALESCE(type, 'missing') "
        "ORDER BY 1, 2").fetchall()
    clean_daily_rows = conn.execute(
        "SELECT date(ts), type, COUNT(*), ROUND(SUM(amount), 2) FROM clean_transactions "
        "GROUP BY date(ts), type ORDER BY 1, 2").fetchall()
    profile_rows = conn.execute(
        "SELECT c.segment, c.country, c.risk_category, COUNT(*) "
        "FROM alerts a JOIN accounts ac ON ac.account_id = a.account_id "
        "JOIN customers c ON c.customer_id = ac.customer_id "
        "GROUP BY c.segment, c.country, c.risk_category "
        "ORDER BY c.segment, c.country, c.risk_category").fetchall()
    transaction_profile_rows = conn.execute(
        "SELECT c.segment, c.country, c.risk_category, COUNT(*), ROUND(SUM(t.amount), 2) "
        "FROM clean_transactions t JOIN accounts ac ON ac.account_id = t.account_id "
        "JOIN customers c ON c.customer_id = ac.customer_id "
        "GROUP BY c.segment, c.country, c.risk_category "
        "ORDER BY c.segment, c.country, c.risk_category").fetchall()
    return {
        "customers": len(frames["customers"]),
        "accounts": len(frames["accounts"]),
        "raw_transactions": int(raw[0]),
        "raw_amount_total": float(raw[1]),
        "clean_transactions": int(clean[0]),
        "clean_amount_total": float(clean[1]),
        "excluded_transactions": int(raw[0] - clean[0]),
        "raw_transactions_by_day": [
            {"day": row[0], "type": row[1], "count": int(row[2]), "amount_total": float(row[3])}
            for row in raw_daily_rows
        ],
        "clean_transactions_by_day": [
            {"day": row[0], "type": row[1], "count": int(row[2]), "amount_total": float(row[3])}
            for row in clean_daily_rows
        ],
        "injected_labels": len(frames["injected_label"]),
        "dq_violations_total": int(sum(row[1] for row in dq_rows)),
        "dq_violations_by_check": {row[0]: int(row[1]) for row in dq_rows},
        "alert_total": int(sum(row[1] for row in rule_rows)),
        "alerts_by_rule": {row[0]: int(row[1]) for row in rule_rows},
        "alerts_by_customer_profile": [
            {"segment": row[0], "country": row[1], "risk_category": row[2], "alerts": int(row[3])}
            for row in profile_rows
        ],
        "transactions_by_customer_profile": [
            {"segment": row[0], "country": row[1], "risk_category": row[2],
             "transactions": int(row[3]), "amount_total": float(row[4])}
            for row in transaction_profile_rows
        ],
        "customers_by_segment": value_counts(frames["customers"], "segment"),
        "customers_by_country": value_counts(frames["customers"], "country"),
        "customers_by_risk_category": value_counts(frames["customers"], "risk_category"),
    }


def config_changes(before, after, prefix=""):
    changes = []
    for key in sorted(set(before) | set(after)):
        path = f"{prefix}.{key}" if prefix else key
        old, new = before.get(key), after.get(key)
        if isinstance(old, dict) and isinstance(new, dict):
            changes.extend(config_changes(old, new, path))
        elif old != new:
            changes.append({"parameter": path, "before": old, "after": new})
    return changes


def _distribution_changes(before_counts, after_counts):
    before_total, after_total = sum(before_counts.values()), sum(after_counts.values())
    changes = []
    for category in sorted(set(before_counts) | set(after_counts)):
        before, after = before_counts.get(category, 0), after_counts.get(category, 0)
        before_share = before / before_total if before_total else None
        after_share = after / after_total if after_total else None
        changes.append({
            "category": category,
            "before": before,
            "after": after,
            "change": after - before,
            "before_share": round(before_share, 4) if before_share is not None else None,
            "after_share": round(after_share, 4) if after_share is not None else None,
            "share_change_percentage_points": round((after_share - before_share) * 100, 2)
            if before_share is not None and after_share is not None else None,
        })
    return changes


def compare_customer_attributes(before, after):
    attributes = ("country", "segment", "risk_category")
    columns = ["customer_id", *attributes]
    matched = before[columns].merge(
        after[columns], on="customer_id", how="outer", suffixes=("_before", "_after"),
        indicator=True, validate="one_to_one")
    both = matched[matched["_merge"] == "both"]
    changes = {}
    for attribute in attributes:
        old_column, new_column = f"{attribute}_before", f"{attribute}_after"
        changed = both[both[old_column] != both[new_column]]
        transitions = changed.groupby([old_column, new_column]).size().reset_index(name="customers")
        changes[attribute] = {
            "changed_customers": len(changed),
            "transitions": [
                {"before": row[old_column], "after": row[new_column], "customers": int(row["customers"])}
                for _, row in transitions.sort_values([old_column, new_column]).iterrows()
            ],
        }
    return {
        "matched_customers": len(both),
        "added_customers": int((matched["_merge"] == "right_only").sum()),
        "removed_customers": int((matched["_merge"] == "left_only").sum()),
        "by_attribute": changes,
    }


def _profile_totals(rows, dimension, metric):
    totals = {}
    for row in rows:
        value = row[dimension]
        totals[value] = totals.get(value, 0) + row[metric]
    return totals


def compare_runs(before, after, customer_attributes=None):
    before_summary, after_summary = before["summary"], after["summary"]
    old_total, new_total = before_summary["alert_total"], after_summary["alert_total"]
    rule_names = sorted(set(before_summary["alerts_by_rule"]) | set(after_summary["alerts_by_rule"]))
    rules = [{
        "rule": rule,
        "before": before_summary["alerts_by_rule"].get(rule, 0),
        "after": after_summary["alerts_by_rule"].get(rule, 0),
        "change": after_summary["alerts_by_rule"].get(rule, 0) - before_summary["alerts_by_rule"].get(rule, 0),
    } for rule in rule_names]
    alert_dimensions = {}
    transaction_dimensions = {}
    for dimension in ("segment", "country", "risk_category"):
        alert_dimensions[dimension] = {
            "before": _profile_totals(before_summary["alerts_by_customer_profile"], dimension, "alerts"),
            "after": _profile_totals(after_summary["alerts_by_customer_profile"], dimension, "alerts"),
        }
        transaction_dimensions[dimension] = {
            "before": _profile_totals(before_summary["transactions_by_customer_profile"], dimension,
                                      "transactions"),
            "after": _profile_totals(after_summary["transactions_by_customer_profile"], dimension,
                                     "transactions"),
        }
    changes = config_changes(before["config"], after["config"])
    return {
        "before_run_id": before["run_id"],
        "after_run_id": after["run_id"],
        "alerts": {
            "before": old_total,
            "after": new_total,
            "change": new_total - old_total,
            "change_percent": round((new_total - old_total) / old_total * 100, 2) if old_total else None,
            "by_rule": rules,
        },
        "transactions": {
            "raw_before": before_summary["raw_transactions"],
            "raw_after": after_summary["raw_transactions"],
            "clean_before": before_summary["clean_transactions"],
            "clean_after": after_summary["clean_transactions"],
            "dataset_identical": before["dataset_sha256"] == after["dataset_sha256"],
        },
        "data_quality_violations": {
            "before": before_summary["dq_violations_total"],
            "after": after_summary["dq_violations_total"],
            "by_check_before": before_summary["dq_violations_by_check"],
            "by_check_after": after_summary["dq_violations_by_check"],
        },
        "configuration_changes": changes,
        "rule_changes": [change for change in changes if change["parameter"].startswith("rules.")],
        "reference_data_changes": [change for change in changes
                       if change["parameter"] == "reference_data"
                       or change["parameter"].startswith("reference_data.")],
        "customer_profile_configuration_changes": [
            change for change in changes if change["parameter"].startswith("data_profile.")],
        "customer_mix": {
            "segment_before": before_summary["customers_by_segment"],
            "segment_after": after_summary["customers_by_segment"],
            "country_before": before_summary["customers_by_country"],
            "country_after": after_summary["customers_by_country"],
            "risk_category_before": before_summary["customers_by_risk_category"],
            "risk_category_after": after_summary["customers_by_risk_category"],
            "snapshot_profile_before": before.get("snapshot", {}).get("profile", {}),
            "snapshot_profile_after": after.get("snapshot", {}).get("profile", {}),
            "distribution_changes": {
                "segment": _distribution_changes(before_summary["customers_by_segment"],
                                                  after_summary["customers_by_segment"]),
                "country": _distribution_changes(before_summary["customers_by_country"],
                                                  after_summary["customers_by_country"]),
                "risk_category": _distribution_changes(before_summary["customers_by_risk_category"],
                                                       after_summary["customers_by_risk_category"]),
            },
        },
        "customer_attribute_changes": customer_attributes,
        "alerts_by_customer_dimension": alert_dimensions,
        "transactions_by_customer_dimension": transaction_dimensions,
        "not_available_in_this_demo": [
            "blacklist entries are review metadata only; no matching rule is implemented",
            "risk-rating categories and versions are synthetic; no scoring model is implemented",
            "external feed and production batch logs",
            "confirmation that a repository change was deployed to production",
        ],
    }


def comparison_markdown(comparison):
    alerts = comparison["alerts"]
    transactions = comparison["transactions"]
    lines = [
        "# Before-and-after alert analysis",
        "",
        f"Baseline run: `{comparison['before_run_id']}`; comparison run: `{comparison['after_run_id']}`.",
        "",
        f"Total alerts: **{alerts['before']} → {alerts['after']}** "
        f"({alerts['change']:+d}; {alerts['change_percent'] if alerts['change_percent'] is not None else 'n/a'}%).",
        "",
        "| Rule | Before | After | Change |",
        "|---|---:|---:|---:|",
    ]
    lines.extend(f"| {row['rule']} | {row['before']} | {row['after']} | {row['change']:+d} |"
                 for row in alerts["by_rule"])
    lines.extend([
        "",
        "## Transaction and data checks",
        "",
        f"Raw rows: {transactions['raw_before']} → {transactions['raw_after']}; "
        f"clean rows: {transactions['clean_before']} → {transactions['clean_after']}.",
        f"Dataset identical: **{transactions['dataset_identical']}**.",
        f"Data-quality violations: {comparison['data_quality_violations']['before']} → "
        f"{comparison['data_quality_violations']['after']}.",
        "",
        "## Configuration changes",
        "",
    ])
    if comparison["configuration_changes"]:
        lines.extend(f"- `{item['parameter']}`: `{item['before']}` → `{item['after']}`"
                     for item in comparison["configuration_changes"])
    else:
        lines.append("No configuration differences recorded.")
    lines.extend(["", "## Customer and reference-data profile", ""])
    mix = comparison["customer_mix"]
    lines.append(f"Snapshot profile: `{mix['snapshot_profile_before']}` → `{mix['snapshot_profile_after']}`.")
    for dimension, rows in mix["distribution_changes"].items():
        lines.extend(["", f"### Customer mix: {dimension}", "",
                      "| Category | Customers before | Customers after | Change | Share before | Share after | Share change (pp) |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
        lines.extend(
            f"| {row['category']} | {row['before']} | {row['after']} | {row['change']:+d} | "
            f"{row['before_share']:.1%} | {row['after_share']:.1%} | "
            f"{row['share_change_percentage_points']:+.2f} |" for row in rows)
    customer_attributes = comparison.get("customer_attribute_changes")
    if customer_attributes is not None:
        lines.extend(["", "### Matched customer attribute transitions", "",
                      f"Matched: {customer_attributes['matched_customers']}; "
                      f"added: {customer_attributes['added_customers']}; "
                      f"removed: {customer_attributes['removed_customers']}."])
        for attribute, result in customer_attributes["by_attribute"].items():
            lines.append(f"{attribute}: {result['changed_customers']} customers changed.")
            lines.extend(f"- `{row['before']}` → `{row['after']}`: {row['customers']} customers"
                         for row in result["transitions"])
    lines.append("Reference data changes:")
    if comparison["reference_data_changes"]:
        lines.extend(f"- `{item['parameter']}`: `{item['before']}` → `{item['after']}`"
                     for item in comparison["reference_data_changes"])
    else:
        lines.append("- No reference-data configuration differences recorded.")
    lines.append("Reference-list entries are review metadata only; they are not applied by a screening rule.")
    for dimension, counts in comparison["alerts_by_customer_dimension"].items():
        lines.append(f"Alerts by {dimension}: `{counts['before']}` → `{counts['after']}`.")
    for dimension, counts in comparison["transactions_by_customer_dimension"].items():
        lines.append(f"Clean transactions by {dimension}: `{counts['before']}` → `{counts['after']}`.")
    dq = comparison["data_quality_violations"]
    checks = sorted(set(dq["by_check_before"]) | set(dq["by_check_after"]))
    if checks:
        lines.extend(["", "Data-quality violations by check:"])
        lines.extend(f"- `{check}`: {dq['by_check_before'].get(check, 0)} → "
                     f"{dq['by_check_after'].get(check, 0)}" for check in checks)
    lines.extend(["", "## Evidence gaps", ""])
    lines.extend(f"- Not available: {item}." for item in comparison["not_available_in_this_demo"])
    lines.append("")
    return "\n".join(lines)