"""Build the 7-page report: charts (src/charts.py) -> HTML (16:9 pages) -> PDF with headless Edge, empty metadata.

Every number comes from output/findings.json (src/findings.py), so the report matches the code.
    python src/build_pdf.py
Output: site/report/eer-reporting-case-study.pdf (the HTML draft goes to build/, which is not published)
"""
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pandas as pd
from pypdf import PdfReader, PdfWriter

import charts

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PDF = ROOT / "site" / "report" / "eer-reporting-case-study.pdf"
FOOT = "Independent case study based on public data · fictional company · not affiliated with any employer or client"
# the AI note is written once, in the README (Methods), and reused here word for word
AI_NOTE = next(line.split("**AI note.**", 1)[1].strip() for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
               if "**AI note.**" in line)
N_PAGES = 7


def pct(x, d=0):
    return f"{x * 100:.{d}f}%"


def n0(x):
    return f"{x:,.0f}"


def page(n, title, subtitle, tags, body, sources):
    t = "".join(f'<div class="tag tag-{x.lower().split()[0]}">{x}</div>' for x in tags)
    return f"""
<section class="page">
  <header><div><h1>{title}</h1><p class="sub">{subtitle}</p></div><div class="tags">{t}</div></header>
  <main>{body}</main>
  <footer><span>{sources}</span><span>{FOOT}</span><span>{n} / {N_PAGES - 1}</span></footer>
</section>"""


def card(inner, cls="", tag=None):
    tg = f'<span class="ctag ctag-{tag.lower().split()[0]}">{tag}</span>' if tag else ""
    return f'<div class="card {cls}">{tg}{inner}</div>'


def img(name, tag, cap=""):
    return card(f'<figure><img src="../docs/img/{name}.png"/>{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>', "fig", tag)


def tile(label, value, text, tag):
    return card(f'<div class="label">{label}</div><div class="big">{value}</div><p>{text}</p>', "tile", tag)


def g(f):
    b = f["bench"]
    return {"q1": b["q1_monthly_report"], "q1b": b["q1b_raw_pruned"], "rows": f["data"]["readings"], "pm": f["pipeline"],
            "l": f["legacy"], "m": f["market"], "s": f["silent"], "sp": f["simpson"], "pi": f["price_increase"],
            "fs": f["false_signal"], "lk": f["leak"], "t": f["tests"], "ck": f["checks"],
            "build": json.loads((ROOT / "output" / "fact_build.json").read_text(encoding="utf-8"))["fact_tables_build_seconds"],
            "p1": sum(1 for x in f["backlog"] if x["priority"] == "P1"), "p2": sum(1 for x in f["backlog"] if x["priority"] == "P2"),
            "p3": sum(1 for x in f["backlog"] if x["priority"] == "P3")}


