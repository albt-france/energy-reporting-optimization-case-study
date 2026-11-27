-- 05_churn.sql - churn by month, segment and offer; entry cohorts; the August "drop" checked against churn.
-- churn rate = customers whose contract ends in the month / customers active at some point in the month
CREATE OR REPLACE TABLE mart_churn_month AS
SELECT d.month, c.segment, c.offer,
       count(*) FILTER (WHERE c.entry_date <= d.month_end AND (c.churn_date IS NULL OR c.churn_date >= d.month_start)) AS active,
       count(*) FILTER (WHERE c.churn_date BETWEEN d.month_start AND d.month_end) AS churned
FROM dim_month d CROSS JOIN customers c
GROUP BY ALL HAVING active >= 5 ORDER BY ALL;

CREATE OR REPLACE TABLE mart_churn_segment_month AS
SELECT month, segment, sum(active) AS active, sum(churned) AS churned, sum(churned) / sum(active) AS churn_rate
FROM mart_churn_month GROUP BY ALL ORDER BY segment, month;

-- SME Fixed vs other SME offers, before / after the 1 Mar 2026 price increase
CREATE OR REPLACE TABLE mart_price_increase_churn AS
SELECT CASE WHEN offer = 'Fixed' THEN 'SME Fixed' ELSE 'SME other offers' END AS grp,
       CASE WHEN month < '2026-03' THEN '1. Jan 2025 - Feb 2026' ELSE '2. Mar - Oct 2026' END AS period,
       sum(churned) AS churned, sum(active) AS active_customer_months, sum(churned) / sum(active) AS monthly_churn_rate
FROM mart_churn_month WHERE segment = 'SME' GROUP BY ALL ORDER BY ALL;

-- entry cohorts (quarter of entry, 2025 onwards): share still active N months after entry
CREATE OR REPLACE TABLE mart_cohorts AS
WITH c AS (
    SELECT customer_id, segment, strftime(entry_date, '%Y') || '-Q' || quarter(entry_date) AS cohort, CAST(entry_date AS DATE) AS entry_date,
           coalesce(CAST(churn_date AS DATE), DATE '2100-01-01') AS end_date
    FROM customers WHERE entry_date >= DATE '2025-01-01'),
k AS (SELECT unnest([3, 6, 9, 12]) AS months_after)
SELECT cohort, segment, months_after, count(*) AS n_customers,
       avg(CAST(end_date > entry_date + to_months(months_after) AS DOUBLE)) AS still_active
FROM c CROSS JOIN k
WHERE entry_date + to_months(months_after) <= DATE '2026-10-31'
GROUP BY ALL HAVING count(*) >= 5 ORDER BY ALL;

-- false signal check (event 8): kWh per active supply point by month vs churn rate
CREATE OR REPLACE TABLE mart_seasonality AS
WITH k AS (
    SELECT f.month, s.segment, sum(f.kwh) AS kwh, count(DISTINCT f.sp_id) AS points
    FROM fct_sp_month f JOIN supply_points s ON s.sp_id = f.sp_id GROUP BY ALL)
SELECT k.month, k.segment, k.kwh / k.points AS kwh_per_point, k.points,
       k.kwh / k.points / lag(k.kwh / k.points) OVER (PARTITION BY k.segment ORDER BY k.month) - 1 AS kwh_per_point_mom,
       ch.churn_rate
FROM k JOIN mart_churn_segment_month ch ON ch.month = k.month AND ch.segment = k.segment
ORDER BY k.segment, k.month;

-- day type effect (August excluded): national holidays look like Sundays for SMEs
CREATE OR REPLACE TABLE mart_daytype AS
SELECT s.segment,
       CASE WHEN h.date IS NOT NULL THEN 'National holiday' WHEN isodow(f.day) = 7 THEN 'Sunday'
            WHEN isodow(f.day) = 6 THEN 'Saturday' ELSE 'Working day' END AS day_type,
       sum(f.kwh) / count(*) AS kwh_per_point_day, count(DISTINCT f.day) AS days
FROM fct_sp_day f JOIN supply_points s ON s.sp_id = f.sp_id
LEFT JOIN (SELECT CAST(date AS DATE) AS date FROM holidays WHERE national) h ON h.date = f.day
WHERE month(f.day) <> 8
GROUP BY ALL ORDER BY ALL;
