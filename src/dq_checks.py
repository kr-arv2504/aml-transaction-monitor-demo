"""Data-quality checks: every file in sql/dq/ is one check returning (violations, total)."""
import pandas as pd

from .load_db import SQL_DIR


def run(conn, load_date):
    """Run all checks, store and return dq_report (check_name, violations, total, share)."""
    rows = []
    for path in sorted((SQL_DIR / "dq").glob("*.sql")):
        violations, total = conn.execute(path.read_text(encoding="utf-8"), {"load_date": load_date}).fetchone()
        rows.append({"check_name": path.stem[3:],  # drop the "01_" ordering prefix
                     "violations": violations, "total": total,
                     "share": violations / total if total else 0.0})
    report = pd.DataFrame(rows)
    conn.execute("DELETE FROM dq_report")
    report.to_sql("dq_report", conn, if_exists="append", index=False)
    conn.commit()
    return report
