"""Explainable statistical anomaly detection.

Detectors (all deterministic; no ML):

1. ``inverter_daily_underperformance`` — per plant-day, robust z-score of each complete
   inverter's energy against its complete peers: z = (E - median) / (1.4826 * MAD).
2. ``inverter_outage`` / ``inverter_production_drop`` — daylight 15-min intervals where an
   inverter delivers < ``drop_ratio`` of the same-timestamp peer median while peers produce;
   consecutive intervals are merged into events of at least ``min_intervals``.
3. ``plant_below_expected`` / ``plant_above_expected`` — robust z-score of the daily
   actual/expected ratio (irradiance model) against all complete days in the dataset.

Findings describe *possible* causes only; the data cannot prove a cause.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import polars as pl

from solarpulse.analytics.assets import resolve_asset
from solarpulse.analytics.production import plant_daily_expected
from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.models import (
    Anomaly,
    AnomalyReport,
    AnomalyRequest,
    AssetType,
    Sensitivity,
    Severity,
)

MAX_ANOMALIES = 100
MIN_PEERS = 5


@dataclass(frozen=True)
class SensitivityParams:
    z_threshold: float
    drop_ratio: float
    min_intervals: int


PARAMS = {
    Sensitivity.LOW: SensitivityParams(z_threshold=5.0, drop_ratio=0.3, min_intervals=4),
    Sensitivity.MEDIUM: SensitivityParams(z_threshold=3.5, drop_ratio=0.5, min_intervals=2),
    Sensitivity.HIGH: SensitivityParams(z_threshold=2.5, drop_ratio=0.7, min_intervals=1),
}

CAUSES_UNDER = [
    "soiling or shading affecting this inverter's strings",
    "string/DC-side fault (e.g. blown fuse, disconnected string)",
    "inverter derating (thermal or fault-related)",
    "metering or communication error",
]
CAUSES_OUTAGE = [
    "inverter trip or fault",
    "planned maintenance or isolation",
    "communication loss reported as zero power",
    "local grid/curtailment action affecting this inverter",
]
CAUSES_PLANT_LOW = [
    "curtailment or export limitation",
    "widespread soiling",
    "partial outage across several inverters",
    "irradiance sensor reading high (sensor fault or recalibration)",
]
CAUSES_PLANT_HIGH = [
    "irradiance sensor reading low (soiled or shaded sensor)",
    "cooler conditions than the calibration period",
    "maintenance/cleaning improved output",
]


def _robust_z(values: pl.Expr, floor_frac: float = 0.01) -> pl.Expr:
    med = values.median()
    mad = (values - med).abs().median() * 1.4826
    floor = med.abs() * floor_frac
    return (values - med) / pl.max_horizontal(mad, floor, pl.lit(1e-9))


def _severity(deviation_pct: float, long_event: bool = False) -> Severity:
    if deviation_pct <= -50 or long_event:
        return Severity.HIGH
    if deviation_pct <= -20 or deviation_pct >= 20:
        return Severity.MEDIUM
    return Severity.LOW


def _daily_underperformance(
    repo: GoldRepository,
    start: date,
    end: date,
    plant_id: int | None,
    inverter_id: str | None,
    p: SensitivityParams,
) -> tuple[list[Anomaly], set[tuple[str, date]]]:
    """Flag inverter-days, then merge consecutive flagged days into one finding."""
    d = repo.daily_inverter(start, end, plant_id)
    d = d.filter(pl.col("is_complete_day")).with_columns(
        _robust_z(pl.col("energy_ac_kwh")).over("plant_id", "date_local").alias("z"),
        (pl.len().over("plant_id", "date_local") - 1).alias("peers"),
    )
    hits = d.filter((pl.col("z") < -p.z_threshold) & (pl.col("peers") >= MIN_PEERS))
    if inverter_id:
        hits = hits.filter(pl.col("inverter_id") == inverter_id)
    flagged = {(r["inverter_id"], r["date_local"]) for r in hits.iter_rows(named=True)}
    if hits.height == 0:
        return [], flagged
    runs = (
        hits.sort("inverter_id", "date_local")
        .with_columns(
            (pl.col("date_local").diff().over("inverter_id") != timedelta(days=1))
            .fill_null(True)
            .cum_sum()
            .over("inverter_id")
            .alias("run")
        )
        .group_by("plant_id", "inverter_id", "run")
        .agg(
            pl.col("date_local").min().alias("first"),
            pl.col("date_local").max().alias("last"),
            pl.len().alias("days"),
            pl.col("energy_ac_kwh").sum().alias("obs"),
            pl.col("peer_median_energy_kwh").sum().alias("exp"),
            pl.col("z").min().alias("zmin"),
            pl.col("peers").min().alias("peers"),
        )
    )
    out = []
    for r in runs.iter_rows(named=True):
        dev = 100 * (r["obs"] - r["exp"]) / r["exp"] if r["exp"] else 0.0
        days = r["days"]
        first = datetime.combine(r["first"], datetime.min.time())
        last = datetime.combine(r["last"], datetime.min.time()) + timedelta(days=1)
        span = "day" if days == 1 else f"{days} consecutive complete days"
        out.append(
            Anomaly(
                anomaly_type="inverter_daily_underperformance",
                asset_id=r["inverter_id"],
                asset_type=AssetType.INVERTER,
                plant_id=r["plant_id"],
                start_timestamp_local=first,
                end_timestamp_local=last,
                observed=round(r["obs"], 1),
                expected=round(r["exp"], 1),
                unit="kWh",
                deviation_pct=round(dev, 2),
                score=round(r["zmin"], 2),
                severity=_severity(dev, long_event=days >= 3 and dev <= -20),
                explanation=(
                    f"Over {span} the inverter produced {r['obs']:.0f} kWh vs "
                    f"{r['exp']:.0f} kWh for the peer median ({dev:+.1f}%); most extreme robust "
                    f"z = {r['zmin']:.1f} against at least {r['peers']} peers under the same "
                    "weather."
                    + (
                        " A persistent shortfall suggests a chronic rather than transient issue."
                        if days >= 3
                        else ""
                    )
                ),
                possible_causes=CAUSES_UNDER,
                confidence="medium" if r["peers"] >= 10 else "low",
            )
        )
    return out, flagged


def _interval_events(
    repo: GoldRepository,
    start: date,
    end: date,
    plant_id: int | None,
    inverter_id: str | None,
    p: SensitivityParams,
    explained: set[tuple[str, date]] | None = None,
) -> tuple[list[Anomaly], int]:
    d = repo.inverter_intervals(start, end, plant_id, inverter_id).filter(
        (pl.col("peer_count") >= MIN_PEERS) & (pl.col("peer_median_ac_kw") > 0)
    )
    bad = d.filter(pl.col("ratio_to_peer_median") < p.drop_ratio).sort("inverter_id", "ts_local")
    if bad.height == 0:
        return [], 0
    step = timedelta(minutes=15)
    bad = bad.with_columns(
        ((pl.col("ts_local").diff().over("inverter_id") != step).fill_null(True))
        .cum_sum()
        .over("inverter_id")
        .alias("event")
    )
    events = (
        bad.group_by("plant_id", "inverter_id", "event")
        .agg(
            pl.col("ts_local").min().alias("start"),
            pl.col("ts_local").max().alias("end"),
            pl.len().alias("n"),
            pl.col("ac_power_kw").mean().alias("obs"),
            pl.col("peer_median_ac_kw").mean().alias("exp"),
            (pl.col("ac_power_kw") <= 0).all().alias("zero"),
            (pl.col("peer_count").min() - 1).alias("peers"),
        )
        .filter(pl.col("n") >= p.min_intervals)
    )
    out = []
    suppressed = 0
    for r in events.iter_rows(named=True):
        if explained and not r["zero"] and (r["inverter_id"], r["start"].date()) in explained:
            suppressed += 1  # already covered by a daily underperformance finding
            continue
        dev = 100 * (r["obs"] - r["exp"]) / r["exp"]
        hours = r["n"] * 0.25
        kind = "inverter_outage" if r["zero"] else "inverter_production_drop"
        out.append(
            Anomaly(
                anomaly_type=kind,
                asset_id=r["inverter_id"],
                asset_type=AssetType.INVERTER,
                plant_id=r["plant_id"],
                start_timestamp_local=r["start"],
                end_timestamp_local=r["end"] + step,
                observed=round(r["obs"], 3),
                expected=round(r["exp"], 3),
                unit="kW (mean)",
                deviation_pct=round(dev, 2),
                score=round(hours, 2),
                severity=_severity(dev, long_event=hours >= 1.0 and r["zero"]),
                explanation=(
                    f"For {hours:.2f} h of daylight the inverter averaged {r['obs']:.1f} kW while "
                    f"{r['peers']} peers had a median of {r['exp']:.1f} kW ({dev:+.0f}%)"
                    + ("; it reported zero output throughout." if r["zero"] else ".")
                ),
                possible_causes=CAUSES_OUTAGE if r["zero"] else CAUSES_UNDER,
                confidence="medium" if r["n"] >= 4 else "low",
            )
        )
    return out, suppressed


def _plant_expected(
    repo: GoldRepository, start: date, end: date, plant_id: int | None, p: SensitivityParams
) -> list[Anomaly]:
    cov = repo.coverage
    assert cov.first_date and cov.last_date
    plants = repo.daily_plant(cov.first_date, cov.last_date, plant_id)
    if plants.height == 0:
        return []
    exp = plant_daily_expected(
        repo, cov.first_date, cov.last_date, sorted(plants["plant_id"].unique().to_list())
    )
    d = (
        plants.filter(pl.col("is_complete_day"))
        .join(exp, on=["plant_id", "date_local"], how="inner")
        .filter(pl.col("expected_kwh") > 0)
        .with_columns((pl.col("actual_model_basis_kwh") / pl.col("expected_kwh")).alias("ratio"))
        .with_columns(_robust_z(pl.col("ratio")).over("plant_id").alias("z"))
        .filter(pl.col("date_local").is_between(start, end) & (pl.col("z").abs() > p.z_threshold))
    )
    out = []
    for r in d.iter_rows(named=True):
        dev = 100 * (r["ratio"] - 1)
        low = r["z"] < 0
        day_start = datetime.combine(r["date_local"], datetime.min.time())
        out.append(
            Anomaly(
                anomaly_type="plant_below_expected" if low else "plant_above_expected",
                asset_id=str(r["plant_id"]),
                asset_type=AssetType.PLANT,
                plant_id=r["plant_id"],
                start_timestamp_local=day_start,
                end_timestamp_local=day_start + timedelta(days=1),
                observed=round(r["actual_model_basis_kwh"], 1),
                expected=round(r["expected_kwh"], 1),
                unit="kWh",
                deviation_pct=round(dev, 2),
                score=round(r["z"], 2),
                severity=_severity(dev),
                explanation=(
                    f"Plant energy was {r['ratio']:.2f}x the irradiance-model expectation "
                    f"(robust z = {r['z']:.1f} vs the plant's other complete days)."
                ),
                possible_causes=CAUSES_PLANT_LOW if low else CAUSES_PLANT_HIGH,
                confidence="low" if plants.height < 20 else "medium",
            )
        )
    return out


def detect_anomalies(repo: GoldRepository, req: AnomalyRequest) -> AnomalyReport:
    p = PARAMS[req.sensitivity]
    plant_id: int | None = None
    inverter_id: str | None = None
    if req.asset_id:
        a = resolve_asset(repo, req.asset_id)
        plant_id, inverter_id = a.plant_id, a.inverter_id
    found, flagged = _daily_underperformance(
        repo, req.start_date, req.end_date, plant_id, inverter_id, p
    )
    events, suppressed = _interval_events(
        repo, req.start_date, req.end_date, plant_id, inverter_id, p, flagged
    )
    found += events
    if inverter_id is None:
        found += _plant_expected(repo, req.start_date, req.end_date, plant_id, p)
    rank = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    found.sort(key=lambda a: (rank[a.severity], -abs(a.score), a.start_timestamp_local))
    method: dict[str, Any] = {
        "detectors": [
            "inverter_daily_underperformance: robust z of daily energy vs complete peers",
            "inverter_outage / inverter_production_drop: daylight intervals below "
            f"{p.drop_ratio:.0%} of same-timestamp peer median, >= {p.min_intervals} x 15 min",
            "plant_below/above_expected: robust z of actual/expected (irradiance model)",
        ],
        "sensitivity": req.sensitivity.value,
        "z_threshold": p.z_threshold,
        "min_peers": MIN_PEERS,
        "merging": "consecutive flagged inverter-days are merged into one finding; intraday "
        "production drops on days already flagged as underperforming are suppressed "
        "(outages with zero output are kept)",
        "suppressed_intraday_drops": suppressed,
        "counts_by_type": {},
    }
    counts: dict[str, int] = {}
    for item in found:
        counts[item.anomaly_type] = counts.get(item.anomaly_type, 0) + 1
    method["counts_by_type"] = counts
    return AnomalyReport(
        start_date=req.start_date,
        end_date=req.end_date,
        asset_id=req.asset_id,
        sensitivity=req.sensitivity,
        method=method,
        anomalies_detected=len(found),
        anomalies=found[:MAX_ANOMALIES],
        truncated=len(found) > MAX_ANOMALIES,
        limitations=[
            "Statistical evidence only; causes listed are possibilities, not diagnoses.",
            "Missing telemetry rows are not treated as outages (no data != zero output).",
            "Peer-based detectors miss problems affecting all inverters of a plant equally.",
            "Night and very low irradiance intervals are excluded.",
            "Plant-level detection depends on the plant irradiance sensor being correct.",
        ],
        coverage=repo.coverage,
    )
