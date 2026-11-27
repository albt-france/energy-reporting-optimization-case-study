-- 06_legacy_vs_optimized.sql - the legacy report next to the rebuilt one.
-- Blocks are separated by "-- name:" lines. src/run_sql.py runs "legacy_kpis"; src/benchmark_sql.py runs the
-- *_legacy / *_optimized pairs (5 runs each, median) and checks that each pair returns the same result.
-- ${report_month} / ${prev_month} are filled in by the caller.

-- name: legacy_kpis
-- The legacy logic (data/simulated/legacy_report.sql) for every month in one set-based pass: the KPI table that
-- was published every month. Same two logic errors: join on local time (25-hour days counted twice for one hour)
-- and SUM of the four quarter-hour prices since 1 Oct 2025.
CREATE OR REPLACE TABLE legacy_kpis AS
WITH dim_time AS (
    SELECT DISTINCT date_trunc('hour', ts_utc) AS hour_utc, date_trunc('hour', ts_local) AS ts_local FROM market_prices),
price_local AS (
    SELECT CAST(ts_local AS DATE) AS d, hour(ts_local) AS h, sum(price_es) AS price FROM market_prices GROUP BY 1, 2),
cur AS (
    SELECT r.month, s.segment, sum(r.kwh) AS kwh, sum(r.kwh * p.price) / 1000 AS energy_cost_eur
    FROM readings r
    JOIN dim_time t ON t.ts_local = r.ts_local
    JOIN supply_points s ON s.sp_id = r.sp_id
    LEFT JOIN price_local p ON p.d = CAST(r.ts_local AS DATE) AND p.h = hour(r.ts_local)
    GROUP BY ALL),
raw AS (SELECT r.month, s.segment, sum(r.kwh) AS kwh FROM readings r JOIN supply_points s ON s.sp_id = r.sp_id GROUP BY ALL),
rev AS (SELECT i.month, c.segment, sum(i.energy_eur) AS revenue_eur
        FROM invoices i JOIN customers c ON c.customer_id = i.customer_id GROUP BY ALL)
SELECT cur.month, cur.segment, cur.kwh, cur.energy_cost_eur, rev.revenue_eur,
       rev.revenue_eur - cur.energy_cost_eur AS gross_margin_eur,
       (rev.revenue_eur - cur.energy_cost_eur) / cur.kwh AS margin_per_kwh,
       prev.kwh AS kwh_prev_month, cur.kwh / prev.kwh - 1 AS kwh_mom
FROM cur
JOIN rev ON rev.month = cur.month AND rev.segment = cur.segment
LEFT JOIN raw prev ON prev.segment = cur.segment
                  AND prev.month = strftime(CAST(cur.month || '-01' AS DATE) - INTERVAL 1 MONTH, '%Y-%m')
ORDER BY cur.segment, cur.month;

-- name: q1_monthly_report_legacy
-- Q1 monthly KPI report, legacy STRUCTURE with the logic corrected (UTC join, average of quarter-hour prices):
-- the month filter is a function of the timestamp, so every Parquet file of the history is read (twice:
-- once more for the previous month), and the price is a correlated subquery per reading.
SELECT s.segment,
       sum(r.kwh) AS kwh,
       sum(r.kwh * (SELECT avg(m.price_es) FROM market_prices m WHERE date_trunc('hour', m.ts_utc) = r.ts_utc)) / 1000 AS energy_cost_eur,
       (SELECT sum(i.energy_eur) FROM invoices i JOIN customers c ON c.customer_id = i.customer_id
        WHERE i.month = '${report_month}' AND c.segment = s.segment) AS revenue_eur,
       (SELECT sum(r2.kwh) FROM readings r2 JOIN supply_points s2 ON s2.sp_id = r2.sp_id
        WHERE s2.segment = s.segment AND strftime(r2.ts_local, '%Y-%m') = '${prev_month}') AS kwh_prev_month
FROM readings r
JOIN supply_points s ON s.sp_id = r.sp_id
WHERE strftime(r.ts_local, '%Y-%m') = '${report_month}'
GROUP BY s.segment
ORDER BY s.segment;

-- name: q1_monthly_report_optimized
-- Q1 rebuilt: read the monthly fact table built once per refresh by sql/03 (fct_sp_month, 64k rows instead of
-- 40.6M readings), revenue aggregated once, previous month with a window function.
WITH m AS (
    SELECT f.month, s.segment, sum(f.kwh_metered) AS kwh, sum(f.cost_metered_eur) AS energy_cost_eur
    FROM fct_sp_month f
    JOIN supply_points s ON s.sp_id = f.sp_id
    WHERE f.month IN ('${prev_month}', '${report_month}')
    GROUP BY ALL),
rev AS (
    SELECT c.segment, sum(i.energy_eur) AS revenue_eur
    FROM invoices i JOIN customers c ON c.customer_id = i.customer_id
    WHERE i.month = '${report_month}' GROUP BY ALL)
