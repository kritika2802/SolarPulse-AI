"""Bronze -> silver for inverter generation data, in PySpark (Databricks job).

Mirrors ``solarpulse.processing.silver.build_generation_silver`` (Polars) rule-for-rule; the
parity is checked by ``tests/spark/test_silver_parity.py`` on the synthetic fixture.

Portable across Spark 3.5 and 4.x (ANSI mode): parsing uses ``try_to_timestamp`` and
``try_cast`` so malformed values become NULL and are quarantined instead of failing the job.

Usage on Databricks (job task, Python file)::

    silver_generation.py --input abfss://solarpulse@<acct>.dfs.core.windows.net/dev/bronze/... \
        --timestamp-format "%d-%m-%Y %H:%M" --plant-label plant_1 \
        --output .../silver/generation --quarantine .../silver/quarantine_generation --format delta
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from functools import reduce

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F  # noqa: N812 - PySpark convention

RAW_COLS = [
    "DATE_TIME",
    "PLANT_ID",
    "SOURCE_KEY",
    "DC_POWER",
    "AC_POWER",
    "DAILY_YIELD",
    "TOTAL_YIELD",
]
NUMERIC = {
    "DC_POWER": "dc_power_raw",
    "AC_POWER": "ac_power_kw",
    "DAILY_YIELD": "daily_yield_kwh",
    "TOTAL_YIELD": "total_yield_kwh",
}
# strftime (used by the Polars pipeline / profiler) -> Spark datetime pattern
FORMAT_MAP = {
    "%Y-%m-%d %H:%M:%S": "yyyy-MM-dd HH:mm:ss",
    "%Y-%m-%d %H:%M": "yyyy-MM-dd HH:mm",
    "%d-%m-%Y %H:%M": "dd-MM-yyyy HH:mm",
    "%m-%d-%Y %H:%M": "MM-dd-yyyy HH:mm",
    "%d-%m-%Y %H:%M:%S": "dd-MM-yyyy HH:mm:ss",
}


@dataclass(frozen=True)
class Config:
    timestamp_format: str
    plant_label: str | None
    utc_offset_minutes: int = 330
    interval_minutes: int = 15
    ac_exceeds_dc_tolerance: float = 0.02
    dc_ac_ratio_plausible_max: float = 1.5
    scale_fit_tolerance: float = 0.2


def read_bronze(spark: SparkSession, path: str) -> DataFrame:
    """Read CSV as strings with the CSV line number (header = line 1).

    Line numbers come from a single ordered window: fine for bronze files of this size; for very
    large files use Auto Loader with ``_metadata.file_name`` + a row offset instead."""
    df = spark.read.option("header", True).option("inferSchema", False).csv(path)
    w = Window.orderBy(F.monotonically_increasing_id())
    return (
        df.select(*RAW_COLS)
        .withColumn("source_line", F.row_number().over(w) + 1)
        .withColumn("source_file", F.element_at(F.split(F.input_file_name(), "/"), -1))
    )


def _typed(df: DataFrame, cfg: Config) -> DataFrame:
    fmt = FORMAT_MAP[cfg.timestamp_format]
    out = df.withColumn("ts_local", F.expr(f"try_to_timestamp(trim(DATE_TIME), '{fmt}')"))
    out = out.withColumn("plant_id", F.expr("try_cast(trim(PLANT_ID) AS BIGINT)"))
    out = out.withColumn("source_key", F.trim("SOURCE_KEY"))
    for src, dst in NUMERIC.items():
        out = out.withColumn(dst, F.expr(f"try_cast(trim({src}) AS DOUBLE)"))
    return out


def _quarantine_split(df: DataFrame) -> tuple[DataFrame, DataFrame]:
    raw_order = Window.partitionBy(*RAW_COLS).orderBy("source_line")
    reason = (
        F.when(F.col("ts_local").isNull(), "unparseable_timestamp")
        .when(F.col("plant_id").isNull(), "invalid_plant_id")
        .when(F.col("source_key").isNull() | (F.col("source_key") == ""), "missing_source_key")
        .when(
            reduce(lambda a, b: a | b, [F.col(c).isNull() for c in NUMERIC.values()]),
            "unparseable_numeric",
        )
        .when(F.row_number().over(raw_order) > 1, "exact_duplicate")
    )
    tagged = df.withColumn("quarantine_reason", reason)
    ok = tagged.filter(F.col("quarantine_reason").isNull())
    key = Window.partitionBy("plant_id", "source_key", "ts_local")
    ok = ok.withColumn("_n", F.count(F.lit(1)).over(key))
    conflict = ok.filter("_n > 1").withColumn(
        "quarantine_reason", F.lit("conflicting_business_key")
    )
    clean = ok.filter("_n = 1").drop("_n", "quarantine_reason")
    quarantine = tagged.filter(F.col("quarantine_reason").isNotNull()).unionByName(
        conflict.drop("_n")
    )
    return clean, quarantine.select("source_file", "source_line", "quarantine_reason", *RAW_COLS)


def dc_scale_factors(df: DataFrame, cfg: Config) -> dict[int, float]:
    stats = (
        df.filter((F.col("ac_power_kw") > 0) & (F.col("dc_power_raw") > 0))
        .groupBy("plant_id")
        .agg(F.expr("percentile_approx(dc_power_raw / ac_power_kw, 0.5, 100000)").alias("ratio"))
        .collect()
    )
    factors: dict[int, float] = {}
    for row in stats:
        ratio = float(row["ratio"])
        factor = 1.0
        if ratio > cfg.dc_ac_ratio_plausible_max:
            candidate = 10.0 ** round(math.log10(ratio))
            if candidate > 1 and abs(ratio / candidate - 1) <= cfg.scale_fit_tolerance:
                factor = candidate
        factors[int(row["plant_id"])] = factor
    return factors


def transform(df: DataFrame, cfg: Config) -> tuple[DataFrame, DataFrame, dict[int, float]]:
    clean, quarantine = _quarantine_split(_typed(df, cfg))
    factors = dc_scale_factors(clean, cfg)
    h = cfg.interval_minutes / 60
    factor_col = F.lit(1.0)
    for pid, f in factors.items():
        factor_col = F.when(F.col("plant_id") == pid, F.lit(f)).otherwise(factor_col)

    day = Window.partitionBy("plant_id", "source_key", "date_local").orderBy("ts_local")
    day_cum = day.rowsBetween(Window.unboundedPreceding, Window.currentRow)
    inv = Window.partitionBy("plant_id", "source_key").orderBy("ts_local")
    inv_all = Window.partitionBy("plant_id", "source_key")

    out = (
        clean.withColumn("_dc_factor", factor_col)
        .withColumn("dc_power_kw", F.col("dc_power_raw") / F.col("_dc_factor"))
        .withColumn("dq_dc_scale_corrected", F.col("_dc_factor") != 1.0)
        .withColumn("date_local", F.to_date("ts_local"))
        .withColumn(
            "_ac_energy_so_far",
            F.sum(F.greatest(F.col("ac_power_kw"), F.lit(0.0)) * h).over(day_cum),
        )
        .withColumn("_dy_diff", F.col("daily_yield_kwh") - F.lag("daily_yield_kwh").over(day))
        .withColumn("_ty_diff", F.col("total_yield_kwh") - F.lag("total_yield_kwh").over(inv))
        .withColumn("dq_negative_power", (F.col("ac_power_kw") < 0) | (F.col("dc_power_kw") < 0))
        .withColumn(
            "dq_ac_exceeds_dc",
            (F.col("dc_power_kw") > 0)
            & (F.col("ac_power_kw") > F.col("dc_power_kw") * (1 + cfg.ac_exceeds_dc_tolerance)),
        )
        .withColumn(
            "dq_daily_yield_carryover",
            (F.col("daily_yield_kwh") > 0) & (F.col("_ac_energy_so_far") == 0),
        )
        .withColumn(
            "_prev_carry", F.coalesce(F.lag("dq_daily_yield_carryover").over(day), F.lit(False))
        )
        .withColumn(
            "dq_daily_yield_decrease",
            F.coalesce(
                (F.col("_dy_diff") < 0)
                & ~F.col("dq_daily_yield_carryover")
                & ~F.col("_prev_carry"),
                F.lit(False),
            ),
        )
        .withColumn(
            "dq_total_yield_unreliable",
            F.max(
                F.coalesce(F.col("_ty_diff") < 0, F.lit(False)) | (F.col("total_yield_kwh") <= 0)
            ).over(inv_all),
        )
        .withColumn(
            "ts_utc", F.col("ts_local") - F.expr(f"INTERVAL {cfg.utc_offset_minutes} MINUTES")
        )
        .withColumn("plant_label", F.lit(cfg.plant_label))
        .withColumn("inverter_id", F.col("source_key"))
        .withColumn("source_timestamp_format", F.lit(cfg.timestamp_format))
        .select(
            "plant_id",
            "plant_label",
            "inverter_id",
            "ts_local",
            "ts_utc",
            "date_local",
            "dc_power_raw",
            "dc_power_kw",
            "ac_power_kw",
            "daily_yield_kwh",
            "total_yield_kwh",
            "dq_dc_scale_corrected",
            "dq_negative_power",
            "dq_ac_exceeds_dc",
            "dq_daily_yield_carryover",
            "dq_daily_yield_decrease",
            "dq_total_yield_unreliable",
            "source_file",
            "source_line",
            "source_timestamp_format",
        )
    )
    return out, quarantine, factors


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--input", required=True)
    p.add_argument("--timestamp-format", required=True, choices=sorted(FORMAT_MAP))
    p.add_argument("--plant-label")
    p.add_argument("--output", required=True)
    p.add_argument("--quarantine", required=True)
    p.add_argument("--format", choices=["delta", "parquet"], default="delta")
    a = p.parse_args(argv)
    spark = SparkSession.builder.appName("solarpulse-silver-generation").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    silver, quarantine, factors = transform(
        read_bronze(spark, a.input), Config(a.timestamp_format, a.plant_label)
    )
    # Overwrite = idempotent re-runs for the same bronze input (mirrors the local pipeline).
    silver.write.mode("overwrite").format(a.format).partitionBy("date_local").save(a.output)
    quarantine.write.mode("overwrite").format(a.format).save(a.quarantine)
    print(f"dc scale factors: {factors}")


if __name__ == "__main__":
    main()
