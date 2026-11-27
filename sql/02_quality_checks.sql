-- 02_quality_checks.sql - automated checks on the readings and the market prices.
-- One row per check: value found, what is expected, PASS / WARN / FAIL.
CREATE OR REPLACE TABLE quality_checks AS
WITH
dup AS (SELECT count(*) AS n FROM (SELECT sp_id, ts_utc FROM readings GROUP BY ALL HAVING count(*) > 1)),
gaps AS (
    SELECT sum(span - n) AS n FROM (
        SELECT sp_id, month, count(*) AS n,
               CAST(date_diff('hour', min(ts_utc), max(ts_utc)) AS BIGINT) + 1 AS span
        FROM readings GROUP BY ALL)),
zeros AS (SELECT count(*) AS n_rows, count(DISTINCT sp_id) AS n_points FROM readings WHERE suspect_zero),
est AS (SELECT avg(CAST(estimated AS DOUBLE)) AS share FROM readings),
local_days AS (   -- hours per local day, counted on UTC instants
    SELECT CAST(ts_local AS DATE) AS d, count(DISTINCT ts_utc) AS n_hours FROM readings GROUP BY 1),
odd_days AS (SELECT string_agg(strftime(d, '%Y-%m-%d') || ' (' || n_hours || 'h)', ', ' ORDER BY d) AS s, count(*) AS n
             FROM local_days WHERE n_hours <> 24),
ambiguous AS (    -- local timestamps that map to 2 UTC instants (the repeated 02:00 of a 25-hour day)
    SELECT count(*) AS n, string_agg(strftime(ts_local, '%Y-%m-%d %H:%M'), ', ' ORDER BY ts_local) AS s FROM (
        SELECT ts_local FROM readings WHERE month IN ('2025-10', '2026-10') GROUP BY 1 HAVING count(DISTINCT ts_utc) > 1)),
steps AS (
    SELECT count(*) FILTER (WHERE date < '2025-10-01' AND step_min <> 60) AS bad_before,
           count(*) FILTER (WHERE date >= '2025-10-01' AND step_min <> 15) AS bad_after,
           count(DISTINCT date) FILTER (WHERE n_periods NOT IN (24, 96)) AS dst_days,
           count(DISTINCT date) AS days
    FROM market_prices),
price_gaps AS (
    SELECT count(*) AS n FROM (SELECT date, max(period) AS mx, count(*) AS c, max(n_periods) AS np FROM market_prices GROUP BY 1)
    WHERE mx <> c OR c <> np)
SELECT * FROM (VALUES
  ('Q01', 'Duplicate (point, UTC hour) keys in readings', (SELECT n FROM dup)::VARCHAR, '0',
   CASE WHEN (SELECT n FROM dup) = 0 THEN 'PASS' ELSE 'FAIL' END,
   'Exact re-sent rows are dropped by the pandas pipeline; this checks what is left'),
  ('Q02', 'Missing hours inside a point-month', (SELECT n FROM gaps)::VARCHAR, '0',
   CASE WHEN (SELECT n FROM gaps) = 0 THEN 'PASS' ELSE 'WARN' END,
   'Communication gaps; small, reported, not filled'),
  ('Q03', 'Silent meters: 2+ days at 0 kWh, not flagged as estimated',
   (SELECT n_points FROM zeros)::VARCHAR || ' points, ' || (SELECT n_rows FROM zeros)::VARCHAR || ' hours', '0',
   CASE WHEN (SELECT n_rows FROM zeros) = 0 THEN 'PASS' ELSE 'FAIL' END,
   'Imputed in the trusted layer from the same point profile (same month, hour and day type)'),
  ('Q04', 'Share of estimated reads', printf('%.2f%%', 100 * (SELECT share FROM est)), '< 2%',
   CASE WHEN (SELECT share FROM est) < 0.02 THEN 'PASS' ELSE 'WARN' END, 'Reported as a KPI'),
  ('Q05', 'Local days with 23 or 25 hours', (SELECT s FROM odd_days), '4 DST days',
   CASE WHEN (SELECT n FROM odd_days) = 4 THEN 'PASS' ELSE 'FAIL' END,
   'Expected: daylight-saving changes. Any join on local time must handle them'),
  ('Q06', 'Ambiguous local timestamps (one local hour, two UTC hours)', (SELECT s FROM ambiguous), '2',
   CASE WHEN (SELECT n FROM ambiguous) = 2 THEN 'WARN' ELSE 'FAIL' END,
   'A join on local time duplicates these hours: join on UTC'),
  ('Q07', 'Price step: 60 min before 1 Oct 2025, 15 min after', (SELECT bad_before + bad_after FROM steps)::VARCHAR || ' periods off', '0',
   CASE WHEN (SELECT bad_before + bad_after FROM steps) = 0 THEN 'PASS' ELSE 'FAIL' END,
   'OMIE day-ahead market moved to 15-minute periods on 1 Oct 2025'),
  ('Q08', 'Price days with 23/25 or 92/100 periods', (SELECT dst_days FROM steps)::VARCHAR || ' of ' || (SELECT days FROM steps)::VARCHAR, '4',
   CASE WHEN (SELECT dst_days FROM steps) = 4 THEN 'PASS' ELSE 'FAIL' END, 'DST days in the price files'),
  ('Q09', 'Price days with missing periods', (SELECT n FROM price_gaps)::VARCHAR, '0',
   CASE WHEN (SELECT n FROM price_gaps) = 0 THEN 'PASS' ELSE 'FAIL' END, 'Every period 1..n present')
) t(check_id, check_name, value, expected, status, detail);
