"""Collect every number used by the dashboard, the PDF, the README and the docs into output/findings.json,
plus a few small chart tables (output/chart_*.csv) and the prioritised improvement backlog.

    python src/findings.py
"""
import json
from datetime import date

import pandas as pd

from run_sql import ROOT, connect

OUT = ROOT / "output"
PUB = ROOT / "data" / "public"
SIM = ROOT / "data" / "simulated"


def csv(n):
    return pd.read_csv(OUT / f"{n}.csv")


def market(con):
    o = pd.read_csv(PUB / "omie_marginal_prices.csv")
    d = pd.read_csv(PUB / "ree_demand_daily.csv")
    r = pd.read_csv(PUB / "ree_prices.csv")
    daily = o.groupby("date").agg(omie_avg=("price_es", "mean"), n_periods=("n_periods", "max")).reset_index()
    daily = daily.merge(d.rename(columns={"demand_mwh": "ree_demand_mwh"}), on="date", how="outer").sort_values("date")
    daily.to_csv(OUT / "chart_market_daily.csv", index=False)
    sw = o[o.date.isin(["2025-09-30", "2025-10-15"])][["date", "period", "n_periods", "price_es"]]
    sw.to_csv(OUT / "chart_omie_switch_days.csv", index=False)
    r["ts"] = pd.to_datetime(r.ts, utc=True).dt.tz_convert("Europe/Madrid")
    r["month"] = r.ts.dt.strftime("%Y-%m")
    pm = r.pivot_table(index="month", columns="series", values="eur_mwh", aggfunc="mean").reset_index()
    pm.columns = ["month", "pvpc", "spot"] if pm.columns[1].startswith("PVPC") else ["month", "spot", "pvpc"]
    pm.to_csv(OUT / "chart_pvpc_spot_month.csv", index=False)
    eu = pd.read_csv(PUB / "eurostat_household_prices_es.csv")
    hol = pd.read_csv(PUB / "holidays_es.csv")
    d["year"] = d.date.str[:4]
    o["year"] = o.date.str[:4]
    first = o[o.date == "2025-10-15"]
    return {
        "ree_demand_2025_gwh": round(d[d.year == "2025"].demand_mwh.sum() / 1000),
        "ree_demand_2026_jan_oct_gwh": round(d[d.year == "2026"].demand_mwh.sum() / 1000),
        "ree_demand_2025_jan_oct_gwh": round(d[(d.year == "2025") & (d.date <= "2025-10-31")].demand_mwh.sum() / 1000),
        "ree_demand_first_day_mwh": round(float(d.iloc[0].demand_mwh)),
        "omie_avg_2025": round(o[o.year == "2025"].price_es.mean(), 2),
        "omie_avg_2026_jan_oct": round(o[o.year == "2026"].price_es.mean(), 2),
        "omie_days": int(o.date.nunique()), "omie_periods": int(len(o)),
        "omie_days_24": int((o.drop_duplicates("date").n_periods <= 25).sum()),
        "omie_days_96": int((o.drop_duplicates("date").n_periods > 25).sum()),
        "omie_2025_10_15_p1": float(first[first.period == 1].price_es.iloc[0]),
        "omie_2025_10_15_p96": float(first[first.period == 96].price_es.iloc[0]),
        "pvpc_avg": round(r[r.series.str.startswith("PVPC")].eur_mwh.mean(), 2),
        "spot_avg": round(r[~r.series.str.startswith("PVPC")].eur_mwh.mean(), 2),
        "eurostat": {p: float(v) for p, v in zip(eu.period, eu.eur_kwh) if p >= "2024-S2"},
        "eurostat_updated": str(eu.extracted_on.iloc[0]),
        "holidays_2025": int((hol.date.str[:4] == "2025").sum()),
        "holidays_2025_national": int(((hol.date.str[:4] == "2025") & hol.national).sum()),
        "extracted_on": date.today().isoformat(),
    }


