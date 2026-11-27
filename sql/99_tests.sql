-- 99_tests.sql - automated tests (python src/run_sql.py --tests). One row per test; the runner fails if one is false.
-- Needs: 01-06 run, src/benchmark_sql.py, src/churn_risk.py, src/spark_job.py, src/monthly_commentary.py.
-- data/_hidden_truth.csv is written by the simulator (planted events); it is regenerated, never published.
CREATE OR REPLACE TABLE tests (test_id VARCHAR, description VARCHAR, passed BOOLEAN, detail VARCHAR);

-- data integrity ------------------------------------------------------------------------------------------------
INSERT INTO tests
SELECT 'T01', 'No duplicate (point, UTC hour) key left after the pipeline', value = '0', 'duplicate keys: ' || value
FROM quality_checks WHERE check_id = 'Q01';

INSERT INTO tests
WITH m AS (SELECT * FROM read_json_auto('data/simulated/simulation_meta.json')),
     p AS (SELECT * FROM read_json_auto('output/pipeline_metrics.json'))
SELECT 'T02', 'Pipeline drops every re-sent row and finds the communication gaps',
       p.exact_duplicates_dropped = m.duplicate_rows AND p.missing_hours BETWEEN 0.8 * m.gap_rows AND m.gap_rows,
       'dropped ' || p.exact_duplicates_dropped || ' of ' || m.duplicate_rows || '; gaps found ' || p.missing_hours || ' of ' || m.gap_rows
FROM m, p;

INSERT INTO tests
SELECT 'T03', 'Every reading has a price for its UTC hour',
       (SELECT count(*) FROM readings) = (SELECT count(*) FROM readings r JOIN price_hourly p ON p.hour_utc = r.ts_utc),
       (SELECT count(*) FROM readings)::VARCHAR || ' readings';

INSERT INTO tests
WITH t AS (SELECT sum(kwh) AS kwh, sum(cost_eur) AS cost FROM read_parquet('data/simulated/_true_usage.parquet')),
     f AS (SELECT sum(kwh) AS kwh, sum(cost_eur) AS cost FROM fct_sp_month),
     b AS (SELECT sum(kwh_billed) AS kwh FROM invoices)
SELECT 'T04', 'Trusted layer: kWh and energy cost within 0.1% of the true values and of billed kWh',
       abs(f.kwh / t.kwh - 1) < 0.001 AND abs(f.cost / t.cost - 1) < 0.001 AND abs(f.kwh / b.kwh - 1) < 0.001,
       printf('kWh %.4f%%, cost %.4f%% vs truth; kWh %.4f%% vs billed', 100 * (f.kwh / t.kwh - 1), 100 * (f.cost / t.cost - 1), 100 * (f.kwh / b.kwh - 1))
FROM t, f, b;

INSERT INTO tests
SELECT 'T05', 'Published marts: no group of fewer than 5 customers',
       (SELECT min(n_customers) FROM mart_margin_segment_month) >= 5 AND (SELECT min(n_customers) FROM mart_margin_detail) >= 5
       AND (SELECT min(active) FROM mart_churn_month) >= 5 AND (SELECT min(n_customers) FROM mart_cohorts) >= 5
       AND (SELECT min(n_customers) FROM mart_sme_offer_month) >= 5,
       'min group size ' || least((SELECT min(n_customers) FROM mart_margin_detail), (SELECT min(active) FROM mart_churn_month),
                                  (SELECT min(n_customers) FROM mart_cohorts))::VARCHAR;

-- the 8 planted events ------------------------------------------------------------------------------------------
INSERT INTO tests
WITH l AS (SELECT month, sum(kwh) AS kwh FROM legacy_kpis WHERE month IN ('2025-10', '2026-10') GROUP BY 1),
     f AS (SELECT month, sum(kwh_metered) AS kwh FROM fct_sp_month WHERE month IN ('2025-10', '2026-10') GROUP BY 1),
     a AS (SELECT month, sum(kwh) AS kwh FROM readings
           WHERE ts_local IN (TIMESTAMP '2025-10-26 02:00', TIMESTAMP '2026-10-25 02:00') GROUP BY 1)
SELECT 'T06', 'Event 1: legacy counts the repeated 02:00 of each 25-hour day twice (and nothing else)',
       bool_and(abs((l.kwh - f.kwh) - a.kwh) < 0.01),
       string_agg(l.month || ': +' || round(l.kwh - f.kwh, 1) || ' kWh', '; ')
FROM l JOIN f USING (month) JOIN a USING (month);

INSERT INTO tests
WITH l AS (SELECT month, sum(energy_cost_eur) AS c FROM legacy_kpis GROUP BY 1),
     f AS (SELECT month, sum(cost_metered_eur) AS c FROM fct_sp_month GROUP BY 1),
     r AS (SELECT month, l.c / f.c AS ratio FROM l JOIN f USING (month))
SELECT 'T07', 'Event 2: legacy energy cost x4 from Oct 2025 (quarter-hour prices summed), exact before',
       bool_and(CASE WHEN month >= '2025-10' THEN ratio BETWEEN 3.95 AND 4.05 ELSE abs(ratio - 1) < 1e-6 END),
       printf('ratio before %.4f, from Oct 2025 %.3f-%.3f', max(ratio) FILTER (WHERE month < '2025-10'),
              min(ratio) FILTER (WHERE month >= '2025-10'), max(ratio) FILTER (WHERE month >= '2025-10'))
FROM r;

INSERT INTO tests
WITH found AS (SELECT DISTINCT sp_id FROM readings WHERE suspect_zero),
     truth AS (SELECT unnest(string_split(sp_ids, ',')) AS sp_id FROM read_csv_auto('data/_hidden_truth.csv') WHERE event = 3)
