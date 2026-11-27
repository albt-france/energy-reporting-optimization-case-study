"""Self-contained interactive dashboard (one HTML file, Plotly embedded, works offline): site/dashboard/index.html

Tabs: (1) Spanish power market, (2) Data quality & pipeline, (3) SQL performance, (4) Margin & churn,
(5) Improvements & commentary. Every figure is read from output/ (src/findings.py and the SQL marts).
    python src/build_dashboard.py
"""
import html
import json

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from run_sql import ROOT

OUT = ROOT / "output"
DEST = ROOT / "site" / "dashboard" / "index.html"
BLUE, ORANGE, GREY, RED, GREEN, INK, MUTED, GRID = "#2A78D6", "#EB6834", "#A3A19A", "#D03B3B", "#1BAF7A", "#0B0B0B", "#52514E", "#E1E0D9"
SEG = {"Residential": BLUE, "SME": ORANGE, "Total": INK}
FOOT = "Independent case study based on public data · fictional company · not affiliated with any employer or client"


def csv(n):
    return pd.read_csv(OUT / f"{n}.csv")


def layout(fig, title=None, y=None, h=330, legend=True):
    fig.update_layout(template="none", height=h, margin=dict(l=55, r=15, t=10, b=40), font=dict(family="Segoe UI, Arial", size=12, color=MUTED),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", showlegend=legend,
                      legend=dict(orientation="h", y=-0.18, x=0), hovermode="x unified")
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, title_text=y)
    return json.loads(fig.to_json())


def tab_market(f):
    d = csv("chart_market_daily")
    a = go.Figure(go.Scatter(x=d.date, y=d.ree_demand_mwh / 1000, mode="lines", line=dict(color=BLUE, width=1.5), name="Demand (GWh/day)"))
    b = go.Figure(go.Scatter(x=d.date, y=d.omie_avg, mode="lines", line=dict(color=BLUE, width=1.5), name="OMIE daily average"))
    b.add_vline(x="2025-10-01", line=dict(color=RED, dash="dash"))
    b.add_annotation(x="2025-10-01", y=1, yref="paper", text="1 Oct 2025: 15-minute periods", showarrow=False, xanchor="left", font=dict(color=RED))
    s = csv("chart_omie_switch_days")
    c = go.Figure()
    for day, col, lab in [("2025-09-30", GREY, "30 Sep 2025: 24 hourly prices"), ("2025-10-15", BLUE, "15 Oct 2025: 96 quarter-hour prices")]:
        x = s[s.date == day]
        c.add_trace(go.Scatter(x=(x.period - 1) * (24 / x.n_periods.iloc[0]), y=x.price_es, mode="lines", line=dict(color=col, shape="hv", width=2), name=lab))
    c.update_xaxes(title_text="hour of the day")
    p = csv("chart_pvpc_spot_month")
    e = go.Figure([go.Bar(x=p.month, y=p.pvpc, name="PVPC (regulated retail price)", marker_color=ORANGE),
                   go.Bar(x=p.month, y=p.spot, name="Spot (day-ahead)", marker_color=BLUE)])
    e.update_layout(barmode="group")
    m = f["market"]
    return [
        ("Daily electricity demand, Spain", "PUBLIC DATA", layout(a, y="GWh per day", legend=False),
         f"REE REData, national demand. 2025 total: {m['ree_demand_2025_gwh']:,} GWh as published by REE (extracted {m['extracted_on']})."),
        ("Day-ahead price, daily average", "PUBLIC DATA", layout(b, y="EUR/MWh", legend=False),
         f"OMIE marginal price, Spain. Average {m['omie_avg_2025']} EUR/MWh in 2025, {m['omie_avg_2026_jan_oct']} in Jan-Oct 2026 (as published by OMIE). Observed values only: no cause is inferred."),
        ("The trap: one price per hour becomes four", "PUBLIC DATA", layout(c, y="EUR/MWh"),
         f"{m['omie_days_24']} market days with hourly periods, {m['omie_days_96']} with 15-minute periods. Any hourly report must average (or weight) the 4 quarter-hour prices."),
        ("PVPC vs spot price, monthly average", "PUBLIC DATA", layout(e, y="EUR/MWh"),
         "REE real-time market prices. PVPC includes regulated components; spot is the wholesale price only."),
    ]