def legacy(con):
    t = con.execute("""
        WITH f AS (SELECT month, sum(kwh_metered) AS kwh_metered, sum(kwh) AS kwh, sum(cost_metered_eur) AS cost_metered, sum(cost_eur) AS cost
                   FROM fct_sp_month GROUP BY 1),
             m AS (SELECT month, sum(revenue_eur) AS revenue, sum(margin_eur) AS margin FROM fct_margin GROUP BY 1),
             l AS (SELECT month, sum(kwh) AS l_kwh, sum(energy_cost_eur) AS l_cost, sum(revenue_eur) AS l_rev FROM legacy_kpis GROUP BY 1)
        SELECT month, l_kwh, kwh_metered, kwh, l_cost, cost_metered, cost, revenue, margin, l_rev - l_cost AS l_margin,
               (l_rev - l_cost) / l_kwh AS l_margin_per_kwh, margin / kwh AS margin_per_kwh, l_cost / cost - 1 AS cost_error
        FROM f JOIN m USING (month) JOIN l USING (month) ORDER BY month""").df()
    t.to_csv(OUT / "chart_legacy_vs_trusted.csv", index=False)
    after = t[t.month >= "2025-10"]
    extra = con.execute("""SELECT strftime(ts_local, '%Y-%m-%d') AS d, sum(kwh) AS kwh FROM readings
                           WHERE ts_local IN (TIMESTAMP '2025-10-26 02:00', TIMESTAMP '2026-10-25 02:00') GROUP BY 1 ORDER BY 1""").df()
    return {
        "months_negative_legacy_margin": int((t.l_margin < 0).sum()),
        "first_negative_month": t[t.l_margin < 0].month.min() if (t.l_margin < 0).any() else None,
        "cost_overstatement_eur_oct25_oct26": round(float((after.l_cost - after.cost_metered).sum())),
        "true_cost_eur_oct25_oct26": round(float(after.cost.sum())),
        "true_margin_eur_oct25_oct26": round(float(after.margin.sum())),
        "legacy_margin_eur_oct25_oct26": round(float(after.l_margin.sum())),
        "cost_ratio_after_min": round(float((after.l_cost / after.cost_metered).min()), 3),
        "cost_ratio_after_max": round(float((after.l_cost / after.cost_metered).max()), 3),
        "legacy_margin_per_kwh_2026_10": round(float(t[t.month == "2026-10"].l_margin_per_kwh.iloc[0]), 4),
        "trusted_margin_per_kwh_2026_10": round(float(t[t.month == "2026-10"].margin_per_kwh.iloc[0]), 4),
        "double_count_kwh": {r.d: round(float(r.kwh), 1) for r in extra.itertuples()},
    }


def silent(con):
    d = con.execute("""
        SELECT f.day, s.segment, sum(f.kwh_metered) AS kwh_metered, sum(f.kwh) AS kwh_trusted
        FROM fct_sp_day f JOIN supply_points s ON s.sp_id = f.sp_id
        WHERE f.day BETWEEN DATE '2026-01-26' AND DATE '2026-03-08' AND s.zone = 'Zone E'
        GROUP BY ALL ORDER BY ALL""").df()
    d.to_csv(OUT / "chart_silent_meters.csv", index=False)
    s = con.execute("""SELECT count(DISTINCT sp_id) AS points, count(*) AS hours, sum(i.kwh_imputed) AS kwh
                       FROM readings r JOIN imputed i USING (sp_id, ts_utc) WHERE r.suspect_zero""").fetchone()
    seg = con.execute("""SELECT s.segment, count(DISTINCT r.sp_id) FROM readings r JOIN supply_points s USING (sp_id)
                         WHERE r.suspect_zero GROUP BY 1""").fetchall()
    rec = csv("recon_billed_vs_metered")
    feb = rec[rec.month == "2026-02"]
    return {"points": s[0], "hours": s[1], "kwh_imputed": round(s[2]), "by_segment": dict(seg),
            "customer_months_gap_over_5pct_feb": int(feb.gap_over_5pct.sum()),
            "customer_months_gap_after_imputation_feb": int(feb.gap_over_5pct_after_imputation.sum()),
            "sme_zone_e_feb_metered_drop": None}