SELECT 'T08', 'Event 3: the silent meters are all found, and only them',
       (SELECT count(*) FROM found) = (SELECT count(*) FROM truth)
       AND NOT EXISTS (SELECT sp_id FROM found EXCEPT SELECT sp_id FROM truth),
       (SELECT count(*) FROM found)::VARCHAR || ' points found, ' || (SELECT count(*) FROM truth)::VARCHAR || ' planted';

INSERT INTO tests
WITH c AS (SELECT grp, period, monthly_churn_rate AS r FROM mart_price_increase_churn),
     m AS (SELECT avg(revenue_per_kwh) FILTER (WHERE month IN ('2026-01', '2026-02')) AS before,
                  avg(revenue_per_kwh) FILTER (WHERE month >= '2026-03') AS after
           FROM mart_sme_offer_month WHERE grp = 'SME Fixed')
SELECT 'T09', 'Event 4: SME Fixed price +0.015 EUR/kWh on 1 Mar 2026, then churn rises 1.5x+ and above other SME offers',
       abs(m.after - m.before - 0.015) < 0.0005
       AND (SELECT r FROM c WHERE grp = 'SME Fixed' AND period LIKE '2.%') >= 1.5 * (SELECT r FROM c WHERE grp = 'SME Fixed' AND period LIKE '1.%')
       AND (SELECT r FROM c WHERE grp = 'SME Fixed' AND period LIKE '2.%') > (SELECT r FROM c WHERE grp = 'SME other offers' AND period LIKE '2.%'),
       printf('price %.4f -> %.4f EUR/kWh; churn %.2f%% -> %.2f%% a month', m.before, m.after,
              100 * (SELECT r FROM c WHERE grp = 'SME Fixed' AND period LIKE '1.%'), 100 * (SELECT r FROM c WHERE grp = 'SME Fixed' AND period LIKE '2.%'))
FROM m;

INSERT INTO tests
WITH s AS (SELECT segment, max(margin_per_kwh) FILTER (WHERE year = '2025') AS y25, max(margin_per_kwh) FILTER (WHERE year = '2026') AS y26
           FROM mart_simpson GROUP BY 1)
SELECT 'T10', 'Event 5 (Simpson): margin per kWh falls in each segment but rises in total',
       bool_and(CASE WHEN segment = 'Total' THEN y26 > y25 ELSE y26 < y25 END),
       string_agg(segment || printf(' %.4f -> %.4f', y25, y26), '; ' ORDER BY segment)
FROM s;

INSERT INTO tests
WITH m AS (SELECT * FROM read_csv_auto('output/churn_model.csv'))
SELECT 'T11', 'Event 6: the leaky churn model looks perfect; the as-of model is excluded from the leak',
       (SELECT roc_auc_test FROM m WHERE version LIKE 'v1 first draft%') >= 0.98
       AND (SELECT roc_auc_test FROM m WHERE version LIKE 'v2%') < 0.9,
       printf('AUC leaky %.3f, as-of %.3f', (SELECT roc_auc_test FROM m WHERE version LIKE 'v1 first draft%'),
              (SELECT roc_auc_test FROM m WHERE version LIKE 'v2%'));

INSERT INTO tests
WITH b AS (SELECT * FROM read_csv_auto('output/sql_benchmark.csv'))
SELECT 'T12', 'Event 7: rebuilt monthly report at least 10x faster, same result; every pair returns the same result',
       (SELECT speedup FROM b WHERE query = 'q1_monthly_report') >= 10 AND bool_and(same_result),
       string_agg(query || ' x' || speedup, '; ' ORDER BY query)
FROM b;

INSERT INTO tests
WITH s AS (SELECT * FROM mart_seasonality WHERE segment = 'SME'),
     a AS (SELECT s.month, s.kwh_per_point_mom, s.points / p.points AS points_ratio
           FROM s JOIN s p ON p.month = strftime(CAST(s.month || '-01' AS DATE) - INTERVAL 1 MONTH, '%Y-%m')
           WHERE s.month IN ('2025-08', '2026-08'))
SELECT 'T13', 'Event 8 (false signal): SME kWh per point drops 20%+ in August while 97%+ of points stay supplied',
       bool_and(kwh_per_point_mom <= -0.2 AND points_ratio >= 0.97),
       string_agg(month || printf(': kWh/point %+.0f%%, points %.1f%% of July', 100 * kwh_per_point_mom, 100 * points_ratio), '; ')
FROM a;

-- cross-checks --------------------------------------------------------------------------------------------------
INSERT INTO tests
SELECT 'T14', 'The legacy report run as found reproduces the published legacy KPI table',
       bool_and(matches_legacy_kpis), string_agg(month || ' ' || matches_legacy_kpis, '; ')
FROM read_csv_auto('output/legacy_report_check.csv');

INSERT INTO tests
SELECT 'T15', 'PySpark = DuckDB to 0.01 (kWh and EUR, by month and segment); skipped without Java',
       equal_to_0_01 OR input = 'not run', CASE WHEN input = 'not run' THEN 'SKIPPED: Spark not available' ELSE printf('max diff %.6f kWh, %.6f EUR, %d groups (%s)', max_abs_diff_kwh, max_abs_diff_cost_eur, groups, input) END
FROM read_csv_auto('output/spark_check.csv');

INSERT INTO tests
WITH c AS (SELECT * FROM read_csv_auto('output/monthly_commentary.csv'))
SELECT 'T16', 'Commentary: every template number exists in the facts; an invented number is rejected',
       bool_and(number_check = 'PASS') FILTER (WHERE source LIKE 'template%')
       AND bool_and(number_check = 'REJECTED') FILTER (WHERE source LIKE 'checker%'),
       count(*) FILTER (WHERE source LIKE 'template%')::VARCHAR || ' templates checked'
FROM c;