SELECT x.segment, x.kwh, x.energy_cost_eur, rev.revenue_eur, x.kwh_prev_month
FROM (SELECT m.*, lag(kwh) OVER (PARTITION BY segment ORDER BY month) AS kwh_prev_month FROM m) x
JOIN rev ON rev.segment = x.segment
WHERE x.month = '${report_month}'
ORDER BY x.segment;

-- name: q1b_raw_pruned_optimized
-- Q1 rewritten on the raw readings only (no fact table): filter on the partition column (2 monthly files read
-- instead of 22), plain join to the hourly price table, previous month with a window function.
-- Compared with the same legacy query (q1_monthly_report_legacy).
WITH m AS (
    SELECT r.month, s.segment, sum(r.kwh) AS kwh, sum(r.kwh * p.price_eur_mwh) / 1000 AS energy_cost_eur
    FROM readings r
    JOIN supply_points s ON s.sp_id = r.sp_id
    JOIN price_hourly p ON p.hour_utc = r.ts_utc
    WHERE r.month IN ('${prev_month}', '${report_month}')
    GROUP BY ALL),
rev AS (
    SELECT c.segment, sum(i.energy_eur) AS revenue_eur
    FROM invoices i JOIN customers c ON c.customer_id = i.customer_id
    WHERE i.month = '${report_month}' GROUP BY ALL)
SELECT x.segment, x.kwh, x.energy_cost_eur, rev.revenue_eur, x.kwh_prev_month
FROM (SELECT m.*, lag(kwh) OVER (PARTITION BY segment ORDER BY month) AS kwh_prev_month FROM m) x
JOIN rev ON rev.segment = x.segment
WHERE x.month = '${report_month}'
ORDER BY x.segment;

-- name: q2_rolling_7d_legacy
-- Q2 7-day rolling average of daily kWh per point (Q3 2026): correlated subquery with a date range
SELECT d.sp_id, d.day, d.kwh_metered,
       (SELECT avg(d2.kwh_metered) FROM fct_sp_day d2
        WHERE d2.sp_id = d.sp_id AND d2.day BETWEEN d.day - 6 AND d.day) AS avg_7d
FROM fct_sp_day d
WHERE d.day BETWEEN DATE '2026-07-01' AND DATE '2026-09-30'
ORDER BY d.sp_id, d.day;

-- name: q2_rolling_7d_optimized
-- Q2 rebuilt: window frame over 7 calendar days (RANGE, so a missing day is handled like the subquery)
SELECT sp_id, day, kwh_metered, avg_7d FROM (
    SELECT sp_id, day, kwh_metered,
           avg(kwh_metered) OVER (PARTITION BY sp_id ORDER BY day RANGE BETWEEN INTERVAL 6 DAYS PRECEDING AND CURRENT ROW) AS avg_7d
    FROM fct_sp_day WHERE day BETWEEN DATE '2026-06-24' AND DATE '2026-09-30')
WHERE day >= DATE '2026-07-01'
ORDER BY sp_id, day;

-- name: q3_contract_in_force_legacy
-- Q3 contract version in force for each invoice: nested correlated subqueries (latest valid_from <= month)
SELECT i.invoice_id,
       (SELECT c.contract_id FROM contracts c
        WHERE c.customer_id = i.customer_id
          AND c.valid_from = (SELECT max(c2.valid_from) FROM contracts c2
                              WHERE c2.customer_id = i.customer_id AND c2.valid_from <= CAST(i.month || '-01' AS TIMESTAMP))) AS contract_id
FROM invoices i
ORDER BY i.invoice_id;

-- name: q3_contract_in_force_optimized
-- Q3 rebuilt: ASOF join (latest version at or before the invoice month)
SELECT i.invoice_id, c.contract_id
FROM (SELECT invoice_id, customer_id, CAST(month || '-01' AS TIMESTAMP) AS m0 FROM invoices) i
ASOF LEFT JOIN contracts c ON c.customer_id = i.customer_id AND c.valid_from <= i.m0
ORDER BY i.invoice_id;

-- name: q4_margin_mom_legacy
-- Q4 month-on-month change of margin per kWh by segment: self-correlated subquery on the previous month
SELECT a.month, a.segment, sum(a.margin_eur) / sum(a.kwh) AS margin_per_kwh,
       sum(a.margin_eur) / sum(a.kwh)
       - (SELECT sum(b.margin_eur) / sum(b.kwh) FROM fct_margin b
          WHERE b.segment = a.segment
            AND b.month = strftime(CAST(a.month || '-01' AS DATE) - INTERVAL 1 MONTH, '%Y-%m')) AS mom_change
FROM fct_margin a
GROUP BY a.month, a.segment
ORDER BY a.segment, a.month;

-- name: q4_margin_mom_optimized
-- Q4 rebuilt: aggregate once, then LAG
SELECT month, segment, margin_per_kwh, margin_per_kwh - lag(margin_per_kwh) OVER (PARTITION BY segment ORDER BY month) AS mom_change
FROM (SELECT month, segment, sum(margin_eur) / sum(kwh) AS margin_per_kwh FROM fct_margin GROUP BY ALL)
ORDER BY segment, month;
