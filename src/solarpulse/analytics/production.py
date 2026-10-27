"""Production summaries and asset performance comparison (deterministic, no LLM)."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import polars as pl

from solarpulse.analytics.assets import Asset, resolve_asset
from solarpulse.analytics.expected import ExpectedPowerModel, daily_expected, fit_expected_model
from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.models import (
    AssetType,
    ComparePerformanceRequest,
    DailyPerformance,
    DQWarning,
    EnergySummary,
    EnergySummaryRequest,
    PerformanceComparison,
)

PLANT_EXPECTED_BASIS = (
    "irradiance x module-temperature model per plant, calibrated on the first 14 days "
    "(model estimate, not an observation)"
)
INVERTER_EXPECTED_BASIS = "median energy of complete peer inverters, same plant and day"


def _r(x: float | None, nd: int = 3) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, nd)


def coverage_warnings(repo: GoldRepository, start: date, end: date) -> list[DQWarning]:
    cov = repo.coverage
    out = []
    if cov.first_date and cov.last_date and (start < cov.first_date or end > cov.last_date):
        out.append(
            DQWarning(
                code="range_outside_coverage",
                message=f"requested {start}..{end}; data covers {cov.first_date}..{cov.last_date}",
            )
        )
    return out


def plant_models(repo: GoldRepository, plant_ids: list[int]) -> dict[int, ExpectedPowerModel]:
    cov = repo.coverage
    assert cov.first_date and cov.last_date
    full = repo.plant_intervals(cov.first_date, cov.last_date)
    return {p: fit_expected_model(full, p) for p in plant_ids}


def plant_daily_expected(
    repo: GoldRepository, start: date, end: date, plant_ids: list[int]
) -> pl.DataFrame:
    models = plant_models(repo, plant_ids)
    rng = repo.plant_intervals(start, end)
    frames = [daily_expected(rng, m) for m in models.values()]
    return pl.concat(frames) if frames else pl.DataFrame()


def energy_summary(repo: GoldRepository, req: EnergySummaryRequest) -> EnergySummary:
    warnings = coverage_warnings(repo, req.start_date, req.end_date)
    asset: Asset | None = resolve_asset(repo, req.asset_id) if req.asset_id else None
    expected: float | None = None
    basis: str | None = None

    if asset is None or asset.asset_type is AssetType.PLANT:
        pid = asset.plant_id if asset else None
        daily = repo.daily_plant(req.start_date, req.end_date, pid)
        n_assets = daily["plant_id"].n_unique() if daily.height else 0
        if daily.height:
            exp = plant_daily_expected(
                repo, req.start_date, req.end_date, sorted(daily["plant_id"].unique().to_list())
            )
            expected = float(exp["expected_kwh"].sum())
            basis = PLANT_EXPECTED_BASIS
            incomplete = daily.filter(~pl.col("is_complete_day")).height
            if incomplete:
                warnings.append(
                    DQWarning(
                        code="incomplete_days",
                        message=f"{incomplete} plant-days below 90% completeness; "
                        "energy is understated "
                        "on those days (missing intervals contribute nothing)",
                    )
                )
    else:
        daily = repo.daily_inverter(req.start_date, req.end_date, inverter_id=asset.inverter_id)
        n_assets = 1 if daily.height else 0
        if daily.height:
            peer = daily["peer_median_energy_kwh"].drop_nulls()
            expected = float(peer.sum()) if peer.len() else None
            basis = INVERTER_EXPECTED_BASIS if expected is not None else None
            incomplete = daily.filter(~pl.col("is_complete_day")).height
            if incomplete:
                warnings.append(
                    DQWarning(
                        code="incomplete_days",
                        message=f"{incomplete} inverter-days below 90% completeness",
                    )
                )

    if daily.height == 0:
        warnings.append(
            DQWarning(code="no_data", message="no generation data in the requested range")
        )
        return EnergySummary(
            start_date=req.start_date,
            end_date=req.end_date,
            asset_id=req.asset_id,
            asset_type=asset.asset_type if asset else None,
            assets_included=0,
            days_with_data=0,
            total_energy_kwh=None,
            average_daily_energy_kwh=None,
            expected_energy_kwh=None,
            expected_basis=None,
            variance_kwh=None,
            variance_pct=None,
            data_quality_warnings=warnings,
            coverage=repo.coverage,
        )

    total = float(daily["energy_ac_kwh"].sum())
    days = daily["date_local"].n_unique()
    included = set(daily["plant_id"].unique().to_list())
    if any(
        d.get("corrected") and d.get("plant_id") in included
        for d in repo.run.notes.get("dc_scale", [])
    ):
        warnings.append(
            DQWarning(
                code="dc_scale_corrected",
                message="DC power was rescaled for at least one plant; AC energy is unaffected",
            )
        )
    variance = total - expected if expected is not None else None
    return EnergySummary(
        start_date=req.start_date,
        end_date=req.end_date,
        asset_id=req.asset_id,
        asset_type=asset.asset_type if asset else None,
        assets_included=n_assets,
        days_with_data=days,
        total_energy_kwh=_r(total),
        average_daily_energy_kwh=_r(total / days),
        expected_energy_kwh=_r(expected),
        expected_basis=basis,
        variance_kwh=_r(variance),
        variance_pct=_r(100 * variance / expected) if variance is not None and expected else None,
        data_quality_warnings=warnings,
        coverage=repo.coverage,
    )


def _trend(days: list[int], values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n < 5:
        return {"status": "insufficient_data", "complete_days": n, "minimum_required": 5}
    mx, my = sum(days) / n, sum(values) / n
    sxx = sum((x - mx) ** 2 for x in days)
    slope = sum((x - mx) * (y - my) for x, y in zip(days, values, strict=True)) / sxx
    resid = [y - (my + slope * (x - mx)) for x, y in zip(days, values, strict=True)]
    se = math.sqrt(sum(r * r for r in resid) / (n - 2) / sxx) if n > 2 else float("nan")
    return {
        "status": "ok",
        "method": "OLS slope of daily performance index vs day number (complete days only)",
        "complete_days": n,
        "slope_per_day": round(slope, 6),
        "slope_per_day_pct": round(100 * slope, 4),
        "slope_95ci_approx": [round(slope - 2 * se, 6), round(slope + 2 * se, 6)],
        "interpretation": (
            "declining"
            if slope + 2 * se < 0
            else "improving"
            if slope - 2 * se > 0
            else "no clear trend (interval includes zero)"
        ),
        "note": "approximate interval (+/-2 SE); not a formal significance test; weather varies",
    }


def compare_asset_performance(
    repo: GoldRepository, req: ComparePerformanceRequest
) -> PerformanceComparison:
    asset = resolve_asset(repo, req.asset_id)
    limitations = [
        "Installed capacity is unknown, so a standard performance ratio (PR) cannot be computed.",
        "Missing telemetry lowers actual energy; days below 90% completeness are excluded from "
        "the trend and the overall index.",
        "Weather comes from one plant-level sensor; local shading/soiling differences between "
        "inverters are not measured.",
    ]
    rows: list[DailyPerformance] = []
    if asset.asset_type is AssetType.PLANT:
        definitions = {
            "performance_index": "sum of actual AC energy / sum of expected energy from the "
            "irradiance model over scored (complete) days, intervals with weather data only "
            "(1.0 = behaves like the calibration period); daily values use the same definition",
            "expected_basis": PLANT_EXPECTED_BASIS,
        }
        daily = repo.daily_plant(req.start_date, req.end_date, asset.plant_id)
        exp = (
            plant_daily_expected(repo, req.start_date, req.end_date, [asset.plant_id])
            if daily.height
            else None
        )
        model = plant_models(repo, [asset.plant_id])[asset.plant_id] if daily.height else None
        if exp is not None and exp.height:
            daily = daily.join(exp, on=["plant_id", "date_local"], how="left")
        for r in daily.iter_rows(named=True):
            e, a_basis = r.get("expected_kwh"), r.get("actual_model_basis_kwh")
            rows.append(
                DailyPerformance(
                    date_local=r["date_local"],
                    actual_kwh=round(r["energy_ac_kwh"], 3),
                    actual_kwh_model_basis=_r(a_basis),
                    expected_kwh=_r(e),
                    performance_index=_r(a_basis / e, 4) if e and a_basis is not None else None,
                    peer_ratio=None,
                    completeness=round(r["completeness"], 4),
                    irradiation_kwh_m2=_r(r["irradiation_kwh_m2"], 4),
                )
            )
        if model:
            limitations.append(
                f"Model calibrated {model.calibration_start}..{model.calibration_end} "
                f"(R²={model.r2:.3f}); deviations are relative to that period."
            )
        complete = {
            r["date_local"] for r in daily.filter(pl.col("is_complete_day")).iter_rows(named=True)
        }
    else:
        definitions = {
            "performance_index": "sum of inverter energy / sum of daily peer-median energy over "
            "scored (complete) days; daily value equals peer_ratio",
            "expected_basis": INVERTER_EXPECTED_BASIS,
        }
        daily = repo.daily_inverter(req.start_date, req.end_date, inverter_id=asset.inverter_id)
        for r in daily.iter_rows(named=True):
            rows.append(
                DailyPerformance(
                    date_local=r["date_local"],
                    actual_kwh=round(r["energy_ac_kwh"], 3),
                    actual_kwh_model_basis=round(r["energy_ac_kwh"], 3),
                    expected_kwh=_r(r["peer_median_energy_kwh"]),
                    performance_index=_r(r["peer_ratio"], 4),
                    peer_ratio=_r(r["peer_ratio"], 4),
                    completeness=round(r["completeness"], 4),
                    irradiation_kwh_m2=None,
                )
            )
        complete = {
            r["date_local"] for r in daily.filter(pl.col("is_complete_day")).iter_rows(named=True)
        }
        limitations.append(
            "Peer comparison cannot detect problems that affect all inverters equally."
        )

    good = [r for r in rows if r.date_local in complete and r.performance_index is not None]
    expected = sum(r.expected_kwh or 0 for r in good) if good else None
    actual_scored = sum(r.actual_kwh_model_basis or 0 for r in good) if good else None
    start = req.start_date
    trend = _trend(
        [(r.date_local - start).days for r in good], [r.performance_index or 0 for r in good]
    )
    peer_vals = sorted(r.peer_ratio for r in good if r.peer_ratio is not None)
    if not rows:
        limitations.append("No data for this asset in the requested range.")
    return PerformanceComparison(
        asset_id=asset.asset_id,
        asset_type=asset.asset_type,
        start_date=req.start_date,
        end_date=req.end_date,
        metric_definitions=definitions,
        actual_kwh=round(sum(r.actual_kwh for r in rows), 3),
        scored_days=len(good),
        actual_kwh_scored_days=_r(actual_scored),
        expected_kwh_scored_days=_r(expected),
        performance_index=_r(actual_scored / expected, 4)
        if actual_scored is not None and expected
        else None,
        median_peer_ratio=_r(peer_vals[len(peer_vals) // 2], 4) if peer_vals else None,
        trend=trend,
        daily=rows,
        data_limitations=limitations,
        coverage=repo.coverage,
    )
