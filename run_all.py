"""Rebuild the whole case study, from the public downloads to the PDF. No API key needed.

    pip install -r requirements.txt
    python run_all.py              # everything (about 15-25 minutes, most of it the first OMIE download)
    python run_all.py --from sql   # restart at a step: fetch, simulate, pipeline, sql, bench, model, spark,
                                   # commentary, tests, findings, powerbi, dashboard, pdf, notebook

PySpark is optional: without Java (8, 11 or 17) the Spark step is skipped and test T15 says so.
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("fetch", ["src/fetch_public.py"]),
    ("simulate", ["src/simulate_eer.py"]),
    ("pipeline", ["src/pipeline_pandas.py"]),
    ("sql", ["src/run_sql.py"]),
    ("bench", ["src/benchmark_sql.py"]),
    ("model", ["src/churn_risk.py"]),
    ("spark", ["src/spark_job.py"]),
    ("commentary", ["src/monthly_commentary.py"]),
    ("tests", ["src/run_sql.py", "--tests"]),
    ("findings", ["src/findings.py"]),
    ("powerbi", ["src/build_powerbi.py"]),
    ("dashboard", ["src/build_dashboard.py"]),
    ("pdf", ["src/build_pdf.py"]),
    ("notebook", ["src/build_notebook.py"]),
]


def main():
    start = sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else STEPS[0][0]
    names = [s for s, _ in STEPS]
    if start not in names:
        sys.exit(f"unknown step {start}; choose one of {names}")
    for name, args in STEPS[names.index(start):]:
        t0 = time.perf_counter()
        print(f"\n=== {name} ===", flush=True)
        r = subprocess.run([sys.executable, *args], cwd=ROOT)
        if r.returncode != 0:
            sys.exit(f"step {name} failed (exit {r.returncode}); fix it and rerun with --from {name}")
        print(f"=== {name}: {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
