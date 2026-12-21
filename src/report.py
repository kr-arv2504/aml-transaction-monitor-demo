"""HTML report (self-contained, charts embedded) and CSV exports for Power BI."""
import base64
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

CSS = """body{font-family:Segoe UI,Arial,sans-serif;max-width:1000px;margin:2em auto;padding:0 16px;color:#222}
table{border-collapse:collapse;margin:1em 0;font-size:14px}td,th{border:1px solid #ccc;padding:4px 10px;text-align:right}
th{background:#f0f0f0}td:first-child,th:first-child{text-align:left}img{max-width:100%}
.note{background:#fff4d6;border:1px solid #e0c060;padding:8px 12px}"""


def _img(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return f'<img alt="chart" src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def _pct(series, digits=0):
    return series.map(lambda v: "n/a" if pd.isna(v) else f"{v:.{digits}%}")


def build(conn, out_dir):
    dq = pd.read_sql("SELECT * FROM dq_report", conn)
    alerts = pd.read_sql("SELECT * FROM alerts", conn)
    evaluation = pd.read_sql("SELECT * FROM evaluation", conn)
    daily = pd.read_sql(
        "SELECT date(ts) AS day, type, COUNT(*) AS n_txn, ROUND(SUM(amount), 2) AS total_amount "
        "FROM clean_transactions GROUP BY date(ts), type ORDER BY day, type", conn)
    top = pd.read_sql(
        "SELECT account_id, COUNT(*) AS alerts, GROUP_CONCAT(rule, ', ') AS rules, "
        "ROUND(SUM(amount), 2) AS alerted_amount FROM alerts "
        "GROUP BY account_id ORDER BY alerts DESC, alerted_amount DESC LIMIT 10", conn)
    alerts_by_profile = pd.read_sql(
        "SELECT a.rule, c.segment, c.country, c.risk_category, COUNT(*) AS alert_count, "
        "COUNT(DISTINCT a.account_id) AS alerted_accounts "
        "FROM alerts a JOIN accounts ac ON ac.account_id = a.account_id "
        "JOIN customers c ON c.customer_id = ac.customer_id "
        "GROUP BY a.rule, c.segment, c.country, c.risk_category "
        "ORDER BY a.rule, c.segment, c.country, c.risk_category", conn)
    transactions_by_profile = pd.read_sql(
        "SELECT c.segment, c.country, c.risk_category, COUNT(*) AS transaction_count, "
        "ROUND(SUM(t.amount), 2) AS total_amount "
        "FROM clean_transactions t JOIN accounts ac ON ac.account_id = t.account_id "
        "JOIN customers c ON c.customer_id = ac.customer_id "
        "GROUP BY c.segment, c.country, c.risk_category "
        "ORDER BY c.segment, c.country, c.risk_category", conn)
    customer_profile = pd.read_sql(
        "SELECT segment, country, risk_category, COUNT(*) AS customer_count "
        "FROM customers GROUP BY segment, country, risk_category "
        "ORDER BY segment, country, risk_category", conn)

    dq.to_csv(out_dir / "dq_report.csv", index=False)
    alerts.to_csv(out_dir / "alerts.csv", index=False)
    evaluation.to_csv(out_dir / "evaluation.csv", index=False)
    daily.to_csv(out_dir / "transactions_daily.csv", index=False)
    alerts_by_profile.to_csv(out_dir / "alerts_by_profile.csv", index=False)
    transactions_by_profile.to_csv(out_dir / "transactions_by_profile.csv", index=False)
    customer_profile.to_csv(out_dir / "customer_profile.csv", index=False)

    fig, ax = plt.subplots(figsize=(8, 3))
    ax.barh(evaluation["rule"], evaluation["true_positives"], color="#2a7f62", label="planted scenario (TP)")
    ax.barh(evaluation["rule"], evaluation["false_positives"], left=evaluation["true_positives"],
            color="#c9c9c9", label="not planted (FP)")
    ax.set_xlabel("alerted accounts")
    ax.legend(frameon=False)
    rules_chart = _img(fig)

    activity_chart = "<p>No alerts.</p>"
    if not top.empty:
        alert = alerts[alerts["account_id"] == top.loc[0, "account_id"]].iloc[0]
        activity = pd.read_sql(
            "SELECT date(ts) AS day, SUM(amount) AS total FROM clean_transactions "
            "WHERE account_id = ? GROUP BY date(ts)", conn, params=(alert["account_id"],))
        fig, ax = plt.subplots(figsize=(9, 3))
        ax.bar(pd.to_datetime(activity["day"]), activity["total"], width=1.5, color="#3b6ea5")
        ax.axvline(pd.to_datetime(alert["alert_ts"]).normalize(), color="#c0392b", linestyle="--", label="alert")
        ax.set_ylabel("daily amount")
        ax.set_title(f"{alert['account_id']} - {alert['rule']}", fontsize=10)
        ax.legend(frameon=False)
        activity_chart = f"<p>{alert['explanation']}</p>" + _img(fig)

    dq["share"] = _pct(dq["share"], 2)
    evaluation["precision"], evaluation["recall"] = _pct(evaluation["precision"]), _pct(evaluation["recall"])
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>AML transaction monitor - report</title><style>{CSS}</style></head><body>
<h1>AML transaction monitor</h1>
<p class="note">Synthetic data. Educational project, not a production monitoring system.</p>
<h2>Data quality</h2>{dq.to_html(index=False)}
<h2>Alerts by rule vs planted scenarios</h2>{evaluation.to_html(index=False)}{rules_chart}
<h2>Alerts by customer profile</h2>{alerts_by_profile.to_html(index=False)}
<h2>Transactions by customer profile</h2>{transactions_by_profile.to_html(index=False)}
<h2>Customer profile distribution</h2>{customer_profile.to_html(index=False)}
<h2>Top 10 accounts by number of alerts</h2>{top.to_html(index=False, float_format="{:,.2f}".format)}
<h2>Activity behind one alert</h2>{activity_chart}
</body></html>"""
    (out_dir / "report.html").write_text(html, encoding="utf-8")
