# SQL optimisation notes (M5)

Engine: DuckDB 1.x on Parquet (40.6M readings, Hive-partitioned by month), one laptop, warm cache.
Method (`src/benchmark_sql.py`): for each pair in `sql/06_legacy_vs_optimized.sql`, 1 warm-up then 5 timed runs,
median kept; both versions must return the same rows (numbers to 0.01); the DuckDB JSON profile (`EXPLAIN ANALYZE`)
gives the rows returned by scan operators (after pushed-down filters) and the slowest operator.
Report month: Oct 2026. Results: `output/sql_benchmark.csv`.

| Query | Legacy | Rebuilt | Speed-up | Same result | Technique |
|---|---|---|---|---|---|
| Q1 monthly KPI report | 0.681 s | 0.017 s | **x39.2** | yes | Read `fct_sp_month` (64k rows) built once per refresh instead of 40.6M readings; revenue aggregated once; `LAG` for the previous month |
| Q1 raw query rewritten (no fact table) | 0.703 s | 0.226 s | x3.1 | yes | Filter on the partition column `month IN (...)` (2 files instead of 22); join to a price table built once; `LAG` instead of a second scan |
| Q2 7-day rolling average per point | 0.584 s | 0.320 s | x1.8 | yes | Window frame `RANGE BETWEEN INTERVAL 6 DAYS PRECEDING AND CURRENT ROW` instead of a correlated range subquery |
| Q3 contract version in force per invoice | 0.068 s | 0.058 s | x1.2 | yes | `ASOF JOIN` instead of nested correlated `MAX(valid_from)` |
| Q4 margin per kWh month-on-month | 0.036 s | 0.007 s | x5.0 | yes | Aggregate once, then `LAG`, instead of re-aggregating the previous month per group |

The monthly fact tables (`sql/03_energy_cost.sql`: hourly prices, imputation, `fct_sp_day`, `fct_sp_month`) take
**2.2 s** to build. They are built once per refresh; after that every report, dashboard and export reads them.

## What the numbers say
1. **The biggest gain is architectural, not syntactic.** Aggregating once and reporting many times (x39) beats any
   rewrite of a query that still reads the raw history (x3).
2. **DuckDB already decorrelates subqueries**, so rewriting them into joins or windows gains x1-x5 here. On engines
   that execute a correlated subquery once per outer row (older MySQL versions, some row-store warehouses), the same
   rewrites are worth far more; the rewritten forms are also easier to read and test.
3. **Filters must be able to prune.** `strftime(ts_local, '%Y-%m') = '2026-10'` forces every file to be opened; the
   partition column does not.
4. **Correctness first.** The rebuilt queries also fix two logic errors (join on UTC, average of quarter-hour prices);
   for a fair timing the legacy query is benchmarked with that logic corrected, and its result must match.

## Habits kept in the SQL layer
CTEs named after what they hold; window functions for previous-period and rolling values; `GROUP BY ALL` only where
no window function is mixed in; `HAVING count(DISTINCT customer_id) >= 5` on every published mart; joins on UTC keys;
one tests file (`sql/99_tests.sql`) that runs after every build.
