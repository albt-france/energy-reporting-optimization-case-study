-- 03_energy_cost.sql - energy cost = consumption x OMIE price of the same UTC hour.
-- Since 1 Oct 2025 OMIE has 4 prices per hour: hourly reads are priced at their AVERAGE (not their sum).
CREATE OR REPLACE TABLE price_hourly AS
SELECT date_trunc('hour', ts_utc) AS hour_utc, avg(price_es) AS price_eur_mwh, count(*) AS n_periods, max(step_min) AS step_min
FROM market_prices
GROUP BY 1;

-- silent meters: replace their zero hours by the same point's average for that local hour and day type, same month
CREATE OR REPLACE TABLE imputed AS
WITH silent AS (SELECT DISTINCT month, sp_id FROM readings WHERE suspect_zero),
prof AS (
    SELECT r.month, r.sp_id, hour(r.ts_local) AS h, isodow(r.ts_local) <= 5 AS wd, avg(r.kwh) AS kwh_avg
    FROM readings r JOIN silent s ON s.month = r.month AND s.sp_id = r.sp_id
    WHERE NOT r.suspect_zero
    GROUP BY ALL)
SELECT r.sp_id, r.ts_utc, p.kwh_avg AS kwh_imputed
FROM readings r
JOIN prof p ON p.month = r.month AND p.sp_id = r.sp_id AND p.h = hour(r.ts_local) AND p.wd = (isodow(r.ts_local) <= 5)
WHERE r.suspect_zero;

-- daily fact per supply point (one pass over the 46M readings); everything downstream reads this or smaller
CREATE OR REPLACE TABLE fct_sp_day AS
SELECT r.month, CAST(r.ts_local AS DATE) AS day, r.sp_id,
       sum(r.kwh)                                                   AS kwh_metered,
       sum(coalesce(i.kwh_imputed, r.kwh))                          AS kwh,
       sum(coalesce(i.kwh_imputed, r.kwh) * p.price_eur_mwh) / 1000 AS cost_eur,
       sum(r.kwh * p.price_eur_mwh) / 1000                          AS cost_metered_eur,
       count(*)                                                     AS n_reads,
       count(*) FILTER (WHERE r.estimated)                          AS n_estimated,
       count(*) FILTER (WHERE r.suspect_zero)                       AS n_suspect_zero
FROM readings r
JOIN price_hourly p ON p.hour_utc = r.ts_utc
LEFT JOIN imputed i ON i.sp_id = r.sp_id AND i.ts_utc = r.ts_utc
GROUP BY ALL;

CREATE OR REPLACE TABLE fct_sp_month AS
SELECT month, sp_id, sum(kwh_metered) AS kwh_metered, sum(kwh) AS kwh, sum(cost_eur) AS cost_eur,
       sum(cost_metered_eur) AS cost_metered_eur, sum(n_reads) AS n_reads, sum(n_estimated) AS n_estimated,
       sum(n_suspect_zero) AS n_suspect_zero
FROM fct_sp_day GROUP BY ALL;

-- monthly market view (PUBLIC DATA)
CREATE OR REPLACE TABLE mart_market_month AS
SELECT strftime(ts_local, '%Y-%m') AS month, avg(price_es) AS omie_avg_eur_mwh, min(price_es) AS omie_min_eur_mwh,
       max(price_es) AS omie_max_eur_mwh, count(*) AS n_periods, max(step_min) AS step_min
FROM market_prices GROUP BY 1 ORDER BY 1;
