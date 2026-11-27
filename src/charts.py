"""Matplotlib charts for the PDF and the README (docs/img/*.png). Every number is read from output/.

Style (same as the earlier case studies): light page, white cards, blue for the data, grey for comparison, red for
the legacy / thresholds, orange for SMEs, Segoe UI. The data type (PUBLIC DATA / SIMULATED) is shown on each PDF card.
"""
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import pandas as pd

from run_sql import ROOT

OUT = ROOT / "output"
IMG = ROOT / "docs" / "img"
BLUE, GREY, RED, INK, MUTED, GRID, ORANGE = "#2A78D6", "#A3A19A", "#D03B3B", "#0B0B0B", "#52514E", "#E1E0D9", "#EB6834"
plt.rcParams.update({
    "font.family": "Segoe UI", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "figure.facecolor": "white", "axes.facecolor": "white", "legend.frameon": False,
    "axes.titlesize": 11, "axes.titleweight": "semibold", "axes.titlecolor": INK, "axes.titlelocation": "left",
})
SIZE = (6.4, 3.3)


def csv(n):
    return pd.read_csv(OUT / f"{n}.csv")


def save(fig, name):
    IMG.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(IMG / f"{name}.png", dpi=200)
    plt.close(fig)


def month_axis(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))


def mdate(s):
    return pd.to_datetime(s + "-01") if len(str(s.iloc[0])) == 7 else pd.to_datetime(s)


def market():
    d = csv("chart_market_daily")
    d["date"] = pd.to_datetime(d.date)
    fig, ax = plt.subplots(figsize=SIZE)
    ax.plot(d.date, d.ree_demand_mwh / 1000, color=BLUE, lw=0.9)
    ax.plot(d.date, d.ree_demand_mwh.rolling(28, center=True).mean() / 1000, color=INK, lw=1.6, label="28-day average")
    ax.set_title("National electricity demand, GWh per day (REE)")
    ax.legend(loc="lower right")
    month_axis(ax)
    save(fig, "market_demand")
    fig, ax = plt.subplots(figsize=SIZE)
    ax.plot(d.date, d.omie_avg, color=BLUE, lw=1)
    ax.axvline(pd.Timestamp("2025-10-01"), color=RED, ls="--", lw=1.2)
    ax.text(pd.Timestamp("2025-10-08"), ax.get_ylim()[1] * 0.92, "1 Oct 2025:\n15-minute periods", color=RED, fontsize=9, va="top")
    ax.set_title("OMIE day-ahead price, Spain, daily average (EUR/MWh)")
    month_axis(ax)
    save(fig, "omie_daily")
    s = csv("chart_omie_switch_days")
    fig, ax = plt.subplots(figsize=SIZE)
    for day, col, lab in [("2025-09-30", GREY, "30 Sep 2025: 24 hourly prices"), ("2025-10-15", BLUE, "15 Oct 2025: 96 quarter-hour prices")]:
        x = s[s.date == day]
        ax.step((x.period - 1) * 24 / x.n_periods.iloc[0], x.price_es, where="post", color=col, lw=1.6, label=lab)
    ax.set_xlabel("hour of the day")
    ax.set_title("Same market, new grain: one price per hour becomes four")
    ax.legend(loc="upper left", fontsize=8.5)
    save(fig, "omie_switch")


def legacy():
    t = csv("chart_legacy_vs_trusted")
    t["m"] = pd.to_datetime(t.month + "-01")
    fig, ax = plt.subplots(figsize=SIZE)
    ax.bar(t.m - pd.Timedelta(days=7), t.cost_metered / 1e3, width=13, color=BLUE, label="Rebuilt: average of the 4 prices, UTC join")
    ax.bar(t.m + pd.Timedelta(days=7), t.l_cost / 1e3, width=13, color=RED, label="Legacy report: sum of the 4 prices")
    ax.set_title("Energy cost by month, thousand EUR")
    ax.legend(loc="upper left", fontsize=8.5)
    month_axis(ax)
    save(fig, "legacy_cost")
    fig, ax = plt.subplots(figsize=SIZE)
    ax.plot(t.m, t.margin / t.kwh, color=INK, lw=2, label="Rebuilt (trusted)")
    ax.plot(t.m, t.l_margin_per_kwh, color=RED, lw=1.6, ls="--", label="Legacy report")
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.set_title("Gross margin per kWh, all customers (EUR/kWh)")
    ax.legend(loc="lower left", fontsize=8.5)
    month_axis(ax)
    save(fig, "margin_legacy")


def silent():
    s = csv("chart_silent_meters")
    s["day"] = pd.to_datetime(s.day)
    x = s.groupby("day")[["kwh_metered", "kwh_trusted"]].sum().reset_index()
    fig, ax = plt.subplots(figsize=SIZE)
    ax.axvspan(pd.Timestamp("2026-02-09"), pd.Timestamp("2026-02-21"), color="#FBE9E0", lw=0)
    ax.plot(x.day, x.kwh_trusted / 1e3, color=BLUE, lw=2, label="Trusted (silent hours imputed)")
    ax.plot(x.day, x.kwh_metered / 1e3, color=RED, lw=1.4, ls="--", label="Metered (as received)")
    ax.set_title("Zone E, MWh per day: 85 meters silent from 9 to 20 Feb 2026")
    ax.legend(loc="lower left", fontsize=8.5)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    save(fig, "silent_meters")


