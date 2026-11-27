"""M5 - measured SQL optimisation: each legacy query next to its rebuilt version (sql/06_legacy_vs_optimized.sql).

    python src/benchmark_sql.py

For each pair: 1 warm-up, then 5 timed runs each, median kept; the two results must be identical (numbers to
0.01); the DuckDB profiler (EXPLAIN ANALYZE, JSON) gives rows scanned and the most expensive operator.
The fact tables' one-off build time is measured too (output/fact_build.json).
Also runs the real legacy report (data/simulated/legacy_report.sql) for 2 months and checks it equals the legacy
KPI table. Outputs: output/sql_benchmark.csv, output/legacy_report_check.csv
"""
import json
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

from run_sql import ROOT, SQL, blocks, connect, fill

OUT = ROOT / "output"
MONTH = "2026-10"
RUNS = 5


def same(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    if a.shape != b.shape:
        return False
    a, b = a.reset_index(drop=True), b.reset_index(drop=True)
    for c in a.columns:
        x, y = a[c], b[b.columns[list(a.columns).index(c)]]
        if pd.api.types.is_numeric_dtype(x):
            if not np.allclose(x.astype(float), y.astype(float), rtol=1e-9, atol=0.01, equal_nan=True):
                return False
        elif not (x.astype(str).values == y.astype(str).values).all():
            return False
    return True


def profile(con, sql):
    """Rows read by scan operators and the slowest operator, from DuckDB's JSON profile."""
    f = Path(tempfile.mkdtemp()) / "p.json"
    con.execute("PRAGMA enable_profiling = 'json'")
    con.execute(f"PRAGMA profiling_output = '{f.as_posix()}'")
    con.execute(sql).fetchall()
    con.execute("PRAGMA disable_profiling")
    tree = json.loads(f.read_text(encoding="utf-8"))
    ops = []

    def walk(n):
        name = n.get("operator_name") or n.get("operator_type") or n.get("name") or ""
        ops.append((name.strip(), float(n.get("operator_timing", 0) or 0), int(n.get("operator_cardinality", 0) or 0),
                    n.get("extra_info", {})))
        for c in n.get("children", []):
            walk(c)
    walk(tree)
    scanned = sum(c for n, _, c, _ in ops if "SCAN" in n.upper() or "PARQUET" in n.upper())
    top = max(ops[1:] or ops, key=lambda o: o[1])
    return scanned, f"{top[0]} ({top[1]:.2f}s)", len(ops)


def timed(con, sql):
    con.execute(sql).fetchall()  # warm-up
    ts = []
    for _ in range(RUNS):
        t0 = time.perf_counter()
        con.execute(sql).fetchall()
        ts.append(time.perf_counter() - t0)
    return statistics.median(ts)


def main():
    con = connect()
    b = blocks(SQL / "06_legacy_vs_optimized.sql")
    rows = []
    for q in sorted({k.rsplit("_", 1)[0] for k in b if k.startswith("q")}):
        legacy_block = "q1_monthly_report_legacy" if q == "q1b_raw_pruned" else q + "_legacy"
        leg, opt = fill(b[legacy_block], MONTH), fill(b[q + "_optimized"], MONTH)
        ok = same(con.execute(leg).df(), con.execute(opt).df())
        t_leg, t_opt = timed(con, leg), timed(con, opt)
        s_leg, top_leg, _ = profile(con, leg)
        s_opt, top_opt, _ = profile(con, opt)
        rows.append({"query": q, "legacy_median_s": round(t_leg, 4), "optimized_median_s": round(t_opt, 4),
                     "speedup": round(t_leg / t_opt, 1), "same_result": ok, "legacy_rows_scanned": s_leg,
                     "optimized_rows_scanned": s_opt, "legacy_slowest_operator": top_leg, "optimized_slowest_operator": top_opt,
                     "runs": RUNS})
        print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv(OUT / "sql_benchmark.csv", index=False)
    # one-off cost of the monthly fact table that q1_monthly_report reads (paid once per refresh, not per report)
    sql03 = (SQL / "03_energy_cost.sql").read_text(encoding="utf-8")
    t0 = time.perf_counter()
    con.execute(sql03)
    build = time.perf_counter() - t0
    (OUT / "fact_build.json").write_text(json.dumps({"fact_tables_build_seconds": round(build, 2),
                                                     "note": "sql/03_energy_cost.sql: price_hourly, imputed, fct_sp_day, fct_sp_month"}), encoding="utf-8")
    print("fact tables build:", round(build, 2), "s")

    # the real legacy report, run as found, must reproduce the legacy KPI table
    legacy_sql = (ROOT / "data" / "simulated" / "legacy_report.sql").read_text(encoding="utf-8")
    chk = []
    for m in ("2025-10", "2026-10"):
        t0 = time.perf_counter()
        r = con.execute(fill(legacy_sql, m)).df()
        secs = time.perf_counter() - t0
        k = con.execute(f"SELECT segment, kwh, energy_cost_eur, revenue_eur, kwh_prev_month FROM legacy_kpis WHERE month = '{m}' ORDER BY segment").df()
        chk.append({"month": m, "seconds": round(secs, 2), "matches_legacy_kpis": same(r, k)})
    pd.DataFrame(chk).to_csv(OUT / "legacy_report_check.csv", index=False)
    print(chk)
    con.close()


if __name__ == "__main__":
    main()
