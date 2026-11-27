-- legacy_report.sql - the INHERITED monthly KPI report of EER (SIMULATED), kept exactly as found.
-- Do not use for decisions: see docs/legacy_report_audit.md.
-- ${report_month} and ${prev_month} (YYYY-MM) are filled in by the caller.
WITH dim_time AS (       -- calendar keyed on local time, one row per market hour
    SELECT DISTINCT date_trunc('hour', ts_utc) AS hour_utc, date_trunc('hour', ts_local) AS ts_local
    FROM market_prices
),
price_local AS (         -- hourly price by local date and hour
    SELECT CAST(ts_local AS DATE) AS d, hour(ts_local) AS h, sum(price_es) AS price
    FROM market_prices
    GROUP BY 1, 2
)
SELECT s.segment,
       sum(r.kwh) AS kwh,
       sum(r.kwh * (SELECT p.price FROM price_local p
                    WHERE p.d = CAST(r.ts_local AS DATE) AND p.h = hour(r.ts_local))) / 1000 AS energy_cost_eur,
       (SELECT sum(i.energy_eur) FROM invoices i JOIN customers c ON c.customer_id = i.customer_id
        WHERE i.month = '${report_month}' AND c.segment = s.segment) AS revenue_eur,
       (SELECT sum(r2.kwh) FROM readings r2 JOIN supply_points s2 ON s2.sp_id = r2.sp_id
        WHERE s2.segment = s.segment AND strftime(r2.ts_local, '%Y-%m') = '${prev_month}') AS kwh_prev_month
FROM readings r
JOIN dim_time t ON t.ts_local = r.ts_local
JOIN supply_points s ON s.sp_id = r.sp_id
WHERE strftime(r.ts_local, '%Y-%m') = '${report_month}'
GROUP BY s.segment
ORDER BY s.segment;