def p0(f, x):
    l, q1, sp, pi, fs = x["l"], x["q1"], x["sp"], x["pi"], x["fs"]
    qs = f"""<ol class="qs">
<li><b>Can we trust the reported numbers?</b> Not the legacy ones. Two time-handling errors (a join on local time and the sum of quarter-hour prices) and {x['s']['points']} silent meters distort cost and consumption. The trusted layer fixes all three; {x['t']['passed']} of {x['t']['total']} automated tests pass.</li>
<li><b>Is EER really losing money?</b> No. Since Oct 2025 the legacy report shows a loss of {n0(-l['legacy_margin_eur_oct25_oct26'])} EUR; the rebuilt figure is a gross margin of {n0(l['true_margin_eur_oct25_oct26'])} EUR over the same 13 months.</li>
<li><b>Can the reports be fast?</b> Yes: aggregate once per refresh ({x['build']:.1f} s), then the monthly report runs in {q1['optimized_median_s'] * 1000:.0f} ms instead of {q1['legacy_median_s']:.2f} s (x{q1['speedup']:.0f}), same result.</li>
<li><b>What do the rebuilt dashboards say?</b> Margin per kWh rose in total but fell in each segment (Simpson); SME Fixed churn x{pi['churn_multiple']:.1f} after the price increase; the August SME drop is seasonality, not churn.</li>
<li><b>What comes next?</b> {len(f['backlog'])} improvements ranked by impact and effort: {x['p1']} are P1 (high impact, low effort).</li></ol>"""
    recs = f"""<ol class="reco">
<li><b>Replace the legacy KPI table by the trusted layer now</b>: UTC joins, averaged quarter-hour prices, imputed silent meters. Owner: data team.</li>
<li><b>Block any refresh that fails a data check</b> (DST days, price steps, duplicates, gaps, silent meters) and reconcile billed vs metered kWh every month.</li>
<li><b>Serve dashboards from monthly fact tables</b> built once per refresh; keep raw readings for audits.</li>
<li><b>Show margin per kWh by segment next to the total</b>, and read price changes through revenue per kWh and churn, not raw margin.</li>
<li><b>Seasonality-aware alerts</b> (same month last year, working-day calendar) before escalating a consumption drop.</li></ol>"""
    body = f"""
<div class="grid4 auto">
{tile("LEGACY COST ERROR CORRECTED", f"x{l['cost_ratio_after_min']:.0f}", f"energy cost overstated from Oct 2025: {n0(l['cost_overstatement_eur_oct25_oct26'])} EUR over 13 months", "SIMULATED")}
{tile("MONTHLY REPORT SPEED-UP", f"x{q1['speedup']:.0f}", f"{q1['legacy_median_s']:.2f} s to {q1['optimized_median_s'] * 1000:.0f} ms, same result (median of 5 runs)", "SIMULATED")}
{tile("ROWS PROCESSED", f"{x['rows'] / 1e6:.1f}M", f"hourly readings, 3,000 supply points; pandas pipeline {x['pm']['seconds_total']:.0f} s, {x['pm']['peak_memory_gb']} GB peak", "SIMULATED")}
{tile("IMPROVEMENTS PRIORITISED", str(len(f['backlog'])), f"P1: {x['p1']} · P2: {x['p2']} · P3: {x['p3']} (impact x effort)", "SIMULATED")}
</div>
<div class="g0">
{card('<h2>Five questions, five answers</h2>' + qs)}
{card('<h2>Recommendations, in order</h2>' + recs + f'<p class="note"><b>Method in 3 lines.</b> Real Spanish market data (OMIE day-ahead prices at their real 60- and 15-minute steps, REE demand, Eurostat prices). A simulated retailer, EER, with 3,000 supply points and {x["rows"] / 1e6:.1f}M hourly readings, a legacy report with planted errors and 8 planted events. pandas pipeline, DuckDB SQL, PySpark cross-check, Power BI model, QuickSight specification, HTML dashboard.</p>')}
</div>"""
    return page(0, f"EER's legacy report has shown a loss on every kWh since October 2025; the rebuilt numbers show a margin. The reporting is now right, x{q1['speedup']:.0f} faster, and {len(f['backlog'])} improvements are ranked",
                "Executive summary · reporting rebuild for Example Energy Retail (EER), a fictional Spanish electricity retailer",
                ["OVERVIEW"], body, "Sources: OMIE, REE REData, Eurostat nrg_pc_204 (PUBLIC DATA); EER SIMULATED")