def tab_quality(f):
    q = csv("quality_checks")
    rows = "".join(f"<tr><td>{r.check_id}</td><td><span class='st st-{r.status.lower()}'>{r.status}</span></td><td>{html.escape(r.check_name)}</td>"
                   f"<td>{html.escape(str(r.value))}</td></tr>" for r in q.itertuples())
    t = csv("chart_legacy_vs_trusted")
    a = go.Figure([go.Bar(x=t.month, y=t.cost_metered / 1000, name="Trusted (average of quarter-hour prices, UTC join)", marker_color=BLUE),
                   go.Bar(x=t.month, y=t.l_cost / 1000, name="Legacy report", marker_color=RED)])
    a.update_layout(barmode="group")
    s = csv("chart_silent_meters")
    b = go.Figure()
    for seg, col in SEG.items():
        x = s[s.segment == seg]
        if len(x):
            b.add_trace(go.Scatter(x=x.day, y=x.kwh_metered, name=f"{seg} metered", line=dict(color=col, dash="dot")))
            b.add_trace(go.Scatter(x=x.day, y=x.kwh_trusted, name=f"{seg} trusted (imputed)", line=dict(color=col)))
    pm = f["pipeline"]
    nv = pm["naive_vs_typed"]
    lk = f["leak"]
    pipe = (f"<ul class='facts'><li><b>{pm['rows_read']:,}</b> rows read from {pm['files']} monthly gzip CSV files in chunks of {pm['chunk_rows']:,}; "
            f"<b>{pm['rows_written']:,}</b> written to Parquet (partitioned by month).</li>"
            f"<li>{pm['seconds_total']:.0f} s end to end, peak memory {pm['peak_memory_gb']} GB. Parquet {pm['parquet_mb']:,.0f} MB vs gzip CSV {pm['raw_gzip_mb']:,.0f} MB.</li>"
            f"<li>Typed reading (category, float32, UTC timestamps): {nv['typed_mb']:,.0f} MB in memory for one month vs {nv['naive_mb']:,.0f} MB read naively (-{nv['memory_saving'] * 100:.0f}%).</li>"
            f"<li>{pm['exact_duplicates_dropped']:,} re-sent duplicate rows dropped; {pm['missing_hours']:,} missing hours reported; "
            f"{pm['suspect_zero_rows']:,} silent-meter hours flagged.</li>"
            f"<li>Leakage (event 6): a churn model using <code>final_invoice_flag</code> scores AUC {lk['auc_leaky']:.3f}. The flag is written when the contract ends. "
            f"With as-of features only: AUC {lk['auc_asof']:.3f}.</li></ul>")
    l = f["legacy"]
    return [
        ("Automated checks (sql/02_quality_checks.sql)", "SIMULATED", None, f"<table class='tbl'><tr><th>Id</th><th>Status</th><th>Check</th><th>Value</th></tr>{rows}</table>"),
        ("Energy cost by month: legacy vs trusted (thousand EUR)", "SIMULATED", layout(a, y="kEUR"),
         f"From Oct 2025 the legacy report sums the 4 quarter-hour prices: cost x{l['cost_ratio_after_min']}-{l['cost_ratio_after_max']}. "
         f"Also: the repeated 02:00 of 25-hour days counted twice ({', '.join(f'{k}: {v:,.0f} kWh' for k, v in l['double_count_kwh'].items())})."),
        ("Silent meters, Zone E, daily kWh", "SIMULATED", layout(b, y="kWh per day"),
         f"{f['silent']['points']} points sent 0 kWh from 9 to 20 Feb 2026 without an estimate flag. Imputed from each point's own profile: {f['silent']['kwh_imputed']:,} kWh."),
        ("pandas pipeline (M4) and leakage check", "SIMULATED", None, pipe),
    ]


