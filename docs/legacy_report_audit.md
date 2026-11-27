# Audit of the legacy monthly KPI report (EER, SIMULATED)

Object: `data/simulated/legacy_report.sql` (kept exactly as found) and the KPI table it published,
`data/simulated/legacy_kpis.csv` (same logic run for every month, `sql/06_legacy_vs_optimized.sql`, block `legacy_kpis`).
Test T14 checks that the query as found reproduces that table for Oct 2025 and Oct 2026.
Reference: the trusted layer (`sql/03`-`05`) and the simulation's ground truth (tests T04, T06, T07).

## Findings

| # | What is wrong | Evidence | Impact (measured) | Fix |
|---|---|---|---|---|
| A1 | **Join on local time.** The calendar `dim_time` is keyed on `ts_local`. On 25-hour days the local hour 02:00 exists twice, so each reading of that hour joins two calendar rows | Q06 lists `2025-10-26 02:00` and `2026-10-25 02:00`; T06: legacy kWh - metered kWh = exactly the kWh of those hours | +1,076 kWh (Oct 2025) and +1,146 kWh (Oct 2026) counted twice, plus their cost | Join readings and prices on `ts_utc`; keep local time for display only |
| A2 | **Sum of quarter-hour prices.** `price_local` is `SUM(price_es)` by local date and hour. With 1 price per hour this was the price; since 1 Oct 2025 OMIE publishes 4 prices per hour | Q07: 15-minute step from 1 Oct 2025; T07: legacy cost / trusted cost = 1.0000 before, 4.000-4.013 after | Energy cost overstated by **2,910,309 EUR** over Oct 2025 - Oct 2026; reported margin **-2,453,918 EUR** instead of **+456,074 EUR**; legacy margin per kWh -0.514 EUR/kWh in Oct 2026 (trusted: -0.0209) | `AVG` of the periods of the UTC hour (or meter and price at 15 min) |
| A3 | **No data checks.** Silent meters (0 kWh for 12 days, no estimate flag) flow straight into consumption and cost | Q03: 85 points, 24,480 hours in Feb 2026; 64 customer-months differ from billed kWh by more than 5% | Consumption and cost understated in Feb 2026 (31,587 kWh); revenue per kWh looks inflated for Zone E | Detect, impute from the point's own profile, reconcile billed vs metered every month |
| A4 | **Slow by construction.** The month filter is `strftime(r.ts_local, '%Y-%m') = ...`, which cannot prune Parquet partitions; the previous month is recomputed by a second correlated scan; the price is a correlated subquery per reading | `EXPLAIN ANALYZE`: the slowest operator is `READ_PARQUET` (2.8 s of thread time) | 0.68 s per run on DuckDB (which decorrelates the subqueries); on an engine that does not, the correlated price lookup runs once per reading (40.6M) | Filter on the partition column; build monthly facts once per refresh; `LAG` for the previous month (x39, `docs/sql_optimization_notes.md`) |
| A5 | **One total, no segments.** The report gives margin per kWh for the whole book | `mart_simpson`: total 0.0355 -> 0.0373 EUR/kWh while residential 0.0280 -> 0.0240 and SME 0.0660 -> 0.0601 | A rising total hides a fall in every segment (Simpson's paradox) | Show segment lines next to the total, and the mix |
| A6 | **Raw margin used to judge a price change** | SME Fixed price +0.0150 EUR/kWh on 1 Mar 2026, but its cost per kWh also went from 0.0429 to 0.0763 | Monthly margin per kWh *fell* after the increase; read alone, it says the increase did nothing | Read price changes through revenue per kWh, margin vs the old price (+21,817 EUR Mar-Oct) and churn |

## What was right
Revenue (from invoices) and customer counts were correct; the errors are all on the meter and market side, which is
why the numbers were disputed while the invoices were not.

## Verdict
Stop publishing the legacy KPI table. Replace it by the trusted marts (same columns plus segment detail), keep the
legacy query only as an audited reference, and block any refresh that fails a check in `sql/02_quality_checks.sql`.
