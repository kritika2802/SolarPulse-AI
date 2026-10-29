"""Irradiance-based expected plant power (an explainable physical baseline).

Model (per plant, 15-min intervals)::

    P_expected = a * G + b * G * (T_module - 25)

* ``G`` = plant irradiance sensor (kW/m2, interpreted unit), ``T_module`` in degC.
* ``a`` ~ effective array size x efficiency; ``b/a`` ~ temperature coefficient (expect < 0).
* Fitted by ordinary least squares (no intercept) on a fixed **calibration window** (first
  ``calibration_days`` of data), daylight intervals only, and only intervals where every
  inverter reported, so missing telemetry cannot bias the fit.
* When some inverters are missing at an interval, expected power is scaled by
  ``inverters_reporting / inverters_total`` so actual and expected cover the same equipment.

This is a *model estimate*, not an observation. It inherits any irradiance sensor error.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any

import polars as pl

from solarpulse.domain.exceptions import InferenceError

DAYLIGHT_KW_M2 = 0.1


@dataclass(frozen=True)
class ExpectedPowerModel:
    plant_id: int
    a_kw_per_kw_m2: float
    b_kw_per_kw_m2_per_c: float
    temperature_coefficient_per_c: float
    inverters_total: int
    calibration_start: date
    calibration_end: date
    n_intervals: int
    r2: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def expr(self) -> pl.Expr:
        g = pl.col("irradiance_kw_m2").clip(lower_bound=0)
        t = pl.col("module_temperature_c") - 25
        scale = pl.col("inverters_reporting") / self.inverters_total
        return ((self.a_kw_per_kw_m2 * g + self.b_kw_per_kw_m2_per_c * g * t) * scale).clip(
            lower_bound=0
        )


def fit_expected_model(
    intervals: pl.DataFrame, plant_id: int, calibration_days: int = 14
) -> ExpectedPowerModel:
    """``intervals`` = gold.plant_interval_features rows (any date range incl. calibration)."""
    p = intervals.filter(pl.col("plant_id") == plant_id)
    if p.height == 0:
        raise InferenceError(f"no interval data for plant {plant_id}")
    total = int(p["inverters_reporting"].max())  # type: ignore[arg-type]
    start = p["date_local"].min()
    if not isinstance(start, date):
        raise InferenceError(f"no calibration dates for plant {plant_id}")
    end = start + timedelta(days=calibration_days - 1)
    cal = p.filter(
        pl.col("date_local").is_between(start, end)
        & pl.col("weather_available")
        & (pl.col("irradiance_kw_m2") > DAYLIGHT_KW_M2)
        & (pl.col("inverters_reporting") == total)
    ).select(
        pl.col("irradiance_kw_m2").alias("x1"),
        (pl.col("irradiance_kw_m2") * (pl.col("module_temperature_c") - 25)).alias("x2"),
        pl.col("plant_ac_kw").alias("y"),
    )
    if cal.height < 50:
        raise InferenceError(f"only {cal.height} calibration intervals for plant {plant_id}")
    s = cal.select(
        (pl.col("x1") ** 2).sum().alias("s11"),
        (pl.col("x1") * pl.col("x2")).sum().alias("s12"),
        (pl.col("x2") ** 2).sum().alias("s22"),
        (pl.col("x1") * pl.col("y")).sum().alias("r1"),
        (pl.col("x2") * pl.col("y")).sum().alias("r2"),
    ).row(0, named=True)
    det = s["s11"] * s["s22"] - s["s12"] ** 2
    if abs(det) < 1e-12:
        raise InferenceError("degenerate calibration data")
    a = (s["r1"] * s["s22"] - s["r2"] * s["s12"]) / det
    b = (s["s11"] * s["r2"] - s["s12"] * s["r1"]) / det
    pred = cal["x1"] * a + cal["x2"] * b
    resid = cal["y"] - pred
    ss_res = float((resid**2).sum())
    ss_tot = float(((cal["y"] - cal["y"].mean()) ** 2).sum())
    return ExpectedPowerModel(
        plant_id=plant_id,
        a_kw_per_kw_m2=a,
        b_kw_per_kw_m2_per_c=b,
        temperature_coefficient_per_c=b / a if a else float("nan"),
        inverters_total=total,
        calibration_start=start,
        calibration_end=end,
        n_intervals=cal.height,
        r2=1 - ss_res / ss_tot if ss_tot else float("nan"),
    )


def daily_expected(
    intervals: pl.DataFrame, model: ExpectedPowerModel, interval_hours: float = 0.25
) -> pl.DataFrame:
    """Daily actual vs expected energy over intervals with weather (same equipment basis)."""
    return (
        intervals.filter((pl.col("plant_id") == model.plant_id) & pl.col("weather_available"))
        .with_columns(model.expr().alias("expected_kw"))
        .group_by("plant_id", "date_local")
        .agg(
            (pl.col("plant_ac_kw").sum() * interval_hours).alias("actual_model_basis_kwh"),
            (pl.col("expected_kw").sum() * interval_hours).alias("expected_kwh"),
        )
        .sort("date_local")
    )
