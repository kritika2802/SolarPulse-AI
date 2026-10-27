"""Silver -> gold analytical datasets.

Metric definitions (also in docs/data-quality.md and docs/data-pipeline.md):

* ``energy_ac_kwh`` = Σ AC power x interval (h) over rows not flagged negative. Missing
  intervals contribute nothing, so always read it together with ``completeness``.
* ``completeness`` = rows present / slots expected (96 per day at 15 min).
* ``peer_ratio`` (inverter-day) = inverter energy / median energy of the *complete*
  inverters of the same plant that day. This is the "expected" value we can compute reliably:
  same site, same weather, same day. It is NOT a capacity-based performance ratio (capacity
  is unknown).
* ``specific_yield_proxy_kwh_per_kwh_m2`` (plant-day) = plant AC energy / irradiation.
  Proportional to a performance ratio up to the unknown capacity; only comparable within a
  plant over time.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from solarpulse.processing.quality_config import QualityConfig


def _hours(cfg: QualityConfig) -> float:
    return cfg.interval_minutes / 60


def _slots(cfg: QualityConfig) -> int:
    return 24 * 60 // cfg.interval_minutes


def daily_inverter_generation(gen: pl.DataFrame, cfg: QualityConfig) -> pl.DataFrame:
    h = _hours(cfg)
    daily = (
        gen.group_by("plant_id", "plant_label", "inverter_id", "date_local")
        .agg(
            pl.len().alias("rows"),
            (
                pl.when(~pl.col("dq_negative_power")).then(pl.col("ac_power_kw")).otherwise(0).sum()
                * h
            ).alias("energy_ac_kwh"),
            (
                pl.when(~pl.col("dq_negative_power")).then(pl.col("dc_power_kw")).otherwise(0).sum()
                * h
            ).alias("energy_dc_kwh"),
            pl.col("daily_yield_kwh")
            .filter(~pl.col("dq_daily_yield_carryover"))
            .max()
            .alias("reported_daily_yield_kwh"),
            pl.col("ac_power_kw").max().alias("peak_ac_kw"),
            pl.col("dq_negative_power").sum().alias("negative_power_rows"),
        )
        .with_columns(
            (pl.col("rows") / _slots(cfg)).alias("completeness"),
            (pl.col("energy_ac_kwh") / pl.col("energy_dc_kwh")).alias("ac_dc_energy_ratio"),
        )
        .with_columns(
            (pl.col("completeness") >= cfg.complete_day_fraction).alias("is_complete_day"),
            (pl.col("reported_daily_yield_kwh") / pl.col("energy_ac_kwh")).alias(
                "reported_vs_integrated_ratio"
            ),
        )
    )
    peer = (
        daily.filter(pl.col("is_complete_day"))
        .group_by("plant_id", "date_local")
        .agg(
            pl.col("energy_ac_kwh").median().alias("peer_median_energy_kwh"),
            pl.len().alias("peer_count"),
        )
    )
    return (
        daily.join(peer, on=["plant_id", "date_local"], how="left")
        .with_columns(
            pl.when(pl.col("peer_median_energy_kwh") > 0)
            .then(pl.col("energy_ac_kwh") / pl.col("peer_median_energy_kwh"))
            .otherwise(None)
            .alias("peer_ratio")
        )
        .sort("plant_id", "inverter_id", "date_local")
    )


def daily_weather(wx: pl.DataFrame, cfg: QualityConfig) -> pl.DataFrame:
    h = _hours(cfg)
    valid = ~pl.col("dq_irradiance_negative") & ~pl.col("dq_temperature_out_of_bounds")
    return (
        wx.group_by("plant_id", "date_local")
        .agg(
            pl.len().alias("weather_rows"),
            (pl.col("irradiance_kw_m2").filter(valid).sum() * h).alias("irradiation_kwh_m2"),
            pl.col("ambient_temperature_c")
            .filter(valid)
            .mean()
            .alias("mean_ambient_temperature_c"),
            pl.col("module_temperature_c").filter(valid).max().alias("max_module_temperature_c"),
            pl.col("irradiance_kw_m2").filter(valid).max().alias("peak_irradiance_kw_m2"),
        )
        .with_columns((pl.col("weather_rows") / _slots(cfg)).alias("weather_completeness"))
    )


def daily_plant_generation(
    inv_daily: pl.DataFrame, wx_daily: pl.DataFrame, cfg: QualityConfig
) -> pl.DataFrame:
    plant = inv_daily.group_by("plant_id", "plant_label", "date_local").agg(
        pl.col("energy_ac_kwh").sum().alias("energy_ac_kwh"),
        pl.col("reported_daily_yield_kwh").sum().alias("reported_daily_yield_kwh"),
        pl.len().alias("inverters_reporting"),
        pl.col("is_complete_day").sum().alias("inverters_complete"),
        pl.col("rows").sum().alias("rows"),
    )
    inverters_total = inv_daily.group_by("plant_id").agg(
        pl.col("inverter_id").n_unique().alias("inverters_total")
    )
    return (
        plant.join(inverters_total, on="plant_id", how="left")
        .join(wx_daily, on=["plant_id", "date_local"], how="left")
        .with_columns(
            (pl.col("rows") / (pl.col("inverters_total") * _slots(cfg))).alias("completeness"),
            pl.when(pl.col("irradiation_kwh_m2") > 0)
            .then(pl.col("energy_ac_kwh") / pl.col("irradiation_kwh_m2"))
            .otherwise(None)
            .alias("specific_yield_proxy_kwh_per_kwh_m2"),
        )
        .with_columns(
            (
                (pl.col("completeness") >= cfg.complete_day_fraction)
                & (pl.col("weather_completeness") >= cfg.complete_day_fraction)
            )
            .fill_null(False)
            .alias("is_complete_day")
        )
        .sort("plant_id", "date_local")
    )


def plant_interval_features(joined: pl.DataFrame) -> pl.DataFrame:
    """Plant-level 15-min table: total AC vs weather (for correlation/anomaly analysis)."""
    return (
        joined.group_by("plant_id", "plant_label", "ts_local", "ts_utc")
        .agg(
            pl.col("ac_power_kw").filter(~pl.col("dq_negative_power")).sum().alias("plant_ac_kw"),
            pl.len().alias("inverters_reporting"),
            pl.col("irradiance_kw_m2").first(),
            pl.col("ambient_temperature_c").first(),
            pl.col("module_temperature_c").first(),
            pl.col("weather_available").first(),
        )
        .with_columns(
            pl.col("ts_local").dt.hour().cast(pl.Int32).alias("hour_local"),
            pl.col("ts_local").dt.date().alias("date_local"),
        )
        .sort("plant_id", "ts_local")
    )


def weather_generation_correlation(plant_15: pl.DataFrame, cfg: QualityConfig) -> pl.DataFrame:
    day = pl.col("irradiance_kw_m2") > cfg.daylight_irradiance_kw_m2
    return (
        plant_15.filter(pl.col("weather_available") & day)
        .group_by("plant_id", "plant_label")
        .agg(
            pl.len().alias("daylight_intervals"),
            pl.corr("plant_ac_kw", "irradiance_kw_m2").alias("pearson_ac_vs_irradiance"),
            pl.corr("plant_ac_kw", "module_temperature_c").alias("pearson_ac_vs_module_temp"),
            pl.corr("plant_ac_kw", "ambient_temperature_c").alias("pearson_ac_vs_ambient_temp"),
        )
        .sort("plant_id")
    )


def inverter_anomaly_features(joined: pl.DataFrame, cfg: QualityConfig) -> pl.DataFrame:
    """Daylight 15-min inverter rows with a same-timestamp peer baseline."""
    daylight = joined.filter(
        pl.col("weather_available") & (pl.col("irradiance_kw_m2") > cfg.daylight_irradiance_kw_m2)
    )
    return (
        daylight.with_columns(
            pl.col("ac_power_kw").median().over("plant_id", "ts_local").alias("peer_median_ac_kw"),
            pl.len().over("plant_id", "ts_local").alias("peer_count"),
        )
        .with_columns(
            pl.when(pl.col("peer_median_ac_kw") > 0)
            .then(pl.col("ac_power_kw") / pl.col("peer_median_ac_kw"))
            .otherwise(None)
            .alias("ratio_to_peer_median"),
            pl.when(pl.col("irradiance_kw_m2") > 0)
            .then(pl.col("ac_power_kw") / pl.col("irradiance_kw_m2"))
            .otherwise(None)
            .alias("ac_per_irradiance"),
        )
        .select(
            "plant_id",
            "plant_label",
            "inverter_id",
            "ts_local",
            "ts_utc",
            "date_local",
            "ac_power_kw",
            "dc_power_kw",
            "irradiance_kw_m2",
            "module_temperature_c",
            "peer_median_ac_kw",
            "peer_count",
            "ratio_to_peer_median",
            "ac_per_irradiance",
            "dq_negative_power",
            "dq_ac_exceeds_dc",
            "source_file",
            "source_line",
        )
        .sort("plant_id", "inverter_id", "ts_local")
    )


def forecasting_features(
    plant_daily: pl.DataFrame, train_frac: float = 0.6, val_frac: float = 0.2
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Day-ahead target table without leakage.

    Row = (plant, target_date D). Prediction is made at the end of D-1 (local), so features use
    only information up to D-1. TOTAL_YIELD and same-day observed weather are excluded.
    Split is chronological on dates shared by all plants.
    """
    p = plant_daily.sort("plant_id", "date_local")
    lagged = (
        p.with_columns(
            pl.col("energy_ac_kwh").shift(1).over("plant_id").alias("lag1_energy_kwh"),
            pl.col("energy_ac_kwh").shift(2).over("plant_id").alias("lag2_energy_kwh"),
            pl.col("energy_ac_kwh")
            .shift(1)
            .rolling_mean(3)
            .over("plant_id")
            .alias("rolling3_mean_energy_kwh"),
            pl.col("irradiation_kwh_m2").shift(1).over("plant_id").alias("lag1_irradiation_kwh_m2"),
            pl.col("completeness").shift(1).over("plant_id").alias("lag1_completeness"),
            pl.col("is_complete_day").shift(1).over("plant_id").alias("lag1_complete"),
            pl.col("date_local").shift(1).over("plant_id").alias("_prev_date"),
            pl.col("date_local").dt.ordinal_day().cast(pl.Int32).alias("day_of_year"),
        )
        .with_columns(
            ((pl.col("date_local") - pl.col("_prev_date")).dt.total_days() == 1)
            .fill_null(False)
            .alias("lags_contiguous"),
            pl.col("date_local").alias("target_date"),
            pl.col("energy_ac_kwh").alias("target_energy_kwh"),
            pl.col("is_complete_day").alias("target_reliable"),
        )
        .filter(pl.col("lag2_energy_kwh").is_not_null())
        .drop("_prev_date")
    )
    dates = sorted(lagged["target_date"].unique().to_list())
    n = len(dates)
    n_train = max(1, int(n * train_frac))
    n_val = max(1, int(n * val_frac))
    train_end, val_end = dates[n_train - 1], dates[min(n_train + n_val, n) - 1]
    out = lagged.with_columns(
        pl.when(pl.col("target_date") <= train_end)
        .then(pl.lit("train"))
        .when(pl.col("target_date") <= val_end)
        .then(pl.lit("validation"))
        .otherwise(pl.lit("test"))
        .alias("split")
    ).select(
        "plant_id",
        "plant_label",
        "target_date",
        "split",
        "target_energy_kwh",
        "target_reliable",
        "lag1_energy_kwh",
        "lag2_energy_kwh",
        "rolling3_mean_energy_kwh",
        "lag1_irradiation_kwh_m2",
        "lag1_completeness",
        "lag1_complete",
        "lags_contiguous",
        "day_of_year",
    )
    spec = {
        "target": "plant AC energy (kWh) on target_date, summed from 15-min AC power",
        "prediction_time": "end of target_date - 1 day (local clock)",
        "horizon": "1 day ahead",
        "features": [c for c in out.columns if c.startswith(("lag", "rolling", "day_of_year"))],
        "excluded": [
            "TOTAL_YIELD (encodes cumulative target; unreliable in plant 2)",
            "same-day observed irradiance/temperature (would need a weather FORECAST at "
            "prediction time)",
            "DAILY_YIELD of target_date (is the target)",
        ],
        "split": {
            "method": "chronological by target_date, shared across plants",
            "train_end": str(train_end),
            "validation_end": str(val_end),
            "test_start": str(dates[min(n_train + n_val, n - 1)]) if n > n_train + n_val else None,
            "dates": n,
        },
    }
    return out.sort("plant_id", "target_date"), spec