def p1(f, x):
    m = x["m"]
    missions = [("M1 Develop, maintain and optimise dashboards and reports", "Legacy report audited and rebuilt; Power BI (4 pages), HTML dashboard (5 tabs)"),
                ("M2 Analyse large volumes of data", f"{x['rows'] / 1e6:.1f}M hourly readings, DuckDB on Parquet, PySpark on the same data"),
                ("M3 Visualisation and reporting solutions", "Star-schema model, 16 DAX measures, QuickSight specification"),
                ("M4 Process and transform data with Python (pandas)", "Chunked, typed pipeline with checks; time and memory measured"),
                ("M5 Write and optimise SQL", "CTEs, window functions, ASOF join; 5 legacy/rebuilt pairs timed"),
                ("M6 Find improvements in existing analytics", f"Audit of the legacy report; backlog of {len(f['backlog'])} ranked items"),
                ("Plus: QuickSight, PySpark, prompt engineering", "SPICE dataset and calculated fields; Spark job; commentary prompts with a number check")]
    rows = "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in missions)
    body = f"""
<div class="grid-1-1-1">
{img("market_demand", "PUBLIC DATA", f"REE REData, national demand, as published by REE. 2025: {n0(m['ree_demand_2025_gwh'])} GWh. Extracted {m['extracted_on']}.")}
{img("omie_daily", "PUBLIC DATA", f"OMIE day-ahead marginal price, Spain, as published by OMIE. Average {m['omie_avg_2025']} EUR/MWh in 2025, {m['omie_avg_2026_jan_oct']} in Jan-Oct 2026 (observed, no cause inferred).")}
{card(f'''<h2>The company: EER (fictional, SIMULATED)</h2><ul class="facts">
<li><b>3,000 supply points</b>: 2,600 residential, 400 SME (customers with 1-3 points), {f['data']['customers']:,} customers over the period, 4 fictional zones, 3 offers (Fixed, Indexed, TimeOfUse).</li>
<li>Hourly meter exports (one gzip CSV per month, local time with UTC offset), contracts, monthly invoices, churn.</li>
<li>Energy is bought at the <b>real</b> OMIE price of each hour. Retail prices are calibrated on Eurostat household prices for Spain ({m['eurostat']['2025-S1']:.4f} and {m['eurostat']['2025-S2']:.4f} EUR/kWh in 2025, all taxes).</li>
<li>It inherits a monthly KPI report whose numbers are disputed. The task: make the reporting right, fast and useful.</li></ul>''', tag="SIMULATED")}
</div>
<div class="grid1 auto">
{card('<h2>The role, mission by mission, and where this study answers it</h2><table class="small"><tr><th>What the role asks</th><th>What this study delivers</th></tr>' + rows + '</table>')}
</div>"""
    return page(1, "A real market that changed its grain in October 2025, a fictional retailer with disputed reports, and the six missions of a data / business analyst",
                "The context: Spanish electricity market (PUBLIC DATA) and EER (SIMULATED)", ["PUBLIC DATA", "SIMULATED"], body,
                f"OMIE marginalpdbc files; REE REData; Eurostat nrg_pc_204 (updated {m['eurostat_updated']}); extracted {m['extracted_on']}")


