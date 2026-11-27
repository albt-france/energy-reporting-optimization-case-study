"""Build and execute the single notebook: notebooks/eer_reporting_case_study.ipynb (short outputs).

    python src/build_notebook.py
"""
import nbformat as nbf
from nbconvert.preprocessors import ExecutePreprocessor

from run_sql import ROOT

NB = ROOT / "notebooks" / "eer_reporting_case_study.ipynb"

CELLS = [
    ("md", "# EER reporting case study\n\nExample Energy Retail (EER) is a **fictional** Spanish electricity retailer (SIMULATED). "
           "The market data is real (PUBLIC DATA: OMIE, REE, Eurostat, Nager.Date). Rebuild everything with `python run_all.py`; "
           "this notebook reads the DuckDB database and the outputs it writes."),
    ("code", "import json, os, pathlib\nimport duckdb, pandas as pd\nROOT = pathlib.Path.cwd().parent if pathlib.Path.cwd().name == 'notebooks' else pathlib.Path.cwd()\n"
             "os.chdir(ROOT)\ncon = duckdb.connect('data/eer.duckdb', read_only=True)\ncon.execute(\"SET TimeZone = 'UTC'\")\n"
             "f = json.loads(pathlib.Path('output/findings.json').read_text(encoding='utf-8'))\npd.set_option('display.width', 140)"),
    ("md", "## 1. Real market (PUBLIC DATA)\nOMIE day-ahead prices switched from 24 hourly to 96 quarter-hour periods on 1 Oct 2025."),
    ("code", "con.execute(\"\"\"SELECT CASE WHEN date < '2025-10-01' THEN 'before 1 Oct 2025' ELSE 'from 1 Oct 2025' END AS market,\n"
             "  count(DISTINCT date) AS days, min(n_periods) AS min_periods, max(n_periods) AS max_periods, round(avg(price_es), 2) AS avg_eur_mwh\n"
             "FROM market_prices GROUP BY 1 ORDER BY 1\"\"\").df()"),
    ("md", "## 2. pandas pipeline (M4)\nMonthly gzip CSV exports read in chunks with explicit dtypes, UTC timestamps, checks, Parquet by month."),
    ("code", "pm = f['pipeline']\n{k: pm[k] for k in ['files', 'rows_read', 'rows_written', 'seconds_total', 'peak_memory_gb', 'exact_duplicates_dropped', 'missing_hours', 'suspect_zero_rows']}"),
    ("code", "pm['naive_vs_typed']"),
    ("md", "## 3. Automated checks"),
    ("code", "con.execute('SELECT check_id, status, check_name, value FROM quality_checks').df()"),
    ("md", "## 4. The planted events\n### Events 1 and 2: the legacy report (join on local time, sum of quarter-hour prices)"),
    ("code", "pd.read_csv('output/chart_legacy_vs_trusted.csv')[['month', 'l_kwh', 'kwh_metered', 'l_cost', 'cost_metered']].assign(\n"
             "    cost_ratio=lambda d: (d.l_cost / d.cost_metered).round(3), extra_kwh=lambda d: (d.l_kwh - d.kwh_metered).round(1)).iloc[8:12]"),
    ("md", "### Event 3: silent meters"),
    ("code", "con.execute(\"\"\"SELECT s.segment, s.zone, count(DISTINCT r.sp_id) AS points, count(*) AS hours,\n"
             "  min(CAST(r.ts_local AS DATE)) AS first_day, max(CAST(r.ts_local AS DATE)) AS last_day\n"
             "FROM readings r JOIN supply_points s USING (sp_id) WHERE r.suspect_zero GROUP BY ALL\"\"\").df()"),
    ("md", "### Event 4: SME Fixed price increase (1 Mar 2026)"),
    ("code", "con.execute('SELECT * FROM mart_price_increase_churn').df()"),
    ("md", "### Event 5: Simpson's paradox on margin per kWh"),
    ("code", "con.execute('SELECT year, segment, n_customers, round(margin_per_kwh, 4) AS margin_per_kwh, round(kwh_share, 3) AS kwh_share FROM mart_simpson ORDER BY year, segment').df()"),
    ("md", "### Event 6: leakage. `final_invoice_flag` is written at termination: it must not be a feature."),
    ("code", "pd.read_csv('output/churn_model.csv')[['version', 'roc_auc_test', 'avg_precision_test', 'test_churners']]"),
    ("md", "### Event 7: the slow legacy query (see section 5)\n### Event 8: false signal, not escalated. August SME consumption drops every year; points stay supplied."),
    ("code", "con.execute(\"SELECT month, round(kwh_per_point) AS kwh_per_point, round(kwh_per_point_mom, 3) AS mom, points, round(churn_rate, 4) AS churn_rate "
             "FROM mart_seasonality WHERE segment = 'SME' AND month IN ('2025-07','2025-08','2025-09','2026-07','2026-08','2026-09')\").df()"),
    ("code", "con.execute(\"SELECT * FROM mart_daytype WHERE segment = 'SME'\").df()"),
    ("md", "## 5. SQL benchmarks (M5): 5 runs each, median, same result checked"),
    ("code", "pd.read_csv('output/sql_benchmark.csv')[['query', 'legacy_median_s', 'optimized_median_s', 'speedup', 'same_result', 'legacy_rows_scanned', 'optimized_rows_scanned']]"),
    ("md", "## 6. DuckDB vs PySpark"),
    ("code", "pd.read_csv('output/spark_check.csv').T"),
    ("md", "## 7. Tests"),
    ("code", "t = pd.read_csv('output/tests.csv')\nprint(f\"{t.passed.sum()} / {len(t)} tests pass\")\nt[['test_id', 'passed', 'description']]"),
    ("code", "con.close()"),
]


def main():
    nb = nbf.v4.new_notebook()
    nb.cells = [nbf.v4.new_markdown_cell(s) if k == "md" else nbf.v4.new_code_cell(s) for k, s in CELLS]
    nb.metadata = {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}}
    ExecutePreprocessor(timeout=600, kernel_name="python3").preprocess(nb, {"metadata": {"path": str(NB.parent)}})
    NB.parent.mkdir(exist_ok=True)
    nbf.write(nb, NB)
    print("written", NB.relative_to(ROOT), len(nb.cells), "cells")


if __name__ == "__main__":
    main()
