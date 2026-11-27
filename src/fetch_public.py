"""Download the public Spanish market data used by the study (sources 1-5 of the README).

    python src/fetch_public.py

Polite collection: official APIs and files only, at most 1 request per second, neutral User-Agent, local cache in
data/raw/ (never published). Clean, tidy CSV files go to data/public/ (aggregated series, small).
  - REE REData: national demand (daily) and real-time market prices (PVPC and spot)
  - OMIE: day-ahead marginal price files (marginalpdbc), one per day, 24 hourly or 96 quarter-hourly periods
  - Eurostat nrg_pc_204: household electricity prices, Spain, 2,500-4,999 kWh band, all taxes included
  - Nager.Date: Spanish public holidays (national ones flagged)
"""
import calendar
import json
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PUB = ROOT / "data" / "public"
UA = "energy-reporting-case-study/1.0"
START, END = date(2025, 1, 1), date(2026, 10, 31)
_last = [0.0]


def get(url: str, cache: Path, binary=False):
    """GET with cache and a 1 request/second limit. Never retries around a 403/429."""
    if cache.exists() and cache.stat().st_size > 0:
        return cache.read_bytes()
    wait = 1.05 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    for attempt in (1, 2):  # one retry after 5 s on a network error or a 5xx, never on 403/429
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == 2:
                raise
        except urllib.error.URLError:
            if attempt == 2:
                raise
        finally:
            _last[0] = time.time()
        time.sleep(5)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(body)
    return body


def months():
    d = START
    while d <= END:
        last = date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        yield d, min(last, END)
        d = last + timedelta(days=1)


# ---------------------------------------------------------------- REE
REE = "https://apidatos.ree.es/en/datos/{path}?start_date={a}T00:00&end_date={b}T23:59&time_trunc={tt}"


def ree_demand():
    """Daily national demand. REData does not serve this series at hourly grain (HTTP 400), so the hour-of-day
    shape of the simulated load is a standard profile and REE gives the season, weekday and holiday pattern."""
    daily = []
    for y0, y1 in [(date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), END)]:
        js = json.loads(get(REE.format(path="demanda/evolucion", a=y0, b=y1, tt="day"), RAW / "ree" / f"demand_day_{y0.year}.json"))
        for v in js["included"][0]["attributes"]["values"]:
            daily.append({"date": v["datetime"][:10], "demand_mwh": v["value"]})
    pd.DataFrame(daily).to_csv(PUB / "ree_demand_daily.csv", index=False)
    print("REE demand:", len(daily), "days")


def ree_prices():
    rows = []
    for a, b in months():
        try:
            js = json.loads(get(REE.format(path="mercados/precios-mercados-tiempo-real", a=a, b=b, tt="hour"),
                                RAW / "ree" / f"prices_{a:%Y%m}.json"))
        except urllib.error.HTTPError as e:
            print("REE prices", a, "HTTP", e.code)
            continue
        for s in js["included"]:
            name = s["attributes"]["title"]
            for v in s["attributes"]["values"]:
                rows.append({"series": name, "ts": v["datetime"], "eur_mwh": v["value"]})
    d = pd.DataFrame(rows)
    d.to_csv(PUB / "ree_prices.csv", index=False)
    print("REE prices:", d.groupby("series").size().to_dict())


# ---------------------------------------------------------------- OMIE
OMIE = "https://www.omie.es/es/file-download?parents%5B0%5D=marginalpdbc&filename=marginalpdbc_{d:%Y%m%d}.1"


def omie():
    rows, missing = [], []
    d = START
    while d <= END:
        try:
            txt = get(OMIE.format(d=d), RAW / "omie" / f"marginalpdbc_{d:%Y%m%d}.1").decode("latin-1")
        except urllib.error.HTTPError as e:
            missing.append((str(d), e.code))
            d += timedelta(days=1)
            continue
        day = []
        for line in txt.splitlines():
            p = line.strip().split(";")
            if len(p) >= 6 and p[0].isdigit():
                day.append((int(p[3]), float(p[4].replace(",", ".")), float(p[5].replace(",", "."))))
        for per, pt, es in day:
            rows.append({"date": str(d), "period": per, "n_periods": len(day), "price_pt": pt, "price_es": es})
        d += timedelta(days=1)
    out = pd.DataFrame(rows)
    out.to_csv(PUB / "omie_marginal_prices.csv", index=False)
    print("OMIE:", out.date.nunique(), "days,", len(out), "periods; periods per day:",
          out.drop_duplicates("date").n_periods.value_counts().to_dict(), "missing:", missing[:5])


# ---------------------------------------------------------------- Eurostat
EUROSTAT = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nrg_pc_204?geo=ES&nrg_cons=KWH2500-4999"
            "&tax=I_TAX&currency=EUR&unit=KWH&format=JSON&lang=EN")


def eurostat():
    js = json.loads(get(EUROSTAT, RAW / "eurostat" / "nrg_pc_204_ES.json"))
    times = js["dimension"]["time"]["category"]["index"]
    inv = {v: k for k, v in times.items()}
    # every other dimension has size 1 here, so the flat index is the time position
    rows = [{"period": inv[int(i)], "eur_kwh": v} for i, v in js["value"].items()]
    d = pd.DataFrame(rows).sort_values("period")
    d["extracted_on"] = js.get("updated", "")[:10]
    d.to_csv(PUB / "eurostat_household_prices_es.csv", index=False)
    print("Eurostat:", d.tail(4).to_dict("records"))


# ---------------------------------------------------------------- holidays
def holidays():
    rows = []
    for y in (2025, 2026):
        for h in json.loads(get(f"https://date.nager.at/api/v3/PublicHolidays/{y}/ES", RAW / "holidays" / f"{y}.json")):
            rows.append({"date": h["date"], "name": h["name"], "national": bool(h["global"]),
                         "regions": ",".join(h["counties"] or [])})
    d = pd.DataFrame(rows)
    d.to_csv(PUB / "holidays_es.csv", index=False)
    print("Holidays:", len(d), "rows,", int(d.national.sum()), "national")


if __name__ == "__main__":
    PUB.mkdir(parents=True, exist_ok=True)
    for f in (eurostat, holidays, ree_demand, ree_prices, omie):
        try:
            f()
        except Exception as e:  # report and keep going: one source down must not block the others
            print(f.__name__, "FAILED:", repr(e)[:200])