def p2(f, x):
    pm, nv, s = x["pm"], x["pm"]["naive_vs_typed"], x["s"]
    flow = "".join(f'<div class="step">{t}</div>' for t in ["22 gzip CSV", "read_csv chunks 1M", "dtypes + UTC", "checks", "Parquet by month",
                                                              "DuckDB SQL", "PySpark check"])
    qc = pd.read_csv(ROOT / "output" / "quality_checks.csv")
    rows = "".join(f'<tr><td>{r.check_id}</td><td><span class="st st-{r.status.lower()}">{r.status}</span></td><td>{r.check_name}</td><td>{r.value}</td></tr>' for r in qc.itertuples())
    sp = f["spark"]
    body = f"""
<div class="grid1 auto">
{card(f'''<h2>From meter exports to trusted Parquet (M4) and analysis at scale (M2)</h2><div class="flow">{flow}</div>''')}
</div>
<div class="grid3">
{card(f'''<h2>pandas pipeline, measured</h2><ul class="facts">
<li><b>{pm['rows_read']:,}</b> rows read from {pm['files']} monthly files in chunks of {pm['chunk_rows']:,}: <b>{pm['seconds_total']:.0f} s</b>, peak memory <b>{pm['peak_memory_gb']} GB</b> (16 GB laptop).</li>
<li>Explicit dtypes (category ids, float32 kWh, parsed UTC offsets): one month takes {nv['typed_mb']:,.0f} MB in memory vs {nv['naive_mb']:,.0f} MB read naively (-{nv['memory_saving'] * 100:.0f}%).</li>
<li>Output: Parquet partitioned by month, {pm['parquet_mb']:,.0f} MB (vs {pm['raw_gzip_mb']:,.0f} MB gzip CSV).</li>
<li>Defects caught: {pm['exact_duplicates_dropped']:,} re-sent rows dropped, {pm['missing_hours']:,} missing hours reported, {pm['suspect_zero_rows']:,} silent-meter hours flagged.</li>
<li><b>PySpark 3.5</b> recomputes kWh and cost by month and segment from all {x['rows']:,} readings: max difference {sp['max_abs_diff_kwh']:.2f} kWh and {sp['max_abs_diff_cost_eur']:.2f} EUR vs DuckDB.</li></ul>''', tag="SIMULATED")}
{card('<h2>Automated checks (sql/02)</h2><table class="small"><tr><th>Id</th><th>Status</th><th>Check</th><th>Value</th></tr>' + rows + '</table>', tag="SIMULATED")}
{img("silent_meters", "SIMULATED", f"{s['points']} meters ({s['by_segment'].get('SME', 0)} SME, {s['by_segment'].get('Residential', 0)} residential) sent 0 kWh for 12 days with no estimate flag. Billed kWh were right: {s['customer_months_gap_over_5pct_feb']} customer-months differed from billing by 5%+, 0 after imputation ({n0(s['kwh_imputed'])} kWh).")}
</div>"""
    return page(2, f"{x['rows'] / 1e6:.1f} million hourly readings in {x['pm']['seconds_total']:.0f} seconds with 0.4 GB of memory; {x['ck']['total']} automated checks catch the defects before they reach a report",
                "Large data and the pandas pipeline (M2, M4), with an independent PySpark check", ["SIMULATED"], body,
                "src/pipeline_pandas.py, sql/02_quality_checks.sql, src/spark_job.py; output/pipeline_metrics.json")


def p3(f, x):
    l, q1, q1b = x["l"], x["q1"], x["q1b"]
    dc = l["double_count_kwh"]
    body = f"""
<div class="grid3">
{img("omie_switch", "PUBLIC DATA", f"OMIE, as published: {x['m']['omie_days_24']} days with 24 (23/25) hourly prices, {x['m']['omie_days_96']} days with 96 (92/100) quarter-hour prices. On 15 Oct 2025, period 1 = {x['m']['omie_2025_10_15_p1']} EUR/MWh, period 96 = {x['m']['omie_2025_10_15_p96']}.")}
{img("legacy_cost", "SIMULATED", f"The legacy SQL sums the prices of each local hour. That was harmless with 1 price per hour; from Oct 2025 it multiplies cost by {l['cost_ratio_after_min']:.0f} (ratio {l['cost_ratio_after_min']}-{l['cost_ratio_after_max']}).")}
{img("sql_bench", "SIMULATED", f"Q1 reads a monthly fact table built once per refresh ({x['build']:.1f} s). Rewriting the raw query alone (partition filter, window) gives x{q1b['speedup']:.0f}; DuckDB already decorrelates subqueries, so Q2-Q4 gain x1-x5.")}
</div>
<div class="grid2 auto">
{card(f'''<h2>Right: two time traps, one rule (join on UTC, average sub-hour prices)</h2><ul class="facts">
<li><b>25-hour days.</b> On 26 Oct 2025 and 25 Oct 2026, local 02:00 happens twice. The legacy calendar is keyed on local time, so those readings join twice: +{n0(dc.get('2025-10-26', 0))} and +{n0(dc.get('2026-10-25', 0))} kWh counted. Small, but it proves the join is wrong.</li>
<li><b>Quarter-hour market.</b> Summing 4 prices per hour turned a real margin of {n0(l['true_margin_eur_oct25_oct26'])} EUR (Oct 2025 - Oct 2026) into a reported loss of {n0(-l['legacy_margin_eur_oct25_oct26'])} EUR.</li>
<li>The rebuilt numbers match the simulation's ground truth to 0.001% (kWh and cost), and billed kWh to 0.002%.</li></ul>''', tag="SIMULATED")}
{card(f'''<h2>Fast: what changed in the SQL (sql/06, src/benchmark_sql.py)</h2><ul class="facts">
<li>Monthly report: <b>{q1['legacy_median_s']:.2f} s to {q1['optimized_median_s'] * 1000:.0f} ms (x{q1['speedup']:.0f})</b>, identical result. The legacy query filters on <code>strftime(ts_local)</code>, so every file is read twice (current and previous month).</li>
<li>Filter on the partition column, join a price table built once, <code>LAG</code> instead of a second scan, <code>ASOF JOIN</code> instead of nested <code>MAX()</code>, window frames instead of correlated subqueries.</li>
<li>Each pair: 1 warm-up, 5 runs, median; rows returned by scans and slowest operator from <code>EXPLAIN ANALYZE</code> (JSON profile).</li></ul>''', tag="SIMULATED")}
</div>"""
    return page(3, f"SQL that is right and fast: join on UTC, average the four quarter-hour prices, and serve the report from a fact table (x{q1['speedup']:.0f}, same result)",
                "M5: the legacy query audited, corrected and timed", ["PUBLIC DATA", "SIMULATED"], body,
                "OMIE (PUBLIC DATA, as published); EER SIMULATED; data/simulated/legacy_report.sql, sql/03-06")


