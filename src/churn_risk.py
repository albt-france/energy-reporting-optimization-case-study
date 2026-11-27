"""Churn-risk model and the leakage trap (event 6). SIMULATED data.

    python src/churn_risk.py

One row per customer and month (2025-02 to 2026-10); target = the contract ends in that month.
  v1 "first draft": features of the month itself, including invoices.final_invoice_flag and the month's kWh.
      final_invoice_flag is written when the contract ends, and the month's kWh is cut short by the exit: both are
      only known AFTER the event. The model looks perfect.
  v2 "as-of": only what is known at the start of the month (previous months' consumption trend, tenure, segment,
      offer, zone, price change in force). Temporal split: train 2025-02..2026-03, test 2026-04..2026-10.
Output: output/churn_model.csv
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, roc_auc_score

from run_sql import ROOT, connect

OUT = ROOT / "output"


def data():
    con = connect(read_only=True)
    d = con.execute("""
        WITH f AS (
            SELECT m.customer_id, m.month, m.segment, m.offer, m.zone, m.kwh, m.final_invoice_flag,
                   avg(m.kwh) OVER (PARTITION BY m.customer_id ORDER BY m.month ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS kwh_prev3,
                   lag(m.kwh) OVER (PARTITION BY m.customer_id ORDER BY m.month) AS kwh_prev1
            FROM fct_margin m)
        SELECT f.*, date_diff('month', c.entry_date, CAST(f.month || '-01' AS DATE)) AS tenure_months,
               CAST(strftime(c.churn_date, '%Y-%m') = f.month AS INTEGER) AS churned,
               coalesce(k.price_change_eur_kwh, 0) AS price_change
        FROM f JOIN customers c ON c.customer_id = f.customer_id
        JOIN invoices i ON i.customer_id = f.customer_id AND i.month = f.month
        LEFT JOIN contracts k ON k.contract_id = i.contract_id
        WHERE f.month >= '2025-02'
        ORDER BY f.customer_id, f.month""").df()
    con.close()
    d["churned"] = d.churned.fillna(0).astype(int)
    d["kwh_ratio_month"] = d.kwh / d.kwh_prev3
    d["trend_prev"] = d.kwh_prev1 / d.kwh_prev3
    d[["kwh_ratio_month", "trend_prev"]] = d[["kwh_ratio_month", "trend_prev"]].round(6)  # parallel float sums differ in the last bits
    for c in ("segment", "offer", "zone"):
        d[c] = d[c].astype("category")
    return d


def fit(d, feats):
    tr, te = d[d.month <= "2026-03"], d[d.month >= "2026-04"]
    cat = [f in ("segment", "offer", "zone") for f in feats]
    m = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, categorical_features=cat, random_state=42)
    m.fit(tr[feats], tr.churned)
    p = m.predict_proba(te[feats])[:, 1]
    return roc_auc_score(te.churned, p), average_precision_score(te.churned, p), len(tr), len(te), int(te.churned.sum())


def main():
    d = data()
    base = ["segment", "offer", "zone", "tenure_months", "price_change"]
    versions = {
        "v1 first draft (leaky)": base + ["final_invoice_flag", "kwh_ratio_month"],
        "v1 without final_invoice_flag": base + ["kwh_ratio_month"],
        "v2 as-of features": base + ["trend_prev"],
    }
    rows = []
    for name, feats in versions.items():
        auc, ap, ntr, nte, pos = fit(d, feats)
        rows.append({"version": name, "features": ", ".join(feats), "roc_auc_test": round(auc, 3), "avg_precision_test": round(ap, 3),
                     "train_rows": ntr, "test_rows": nte, "test_churners": pos, "base_rate_test": round(pos / nte, 4)})
        print(rows[-1])
    flag = d.groupby("final_invoice_flag").churned.mean()
    rows.append({"version": "check: churn rate when final_invoice_flag = 1", "roc_auc_test": np.nan,
                 "avg_precision_test": round(float(flag.get(1, np.nan)), 3), "features": "share of flagged rows that are churners"})
    pd.DataFrame(rows).to_csv(OUT / "churn_model.csv", index=False)


if __name__ == "__main__":
    main()
