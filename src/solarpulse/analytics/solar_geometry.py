"""Solar geometry helpers and data-driven longitude inference.

Why this works
--------------
The sun is highest at *solar noon*. On the clock, solar noon happens at::

    noon_clock_min = 720 - 4 * longitude_deg - EoT_min + 60 * utc_offset_h

(4 minutes per degree of longitude; EoT = equation of time, the ±16 min wobble from Earth's
orbital eccentricity and axial tilt.) If we can observe *when* irradiance is centred each
day, and we know which clock the timestamps use, we can solve for longitude::

    longitude_deg = (720 - EoT_min + 60 * utc_offset_h - noon_clock_min) / 4

Latitude is NOT recoverable this way: it affects day length and peak height, which are
confounded with sensor tilt, clouds and the short 34-day window.

All results are labelled ``inferred`` and carry an explicit uncertainty budget.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

import polars as pl

from solarpulse.domain.exceptions import InferenceError

INDIA_LONGITUDE_RANGE = (68.1, 97.4)  # mainland extent, used only as a plausibility check


def _gamma(day_of_year: int, hour: float = 12.0) -> float:
    return 2 * math.pi / 365 * (day_of_year - 1 + (hour - 12) / 24)


def equation_of_time_minutes(day_of_year: int, hour: float = 12.0) -> float:
    """NOAA (Spencer 1971) approximation; accurate to well under a minute."""
    g = _gamma(day_of_year, hour)
    return 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )


def declination_rad(day_of_year: int, hour: float = 12.0) -> float:
    g = _gamma(day_of_year, hour)
    return (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g)
        + 0.00148 * math.sin(3 * g)
    )


def cos_zenith(ts_local: datetime, lat_deg: float, lon_deg: float, utc_offset_h: float) -> float:
    doy = ts_local.timetuple().tm_yday
    clock_min = ts_local.hour * 60 + ts_local.minute + ts_local.second / 60
    solar_min = clock_min - 60 * utc_offset_h + 4 * lon_deg + equation_of_time_minutes(doy)
    hour_angle = math.radians(solar_min / 4 - 180)
    lat = math.radians(lat_deg)
    dec = declination_rad(doy)
    return math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(hour_angle)


def longitude_from_noon(noon_clock_min: float, day_of_year: int, utc_offset_h: float) -> float:
    eot = equation_of_time_minutes(day_of_year)
    return (720 - eot + 60 * utc_offset_h - noon_clock_min) / 4


@dataclass
class DailyNoon:
    day: date
    samples: int
    centroid_noon_min: float | None
    threshold_midpoint_min: float | None
    longitude_deg: float | None
    used: bool
    reason: str


@dataclass
class LongitudeInference:
    label: str
    longitude_deg: float
    statistical_uncertainty_deg: float
    systematic_uncertainty_deg: float
    conservative_bound_deg: float
    cross_check_longitude_deg: float | None
    n_days_used: int
    n_days_total: int
    within_india_range: bool
    method: str
    assumptions: list[str]
    limitations: list[str]
    latitude: str = "not inferred (not identifiable from this data)"
    daily: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _median_se(values: list[float]) -> float:
    """Robust standard error of the median: 1.253 * 1.4826 * MAD / sqrt(n)."""
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    return 1.253 * 1.4826 * mad / math.sqrt(len(values))


def infer_longitude(
    df: pl.DataFrame,
    *,
    ts_col: str = "ts_local",
    value_col: str = "irradiance",
    utc_offset_h: float = 5.5,
    sampling_minutes: int = 15,
    label_offset_minutes: float = 0.0,
    min_daylight_samples: int = 16,
    threshold_fraction: float = 0.05,
    cloudy_day_fraction: float = 0.5,
) -> LongitudeInference:
    """Infer longitude from a single plant's irradiance series in local clock time.

    ``label_offset_minutes`` shifts timestamps to the centre of each measurement interval if
    the labelling convention is known (e.g. -7.5 for end-labelled 15-min means). When it is
    unknown we keep 0 and carry ±sampling/2 as a systematic uncertainty instead.
    """
    data = (
        df.select(pl.col(ts_col).alias("ts"), pl.col(value_col).cast(pl.Float64).alias("g"))
        .drop_nulls()
        .unique(subset="ts", keep="first")
        .sort("ts")
        .with_columns(
            pl.col("ts").dt.date().alias("day"),
            # Cast BEFORE arithmetic: dt.hour() is Int8 in Polars, so hour * 60 would overflow.
            (
                pl.col("ts").dt.hour().cast(pl.Float64) * 60
                + pl.col("ts").dt.minute().cast(pl.Float64)
                + label_offset_minutes
            ).alias("m"),
        )
    )
    if data.height == 0:
        raise InferenceError("no irradiance samples available")

    daily_max = data.group_by("day").agg(pl.col("g").max().alias("gmax"))
    reference = float(daily_max["gmax"].quantile(0.9))  # type: ignore[arg-type]
    if reference <= 0:
        raise InferenceError("irradiance is never positive; cannot locate solar noon")

    results: list[DailyNoon] = []
    for (day,), part in data.group_by(["day"], maintain_order=True):
        gmax = float(part["g"].max())  # type: ignore[arg-type]
        thr = threshold_fraction * gmax
        lit = part.filter(pl.col("g") > thr)
        if gmax < cloudy_day_fraction * reference:
            results.append(DailyNoon(day, part.height, None, None, None, False, "overcast/low day"))
            continue
        if lit.height < min_daylight_samples:
            results.append(DailyNoon(day, part.height, None, None, None, False, "too few samples"))
            continue
        first, last = float(lit["m"].min()), float(lit["m"].max())  # type: ignore[arg-type]
        expected = round((last - first) / sampling_minutes) + 1
        window = part.filter((pl.col("m") >= first) & (pl.col("m") <= last))
        if window.height < expected:
            results.append(
                DailyNoon(
                    day,
                    part.height,
                    None,
                    None,
                    None,
                    False,
                    f"gap in daylight ({window.height}/{expected} samples)",
                )
            )
            continue
        w = window["g"].clip(lower_bound=0)
        centroid = float((window["m"] * w).sum()) / float(w.sum())
        midpoint = (first + last) / 2
        doy = day.timetuple().tm_yday
        lon = longitude_from_noon(centroid, doy, utc_offset_h)
        results.append(DailyNoon(day, part.height, centroid, midpoint, lon, True, "ok"))

    used = [r for r in results if r.used and r.longitude_deg is not None]
    if len(used) < 3:
        raise InferenceError(f"only {len(used)} usable days; need at least 3")

    lons = [r.longitude_deg for r in used if r.longitude_deg is not None]
    estimate = statistics.median(lons)
    stat = _median_se(lons)
    mid_lons = [
        longitude_from_noon(r.threshold_midpoint_min, r.day.timetuple().tm_yday, utc_offset_h)
        for r in used
        if r.threshold_midpoint_min is not None
    ]
    cross = statistics.median(mid_lons) if mid_lons else None
    systematic = 0.0 if label_offset_minutes else (sampling_minutes / 2) / 4
    lo, hi = INDIA_LONGITUDE_RANGE
    return LongitudeInference(
        label="inferred",
        longitude_deg=round(estimate, 3),
        statistical_uncertainty_deg=round(stat, 3),
        systematic_uncertainty_deg=round(systematic, 3),
        conservative_bound_deg=round(2 * stat + systematic, 3),
        cross_check_longitude_deg=round(cross, 3) if cross is not None else None,
        n_days_used=len(used),
        n_days_total=len(results),
        within_india_range=lo <= estimate <= hi,
        method="median over days of irradiance-weighted daily time centroid (solar noon), "
        "corrected by NOAA equation of time",
        assumptions=[
            f"timestamps are local clock time at UTC{utc_offset_h:+g}h "
            "(India uses a single zone, IST = UTC+5:30, no DST)",
            "irradiance sensor responds symmetrically about solar noon "
            "(horizontal or south-facing plane)",
            f"timestamp marks the interval centre (offset applied: {label_offset_minutes} min)",
            "logger clock was not drifting or offset",
        ],
        limitations=[
            "a non-south-facing tilted sensor or one-sided shading biases the centroid",
            f"unknown interval labelling adds up to ±{systematic:.3f}° systematic error",
            "clouds bias individual days; mitigated by excluding low days and using the median",
            "latitude cannot be inferred reliably from 34 days of data",
        ],
        daily=[asdict(r) for r in results],
    )
