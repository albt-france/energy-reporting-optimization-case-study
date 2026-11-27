"""Run the SQL layer (DuckDB) and export the published marts.

    python src/run_sql.py            # 01-06: load, checks, energy cost, margin, churn, legacy KPI table
    python src/run_sql.py --tests    # 99_tests.sql (after src/benchmark_sql.py, src/churn_risk.py, src/spark_job.py)

Database: data/eer.duckdb (rebuilt, not versioned). Marts: output/*.csv (aggregates, groups of 5+ customers).
The legacy KPI table also goes to data/simulated/legacy_kpis.csv (what the inherited report published).
"""
import os
import re
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"
DB = ROOT / "data" / "eer.duckdb"
OUT = ROOT / "output"
MARTS = ["quality_checks", "mart_market_month", "recon_billed_vs_metered", "mart_margin_segment_month", "mart_margin_detail",
         "mart_simpson", "mart_sme_offer_month", "mart_churn_segment_month", "mart_churn_month", "mart_price_increase_churn",
         "mart_cohorts", "mart_seasonality", "mart_daytype", "legacy_kpis"]


def blocks(path: Path) -> dict:
    """'-- name: x' blocks of a SQL file -> {name: sql}."""
    parts = re.split(r"^-- name: (\w+)\s*$", path.read_text(encoding="utf-8"), flags=re.M)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def fill(sql: str, month: str) -> str:
    y, m = int(month[:4]), int(month[5:])
    prev = f"{y - (m == 1)}-{12 if m == 1 else m - 1:02d}"
    return sql.replace("${report_month}", month).replace("${prev_month}", prev)


def connect(read_only=False):
    os.chdir(ROOT)  # the SQL files use paths relative to the repository root
    con = duckdb.connect(str(DB), read_only=read_only)
    con.execute("SET TimeZone = 'UTC'")
    return con


def main():
    OUT.mkdir(exist_ok=True)
    con = connect()
    if "--tests" in sys.argv:
        con.execute((SQL / "99_tests.sql").read_text(encoding="utf-8"))
        t = con.execute("SELECT * FROM tests ORDER BY test_id").df()
        t.to_csv(OUT / "tests.csv", index=False)
        for r in t.itertuples():
            print(f"{'PASS' if r.passed else 'FAIL'}  {r.test_id}  {r.description}  [{r.detail}]")
        con.close()
        if not t.passed.all():
            sys.exit(f"{(~t.passed).sum()} test(s) failed")
        return
    for f in sorted(SQL.glob("0[1-5]_*.sql")):
        t0 = time.perf_counter()
        con.execute(f.read_text(encoding="utf-8"))
        print(f"{f.name}: {time.perf_counter() - t0:.1f}s", flush=True)
    t0 = time.perf_counter()
    con.execute(blocks(SQL / "06_legacy_vs_optimized.sql")["legacy_kpis"])
    print(f"06 legacy_kpis: {time.perf_counter() - t0:.1f}s")
    for m in MARTS:
        con.execute(f"SELECT * FROM {m}").df().to_csv(OUT / f"{m}.csv", index=False)
    con.execute("SELECT * FROM legacy_kpis").df().to_csv(ROOT / "data" / "simulated" / "legacy_kpis.csv", index=False)
    print(con.execute("SELECT check_id, status, value FROM quality_checks").df().to_string(index=False))
    con.close()


if __name__ == "__main__":
    main()
