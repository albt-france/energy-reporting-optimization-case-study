"""M4 - pandas pipeline: monthly meter exports (gzip CSV, local time with UTC offset) -> typed, checked Parquet.

    python src/pipeline_pandas.py

For each monthly file:
  1. read in chunks of 1,000,000 rows with explicit dtypes (category for ids and quality codes, float32 for kWh)
  2. parse timestamps with their UTC offset (the 25-hour day keeps 2 distinct 02:00 hours), keep UTC and local time
  3. checks: nulls, negative kWh, unknown quality codes, exact duplicates (dropped), key duplicates with different
     values, missing hours, and "silent meters" (2+ consecutive days at exactly 0 kWh, not flagged as estimated)
  4. write data/simulated/readings/month=YYYY-MM/part-0.parquet (Hive partitioning by month)
Time and peak memory are measured (output/pipeline_metrics.json); one month is also read the naive way (no dtypes)
to show what typing saves. Check results: output/pipeline_checks.csv.
"""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import psutil
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "data" / "simulated"
EXP = SIM / "meter_exports"
OUTP = SIM / "readings"
OUT = ROOT / "output"
TZ = "Europe/Madrid"
CHUNK = 1_000_000


def rss_gb():
    m = psutil.Process().memory_info()
    return getattr(m, "peak_wset", m.rss) / 1e9


def read_month(path: Path, sp_type: pd.CategoricalDtype) -> tuple[pd.DataFrame, dict]:
    parts, chk = [], {"rows_read": 0, "null_kwh": 0, "negative_kwh": 0, "unknown_quality": 0}
    dtypes = {"sp_id": sp_type, "ts": "string", "kwh": "float32", "quality": pd.CategoricalDtype(["R", "E"])}
    for ch in pd.read_csv(path, chunksize=CHUNK, dtype=dtypes, compression="gzip"):
        chk["rows_read"] += len(ch)
        chk["null_kwh"] += int(ch.kwh.isna().sum())
        chk["negative_kwh"] += int((ch.kwh < 0).sum())
        chk["unknown_quality"] += int(ch.quality.isna().sum())
        ts = pd.to_datetime(ch.ts, format="%Y-%m-%d %H:%M:%S%z", utc=True)
        parts.append(pd.DataFrame({"sp_id": ch.sp_id, "ts_utc": ts, "kwh": ch.kwh, "estimated": ch.quality.eq("E")}))
    return pd.concat(parts, ignore_index=True), chk


def checks(df: pd.DataFrame, chk: dict) -> pd.DataFrame:
    n0 = len(df)
    df = df.drop_duplicates(["sp_id", "ts_utc", "kwh", "estimated"])
    chk["exact_duplicates_dropped"] = n0 - len(df)
    chk["key_duplicates_conflicting"] = int(df.duplicated(["sp_id", "ts_utc"]).sum())
    df = df.sort_values(["sp_id", "ts_utc"], ignore_index=True)
    # missing hours: gaps inside each point's own first..last reading of the month
    step = df.ts_utc.diff().dt.total_seconds().div(3600)
    same = df.sp_id.eq(df.sp_id.shift())
    chk["missing_hours"] = int(((step - 1).where(same & (step > 1), 0)).sum())
    # silent meters: whole local days at exactly 0 kWh, 2+ consecutive days, not flagged as estimated
    df["ts_local"] = df.ts_utc.dt.tz_convert(TZ).dt.tz_localize(None)
    day = df.ts_local.dt.normalize()
    daily = df.assign(day=day).groupby(["sp_id", "day"], observed=True).agg(kwh=("kwh", "sum"), est=("estimated", "any")).reset_index()
    z = daily.kwh.eq(0) & ~daily.est
    run = (z != z.shift()) | daily.sp_id.ne(daily.sp_id.shift())
    daily["run_id"] = run.cumsum()
    daily["run_len"] = daily.groupby("run_id").kwh.transform("size")
    bad = daily[z & daily.run_len.ge(2)][["sp_id", "day"]]
    key = pd.MultiIndex.from_frame(bad)
    df["suspect_zero"] = pd.MultiIndex.from_arrays([df.sp_id, day]).isin(key)
    chk["suspect_zero_rows"] = int(df.suspect_zero.sum())
    chk["suspect_zero_points"] = int(bad.sp_id.nunique())
    chk["estimated_rows"] = int(df.estimated.sum())
    chk["rows_written"] = len(df)
    return df


def write(df: pd.DataFrame, month: str):
    d = OUTP / f"month={month}"
    d.mkdir(parents=True, exist_ok=True)
    t = pa.Table.from_pandas(df[["sp_id", "ts_utc", "ts_local", "kwh", "estimated", "suspect_zero"]], preserve_index=False)
    pq.write_table(t, d / "part-0.parquet", compression="zstd")


def naive_vs_typed(path: Path, sp_type) -> dict:
    t0 = time.perf_counter()
    naive = pd.read_csv(path)
    t1 = time.perf_counter()
    mem_naive = naive.memory_usage(deep=True).sum() / 1e6
    typed = pd.read_csv(path, dtype={"sp_id": sp_type, "kwh": "float32", "quality": "category"})
    typed["ts"] = pd.to_datetime(typed.ts, format="%Y-%m-%d %H:%M:%S%z", utc=True)
    mem_typed = typed.memory_usage(deep=True).sum() / 1e6
    return {"file": path.name, "rows": len(naive), "naive_mb": round(mem_naive, 1), "typed_mb": round(mem_typed, 1),
            "naive_read_s": round(t1 - t0, 1), "memory_saving": round(1 - mem_typed / mem_naive, 3)}


def main():
    OUT.mkdir(exist_ok=True)
    sps = pd.read_parquet(SIM / "supply_points.parquet").sp_id.sort_values()
    sp_type = pd.CategoricalDtype(sps.tolist())
    files = sorted(EXP.glob("readings_*.csv.gz"))
    t0 = time.perf_counter()
    rows = []
    for f in files:
        month = f.name[9:16]
        ts = time.perf_counter()
        df, chk = read_month(f, sp_type)
        df = checks(df, chk)
        write(df, month)
        rows.append({"month": month, **chk, "seconds": round(time.perf_counter() - ts, 1)})
        print(month, chk["rows_written"], f"{rows[-1]['seconds']}s", flush=True)
        del df
    total = time.perf_counter() - t0
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "pipeline_checks.csv", index=False)
    metrics = {
        "files": len(files), "rows_read": int(res.rows_read.sum()), "rows_written": int(res.rows_written.sum()),
        "seconds_total": round(total, 1), "peak_memory_gb": round(rss_gb(), 2), "chunk_rows": CHUNK,
        "raw_gzip_mb": round(sum(f.stat().st_size for f in files) / 1e6, 1),
        "parquet_mb": round(sum(p.stat().st_size for p in OUTP.rglob("*.parquet")) / 1e6, 1),
        "exact_duplicates_dropped": int(res.exact_duplicates_dropped.sum()), "missing_hours": int(res.missing_hours.sum()),
        "suspect_zero_rows": int(res.suspect_zero_rows.sum()), "estimated_rows": int(res.estimated_rows.sum()),
        "naive_vs_typed": naive_vs_typed(files[0], sp_type),
    }
    (OUT / "pipeline_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print({k: v for k, v in metrics.items() if k != "naive_vs_typed"}, metrics["naive_vs_typed"])


if __name__ == "__main__":
    main()