def bench():
    b = csv("sql_benchmark")
    lab = {"q1_monthly_report": "Q1 monthly KPI report", "q2_rolling_7d": "Q2 7-day rolling avg", "q3_contract_in_force": "Q3 contract in force",
           "q4_margin_mom": "Q4 margin MoM", "q1b_raw_pruned": "Q1 raw query rewritten"}
    fig, ax = plt.subplots(figsize=SIZE)
    y = range(len(b))
    ax.barh([i + 0.2 for i in y], b.legacy_median_s, height=0.38, color=RED, label="Legacy")
    ax.barh([i - 0.2 for i in y], b.optimized_median_s, height=0.38, color=BLUE, label="Rebuilt")
    for i, r in enumerate(b.itertuples()):
        ax.text(r.legacy_median_s * 1.15, i + 0.2, f"x{r.speedup:g}", va="center", fontsize=9, color=INK, fontweight="bold")
    ax.set_yticks(list(y), [lab.get(q, q) for q in b["query"]])
    ax.set_xscale("log")
    ax.invert_yaxis()
    ax.set_xlabel("median of 5 runs, seconds (log scale)")
    ax.set_title("Same results, measured speed-up per query (DuckDB)")
    ax.legend(loc="lower right", fontsize=8.5)
    save(fig, "sql_bench")


def margin():
    sim = csv("mart_simpson")
    fig, ax = plt.subplots(figsize=SIZE)
    segs = ["Residential", "SME", "Total"]
    for j, (yr, col) in enumerate((("2025", GREY), ("2026", BLUE))):
        x = sim[sim.year.astype(str) == yr].set_index("segment").loc[segs]
        bars = ax.bar([i + (j - 0.5) * 0.38 for i in range(3)], x.margin_per_kwh, width=0.38, color=col, label=yr if yr == "2025" else "2026 (Jan-Oct)")
        for bb, v in zip(bars, x.margin_per_kwh):
            ax.text(bb.get_x() + bb.get_width() / 2, v, f"{v:.4f}", ha="center", va="bottom", fontsize=8.5)
    sh = sim[sim.segment == "SME"].set_index(sim[sim.segment == "SME"].year.astype(str)).kwh_share
    ax.set_xticks(range(3), ["Residential", "SME", f"Total\n(SME share of kWh {sh['2025']:.0%} -> {sh['2026']:.0%})"])
    ax.set_title("Margin per kWh: down in each segment, up in total (EUR/kWh)")
    ax.legend(loc="upper left", fontsize=8.5)
    save(fig, "simpson")
    ch = csv("mart_churn_month")
    ch = ch[ch.segment == "SME"].assign(grp=lambda d: d.offer.eq("Fixed").map({True: "SME Fixed", False: "SME other offers"}))
    ch = ch.groupby(["month", "grp"]).agg(churned=("churned", "sum"), active=("active", "sum")).reset_index()
    ch["q"] = pd.PeriodIndex(ch.month, freq="M").asfreq("Q").astype(str)
    q = ch.groupby(["q", "grp"]).agg(churned=("churned", "sum"), active=("active", "sum")).reset_index()
    fig, ax = plt.subplots(figsize=SIZE)
    qs = sorted(q.q.unique())
    for j, (g, col) in enumerate((("SME Fixed", ORANGE), ("SME other offers", GREY))):
        x = q[q.grp == g].set_index("q").reindex(qs)
        ax.bar([i + (j - 0.5) * 0.38 for i in range(len(qs))], x.churned / x.active, width=0.38, color=col, label=g)
    ax.axvline(qs.index("2026Q1") + 0.5 - 0.17, color=RED, ls="--", lw=1)
    ax.text(qs.index("2026Q1") + 0.4, ax.get_ylim()[1] * 0.95, "price +0.015 EUR/kWh\n1 Mar 2026", color=RED, fontsize=8.5, va="top", ha="right")
    ax.set_xticks(range(len(qs)), [s.replace("Q", " Q") if s != "2026Q4" else "2026 Q4 (Oct)" for s in qs], fontsize=8.5)
    ax.yaxis.set_major_locator(mtick.MultipleLocator(0.005))
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=1))
    ax.set_title("Monthly churn rate by quarter, SME customers")
    ax.legend(loc="upper left", fontsize=8.5)
    save(fig, "price_increase")
    se = csv("mart_seasonality")
    x = se[se.segment == "SME"].copy()
    x["m"] = pd.to_datetime(x.month + "-01")
    fig, ax = plt.subplots(figsize=SIZE)
    ax.bar(x.m, x.kwh_per_point, width=20, color=[ORANGE if m.endswith("-08") else BLUE for m in x.month])
    ax.set_ylabel("kWh per supplied point")
    ax2 = ax.twinx()
    ax2.plot(x.m, x.churn_rate, color=INK, lw=1.6, marker="o", ms=3)
    ax2.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=1))
    ax2.set_ylim(0, max(0.05, x.churn_rate.max() * 1.3))
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    ax2.set_ylabel("churn rate (line)")
    ax.set_title("SMEs: August consumption drops every year, churn does not follow")
    month_axis(ax)
    save(fig, "august")


def build_all():
    for f in (market, legacy, silent, bench, margin):
        f()


if __name__ == "__main__":
    build_all()
    print("charts written to", IMG)