def tab_sql(f):
    b = csv("sql_benchmark")
    lab = {"q1_monthly_report": "Q1 monthly KPI report", "q2_rolling_7d": "Q2 7-day rolling average", "q3_contract_in_force": "Q3 contract in force",
           "q4_margin_mom": "Q4 margin month-on-month", "q1b_raw_pruned": "Q1 raw query rewritten (no fact table)"}
    names = [lab.get(q, q) for q in b["query"]]
    a = go.Figure([go.Bar(y=names, x=b.legacy_median_s, orientation="h", name="Legacy", marker_color=RED),
                   go.Bar(y=names, x=b.optimized_median_s, orientation="h", name="Rebuilt", marker_color=BLUE)])
    a.update_layout(barmode="group")
    a.update_xaxes(type="log", title_text="median of 5 runs, seconds (log scale)")
    rows = "".join(f"<tr><td>{lab.get(r.query, r.query)}</td><td>{r.legacy_median_s:.3f}</td><td>{r.optimized_median_s:.3f}</td><td><b>x{r.speedup}</b></td>"
                   f"<td>{'yes' if r.same_result else 'NO'}</td><td>{r.legacy_rows_scanned:,}</td><td>{r.optimized_rows_scanned:,}</td></tr>" for r in b.itertuples())
    tech = ("<ul class='facts'><li><b>Q1</b>: filter on the partition column (<code>month IN (...)</code>) instead of <code>strftime(ts_local)</code>, so 2 files are read instead of 22; "
            "hourly price table built once and joined on UTC; previous month with <code>LAG</code> instead of a second full scan.</li>"
            "<li><b>Q2</b>: window frame <code>RANGE 6 DAYS PRECEDING</code> instead of a correlated subquery per row.</li>"
            "<li><b>Q3</b>: <code>ASOF JOIN</code> instead of nested correlated <code>MAX(valid_from)</code>.</li>"
            "<li><b>Q4</b>: aggregate once, then <code>LAG</code>, instead of re-aggregating the previous month per group.</li>"
            "<li>Each pair returns the same rows (checked to 0.01); DuckDB 1.x, 16 GB laptop, warm cache.</li></ul>")
    sp = f["spark"]
    spark = (f"<p>PySpark 3.5 recomputes kWh and energy cost by month and segment from all {f['data']['readings']:,} readings: "
             f"max difference {sp['max_abs_diff_kwh']:.6f} kWh and {sp['max_abs_diff_cost_eur']:.6f} EUR vs DuckDB ({sp['groups']} groups, {sp['spark_seconds']} s; input: {sp['input']}).</p>"
             if sp.get("input") != "not run" else "<p>Spark was not available on this run (Java missing); the check is skipped.</p>")
    return [
        ("Legacy vs rebuilt, by query", "SIMULATED", layout(a, h=300), "DuckDB profiler (EXPLAIN ANALYZE) gives the rows returned by scan operators (after pushed-down filters) and the slowest operator for each run."),
        ("Measured results", "SIMULATED", None, f"<table class='tbl'><tr><th>Query</th><th>Legacy s</th><th>Rebuilt s</th><th>Speed-up</th><th>Same result</th>"
                                                f"<th>Rows out of scans (legacy)</th><th>Rows out of scans (rebuilt)</th></tr>{rows}</table>"),
        ("What changed", "SIMULATED", None, tech),
        ("Same numbers on another engine: PySpark", "SIMULATED", None, spark),
    ]