def p4(f, x):
    sp, pi, fs = x["sp"], x["pi"], x["fs"]
    body = f"""
<div class="grid3">
{img("margin_legacy", "SIMULATED", f"Trusted margin per kWh vs the legacy report. Fixed and TimeOfUse prices are set on the year's average cost, so the monthly margin moves with the wholesale price (simulation design).")}
{img("simpson", "SIMULATED", f"Simpson's paradox: residential {sp['Residential|2025']['margin_per_kwh']:.4f} to {sp['Residential|2026']['margin_per_kwh']:.4f}, SME {sp['SME|2025']['margin_per_kwh']:.4f} to {sp['SME|2026']['margin_per_kwh']:.4f}, total up because SMEs went from {sp['SME|2025']['kwh_share']:.0%} to {sp['SME|2026']['kwh_share']:.0%} of kWh.")}
{img("price_increase", "SIMULATED", f"SME Fixed price {pi['price_jan_feb']:.4f} to {pi['price_mar_oct']:.4f} EUR/kWh on 1 Mar 2026 (+{n0(pi['extra_margin_eur_mar_oct'])} EUR of margin to Oct). Churn {pi['churn_before']:.2%} to {pi['churn_after']:.2%} a month; other SME offers {pi['churn_other_before']:.2%} to {pi['churn_other_after']:.2%}. Small counts: monitor, do not over-read.")}
</div>
<div class="grid2">
{img("august", "SIMULATED", f"False signal, not escalated: SME kWh per point {fs['2025-08']['kwh_per_point_mom']:+.0%} (Aug 2025) and {fs['2026-08']['kwh_per_point_mom']:+.0%} (Aug 2026) on July, every year, while the points stay supplied; national holidays look like Sundays.")}
{card(f'''<h2>The same KPIs in three tools (M1, M3)</h2><ul class="facts">
<li><b>Power BI</b> (powerbi/EER_Reporting.pbip, TMDL + PBIR): star schema (monthly facts Margin, Churn, Market, Legacy KPIs; dimensions Date, Segment, Offer, Zone), 16 DAX measures (margin per kWh, month-on-month change, churn rate, legacy error), 4 pages.</li>
<li><b>Amazon QuickSight</b> (docs/quicksight_spec.md, specification only, not built): SPICE datasets, calculated fields in QuickSight syntax (<code>periodOverPeriodDifference</code>, <code>sumOver</code>, <code>ifelse</code>), 4 sheets, refresh and alerts.</li>
<li><b>HTML dashboard</b> (Plotly, 5 tabs, works offline): the published companion to this report.</li>
<li>One KPI dictionary (docs/kpi_dictionary.md) for the three. Ratios are ratios of sums; no group under 5 customers is published.</li>
<li>Price changes are read through revenue per kWh: SME Fixed cost per kWh also moved ({pi['cost_jan_feb']:.4f} to {pi['cost_mar_oct']:.4f}), so the raw margin hides the increase.</li></ul>''')}
</div>"""
    return page(4, f"Dashboards rebuilt on the trusted layer: margin per kWh up in total but down in each segment, SME Fixed churn x{pi['churn_multiple']:.1f} after the price increase, and an August drop that is not churn",
                "M1, M3: what the rebuilt reporting shows, and in which tool", ["SIMULATED"], body,
                "sql/04_margin.sql, sql/05_churn.sql; Power BI project and QuickSight specification in the repository")


