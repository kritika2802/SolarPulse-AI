"""Bronze -> silver: typing, lineage, data quality flags and quarantine.

Principles
----------
* **Flag, don't delete.** Suspicious-but-processable rows stay in silver with ``dq_*`` flags.
* **Quarantine only what cannot be processed safely** (unparseable timestamp/number, missing
  keys, exact duplicates, conflicting business-key duplicates), with a reason and the original
  text values.
* **Row conservation:** ``rows_in == silver_rows + quarantined_rows`` is asserted.
* **Lineage:** every row keeps ``source_file``, ``source_line`` (CSV line number) and
  ``ingestion_run_id``.
* **Explicit time:** ``ts_local`` is the naive source clock; ``ts_utc`` applies the catalog's
  (assumed) UTC offset.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import polars as pl

from solarpulse.domain.exceptions import IntegrityError
from solarpulse.processing.quality_checks import CheckKind, CheckResult, evaluate
from solarpulse.processing.quality_config import QualityConfig
from solarpulse.processing.scale_detection import detect_dc_scale
from solarpulse.processing.timestamps import detect_format

GEN_NUMERIC = {
    "DC_POWER": "dc_power_raw",
    "AC_POWER": "ac_power_kw",
    "DAILY_YIELD": "daily_yield_kwh",
    "TOTAL_YIELD": "total_yield_kwh",
}
WX_NUMERIC = {
    "AMBIENT_TEMPERATURE": "ambient_temperature_c",
    "MODULE_TEMPERATURE": "module_temperature_c",
    "IRRADIATION": "irradiance_kw_m2",
}


@dataclass
class SilverResult:
    table: str
    data: pl.DataFrame
    quarantine: pl.DataFrame
    checks: list[CheckResult] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)


def _read_raw(path: Path, ingestion_run_id: str) -> pl.DataFrame:
    raw = pl.read_csv(path, infer_schema=False)
    return raw.with_row_index("source_line", offset=2).with_columns(  # line 1 is the header
        pl.lit(path.name).alias("source_file"),
        pl.lit(ingestion_run_id).alias("ingestion_run_id"),
    )


def _type_common(raw: pl.DataFrame, numeric: dict[str, str], utc_offset_h: float) -> pl.DataFrame:
    det = detect_format(raw["DATE_TIME"])
    fmt = det.chosen_format or "%Y-%m-%d %H:%M:%S"
    offset = timedelta(hours=utc_offset_h)
    return raw.with_columns(
        pl.col("DATE_TIME").str.strip_chars().str.to_datetime(fmt, strict=False).alias("ts_local"),
        pl.col("PLANT_ID").str.strip_chars().cast(pl.Int64, strict=False).alias("plant_id"),
        pl.col("SOURCE_KEY").str.strip_chars().alias("source_key"),
        *[
            pl.col(src).str.strip_chars().cast(pl.Float64, strict=False).alias(dst)
            for src, dst in numeric.items()
        ],
    ).with_columns(
        (pl.col("ts_local") - offset).dt.replace_time_zone("UTC").alias("ts_utc"),
        pl.lit(fmt).alias("source_timestamp_format"),
    )


def _quarantine_split(
    typed: pl.DataFrame, raw_cols: list[str], numeric_cols: list[str], key: list[str]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    reason = (
        pl.when(pl.col("ts_local").is_null())
        .then(pl.lit("unparseable_timestamp"))
        .when(pl.col("plant_id").is_null())
        .then(pl.lit("invalid_plant_id"))
        .when(pl.col("source_key").is_null() | (pl.col("source_key") == ""))
        .then(pl.lit("missing_source_key"))
        .when(pl.any_horizontal([pl.col(c).is_null() for c in numeric_cols]))
        .then(pl.lit("unparseable_numeric"))
        .when(~pl.struct(raw_cols).is_first_distinct())
        .then(pl.lit("exact_duplicate"))
        .otherwise(pl.lit(None, dtype=pl.String))
    )
    typed = typed.with_columns(reason.alias("quarantine_reason"))
    ok = typed.filter(pl.col("quarantine_reason").is_null())
    # Same business key, different values: we cannot know which is right -> quarantine all.
    conflict = ok.filter(pl.struct(key).is_duplicated())
    ok = ok.filter(~pl.struct(key).is_duplicated())
    bad = pl.concat(
        [
            typed.filter(pl.col("quarantine_reason").is_not_null()),
            conflict.with_columns(pl.lit("conflicting_business_key").alias("quarantine_reason")),
        ],
        how="vertical",
    )
    quarantine = bad.select(
        "source_file", "source_line", "ingestion_run_id", "quarantine_reason", *raw_cols
    ).sort("source_line")
    return ok.drop("quarantine_reason"), quarantine


def build_generation_silver(
    path: Path,
    ingestion_run_id: str,
    plant_label: str | None,
    utc_offset_h: float,
    cfg: QualityConfig,
) -> SilverResult:
    table = "generation"
    raw = _read_raw(path, ingestion_run_id)
    raw_cols = [
        c for c in raw.columns if c not in ("source_line", "source_file", "ingestion_run_id")
    ]
    typed = _type_common(raw, GEN_NUMERIC, utc_offset_h)
    data, quarantine = _quarantine_split(
        typed, raw_cols, list(GEN_NUMERIC.values()), ["plant_id", "source_key", "ts_local"]
    )
    if data.height + quarantine.height != raw.height:
        raise IntegrityError(f"{path.name}: row conservation violated")

    # DC scale correction (data-driven, per plant; raw value retained).
    decisions = detect_dc_scale(data, cfg.dc_ac_ratio_plausible_max, cfg.scale_fit_tolerance)
    factors = pl.DataFrame(
        {"plant_id": [d.plant_id for d in decisions], "_dc_factor": [d.factor for d in decisions]},
        schema={"plant_id": pl.Int64, "_dc_factor": pl.Float64},
    )
    h = cfg.interval_minutes / 60
    data = (
        data.join(factors, on="plant_id", how="left")
        .with_columns(
            (pl.col("dc_power_raw") / pl.col("_dc_factor")).alias("dc_power_kw"),
            (pl.col("_dc_factor") != 1.0).alias("dq_dc_scale_corrected"),
            pl.col("ts_local").dt.date().alias("date_local"),
        )
        .drop("_dc_factor")
        .sort("plant_id", "source_key", "ts_local")
    )

    # Daily-yield semantics: DAILY_YIELD should equal AC energy accumulated since midnight.
    data = (
        data.with_columns(
            (pl.col("ac_power_kw").clip(lower_bound=0) * h)
            .cum_sum()
            .over("plant_id", "source_key", "date_local")
            .alias("_ac_energy_so_far"),
            pl.col("daily_yield_kwh")
            .diff()
            .over("plant_id", "source_key", "date_local")
            .alias("_dy_diff"),
            pl.col("total_yield_kwh").diff().over("plant_id", "source_key").alias("_ty_diff"),
        )
        .with_columns(
            ((pl.col("ac_power_kw") < 0) | (pl.col("dc_power_kw") < 0)).alias("dq_negative_power"),
            (
                (pl.col("dc_power_kw") > 0)
                & (
                    pl.col("ac_power_kw")
                    > pl.col("dc_power_kw") * (1 + cfg.ac_exceeds_dc_tolerance)
                )
            ).alias("dq_ac_exceeds_dc"),
            ((pl.col("daily_yield_kwh") > 0) & (pl.col("_ac_energy_so_far") == 0)).alias(
                "dq_daily_yield_carryover"
            ),
        )
        .with_columns(
            (
                (pl.col("_dy_diff") < 0)
                & ~pl.col("dq_daily_yield_carryover")
                & ~pl.col("dq_daily_yield_carryover")
                .shift(1)
                .over("plant_id", "source_key", "date_local")
                .fill_null(False)
            )
            .fill_null(False)
            .alias("dq_daily_yield_decrease"),
        )
    )
    # TOTAL_YIELD reliability is an inverter-level property.
    unreliable = data.group_by("plant_id", "source_key").agg(
        ((pl.col("_ty_diff") < 0).any() | (pl.col("total_yield_kwh") <= 0).any()).alias(
            "dq_total_yield_unreliable"
        )
    )
    data = data.join(unreliable, on=["plant_id", "source_key"], how="left").drop(
        "_ac_energy_so_far", "_dy_diff", "_ty_diff"
    )
    data = (
        data.with_columns(
            pl.lit(plant_label).alias("plant_label"),
            pl.col("source_key").alias("inverter_id"),
        )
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
            "ingestion_run_id",
            "source_timestamp_format",
        )
        .sort("plant_id", "inverter_id", "ts_local")
    )

    n = data.height
    tname = f"{table}:{path.name}"
    checks = [
        evaluate(
            cfg,
            "quarantined_rows",
            tname,
            CheckKind.STRUCTURAL,
            "rows that could not be processed safely",
            quarantine.height,
            raw.height,
            {"by_reason": dict(quarantine.group_by("quarantine_reason").len().iter_rows())},
        ),
        evaluate(
            cfg,
            "negative_power",
            tname,
            CheckKind.HEURISTIC,
            "negative AC or DC power (kept, excluded from energy totals)",
            int(data["dq_negative_power"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "ac_exceeds_dc",
            tname,
            CheckKind.PHYSICAL,
            f"AC > DC x (1+{cfg.ac_exceeds_dc_tolerance}) after scale correction",
            int(data["dq_ac_exceeds_dc"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "dc_scale_corrected",
            tname,
            CheckKind.STRUCTURAL,
            "DC power rescaled by a detected power-of-ten factor",
            int(data["dq_dc_scale_corrected"].sum()),
            n,
            {"decisions": [d.to_dict() for d in decisions]},
        ),
        evaluate(
            cfg,
            "daily_yield_carryover",
            tname,
            CheckKind.HEURISTIC,
            "DAILY_YIELD > 0 before any AC energy that day (late counter reset)",
            int(data["dq_daily_yield_carryover"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "daily_yield_decrease",
            tname,
            CheckKind.HEURISTIC,
            "DAILY_YIELD decreases within a day (excluding resets)",
            int(data["dq_daily_yield_decrease"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "total_yield_unreliable",
            tname,
            CheckKind.HEURISTIC,
            "rows from inverters whose TOTAL_YIELD has zeros or decreases",
            int(data["dq_total_yield_unreliable"].sum()),
            n,
            {"inverters": int(unreliable["dq_total_yield_unreliable"].sum())},
        ),
        _missing_intervals_check(cfg, data, tname, ["plant_id", "inverter_id"]),
    ]
    return SilverResult(
        table, data, quarantine, checks, {"dc_scale": [d.to_dict() for d in decisions]}
    )


def build_weather_silver(
    path: Path,
    ingestion_run_id: str,
    plant_label: str | None,
    utc_offset_h: float,
    cfg: QualityConfig,
) -> SilverResult:
    table = "weather"
    raw = _read_raw(path, ingestion_run_id)
    raw_cols = [
        c for c in raw.columns if c not in ("source_line", "source_file", "ingestion_run_id")
    ]
    typed = _type_common(raw, WX_NUMERIC, utc_offset_h)
    data, quarantine = _quarantine_split(
        typed, raw_cols, list(WX_NUMERIC.values()), ["plant_id", "ts_local"]
    )
    if data.height + quarantine.height != raw.height:
        raise IntegrityError(f"{path.name}: row conservation violated")
    a_lo, a_hi = cfg.ambient_temp_bounds_c
    m_lo, m_hi = cfg.module_temp_bounds_c
    data = (
        data.with_columns(
            pl.lit(plant_label).alias("plant_label"),
            pl.col("source_key").alias("sensor_id"),
            pl.col("ts_local").dt.date().alias("date_local"),
            (pl.col("irradiance_kw_m2") < 0).alias("dq_irradiance_negative"),
            (pl.col("irradiance_kw_m2") > cfg.irradiance_max_kw_m2).alias(
                "dq_irradiance_above_bound"
            ),
            (
                ~pl.col("ambient_temperature_c").is_between(a_lo, a_hi)
                | ~pl.col("module_temperature_c").is_between(m_lo, m_hi)
            ).alias("dq_temperature_out_of_bounds"),
        )
        .select(
            "plant_id",
            "plant_label",
            "sensor_id",
            "ts_local",
            "ts_utc",
            "date_local",
            "ambient_temperature_c",
            "module_temperature_c",
            "irradiance_kw_m2",
            "dq_irradiance_negative",
            "dq_irradiance_above_bound",
            "dq_temperature_out_of_bounds",
            "source_file",
            "source_line",
            "ingestion_run_id",
            "source_timestamp_format",
        )
        .sort("plant_id", "ts_local")
    )
    n = data.height
    tname = f"{table}:{path.name}"
    checks = [
        evaluate(
            cfg,
            "quarantined_rows",
            tname,
            CheckKind.STRUCTURAL,
            "rows that could not be processed safely",
            quarantine.height,
            raw.height,
            {"by_reason": dict(quarantine.group_by("quarantine_reason").len().iter_rows())},
        ),
        evaluate(
            cfg,
            "irradiance_negative",
            tname,
            CheckKind.PHYSICAL,
            "irradiance below zero",
            int(data["dq_irradiance_negative"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "irradiance_above_bound",
            tname,
            CheckKind.HEURISTIC,
            f"irradiance above {cfg.irradiance_max_kw_m2} kW/m2 (possible, e.g. cloud edge)",
            int(data["dq_irradiance_above_bound"].sum()),
            n,
        ),
        evaluate(
            cfg,
            "temperature_out_of_bounds",
            tname,
            CheckKind.PHYSICAL,
            f"ambient outside {cfg.ambient_temp_bounds_c} or module outside "
            f"{cfg.module_temp_bounds_c} degC",
            int(data["dq_temperature_out_of_bounds"].sum()),
            n,
        ),
        _missing_intervals_check(cfg, data, tname, ["plant_id", "sensor_id"]),
    ]
    return SilverResult(table, data, quarantine, checks)


def _missing_intervals_check(
    cfg: QualityConfig, data: pl.DataFrame, table: str, series: list[str]
) -> CheckResult:
    """Expected slots per series = full days in the observed range x slots per day."""
    if data.height == 0:
        return evaluate(
            cfg, "missing_intervals", table, CheckKind.STRUCTURAL, "missing 15-min intervals", 0, 0
        )
    slots_per_day = 24 * 60 // cfg.interval_minutes
    days = data["date_local"].n_unique()
    per_series = data.group_by(series).agg(pl.col("ts_local").n_unique().alias("n"))
    expected = per_series.height * days * slots_per_day
    present = int(per_series["n"].sum())
    return evaluate(
        cfg,
        "missing_intervals",
        table,
        CheckKind.STRUCTURAL,
        f"missing {cfg.interval_minutes}-min intervals across {per_series.height} series x "
        f"{days} days",
        expected - present,
        expected,
        {"series": per_series.height, "days": days, "expected": expected, "present": present},
    )


def join_generation_weather(
    gen: pl.DataFrame, wx: pl.DataFrame, cfg: QualityConfig
) -> tuple[pl.DataFrame, CheckResult]:
    """Many-to-one join on (plant_id, ts_local). Weather is plant-level (verified by profile).

    The join must never multiply generation rows: polars' ``validate="m:1"`` raises if the
    weather side is not unique on the key, and we additionally assert row counts.
    """
    right = wx.select(
        "plant_id",
        "ts_local",
        "irradiance_kw_m2",
        "ambient_temperature_c",
        "module_temperature_c",
        "dq_irradiance_negative",
        "dq_temperature_out_of_bounds",
    )
    try:
        joined = gen.join(right, on=["plant_id", "ts_local"], how="left", validate="m:1")
    except pl.exceptions.ComputeError as exc:
        raise IntegrityError(
            "weather is not unique per (plant_id, ts_local); join refused"
        ) from exc
    if joined.height != gen.height:
        raise IntegrityError(f"join changed row count {gen.height} -> {joined.height}")
    joined = joined.with_columns(
        pl.col("irradiance_kw_m2").is_not_null().alias("weather_available")
    )
    missing = int((~joined["weather_available"]).sum())
    check = evaluate(
        cfg,
        "generation_without_weather",
        "telemetry_joined",
        CheckKind.STRUCTURAL,
        "generation rows with no plant weather reading at the same timestamp",
        missing,
        joined.height,
        {"rows_in": gen.height, "rows_out": joined.height},
    )
    return joined, check