def tab_margin(f):
    s = csv("mart_margin_segment_month")
    t = csv("chart_legacy_vs_trusted")
    a = go.Figure()
    for seg in ("Residential", "SME"):
        x = s[s.segment == seg]
        a.add_trace(go.Scatter(x=x.month, y=x.margin_per_kwh, name=seg, line=dict(color=SEG[seg], width=2)))
    a.add_trace(go.Scatter(x=t.month, y=t.margin / t.kwh, name="Total (trusted)", line=dict(color=INK, width=2)))
    a.add_trace(go.Scatter(x=t.month, y=t.l_margin_per_kwh, name="Total, legacy report", line=dict(color=RED, dash="dot")))
    sim = csv("mart_simpson")
    b = go.Figure()
    for yr, col in (("2025", GREY), ("2026", BLUE)):
        x = sim[sim.year.astype(str) == yr]
        b.add_trace(go.Bar(x=x.segment, y=x.margin_per_kwh, name=yr if yr == "2025" else "2026 (Jan-Oct)", marker_color=col,
                           text=[f"{v:.4f}" for v in x.margin_per_kwh], textposition="outside"))
    so = csv("mart_sme_offer_month")
    ch = csv("mart_churn_month")
    ch = ch[ch.segment == "SME"].assign(grp=lambda d: d.offer.eq("Fixed").map({True: "SME Fixed", False: "SME other offers"}))
    ch = ch.groupby(["month", "grp"]).agg(churned=("churned", "sum"), active=("active", "sum")).reset_index()
    c = go.Figure()
    for g, col in (("SME Fixed", ORANGE), ("SME other offers", GREY)):
        x = ch[ch.grp == g]
        c.add_trace(go.Bar(x=x.month, y=x.churned / x.active, name=f"{g}: churn rate", marker_color=col))
    c.add_vline(x="2026-03", line=dict(color=RED, dash="dash"))
    c.update_yaxes(tickformat=".1%")
    se = csv("mart_seasonality")
    x = se[se.segment == "SME"]
    d = go.Figure([go.Bar(x=x.month, y=x.kwh_per_point, name="SME kWh per supplied point", marker_color=[ORANGE if m.endswith("-08") else BLUE for m in x.month]),
                   go.Scatter(x=x.month, y=x.churn_rate, name="SME churn rate (right axis)", yaxis="y2", line=dict(color=INK))])
    d.update_layout(yaxis2=dict(overlaying="y", side="right", tickformat=".1%", showgrid=False))
    pi, fs, sp = f["price_increase"], f["false_signal"], f["simpson"]
    return [
        ("Gross margin per kWh by month", "SIMULATED", layout(a, y="EUR/kWh"),
         f"Trusted layer vs legacy. Legacy shows a negative margin from {f['legacy']['first_negative_month']}: an artefact of the quarter-hour price sum."),
        ("Simpson's paradox: margin per kWh by year", "SIMULATED", layout(b, y="EUR/kWh"),
         f"Total {sp['Total|2025']['margin_per_kwh']:.4f} -> {sp['Total|2026']['margin_per_kwh']:.4f} EUR/kWh, but residential {sp['Residential|2025']['margin_per_kwh']:.4f} -> "
         f"{sp['Residential|2026']['margin_per_kwh']:.4f} and SME {sp['SME|2025']['margin_per_kwh']:.4f} -> {sp['SME|2026']['margin_per_kwh']:.4f}. "
         f"SME share of kWh: {sp['SME|2025']['kwh_share']:.0%} -> {sp['SME|2026']['kwh_share']:.0%}."),
        ("SME Fixed price increase (1 Mar 2026): churn", "SIMULATED", layout(c),
         f"SME Fixed margin {pi['margin_jan_feb']:.4f} -> {pi['margin_mar_oct']:.4f} EUR/kWh; monthly churn {pi['churn_before']:.2%} -> {pi['churn_after']:.2%} "
         f"(other SME offers {pi['churn_other_before']:.2%} -> {pi['churn_other_after']:.2%})."),
        ("False signal: the August SME drop is seasonality, not churn", "SIMULATED", layout(d, y="kWh per point"),
         f"kWh per point in August: {fs['2025-08']['kwh_per_point_mom']:+.0%} (2025) and {fs['2026-08']['kwh_per_point_mom']:+.0%} (2026) on July, "
         f"while {fs['2025-08']['points_vs_july']:.0%} and {fs['2026-08']['points_vs_july']:.0%} of July's points are still supplied. Not escalated."),
    ]


def tab_improve(f):
    rows = "".join(f"<tr><td><b>{b['priority']}</b></td><td>{b['id']}</td><td>{html.escape(b['improvement'])}</td><td>{b['impact']}</td><td>{b['effort']}</td>"
                   f"<td>{html.escape(b['evidence'])}</td></tr>" for b in f["backlog"])
    c = csv("monthly_commentary")
    tpl = c[c.source.str.startswith("template")]
    com = "".join(f"<p><b>{r.month}</b> · number check: <span class='st st-pass'>{r.number_check}</span><br>{html.escape(r.text)}</p>" for r in tpl.itertuples())
    st = c[c.source.str.startswith("checker")].iloc[0]
    return [
        ("Prioritised improvement backlog (M6)", "SIMULATED", None,
         f"<table class='tbl'><tr><th>Priority</th><th>Id</th><th>Improvement</th><th>Impact</th><th>Effort</th><th>Evidence</th></tr>{rows}</table>"),
        ("Monthly commentary (templates, published)", "SIMULATED", None,
         com + f"<p class='note'>Checker self-test: a sentence with an invented figure ({html.escape(str(st.unknown_numbers))}) is <b>{st.number_check}</b>. "
               "An LLM draft is only produced when a key is configured, and never published without passing the same check.</p>"),
    ]


TABS = [("t1", "Spanish power market", tab_market), ("t2", "Data quality & pipeline", tab_quality), ("t3", "SQL performance", tab_sql),
        ("t4", "Margin & churn", tab_margin), ("t5", "Improvements & commentary", tab_improve)]

