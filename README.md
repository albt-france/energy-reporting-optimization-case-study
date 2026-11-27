# From slow, fragile reports to a trusted analytics layer: rebuilding the reporting of a fictional Spanish electricity retailer on 41 million hourly readings

**[Read the report (PDF)](https://albt-france.github.io/energy-reporting-optimization-case-study/report/eer-reporting-case-study.pdf) · [Open the interactive dashboard](https://albt-france.github.io/energy-reporting-optimization-case-study/dashboard/)**

<sub>Fallback links in this repository: [`site/report/eer-reporting-case-study.pdf`](site/report/eer-reporting-case-study.pdf) · [`site/dashboard/index.html`](site/dashboard/index.html) (download and open locally)</sub>

Example Energy Retail (EER) is a **fictional** Spanish electricity retailer (all its data is **SIMULATED**). The
Spanish market data is **real** (**PUBLIC DATA**: OMIE, REE, Eurostat, Nager.Date). EER inherits a monthly KPI
report whose numbers are disputed. The question: how do we make its reporting **right, fast and useful**, and which
improvements come first?

## Key results
1. **The legacy report has shown a loss since October 2025 that does not exist.** OMIE moved to 15-minute prices on
   1 Oct 2025 and the legacy SQL sums the four prices of each hour: energy cost x4.0, overstated by 2,910,309 EUR over
   13 months. The rebuilt gross margin is +456,074 EUR where the report says -2,453,918 EUR. A join on local time
   also counts the repeated hour of each 25-hour day twice, and 85 silent meters went unnoticed.
2. **Right, and checked.** The trusted layer (UTC joins, averaged quarter-hour prices, imputed silent meters) matches
   the simulation's ground truth to 0.001%; **16 / 16 automated tests** pass, including the 8 planted events and an
   independent **PySpark** recomputation (difference 0.00 kWh / EUR).
3. **Fast.** 40,625,816 readings go through a chunked, typed **pandas** pipeline in 315 s with a 0.43 GB memory
   peak. The monthly report runs in **17 ms instead of 0.68 s (x39)** from fact tables built once (2.2 s), with the
   same result; rewriting the raw query alone gives x3.
4. **Useful.** The rebuilt dashboards show margin per kWh up in total but **down in each segment** (Simpson), SME
   Fixed churn **x1.8** after a price increase, and an **August SME drop that is seasonality, not churn**.
   10 improvements are ranked by impact and effort (4 are P1).

![Dashboard, first tab](docs/img/dashboard.png)

## What the role asks, and where it is in this repository
| Mission | Deliverable |
|---|---|
| M1 Develop, maintain and optimise dashboards and reports | [Legacy report audit](docs/legacy_report_audit.md); Power BI project [`powerbi/EER_Reporting.pbip`](powerbi/); [HTML dashboard](site/dashboard/index.html) |
| M2 Analyse large volumes of data | 40.6M hourly readings in Parquet; DuckDB SQL [`sql/`](sql/); PySpark job [`src/spark_job.py`](src/spark_job.py) |
| M3 Visualisation and reporting solutions | Star-schema model, 16 DAX measures ([docs/powerbi_measures.md](docs/powerbi_measures.md)); [QuickSight specification](docs/quicksight_spec.md); [KPI dictionary](docs/kpi_dictionary.md) |
| M4 Process and transform data with Python (pandas) | [`src/pipeline_pandas.py`](src/pipeline_pandas.py): chunks, explicit dtypes, UTC timestamps, checks, Parquet; time and memory measured |
| M5 Write and optimise SQL | [`sql/06_legacy_vs_optimized.sql`](sql/06_legacy_vs_optimized.sql), [`src/benchmark_sql.py`](src/benchmark_sql.py), [notes](docs/sql_optimization_notes.md) |
| M6 Find improvements in existing analytics | [Improvement backlog](docs/improvement_backlog.md), [data issues log](docs/data_issues_log.md), [decision memo](docs/decision_memo.md) |
| Plus: QuickSight, PySpark, prompt engineering | [QuickSight spec](docs/quicksight_spec.md); PySpark check; [prompt library](docs/prompt_library.md) with an automatic number check |

## Methods
- **Real market data** ([`src/fetch_public.py`](src/fetch_public.py)): OMIE day-ahead marginal prices at their real step
  (24 hourly periods until 30 Sep 2025, 96 quarter-hour periods from 1 Oct 2025; DST days with 23/25 or 92/100), REE
  daily demand and real-time PVPC / spot prices, Eurostat household prices, national holidays.
- **Simulated retailer** ([`src/simulate_eer.py`](src/simulate_eer.py), seed 42): 3,000 supply points (2,600 residential,
  400 SME), contracts, invoices, churn and monthly meter exports, calibrated on the REE season pattern, OMIE prices and
  Eurostat price levels, with 8 planted events. Assumptions: [docs/assumptions.md](docs/assumptions.md).
- **Pipeline and SQL**: pandas to Parquet, then DuckDB (`01_load` to `05_churn`, CTEs and window functions, groups of
  5+ customers only in published marts), legacy vs rebuilt queries timed (`06`), tests (`99_tests.sql`).
- **Tools**: Power BI project in TMDL/PBIR (no `.pbix`), QuickSight specification (not built), self-contained HTML
  dashboard (Plotly), one executed notebook ([notebooks/eer_reporting_case_study.ipynb](notebooks/eer_reporting_case_study.ipynb)).
- **Monthly commentary**: templates (published). An optional LLM draft is only accepted if every number in it exists
  in the facts table; the checker rejects an invented figure on every run.
- **AI note.** AI-assisted workflow: I used Claude, mainly to write scripts faster. I drove the project: I defined the questions, chose and validated the data sources, made the analytical decisions and checked every result.

## How to rerun
```bash
pip install -r requirements.txt
python run_all.py                  # fetch (1 request/s, cached), simulate, pipeline, SQL, benchmark, churn model,
                                   # PySpark, commentary, tests, findings, Power BI, dashboard, PDF, notebook
python run_all.py --from sql       # restart at a step
python src/run_sql.py --tests      # the 16 tests
```
No API key is needed. PySpark is optional (Java 8, 11 or 17 with `pyspark==3.5.*`); without Java the Spark step is
skipped and test T15 says so. The PDF is printed with Edge or Chrome (headless). The first run downloads about 700
small files from OMIE and REE (about 15 minutes at 1 request per second); the full run takes about 25 minutes.
Power BI: open `powerbi/EER_Reporting.pbip`, set the `DataFolder` parameter to the full path of `powerbi/data/` in your
clone, then refresh.

## Sources and licences
| Source | Data | Terms |
|---|---|---|
| [OMIE](https://www.omie.es/) `marginalpdbc` files | Day-ahead marginal price, Spain, 1 Jan 2025 - 31 Oct 2026 (667 of 669 days; 2 days missing at the source filled with the REE spot price) | Free use of public information, citing the source and respecting the original content (omie.es, aviso legal) |
| [REE REData](https://www.ree.es/es/apidatos) | Daily national demand; real-time PVPC and spot prices | Informational, non-commercial reuse, citing REE and the date (ree.es, aviso legal, 5.1). Only aggregates and charts are published |
| [Eurostat nrg_pc_204](https://ec.europa.eu/eurostat/databrowser/view/nrg_pc_204/default/table) | Household electricity prices, Spain, 2,500-4,999 kWh, all taxes (updated 2026-10-19) | CC BY 4.0 |
| [Nager.Date](https://date.nager.at/) | Spanish public holidays 2025-2026 | Open API |

All data extracted on 2026-11-27. Raw downloads are cached locally and are not part of the repository; `run_all.py`
downloads them again. Market figures are given as published; no cause is given for their changes.

## Limits
- EER, its margins, churn and planted events are simulated to illustrate methods; they say nothing about the Spanish
  retail market or about any employer or client. The energy sector is a choice of this study (rich public data).
- Network charges and taxes are simplified; the wholesale cost excludes losses, ancillary services and capacity payments.
- Timings come from one laptop (DuckDB, warm cache). Churn counts per offer are small.
- QuickSight is specified, not built. No tariff, energy or investment advice.

---
<sub>Independent case study based on public data · fictional company · not affiliated with any employer or client</sub>
