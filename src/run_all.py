"""Generate one self-contained output directory for each AML pipeline run."""
import argparse
import hashlib
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import dq_checks, evaluate, report, rules
from .generate_data import append_transactions, generate
from .load_db import ROOT, load
from .run_history import (
    collect_summary,
    compare_runs,
    comparison_markdown,
    frames_sha256,
    git_branch,
    git_commit,
    load_snapshot,
    save_snapshot,
    source_worktree_dirty,
)


def _record_stage(stages, name, started, **metrics):
    stages.append({"stage": name, "duration_seconds": round(time.perf_counter() - started, 4), **metrics})


def _value_counts(frame, column):
    return {str(key): int(value) for key, value in frame[column].value_counts(dropna=False).sort_index().items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--customers", type=int)
    parser.add_argument("--accounts", type=int)
    parser.add_argument("--transactions", type=int,
                        help="Transaction count for new data (default: 100000).")
    parser.add_argument("--seed", type=int, help="Seed for new data (default: 42).")
    parser.add_argument("--new-data", action="store_true",
                        help="Generate fresh data instead of reusing the compared run's input.")
    parser.add_argument("--append-transactions", type=int, default=0,
                        help="Append deterministic normal transactions to the input dataset.")
    parser.add_argument("--out", default="output", help="Root output directory; each run gets a subdirectory.")
    parser.add_argument("--run-id", help="Optional unique identifier for this execution.")
    parser.add_argument("--compare", help="Compare with a prior run ID under --out.")
    args = parser.parse_args(argv)

    config_path = ROOT / "config.json"
    config_text = config_path.read_text(encoding="utf-8")
    config = json.loads(config_text)
    run_id = args.run_id or f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    if Path(run_id).name != run_id or run_id in {".", ".."}:
        parser.error("--run-id must be a simple directory name")
    if args.append_transactions < 0:
        parser.error("--append-transactions must be non-negative")

    output_root = Path(args.out)
    out_dir = output_root / run_id
    if out_dir.exists():
        parser.error(f"run output already exists: {out_dir}")

    base_run_id = None
    base_manifest = None
    baseline_log = None
    started = time.perf_counter()
    if args.compare:
        baseline_path = output_root / args.compare / "run_log.json"
        if not baseline_path.exists():
            parser.error(f"baseline run log not found: {baseline_path}")
        baseline_log = json.loads(baseline_path.read_text(encoding="utf-8"))
    if args.compare and not args.new_data:
        if any(value is not None for value in (args.customers, args.accounts, args.transactions, args.seed)):
            parser.error("Use --new-data when supplying counts or a seed with --compare")
        base_run_id = args.compare
        base_run_dir = output_root / base_run_id
        baseline_path = base_run_dir / "run_log.json"
        if not baseline_path.exists():
            parser.error(f"baseline run log not found: {baseline_path}")
        frames, base_manifest = load_snapshot(base_run_dir / "input")
        if frames is None:
            parser.error(f"baseline run has no saved input snapshot: {base_run_dir / 'input'}")
        seed = base_manifest["seed"]
        requested_counts = base_manifest.get("requested_counts", {})
        data_profile = base_manifest.get("data_profile", {})
    else:
        customers = args.customers if args.customers is not None else 2000
        accounts = args.accounts if args.accounts is not None else 3000
        transactions = args.transactions if args.transactions is not None else 100_000
        seed = args.seed if args.seed is not None else 42
        data_profile = config.get("data_profile", {})
        frames = generate(customers, accounts, transactions, seed, data_profile)
        requested_counts = {"customers": customers, "accounts": accounts, "transactions": transactions}

    base_dataset_sha256 = frames_sha256(frames)
    if args.append_transactions:
        frames = append_transactions(frames, args.append_transactions, seed + 1)
    dataset_sha256 = frames_sha256(frames)

    output_root.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=False)
    input_dir = out_dir / "input"
    snapshot_manifest = save_snapshot(frames, input_dir, {
        "seed": seed,
        "requested_counts": requested_counts,
        "data_profile": data_profile,
        "base_run_id": base_run_id,
        "base_dataset_sha256": base_dataset_sha256,
        "appended_transactions": args.append_transactions,
    })

    stages = []
    _record_stage(
        stages, "generate_inputs", started,
        input_source=f"reused_run:{base_run_id}" if base_run_id else "generated",
        base_run_id=base_run_id,
        snapshot_dir=str(input_dir),
        base_dataset_sha256=base_dataset_sha256,
        dataset_sha256=dataset_sha256,
        appended_transactions=args.append_transactions,
        row_counts={name: len(frame) for name, frame in frames.items()},
        customers_by_segment=_value_counts(frames["customers"], "segment"),
        customers_by_country=_value_counts(frames["customers"], "country"),
        customers_by_risk_category=_value_counts(frames["customers"], "risk_category"),
    )

    db_path = out_dir / "aml.db"
    conn = sqlite3.connect(db_path)
    started = time.perf_counter()
    load(conn, frames)
    _record_stage(stages, "load_sqlite", started, table_rows={
        table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in ("customers", "accounts", "transactions", "injected_label")
    })

    started = time.perf_counter()
    dq = dq_checks.run(conn, config["load_date"])
    dq.to_csv(out_dir / "dq_report.csv", index=False)
    _record_stage(stages, "data_quality", started,
                  checks=len(dq),
                  violations=int(dq["violations"].sum()),
                  violations_by_check={row.check_name: int(row.violations) for row in dq.itertuples()})

    started = time.perf_counter()
    rules.build_clean(conn, config["load_date"])
    clean_transactions = pd.read_sql(
        "SELECT * FROM clean_transactions ORDER BY ts, account_id, transaction_id", conn)
    clean_transactions.to_csv(out_dir / "clean_transactions.csv", index=False)
    _record_stage(stages, "clean_transactions", started,
                  raw_rows=len(frames["transactions"]),
                  clean_rows=len(clean_transactions),
                  excluded_rows=len(frames["transactions"]) - len(clean_transactions),
                  clean_amount_total=round(float(clean_transactions["amount"].sum()), 2))

    started = time.perf_counter()
    alerts = rules.run(conn, config, clean_ready=True)
    alerts.to_csv(out_dir / "alerts.csv", index=False)
    _record_stage(stages, "aml_rules", started, alert_total=len(alerts),
                  alerts_by_rule={str(key): int(value) for key, value in
                                  alerts.groupby("rule").size().sort_index().items()})

    started = time.perf_counter()
    evaluation = evaluate.run(conn)
    evaluation.to_csv(out_dir / "evaluation.csv", index=False)
    _record_stage(stages, "evaluation", started, evaluated_rules=len(evaluation),
                  results=json.loads(evaluation.to_json(orient="records")))

    summary = collect_summary(conn, frames)
    started = time.perf_counter()
    report.build(conn, out_dir)
    conn.close()
    _record_stage(stages, "report_generation", started,
                  output_files=sorted(path.name for path in out_dir.iterdir() if path.is_file()))

    (out_dir / "config_snapshot.json").write_text(
        json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    run_log = {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(ROOT),
        "git_branch": git_branch(ROOT),
        "source_worktree_dirty": source_worktree_dirty(ROOT),
        "seed": seed,
        "snapshot": {
            "path": str(input_dir),
            "created_in_this_run": base_run_id is None or args.new_data,
            "base_run_id": base_run_id,
            "base_dataset_sha256": base_dataset_sha256,
            "dataset_sha256": snapshot_manifest["dataset_sha256"],
            "profile": data_profile,
            "requested_counts": requested_counts,
            "appended_transactions": args.append_transactions,
        },
        "dataset_sha256": dataset_sha256,
        "config": config,
        "config_sha256": hashlib.sha256(config_text.encode("utf-8")).hexdigest(),
        "output_dir": str(out_dir),
        "stages": stages,
        "summary": summary,
        "comparison": {"status": "not_requested", "command_option": "--compare <baseline-run-id>"},
        "evidence_gaps": [
            "no blacklist/reference-list version history in this demo",
            "no risk scoring model or model-version history in this demo",
            "no external feed or production batch logs in this demo",
            "repository state does not prove deployment to production",
        ],
    }
    if baseline_log is not None:
        comparison = compare_runs(baseline_log, run_log)
        run_log["comparison"] = comparison
        (out_dir / "comparison.json").write_text(
            json.dumps(comparison, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out_dir / "comparison.md").write_text(comparison_markdown(comparison), encoding="utf-8")

    run_log["artifacts"] = sorted(
        str(path.relative_to(out_dir)) for path in out_dir.rglob("*") if path.is_file())
    run_log["artifacts"].append("run_log.json")
    (out_dir / "run_log.json").write_text(
        json.dumps(run_log, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(dq.to_string(index=False), end="\n\n")
    print(evaluation.to_string(index=False), end="\n\n")
    print(f"{len(alerts)} alerts. Report: {out_dir / 'report.html'}")
    print(f"Run output: {out_dir}")
    if baseline_log is not None:
        print(f"Before/after analysis: {out_dir / 'comparison.md'}")


if __name__ == "__main__":
    main()