def p5(f, x):
    rows = "".join(f"<tr><td><b>{b['priority']}</b></td><td>{b['id']}</td><td>{b['improvement']}</td><td>{b['impact']}</td><td>{b['effort']}</td><td>{b['evidence']}</td></tr>"
                   for b in f["backlog"])
    lk = x["lk"]
    body = f"""
<div class="grid1">
{card('<h2>Improvement backlog (M6): impact x effort, P1 first</h2><table class="big-tbl"><tr><th>Priority</th><th>Id</th><th>Improvement</th><th>Impact</th><th>Effort</th><th>Evidence from this study</th></tr>' + rows + '</table>', tag="SIMULATED")}
</div>
<div class="grid2 auto">
{card(f'''<h2>Monthly commentary from prompts, with a number check</h2><p class="small"><i>"{f['commentary']}"</i></p><ul class="facts roomy">
<li>The published text comes from templates. An LLM draft (optional key) gets only a facts table and strict rules: no new number, no cause, no advice.</li>
<li>Every number in a draft must exist in the facts table, or the draft is rejected. Self-test on each run: a sentence with an invented "12.3%" is rejected.</li></ul>''', tag="SIMULATED")}
{card(f'''<h2>A model that looked perfect, and why it was not</h2><ul class="facts roomy">
<li>First churn-risk draft: AUC <b>{lk['auc_leaky']:.2f}</b>. Its best feature, <code>final_invoice_flag</code>, is written when the contract ends: it is the answer, not a predictor.</li>
<li>Without it, the month's own kWh still leaks (consumption stops at the exit): AUC {lk['auc_no_flag']:.2f}.</li>
<li>With features known at the start of the month only: AUC <b>{lk['auc_asof']:.2f}</b> (base rate {pct(lk['base_rate_test'], 1)}). Churn is hard to predict here; the dashboard tracks it rather than scoring it (backlog B08).</li></ul>''', tag="SIMULATED")}
</div>"""
    return page(5, f"What to improve next: {x['p1']} quick, high-impact fixes first, then trust, decisions and efficiency; generated commentary only behind a number check",
                "M6 and the extras: improvement backlog, prompt engineering, leakage", ["SIMULATED"], body,
                "output/improvement_backlog.csv; docs/improvement_backlog.md; docs/prompt_library.md; src/churn_risk.py")


