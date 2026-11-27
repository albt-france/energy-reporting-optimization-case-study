-- 01_load.sql - views over the Parquet files (DuckDB). Run from the repository root.
-- readings: Hive-partitioned by local month (month=YYYY-MM), written by src/pipeline_pandas.py
SET TimeZone = 'UTC';

CREATE OR REPLACE VIEW readings AS
SELECT * FROM read_parquet('data/simulated/readings/*/*.parquet', hive_partitioning = true, hive_types = {'month': VARCHAR});

CREATE OR REPLACE VIEW market_prices AS SELECT * FROM read_parquet('data/simulated/market_prices.parquet');  -- REAL (OMIE)
CREATE OR REPLACE VIEW holidays      AS SELECT * FROM read_parquet('data/simulated/holidays.parquet');       -- REAL (Nager.Date)
CREATE OR REPLACE VIEW supply_points AS SELECT * FROM read_parquet('data/simulated/supply_points.parquet');  -- SIMULATED
CREATE OR REPLACE VIEW customers     AS SELECT * FROM read_parquet('data/simulated/customers.parquet');      -- SIMULATED
CREATE OR REPLACE VIEW contracts     AS SELECT * FROM read_parquet('data/simulated/contracts.parquet');      -- SIMULATED
CREATE OR REPLACE VIEW invoices      AS SELECT * FROM read_parquet('data/simulated/invoices.parquet');       -- SIMULATED

CREATE OR REPLACE TABLE dim_month AS
SELECT strftime(m, '%Y-%m') AS month, CAST(m AS DATE) AS month_start, CAST(last_day(m) AS DATE) AS month_end
FROM range(TIMESTAMP '2025-01-01', TIMESTAMP '2026-11-01', INTERVAL 1 MONTH) t(m);
