"""The PySpark (Databricks) silver job must produce the same results as the Polars pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl
import pytest

from solarpulse.processing.quality_config import QualityConfig
from solarpulse.processing.silver import build_generation_silver
from solarpulse.spark.silver_generation import Config, read_bronze, transform

pytestmark = pytest.mark.spark
FLAGS = [
    "dq_dc_scale_corrected",
    "dq_negative_power",
    "dq_ac_exceeds_dc",
    "dq_daily_yield_carryover",
    "dq_daily_yield_decrease",
    "dq_total_yield_unreliable",
]


@pytest.mark.parametrize(
    ("file_name", "fmt", "label"),
    [
        ("Plant_1_Generation_Data.csv", "%d-%m-%Y %H:%M", "plant_1"),
        ("Plant_2_Generation_Data.csv", "%Y-%m-%d %H:%M:%S", "plant_2"),
    ],
)
def test_spark_matches_polars(
    spark: Any, synthetic_dir: Path, file_name: str, fmt: str, label: str
) -> None:
    path = synthetic_dir / file_name
    polars_res = build_generation_silver(path, "run", label, 5.5, QualityConfig())
    s_silver, s_quar, factors = transform(read_bronze(spark, str(path)), Config(fmt, label))
    sp = pl.DataFrame([r.asDict() for r in s_silver.collect()])
    sq = [r.asDict() for r in s_quar.collect()]

    assert sp.height == polars_res.data.height
    assert sorted(q["quarantine_reason"] for q in sq) == sorted(
        polars_res.quarantine["quarantine_reason"].to_list()
    )
    assert (
        sorted(q["source_line"] for q in sq)
        == polars_res.quarantine["source_line"].sort().to_list()
    )
    for flag in FLAGS:
        assert int(sp[flag].sum()) == int(polars_res.data[flag].sum()), flag
    expected_factor = 10.0 if label == "plant_1" else 1.0
    assert set(factors.values()) == {expected_factor}

    key = ["inverter_id", "ts_local"]
    joined = polars_res.data.select(*key, "dc_power_kw", "ts_utc", "source_line").join(
        sp.select(
            *key,
            pl.col("dc_power_kw").alias("dc_spark"),
            pl.col("ts_utc").alias("utc_spark"),
            pl.col("source_line").alias("line_spark"),
        ),
        on=key,
        how="inner",
    )
    assert joined.height == sp.height
    assert (joined["dc_power_kw"] - joined["dc_spark"]).abs().max() < 1e-9  # type: ignore[operator]
    assert (joined["source_line"] == joined["line_spark"]).all()
    assert (joined["ts_utc"].dt.replace_time_zone(None) == joined["utc_spark"]).all()


def test_malformed_values_are_quarantined_not_fatal(spark: Any, tmp_path: Path) -> None:
    f = tmp_path / "g.csv"
    f.write_text(
        "DATE_TIME,PLANT_ID,SOURCE_KEY,DC_POWER,AC_POWER,DAILY_YIELD,TOTAL_YIELD\n"
        "2020-05-15 06:00:00,1,A,10.3,10.0,2.5,1000\n"
        "garbage,1,A,10.3,10.0,2.5,1000\n"
        "2020-05-15 06:15:00,1,A,abc,10.0,2.5,1000\n"
    )
    silver, quar, _ = transform(read_bronze(spark, str(f)), Config("%Y-%m-%d %H:%M:%S", "p"))
    assert silver.count() == 1
    assert sorted(r["quarantine_reason"] for r in quar.collect()) == [
        "unparseable_numeric",
        "unparseable_timestamp",
    ]