def backlog(f):
    b = f["bench"]["q1_monthly_report"]
    items = [
        ("B01", "Join readings and prices on UTC time, never on local time", "Correctness", "High", "Low",
         f"Removes the double count of the repeated 02:00 on 25-hour days ({sum(f['legacy']['double_count_kwh'].values()):,.0f} kWh over 2 days)"),
        ("B02", "Average the 4 quarter-hour prices of each hour (or meter at 15 min)", "Correctness", "High", "Low",
         f"Energy cost was overstated x{f['legacy']['cost_ratio_after_min']}-{f['legacy']['cost_ratio_after_max']} since Oct 2025 "
         f"({f['legacy']['cost_overstatement_eur_oct25_oct26']:,} EUR over 13 months); legacy margin turned negative"),
        ("B03", "Automated data checks before every refresh (DST days, price steps, duplicates, gaps, silent meters)", "Trust", "High", "Low",
         "9 checks in sql/02; a failed check blocks the refresh instead of a wrong report"),
        ("B04", "Silent-meter detection, imputation and billed-vs-metered reconciliation", "Trust", "High", "Medium",
         f"{f['silent']['points']} points, {f['silent']['hours']:,} hours, {f['silent']['kwh_imputed']:,} kWh restored in Feb 2026"),
        ("B05", "Partition-aware SQL and a monthly fact table built once", "Speed", "High", "Low",
         f"Monthly report x{b['speedup']} faster ({b['legacy_median_s']:.2f} s to {b['optimized_median_s'] * 1000:.0f} ms), same result"),
        ("B06", "Report margin per kWh by segment next to the total (Simpson)", "Decisions", "Medium", "Low",
         "The total rose while every segment fell: the mix moved to SMEs"),
        ("B07", "Seasonality-aware alerts (same month last year, working-day calendar)", "Decisions", "Medium", "Medium",
         "Stops the August SME drop and holidays being read as churn"),
        ("B08", "Feature review for the churn model: as-of features only", "Decisions", "Medium", "Low",
         f"final_invoice_flag removed: AUC {f['leak']['auc_leaky']:.2f} was a leak, {f['leak']['auc_asof']:.2f} is the honest figure"),
        ("B09", "Price-change monitor: price, margin vs the old price and churn of the offer, before / after", "Decisions", "Medium", "Low",
         f"SME Fixed churn x{f['price_increase']['churn_multiple']:.1f} after the 1 Mar 2026 increase"),
        ("B10", "Monthly commentary from templates, LLM draft only behind a number check", "Efficiency", "Low", "Low",
         "Every figure in the text is checked against the facts table"),
    ]
    order = {"High": 0, "Medium": 1, "Low": 2}
    df = pd.DataFrame(items, columns=["id", "improvement", "theme", "impact", "effort", "evidence"])
    df["priority"] = [("P1" if i == "High" and e == "Low" else "P2" if i == "High" or (i == "Medium" and e == "Low") else "P3")
                      for i, e in zip(df.impact, df.effort)]
    df = df.sort_values(["priority", "id"], key=lambda s: s if s.name != "impact" else s.map(order))
    df.to_csv(OUT / "improvement_backlog.csv", index=False)
    return df.to_dict("records")


