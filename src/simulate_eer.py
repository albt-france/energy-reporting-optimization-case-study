"""Simulate Example Energy Retail (EER), a FICTIONAL Spanish electricity retailer (seed 42).

    python src/simulate_eer.py

Everything about EER is SIMULATED: 3,000 supply points (SP000001-SP003000, 2,600 residential and 400 SME), their
customers (CU00001...), contracts, monthly invoices and the hourly meter export (one gzip CSV per month, local time
with UTC offset, like a meter-data-management export). No real CUPS code, address, account number or person name.
The market side is REAL: day-ahead prices from OMIE (as published, at their real 60- or 15-minute step), national
demand from REE (season pattern) and Spanish national holidays (Nager.Date).

Outputs (data/simulated/, regenerated, not versioned): meter_exports/readings_YYYY-MM.csv.gz, supply_points,
customers, contracts, invoices, market_prices, holidays (Parquet), and data/_hidden_truth.csv (the planted events,
used only by the tests; removed before publication).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / "data" / "public"
SIM = ROOT / "data" / "simulated"
EXP = SIM / "meter_exports"
TZ = "Europe/Madrid"
SEED = 42
N_RES, N_SME = 2600, 400
START_LOCAL, END_LOCAL = pd.Timestamp("2025-01-01", tz=TZ), pd.Timestamp("2026-11-01", tz=TZ)
ZONES = ["Zone N", "Zone S", "Zone E", "Zone W"]
OFFERS = ["Fixed", "Indexed", "TimeOfUse"]
# target gross margin on energy (EUR/kWh) by segment and year; SME Fixed gets +0.015 on 2026-03-01 (event 4)
MARGIN = {("Residential", 2025): 0.028, ("Residential", 2026): 0.024, ("SME", 2025): 0.066, ("SME", 2026): 0.054}
SME_FIXED_INCREASE, INCREASE_DATE = 0.015, pd.Timestamp("2026-03-01")
SILENT = (pd.Timestamp("2026-02-09"), pd.Timestamp("2026-02-20"), 85)  # event 3: first day, last day, points
IEE, VAT = 0.051127, 0.21  # electricity tax and VAT (simplified: same rules for both segments)
POWER_TERM = {"Residential": 13.8, "SME": 36.0}  # EUR per supply point per month (simplified)

rng = np.random.default_rng(SEED)


# ------------------------------------------------------------------ real market data
def market_prices() -> pd.DataFrame:
    """OMIE day-ahead marginal price for Spain, one row per market period, with the UTC start of the period.
    Period p of a market day starts p-1 steps after local midnight (elapsed time), which handles 23/25-hour days."""
    o = pd.read_csv(PUB / "omie_marginal_prices.csv")
    o["step_min"] = np.where(o.n_periods <= 25, 60, 15)
    midnight = pd.to_datetime(o.date).dt.tz_localize(TZ).dt.tz_convert("UTC")
    o["ts_utc"] = midnight + pd.to_timedelta((o.period - 1) * o.step_min, unit="min")
    o["ts_local"] = o.ts_utc.dt.tz_convert(TZ).dt.tz_localize(None)
    o["source"] = "OMIE marginalpdbc"
    days = set(o.date)
    # fallback for days OMIE did not serve: REE real-time spot price (same market, same step)
    want = pd.date_range(START_LOCAL.date(), (END_LOCAL - pd.Timedelta(days=1)).date(), freq="D").strftime("%Y-%m-%d")
    miss = [d for d in want if d not in days]
    if miss:
        r = pd.read_csv(PUB / "ree_prices.csv")
        r = r[r.series.str.startswith("Spot")].copy()
        r["ts_utc"] = pd.to_datetime(r.ts, utc=True)
        r["date"] = r.ts_utc.dt.tz_convert(TZ).dt.strftime("%Y-%m-%d")
        r = r[r.date.isin(miss)].sort_values("ts_utc")
        r["period"] = r.groupby("date").cumcount() + 1
        r["n_periods"] = r.groupby("date").period.transform("size")
        r["step_min"] = np.where(r.n_periods <= 25, 60, 15)
        r["price_es"] = r.eur_mwh
        r["price_pt"] = np.nan
        r["ts_local"] = r.ts_utc.dt.tz_convert(TZ).dt.tz_localize(None)
        r["source"] = "REE spot (fallback)"
        o = pd.concat([o, r[o.columns]], ignore_index=True)
        print("market prices: REE fallback for", len(miss), "days")
    o = o.sort_values("ts_utc").reset_index(drop=True)
    return o[["date", "period", "n_periods", "step_min", "ts_utc", "ts_local", "price_es", "price_pt", "source"]]


def hourly_price(mp: pd.DataFrame, hours_utc: pd.DatetimeIndex) -> np.ndarray:
    """EUR/MWh for each UTC hour: the hourly price, or the mean of the 4 quarter-hour prices since 1 Oct 2025
    (hourly meter reads have no sub-hour profile, so the 4 quarters weigh the same)."""
    h = mp.assign(hour=mp.ts_utc.dt.floor("h")).groupby("hour").price_es.mean()
    p = h.reindex(hours_utc)
    return p.interpolate(limit_direction="both").to_numpy()


# ------------------------------------------------------------------ entities
def entities():
    # SME customers own 1-3 supply points
    sizes = []
    while sum(sizes) < N_SME:
        sizes.append(int(rng.choice([1, 2, 3], p=[0.55, 0.3, 0.15])))
    sizes[-1] -= sum(sizes) - N_SME
    sizes = [s for s in sizes if s > 0]
    seg = ["Residential"] * N_RES + ["SME"] * len(sizes)
    n_sps = [1] * N_RES + sizes
    cust = pd.DataFrame({"segment": seg, "n_sps": n_sps})
    cust = cust.sample(frac=1, random_state=SEED).reset_index(drop=True)
    cust["customer_id"] = [f"CU{i + 1:05d}" for i in range(len(cust))]
    cust["zone"] = rng.choice(ZONES, len(cust), p=[0.3, 0.25, 0.25, 0.2])
    res = cust.segment.eq("Residential")
    cust["offer"] = np.where(res, rng.choice(OFFERS, len(cust), p=[0.55, 0.25, 0.20]),
                             rng.choice(OFFERS, len(cust), p=[0.50, 0.35, 0.15]))
    # entry: most residential customers predate 2025; EER grows its SME book from mid-2025 (mix shift, event 5)
    old = np.where(res, rng.random(len(cust)) < 0.962, rng.random(len(cust)) < 0.30)
    before = pd.to_datetime("2019-01-01") + pd.to_timedelta(rng.integers(0, 6 * 365, len(cust)), unit="D")
    new_res = pd.to_datetime("2025-01-01") + pd.to_timedelta(rng.integers(0, 638, len(cust)), unit="D")
    new_sme = pd.to_datetime("2025-06-01") + pd.to_timedelta(rng.integers(0, 334, len(cust)), unit="D")
    cust["entry_date"] = np.where(old, before, np.where(res, new_res, new_sme))
    cust["entry_date"] = pd.to_datetime(cust.entry_date).dt.normalize()
    cust["churn_date"] = churn(cust)
    sp = cust.loc[cust.index.repeat(cust.n_sps), ["customer_id", "segment", "zone", "offer", "entry_date", "churn_date"]]
    sp = sp.sample(frac=1, random_state=SEED + 1).reset_index(drop=True)
    sp.insert(0, "sp_id", [f"SP{i + 1:06d}" for i in range(len(sp))])
    resp = sp.segment.eq("Residential")
    sp["contracted_kw"] = np.where(resp, rng.choice([3.45, 4.6, 5.75, 6.9], len(sp), p=[.25, .45, .2, .1]),
                                   rng.choice([10.0, 15.0, 20.0, 30.0], len(sp), p=[.3, .35, .25, .1]))
    annual = np.where(resp, rng.lognormal(np.log(3300) - 0.1, 0.45, len(sp)), rng.lognormal(np.log(16000) - 0.18, 0.6, len(sp)))
    sp["annual_kwh"] = annual.round(0)
    return cust, sp


def churn(cust):
    """Monthly churn hazard per customer, 2025-01 to 2026-10. Not seasonal: August is a normal month (event 8)."""
    months = pd.period_range("2025-01", "2026-10", freq="M")
    out = []
    for c in cust.itertuples():
        end = pd.NaT
        for m in months:
            m0 = m.to_timestamp()
            if m0 + pd.offsets.MonthEnd(0) < c.entry_date:
                continue
            h = 0.0085 if c.segment == "Residential" else 0.0060
            if c.offer == "Indexed":
                h *= 1.25
            if (m0 - c.entry_date).days < 180:
                h *= 1.4
            if c.segment == "SME" and c.offer == "Fixed" and m0 >= INCREASE_DATE:  # event 4
                h *= 4.0 if m0 < pd.Timestamp("2026-06-01") else 2.0
            if rng.random() < h:
                first = max(m0, c.entry_date + pd.Timedelta(days=1))
                last = m0 + pd.offsets.MonthEnd(0)
                end = first + pd.Timedelta(days=int(rng.integers(0, max((last - first).days, 0) + 1)))
                break
        out.append(end)
    return pd.to_datetime(out)


# ------------------------------------------------------------------ load profiles
RES_SHAPE = np.array([.55, .45, .40, .38, .38, .42, .60, .85, .95, .90, .85, .85, .90, .95, .90, .80, .80, .90, 1.05, 1.30, 1.50, 1.55, 1.30, .85])
SME_WD = np.array([.35, .35, .35, .35, .35, .40, .55, .90, 1.60, 1.75, 1.80, 1.80, 1.75, 1.60, 1.65, 1.75, 1.70, 1.55, 1.20, .80, .55, .45, .40, .35])
SME_WE = np.full(24, 1.0)
RES_SHAPE, SME_WD = RES_SHAPE / RES_SHAPE.mean(), SME_WD / SME_WD.mean()


def calendar(hours_utc, national):
    loc = hours_utc.tz_convert(TZ)
    d = pd.DataFrame({"ts_utc": hours_utc, "ts_local": loc.tz_localize(None), "date": loc.strftime("%Y-%m-%d"),
                      "hour": loc.hour, "dow": loc.dayofweek, "month": loc.month})
    d["holiday"] = d.date.isin(national)
    d["workday"] = (d.dow < 5) & ~d.holiday
    d["peak"] = d.workday & d.hour.between(8, 21)
    return d


def seasonal_factor(cal):
    """REE national demand by calendar month, normalised to 1 (the season pattern of the simulated load)."""
    r = pd.read_csv(PUB / "ree_demand_daily.csv")
    r["m"] = pd.to_datetime(r.date).dt.month
    f = r.groupby("m").demand_mwh.mean()
    f = f / f.mean()
    return cal.month.map(f).to_numpy()


def load_matrix(sp, cal, season):
    """True hourly kWh, shape (supply points, hours)."""
    res = sp.segment.eq("Residential").to_numpy()
    h = cal.hour.to_numpy()
    wd = cal.workday.to_numpy()
    res_day = np.where(wd, 1.0, 1.07) * season
    sme_day = np.where(wd, 1.0, np.where(cal.dow.to_numpy() == 5, 0.5, 0.33)) * season ** 0.7
    sme_day = sme_day * np.where(cal.month.to_numpy() == 8, 0.66, 1.0)  # August: SMEs close or slow down (event 8)
    xmas = cal.ts_local.dt.strftime("%m-%d").to_numpy()
    sme_day = sme_day * np.where((xmas >= "12-24") | (xmas <= "01-06"), 0.8, 1.0)
    prof_res = RES_SHAPE[h] * res_day
    prof_sme = np.where(wd, SME_WD[h], SME_WE[h]) * sme_day
    base = (sp.annual_kwh.to_numpy() / 8760.0)[:, None]
    prof = np.where(res[:, None], prof_res[None, :], prof_sme[None, :])
    sigma = np.where(res, 0.30, 0.12)[:, None]
    noise = rng.lognormal(-sigma ** 2 / 2, sigma, size=prof.shape)
    return (base * prof * noise).astype(np.float64)


# ------------------------------------------------------------------ main
def write_export(month, ids, ts_str, k, quality, extra=None):
    n_sp, n_h = k.shape
    t = pa.table({
        "sp_id": pa.DictionaryArray.from_arrays(pa.array(np.repeat(np.arange(n_sp, dtype=np.int32), n_h)), pa.array(ids)).cast(pa.string()),
        "ts": pa.DictionaryArray.from_arrays(pa.array(np.tile(np.arange(n_h, dtype=np.int32), n_sp)), pa.array(ts_str)).cast(pa.string()),
        "kwh": pa.array(np.round(k.ravel(), 3)),
        "quality": pa.DictionaryArray.from_arrays(pa.array(quality.ravel().astype(np.int8)), pa.array(["R", "E"])).cast(pa.string()),
    })
    mask = ~np.isnan(t.column("kwh").to_numpy(zero_copy_only=False))
    t = t.filter(pa.array(mask))
    if extra is not None:
        t = pa.concat_tables([t, extra])
    with pa.CompressedOutputStream(str(EXP / f"readings_{month}.csv.gz"), "gzip") as out:
        pacsv.write_csv(t, out)
    return t.num_rows


def main():
    for d in (SIM, EXP):
        d.mkdir(parents=True, exist_ok=True)
    mp = market_prices()
    hol = pd.read_csv(PUB / "holidays_es.csv")
    national = set(hol[hol.national].date)
    cust, sp = entities()
    hours = pd.date_range(START_LOCAL.tz_convert("UTC"), END_LOCAL.tz_convert("UTC"), freq="h", inclusive="left")
    cal = calendar(hours, national)
    season = seasonal_factor(cal)
    price = hourly_price(mp, hours)
    offset = cal.ts_utc.dt.tz_convert(TZ).dt.strftime("%Y-%m-%d %H:%M:%S%z").str.replace(r"(\d\d)$", r":\1", regex=True)
    cal["ts_str"] = offset.to_numpy()
    cal["ym"] = cal.ts_local.dt.strftime("%Y-%m")

    # event 3: silent meters in Zone E (one meter batch), mostly SMEs
    active_feb = (sp.entry_date <= SILENT[0]) & ~(sp.churn_date <= SILENT[1] + pd.Timedelta(days=1))
    ze = sp[active_feb & sp.zone.eq("Zone E")]
    silent = list(ze[ze.segment.eq("SME")].sp_id.sample(60, random_state=SEED)) + \
        list(ze[ze.segment.eq("Residential")].sp_id.sample(SILENT[2] - 60, random_state=SEED))
    silent_set = set(silent)
    gaps_sp = set(sp[sp.churn_date.isna()].sp_id.sample(40, random_state=SEED + 2))
    dup_sp = set(sp[sp.churn_date.isna() & (sp.entry_date < "2026-05-01")].sp_id.sample(300, random_state=SEED + 3))

    agg, truth_silent_kwh, n_rows, gap_rows, dup_rows = [], 0.0, 0, 0, 0
    entry = sp.entry_date.to_numpy()
    end = sp.churn_date.fillna(pd.Timestamp("2100-01-01")).to_numpy()
    for ym, idx in cal.groupby("ym").indices.items():
        c = cal.iloc[idx]
        k = load_matrix(sp, c, season[idx])
        day = pd.to_datetime(c.date).to_numpy()
        active = (entry[:, None] <= day[None, :]) & (day[None, :] < end[:, None])
        k[~active] = np.nan
        keep = active.any(axis=1)
        p = price[idx]
        pk = c.peak.to_numpy()
        kz = np.nan_to_num(k)
        agg.append(pd.DataFrame({"sp_id": sp.sp_id, "month": ym, "kwh": kz.sum(1), "kwh_peak": (kz * pk).sum(1),
                                 "cost_eur": kz @ p / 1000.0})[keep])
        # what the meter export shows (raw): estimated reads, silent meters, gaps, re-sent rows
        raw = k.copy()
        quality = (rng.random(k.shape) < 0.006) & active
        sil_rows = sp.sp_id.isin(silent_set).to_numpy()
        sil_cols = (day >= np.datetime64(SILENT[0])) & (day <= np.datetime64(SILENT[1]))
        if sil_cols.any():
            truth_silent_kwh += np.nansum(raw[np.ix_(sil_rows, sil_cols)])
            sub = raw[np.ix_(sil_rows, sil_cols)]
            sub[~np.isnan(sub)] = 0.0
            raw[np.ix_(sil_rows, sil_cols)] = sub
            quality[np.ix_(sil_rows, sil_cols)] = False
        for i in np.where(sp.sp_id.isin(gaps_sp).to_numpy())[0]:
            if ym in ("2025-04", "2026-07"):
                j0 = int(rng.integers(0, len(idx) - 6))
                gap_rows += int((~np.isnan(raw[i, j0:j0 + 6])).sum())
                raw[i, j0:j0 + 6] = np.nan
        extra = None
        if ym == "2026-05":  # one day re-sent for 300 points: exact duplicate rows
            rows = sp.sp_id.isin(dup_sp).to_numpy()
            cols = c.date.eq("2026-05-14").to_numpy()
            sub = raw[np.ix_(rows, cols)]
            ids = np.repeat(sp.sp_id.to_numpy()[rows], cols.sum())
            ts = np.tile(c.ts_str.to_numpy()[cols], rows.sum())
            q = quality[np.ix_(rows, cols)].ravel()
            extra = pa.table({"sp_id": ids, "ts": ts, "kwh": np.round(sub.ravel(), 3), "quality": np.where(q, "E", "R")})
            dup_rows = extra.num_rows
        n_rows += write_export(ym, sp.sp_id.to_numpy(), c.ts_str.to_numpy(), raw, quality, extra)
        print(ym, "rows so far:", f"{n_rows:,}", flush=True)

    usage = pd.concat(agg, ignore_index=True).merge(sp[["sp_id", "customer_id", "segment", "offer"]], on="sp_id")
    contracts, invoices = pricing_and_invoices(cust, usage)

    mp.to_parquet(SIM / "market_prices.parquet", index=False)
    hol.to_parquet(SIM / "holidays.parquet", index=False)
    sp.drop(columns=["annual_kwh"]).to_parquet(SIM / "supply_points.parquet", index=False)
    cust.to_parquet(SIM / "customers.parquet", index=False)
    contracts.to_parquet(SIM / "contracts.parquet", index=False)
    invoices.to_parquet(SIM / "invoices.parquet", index=False)
    usage.to_parquet(SIM / "_true_usage.parquet", index=False)  # true kWh and cost per point-month (tests only)

    truth = pd.DataFrame([
        {"event": 1, "name": "25-hour day double count", "detail": "2025-10-26 local 02:00 occurs twice; a join on local time fans out"},
        {"event": 2, "name": "quarter-hour prices summed", "detail": "from 2025-10-01 OMIE publishes 96 periods; legacy SUMs 4 prices per hour"},
        {"event": 3, "name": "silent meters", "detail": f"{len(silent)} points report 0 kWh from {SILENT[0].date()} to {SILENT[1].date()} without estimate flag",
         "value": round(truth_silent_kwh, 1), "sp_ids": ",".join(sorted(silent))},
        {"event": 4, "name": "SME Fixed price increase", "detail": f"+{SME_FIXED_INCREASE} EUR/kWh on {INCREASE_DATE.date()}; churn hazard x4 then x2"},
        {"event": 5, "name": "Simpson", "detail": "margin per kWh falls in each segment 2025->2026 but rises in total (mix shift to SME)"},
        {"event": 6, "name": "leakage", "detail": "invoices.final_invoice_flag is written at termination"},
        {"event": 7, "name": "slow legacy query", "detail": "correlated subqueries, full history scan; optimized must be >=10x faster"},
        {"event": 8, "name": "false signal", "detail": "SME consumption drops in August and on national holidays: seasonality, churn hazard unchanged"},
        {"event": 0, "name": "export defects", "detail": f"{dup_rows} re-sent duplicate rows (2026-05-14), {gap_rows} missing hours (40 points)"},
    ])
    truth.to_csv(ROOT / "data" / "_hidden_truth.csv", index=False)
    meta = {"rows_in_export": n_rows, "duplicate_rows": dup_rows, "gap_rows": gap_rows, "supply_points": len(sp),
            "customers": len(cust), "hours": len(hours)}
    (SIM / "simulation_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print("simulation:", meta)


def pricing_and_invoices(cust, usage):
    """Prices are set from the profile-weighted energy cost of each segment x offer x year, plus a target margin."""
    u = usage.copy()
    u["year"] = u.month.str[:4].astype(int)
    u["kwh_off"] = u.kwh - u.kwh_peak
    # peak / off-peak cost split from the hourly cost is not kept per point; approximate with the group ratio
    g = u.groupby(["segment", "offer", "year"]).agg(kwh=("kwh", "sum"), cost=("cost_eur", "sum"),
                                                     kp=("kwh_peak", "sum")).reset_index()
    g["avg_cost"] = g.cost / g.kwh
    rows = []
    for c in cust.itertuples():
        for year, v_from, v_to in [(2025, "2025-01-01", "2025-12-31"), (2026, "2026-01-01", "2026-10-31")]:
            ac = g[(g.segment == c.segment) & (g.offer == c.offer) & (g.year == year)].avg_cost
            if ac.empty:
                continue
            ac, m = float(ac.iloc[0]), MARGIN[(c.segment, year)]
            base = {"customer_id": c.customer_id, "offer": c.offer}
            if c.offer == "Fixed":
                price = round(ac + m, 4)
                if c.segment == "SME" and year == 2026:
                    rows.append({**base, "valid_from": v_from, "valid_to": "2026-02-28", "energy_price_eur_kwh": price, "price_change_eur_kwh": 0.0})
                    rows.append({**base, "valid_from": "2026-03-01", "valid_to": v_to, "energy_price_eur_kwh": round(price + SME_FIXED_INCREASE, 4),
                                 "price_change_eur_kwh": SME_FIXED_INCREASE})
                    continue
                rows.append({**base, "valid_from": v_from, "valid_to": v_to, "energy_price_eur_kwh": price, "price_change_eur_kwh": 0.0})
            elif c.offer == "TimeOfUse":
                rows.append({**base, "valid_from": v_from, "valid_to": v_to, "peak_price_eur_kwh": round((ac + m) * 1.25, 4),
                             "offpeak_price_eur_kwh": None, "price_change_eur_kwh": 0.0})
            else:
                rows.append({**base, "valid_from": v_from, "valid_to": v_to, "indexed_fee_eur_kwh": m, "price_change_eur_kwh": 0.0})
    con = pd.DataFrame(rows)
    # TimeOfUse off-peak price: chosen so that the group's average price = average cost + margin
    for (seg, year), grp in g[g.offer == "TimeOfUse"].groupby(["segment", "year"]):
        r = grp.iloc[0]
        target = (r.avg_cost + MARGIN[(seg, year)]) * r.kwh
        sel = (con.offer == "TimeOfUse") & con.customer_id.isin(cust[cust.segment == seg].customer_id) & con.valid_from.str.startswith(str(year))
        pk = con.loc[sel, "peak_price_eur_kwh"].iloc[0]
        con.loc[sel, "offpeak_price_eur_kwh"] = round((target - pk * r.kp) / (r.kwh - r.kp), 4)
    con.insert(0, "contract_id", [f"CT{i + 1:06d}" for i in range(len(con))])
    for c in ("valid_from", "valid_to"):
        con[c] = pd.to_datetime(con[c])

    # invoices: one per customer and month, billed on the true consumption (billing received corrected reads)
    inv = u.groupby(["customer_id", "segment", "offer", "month", "year"]).agg(
        kwh=("kwh", "sum"), kwh_peak=("kwh_peak", "sum"), kwh_off=("kwh_off", "sum"), cost=("cost_eur", "sum"),
        n_sps=("sp_id", "nunique")).reset_index()
    inv["m0"] = pd.to_datetime(inv.month + "-01")
    con_sorted = con.sort_values("valid_from")
    inv = pd.merge_asof(inv.sort_values("m0"), con_sorted.rename(columns={"valid_from": "m0"}).drop(columns=["offer"]),
                        on="m0", by="customer_id", direction="backward")
    energy = np.select([inv.offer.eq("Fixed"), inv.offer.eq("TimeOfUse")],
                       [inv.kwh * inv.energy_price_eur_kwh, inv.kwh_peak * inv.peak_price_eur_kwh + inv.kwh_off * inv.offpeak_price_eur_kwh],
                       inv.cost + inv.kwh * inv.indexed_fee_eur_kwh)
    inv["energy_eur"] = energy.round(2)
    inv["power_term_eur"] = (inv.segment.map(POWER_TERM) * inv.n_sps).round(2)
    # network tolls and charges (pass-through), calibrated so that the residential all-in price in 2025 matches
    # Eurostat nrg_pc_204 (Spain, 2,500-4,999 kWh, all taxes), average of 2025-S1 and 2025-S2
    eu = pd.read_csv(PUB / "eurostat_household_prices_es.csv").set_index("period").eur_kwh
    target = (eu["2025-S1"] + eu["2025-S2"]) / 2
    r25 = inv[(inv.segment == "Residential") & (inv.year == 2025)]
    pre_tax = target / ((1 + IEE) * (1 + VAT))
    toll = (pre_tax * r25.kwh.sum() - r25.energy_eur.sum() - r25.power_term_eur.sum()) / r25.kwh.sum()
    inv["network_eur"] = (inv.kwh * toll).round(2)
    base = inv.energy_eur + inv.power_term_eur + inv.network_eur
    inv["electricity_tax_eur"] = (base * IEE).round(2)
    inv["vat_eur"] = ((base + inv.electricity_tax_eur) * VAT).round(2)
    inv["total_eur"] = (base + inv.electricity_tax_eur + inv.vat_eur).round(2)
    inv["kwh_billed"] = inv.kwh.round(1)
    churn = cust.set_index("customer_id").churn_date
    inv["final_invoice_flag"] = [int(pd.notna(churn[c]) and churn[c].strftime("%Y-%m") == m) for c, m in zip(inv.customer_id, inv.month)]
    inv = inv.sort_values(["month", "customer_id"]).reset_index(drop=True)
    inv.insert(0, "invoice_id", [f"IN{i + 1:07d}" for i in range(len(inv))])
    print(f"network toll calibrated: {toll:.4f} EUR/kWh (Eurostat 2025 target {target:.4f})")
    cols = ["invoice_id", "customer_id", "month", "contract_id", "kwh_billed", "energy_eur", "power_term_eur", "network_eur",
            "electricity_tax_eur", "vat_eur", "total_eur", "final_invoice_flag"]
    return con, inv[cols]


if __name__ == "__main__":
    main()
