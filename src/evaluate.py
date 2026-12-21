"""Compare alerts with the generator's hidden labels, per rule, at account level."""
import pandas as pd


def run(conn):
    """A rule's alert is a true positive if that account carries the rule's own planted scenario."""
    alerts = pd.read_sql("SELECT DISTINCT rule, account_id FROM alerts", conn)
    labels = pd.read_sql("SELECT DISTINCT scenario AS rule, account_id FROM injected_label", conn)
    rows = []
    for rule in sorted(set(alerts["rule"]) | set(labels["rule"])):
        alerted = set(alerts.loc[alerts["rule"] == rule, "account_id"])
        planted = set(labels.loc[labels["rule"] == rule, "account_id"])
        tp = len(alerted & planted)
        rows.append({
            "rule": rule, "alerted_accounts": len(alerted), "planted_accounts": len(planted),
            "true_positives": tp, "false_positives": len(alerted - planted),
            "missed": len(planted - alerted),
            "precision": tp / len(alerted) if alerted else None,
            "recall": tp / len(planted) if planted else None,
        })
    result = pd.DataFrame(rows)
    result.to_sql("evaluation", conn, if_exists="replace", index=False)
    conn.commit()
    return result