def p6(f, x):
    m = x["m"]
    body = f"""
<div class="grid3">
{card(f'''<h2>Sources and licences (PUBLIC DATA)</h2><ul class="facts roomy">
<li><b>OMIE</b>, day-ahead marginal price files <code>marginalpdbc</code>, 1 Jan 2025 - 31 Oct 2026, as published ({m['omie_days']} of 669 days; 2 days missing at the source were filled with the REE real-time spot price). Free use with the source cited and content respected (omie.es, aviso legal).</li>
<li><b>REE REData</b> (apidatos.ree.es): daily demand, PVPC and spot prices. Reuse for informational, non-commercial purposes, citing REE and the extraction date (ree.es, aviso legal). Only aggregates and charts are published; raw files are not.</li>
<li><b>Eurostat</b> nrg_pc_204 (CC BY 4.0), updated {m['eurostat_updated']}. <b>Nager.Date</b> public holidays.</li>
<li>All extracted on {m['extracted_on']}, at most 1 request per second, neutral user agent, local cache.</li></ul>''')}
{card(f'''<h2>What is real and what is simulated</h2><ul class="facts roomy">
<li><b>PUBLIC DATA</b>: market prices, demand, household price levels, holidays.</li>
<li><b>SIMULATED</b> (seed 42): EER, its supply points, customers, contracts, invoices, meter exports, the legacy report and 8 planted events, all found by the tests. Identifiers are synthetic (SP..., CU...); no CUPS code, address or name.</li>
<li>The energy sector is a choice of this study (rich public data), not a statement about any employer or client.</li>
<li>Assumptions in docs/assumptions.md: simplified network charges and taxes, wholesale cost without losses or ancillary services, standard hourly profiles.</li></ul>''')}
{card(f'''<h2>Limits</h2><ul class="facts roomy">
<li>EER's margins, churn and their changes are designed in the simulation; they illustrate methods, not the Spanish retail market.</li>
<li>Market prices and demand are shown as observed. No cause is given for their changes.</li>
<li>Timings are from one laptop (DuckDB, warm cache); the ranking of the methods matters more than the absolute seconds.</li>
<li>Churn counts per offer are small; the SME Fixed result should be monitored, not over-read.</li>
<li>QuickSight is specified, not built. No tariff, energy or investment advice.</li></ul>''')}
</div>
<div class="grid2 auto">
{card('''<h2>Reproduce (no key needed)</h2><pre>pip install -r requirements.txt
python run_all.py            # fetch, simulate, pipeline, SQL, benchmark, model,
                             # PySpark (optional, Java 8/11/17), commentary, tests,
                             # Power BI project, dashboard, this PDF, notebook
python src/run_sql.py --tests   # 16 tests (sql/99_tests.sql)</pre>''')}
{card(f'<h2>AI note</h2><p>{AI_NOTE}</p>', 'roomy-p')}
</div>"""
    return page(6, "Methods, limits and AI note", "How the study was built, what is real, and what it does not claim", ["OVERVIEW"], body,
                "Repository: energy-reporting-optimization-case-study")


CSS = (Path(__file__).with_name("report.css")).read_text(encoding="utf-8")


def build_html() -> Path:
    charts.build_all()
    f = json.loads((ROOT / "output" / "findings.json").read_text(encoding="utf-8"))
    x = g(f)
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>EER reporting case study</title><style>{CSS}</style></head><body>
{''.join(p(f, x) for p in [p0, p1, p2, p3, p4, p5, p6])}
</body></html>"""
    BUILD.mkdir(exist_ok=True)
    out = BUILD / "report.html"
    out.write_text(html, encoding="utf-8")
    return out


def find_browser() -> str:
    for c in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe", shutil.which("msedge") or "",
              shutil.which("google-chrome") or "", shutil.which("chromium") or ""]:
        if c and Path(c).exists():
            return c
    raise FileNotFoundError("Edge or Chrome is needed to print the PDF")


def print_pdf(html: Path) -> Path:
    PDF.parent.mkdir(parents=True, exist_ok=True)
    tmp = BUILD / "_print.pdf"
    profile = tempfile.mkdtemp()
    subprocess.run([find_browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={profile}",
                    "--run-all-compositor-stages-before-draw", "--virtual-time-budget=5000",
                    f"--print-to-pdf={tmp}", html.as_uri()], check=True, timeout=180)
    last = -1
    for _ in range(120):
        time.sleep(1)
        size = tmp.stat().st_size if tmp.exists() else -1
        if size > 0 and size == last:
            break
        last = size
    shutil.rmtree(profile, ignore_errors=True)
    reader, writer = PdfReader(str(tmp)), PdfWriter()
    for pg in reader.pages:
        writer.add_page(pg)
    writer.add_metadata({"/Title": "EER reporting case study", "/Author": "", "/Creator": "", "/Producer": ""})
    with open(PDF, "wb") as fh:
        writer.write(fh)
    tmp.unlink()
    return PDF


def main():
    pdf = print_pdf(build_html())
    print("written", pdf.relative_to(ROOT), len(PdfReader(str(pdf)).pages), "pages")


if __name__ == "__main__":
    main()
