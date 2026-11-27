"""PySpark job: the same monthly aggregates as DuckDB, to show the logic is not tied to one engine.

    python src/spark_job.py

Runs on Spark 3.5 (pip install "pyspark==3.5.*") with Java 8, 11 or 17 (PySpark 4 needs Java 17). Reads the
46M readings, joins the hourly OMIE price (broadcast) and the supply points (broadcast), and aggregates kWh and
energy cost by month and segment. The result must equal DuckDB's fct_sp_month to 0.01 (kWh and EUR).
On Windows without winutils.exe, Spark cannot read local Parquet directly: the job then hands each monthly
partition to Spark through Arrow (4 columns) and the aggregation still runs in Spark, one partition at a time.
If Spark cannot start, the script says so and exits without failing the pipeline.
Output: output/spark_check.csv
"""
import sys
import time

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from run_sql import ROOT, connect

OUT = ROOT / "output"
READ = ROOT / "data" / "simulated" / "readings"


def duckdb_reference():
    con = connect(read_only=True)
    ref = con.execute("""SELECT f.month, s.segment, sum(f.kwh_metered) AS kwh, sum(f.cost_metered_eur) AS cost_eur
                         FROM fct_sp_month f JOIN supply_points s ON s.sp_id = f.sp_id GROUP BY ALL""").df()
    price = con.execute("SELECT CAST(epoch(hour_utc) // 3600 AS BIGINT) AS hour_key, price_eur_mwh FROM price_hourly").df()
    sp = con.execute("SELECT sp_id, segment FROM supply_points").df()
    con.close()
    return ref, price, sp


def not_run(reason):
    print(reason)
    pd.DataFrame([{"groups": 0, "rows_aggregated_by_spark": "", "max_abs_diff_kwh": None, "max_abs_diff_cost_eur": None,
                   "total_kwh_spark": None, "total_kwh_duckdb": None, "spark_seconds": None, "input": "not run",
                   "equal_to_0_01": False, "reason": reason}]).to_csv(OUT / "spark_check.csv", index=False)


def main():
    try:
        from pyspark.sql import SparkSession, functions as F
    except ImportError:
        return not_run('pyspark is not installed: pip install "pyspark==3.5.*" (needs Java 8, 11 or 17)')
    ref, price, sp = duckdb_reference()
    t0 = time.perf_counter()
    try:
        spark = (SparkSession.builder.master("local[*]").appName("eer-reporting")
                 .config("spark.driver.memory", "6g").config("spark.ui.enabled", "false")
                 .config("spark.sql.session.timeZone", "UTC")
                 .config("spark.sql.execution.arrow.pyspark.enabled", "true").getOrCreate())
    except Exception as e:  # Java missing or incompatible
        return not_run("Spark could not start: " + str(e).splitlines()[0][:200])
    spark.sparkContext.setLogLevel("ERROR")
    p = F.broadcast(spark.createDataFrame(price))
    s = F.broadcast(spark.createDataFrame(sp))

    def agg(df):
        return (df.join(p, "hour_key").join(s, "sp_id").groupBy("month", "segment")
                .agg(F.sum("kwh").alias("kwh"), (F.sum(F.col("kwh") * F.col("price_eur_mwh")) / 1000).alias("cost_eur")))

    try:
        df = spark.read.parquet(str(READ)).withColumn("hour_key", (F.col("ts_utc").cast("long") / 3600).cast("long"))
        res = agg(df).toPandas()
        source = "spark.read.parquet (46M rows, lazy plan, one action)"
    except Exception:
        parts = []
        for d in sorted(READ.glob("month=*")):
            t = pq.read_table(d, columns=["sp_id", "ts_utc", "kwh"])
            key = pc.divide(pc.cast(pc.cast(t["ts_utc"], pa.timestamp("s", tz="UTC")), "int64"), 3600)
            pdf = pd.DataFrame({"sp_id": t["sp_id"].to_pandas().astype(str), "hour_key": key.to_numpy(),
                                "kwh": t["kwh"].to_numpy().astype("float64")})
            pdf["month"] = d.name.split("=")[1]
            parts.append(agg(spark.createDataFrame(pdf)).toPandas())
        res = pd.concat(parts, ignore_index=True)
        source = "pyarrow -> Spark (Arrow), one monthly partition at a time"
    secs = time.perf_counter() - t0
    spark.stop()
    m = res.merge(ref, on=["month", "segment"], suffixes=("_spark", "_duckdb"))
    check = pd.DataFrame([{
        "groups": len(m), "rows_aggregated_by_spark": "all readings",
        "max_abs_diff_kwh": float((m.kwh_spark - m.kwh_duckdb).abs().max()),
        "max_abs_diff_cost_eur": float((m.cost_eur_spark - m.cost_eur_duckdb).abs().max()),
        "total_kwh_spark": round(float(m.kwh_spark.sum()), 2), "total_kwh_duckdb": round(float(m.kwh_duckdb.sum()), 2),
        "spark_seconds": round(secs, 1), "input": source}])
    check["equal_to_0_01"] = (check.max_abs_diff_kwh <= 0.01) & (check.max_abs_diff_cost_eur <= 0.01) & (len(m) == len(ref))
    check.to_csv(OUT / "spark_check.csv", index=False)
    print(check.T.to_string())
    if not bool(check.equal_to_0_01.iloc[0]):
        sys.exit("Spark and DuckDB disagree")


if __name__ == "__main__":
    main()