CSS = """
* { box-sizing: border-box; }
body { margin:0; font-family:'Segoe UI', Arial, sans-serif; background:#F4F4F2; color:#0B0B0B; }
.wrap { max-width:1320px; margin:0 auto; padding:20px 16px 40px; }
h1 { font-size:24px; margin:0 0 4px; } .sub { color:#52514E; margin:0 0 14px; font-size:14px; }
nav { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:12px; }
nav button { border:1px solid #E1E0D9; background:#FCFCFB; color:#0B0B0B; padding:7px 12px; border-radius:6px; cursor:pointer; font:inherit; font-size:14px; }
nav button.on { border-color:#2A78D6; color:#2A78D6; font-weight:600; }
.tab { display:none; } .tab.on { display:grid; grid-template-columns:repeat(auto-fit, minmax(560px, 1fr)); gap:12px; }
.card { background:#FCFCFB; border:1px solid #E1E0D9; border-radius:8px; padding:12px 14px; min-width:0; }
.card h2 { font-size:15px; margin:0 0 6px; } .card p, .card li { font-size:13px; color:#52514E; margin:4px 0; line-height:1.45; }
.tag { font-size:10.5px; font-weight:700; letter-spacing:.06em; padding:2px 7px; border-radius:4px; margin-left:6px; vertical-align:middle; }
.pub { background:#E3EEFB; color:#1C5CAB; } .sim { background:#FBE9E0; color:#9A3B12; }
.tbl { border-collapse:collapse; width:100%; font-size:12.5px; } .tbl th, .tbl td { text-align:left; padding:4px 6px; border-bottom:1px solid #E1E0D9; vertical-align:top; }
.tbl th { color:#52514E; font-weight:600; }
.st { font-weight:700; font-size:11px; padding:1px 6px; border-radius:3px; }
.st-fail { background:#FBE3E3; color:#A32020; } .st-warn { background:#FDF1DC; color:#8A5A00; } .st-pass { background:#E2F4EC; color:#146B47; } .st-rejected { background:#FBE3E3; color:#A32020; }
.note { font-size:12px !important; color:#6B6A65 !important; } code { font-size:12px; background:#F0EFEC; padding:0 3px; border-radius:3px; }
footer { margin-top:18px; font-size:12px; color:#898781; }
"""


def main():
    f = json.loads((OUT / "findings.json").read_text(encoding="utf-8"))
    figs, sections = {}, []
    for tid, name, fn in TABS:
        cards = []
        for i, (title, tag, fig, text) in enumerate(fn(f)):
            cls = "pub" if tag.startswith("PUBLIC") else "sim"
            body = ""
            if fig is not None:
                fid = f"{tid}_{i}"
                figs[fid] = fig
                body = f"<div id='{fid}' class='plot'></div><p>{text}</p>"
            else:
                body = text
            cards.append(f"<div class='card'><h2>{html.escape(title)}<span class='tag {cls}'>{tag}</span></h2>{body}</div>")
        sections.append(f"<section id='{tid}' class='tab{' on' if tid == 't1' else ''}'>{''.join(cards)}</section>")
    nav = "".join(f"<button data-t='{tid}' class='{'on' if tid == 't1' else ''}'>{name}</button>" for tid, name, _ in TABS)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>EER reporting case study · dashboard</title><style>{CSS}</style><script>{get_plotlyjs()}</script></head><body><div class="wrap">
<h1>Example Energy Retail (fictional) · trusted reporting</h1>
<p class="sub">Companion to the PDF report. Spanish market data is real (<span class="tag pub">PUBLIC DATA</span> OMIE, REE, Eurostat, as published, extracted {f['market']['extracted_on']});
company data is simulated (<span class="tag sim">SIMULATED</span> EER, 3,000 supply points, {f['data']['readings']:,} hourly readings, Jan 2025 - Oct 2026).</p>
<nav id="nav">{nav}</nav>
{''.join(sections)}
<footer>{FOOT} · Sources: OMIE (omie.es), REE REData (ree.es), Eurostat nrg_pc_204 (CC BY 4.0), Nager.Date. No tariff, energy or investment advice.</footer>
</div>
<script>
const FIGS = {json.dumps(figs)};
const drawn = {{}};
function draw(tab) {{
  document.querySelectorAll('#' + tab + ' .plot').forEach(el => {{
    if (!drawn[el.id]) {{ const f = FIGS[el.id]; Plotly.newPlot(el, f.data, f.layout, {{displaylogo:false, responsive:true}}); drawn[el.id] = 1; }}
  }});
}}
document.querySelectorAll('#nav button').forEach(b => b.onclick = () => {{
  document.querySelectorAll('#nav button').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('on', t.id === b.dataset.t));
  draw(b.dataset.t);
}});
draw('t1');
</script></body></html>"""
    DEST.parent.mkdir(parents=True, exist_ok=True)
    DEST.write_text(page, encoding="utf-8")
    print("written", DEST.relative_to(ROOT), f"{DEST.stat().st_size / 1e6:.1f} MB,", len(figs), "charts")


if __name__ == "__main__":
    main()