def main():
    con = connect(read_only=True)
    f = {"market": market(con), "legacy": legacy(con), "silent": silent(con)}
    meta = json.loads((SIM / "simulation_meta.json").read_text(encoding="utf-8"))
    pm = json.loads((OUT / "pipeline_metrics.json").read_text(encoding="utf-8"))
    n_read = con.execute("SELECT count(*) FROM readings").fetchone()[0]
    f["data"] = {**meta, "readings": n_read, "months": 22,
                 "customers_active_oct26": int(con.execute("SELECT count(*) FROM customers WHERE churn_date IS NULL").fetchone()[0])}
    f["pipeline"] = pm
    sim = csv("mart_simpson")
    f["simpson"] = {f"{r.segment}|{r.year}": {"margin_per_kwh": round(r.margin_per_kwh, 4), "kwh_share": None if pd.isna(r.kwh_share) else round(r.kwh_share, 3),
                                              "n_customers": int(r.n_customers)} for r in sim.itertuples()}
    pic = csv("mart_price_increase_churn").set_index(["grp", "period"]).monthly_churn_rate
    so = csv("mart_sme_offer_month")
    sf = so[so.grp == "SME Fixed"]
    f["price_increase"] = {
        "churn_before": round(float(pic[("SME Fixed", "1. Jan 2025 - Feb 2026")]), 4),
        "churn_after": round(float(pic[("SME Fixed", "2. Mar - Oct 2026")]), 4),
        "churn_other_before": round(float(pic[("SME other offers", "1. Jan 2025 - Feb 2026")]), 4),
        "churn_other_after": round(float(pic[("SME other offers", "2. Mar - Oct 2026")]), 4),
        "margin_jan_feb": round(float(sf[sf.month.isin(["2026-01", "2026-02"])].margin_per_kwh.mean()), 4),
        "margin_mar_oct": round(float(sf[sf.month >= "2026-03"].margin_per_kwh.mean()), 4),
        "price_jan_feb": round(float(sf[sf.month.isin(["2026-01", "2026-02"])].revenue_per_kwh.mean()), 4),
        "price_mar_oct": round(float(sf[sf.month >= "2026-03"].revenue_per_kwh.mean()), 4),
        "cost_jan_feb": round(float(sf[sf.month.isin(["2026-01", "2026-02"])].cost_per_kwh.mean()), 4),
        "cost_mar_oct": round(float(sf[sf.month >= "2026-03"].cost_per_kwh.mean()), 4),
        "extra_margin_eur_mar_oct": round(float(0.015 * sf[sf.month >= "2026-03"].kwh.sum()))}
    f["price_increase"]["churn_multiple"] = f["price_increase"]["churn_after"] / f["price_increase"]["churn_before"]
    se = csv("mart_seasonality")
    sme = se[se.segment == "SME"].set_index("month")
    f["false_signal"] = {m: {"kwh_per_point_mom": round(float(sme.loc[m, "kwh_per_point_mom"]), 3),
                             "points_vs_july": round(float(sme.loc[m, "points"] / sme.loc[m[:5] + "07", "points"]), 3),
                             "churn_rate": round(float(sme.loc[m, "churn_rate"]), 4)} for m in ("2025-08", "2026-08")}
    f["false_signal"]["sme_churn_avg_other_months"] = round(float(sme[~sme.index.str.endswith("-08")].churn_rate.mean()), 4)
    dt = csv("mart_daytype")
    f["daytype"] = {f"{r.segment}|{r.day_type}": round(r.kwh_per_point_day, 1) for r in dt.itertuples()}
    cm = csv("churn_model")
    f["leak"] = {"auc_leaky": float(cm[cm.version.str.startswith("v1 first")].roc_auc_test.iloc[0]),
                 "auc_no_flag": float(cm[cm.version.str.startswith("v1 without")].roc_auc_test.iloc[0]),
                 "auc_asof": float(cm[cm.version.str.startswith("v2")].roc_auc_test.iloc[0]),
                 "ap_asof": float(cm[cm.version.str.startswith("v2")].avg_precision_test.iloc[0]),
                 "base_rate_test": float(cm[cm.version.str.startswith("v2")].base_rate_test.iloc[0])}
    b = csv("sql_benchmark")
    f["bench"] = {r.query: {k: (v.item() if hasattr(v, "item") else v) for k, v in r._asdict().items() if k != "Index"} for r in b.itertuples()}
    sp = csv("spark_check").iloc[0].to_dict()
    f["spark"] = {k: (v.item() if hasattr(v, "item") else v) for k, v in sp.items()}
    t = csv("tests")
    f["tests"] = {"passed": int(t.passed.sum()), "total": len(t)}
    q = csv("quality_checks")
    f["checks"] = {"fail": int((q.status == "FAIL").sum()), "warn": int((q.status == "WARN").sum()), "total": len(q)}
    cmt = csv("monthly_commentary")
    f["commentary"] = cmt[cmt.source.str.startswith("template")].iloc[-1].text
    f["backlog"] = backlog(f)
    seg = csv("mart_margin_segment_month")
    f["latest"] = {r.segment: {"margin_per_kwh": round(r.margin_per_kwh, 4), "n_customers": int(r.n_customers)}
                   for r in seg[seg.month == "2026-10"].itertuples()}
    con.close()
    (OUT / "findings.json").write_text(json.dumps(f, indent=2, default=str), encoding="utf-8")
    print("findings:", len(json.dumps(f, default=str)), "bytes; tests", f["tests"], "; q1 speedup", f["bench"]["q1_monthly_report"]["speedup"])


if __name__ == "__main__":
    main()
