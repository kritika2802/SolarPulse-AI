from __future__ import annotations

from solarpulse.analytics import anomalies, production
from solarpulse.analytics.assets import resolve_asset
from solarpulse.analytics.production import coverage_warnings
from solarpulse.domain.models import (
    AnomalyReport,
    AnomalyRequest,
    AssetType,
    ComparePerformanceRequest,
    DQWarning,
    EnergySummary,
    EnergySummaryRequest,
    PerformanceComparison,
    TelemetryRecord,
    TelemetryRequest,
    TelemetryResponse,
)
from solarpulse.services.context import ServiceContext

FLAG_COLUMNS = (
    "dq_negative_power",
    "dq_ac_exceeds_dc",
    "dq_daily_yield_carryover",
    "dq_daily_yield_decrease",
    "dq_total_yield_unreliable",
    "dq_dc_scale_corrected",
)


def get_energy_summary(ctx: ServiceContext, req: EnergySummaryRequest) -> EnergySummary:
    return production.energy_summary(ctx.repo, req)


def compare_asset_performance(
    ctx: ServiceContext, req: ComparePerformanceRequest
) -> PerformanceComparison:
    return production.compare_asset_performance(ctx.repo, req)


def detect_energy_anomalies(ctx: ServiceContext, req: AnomalyRequest) -> AnomalyReport:
    return anomalies.detect_anomalies(ctx.repo, req)


def get_asset_telemetry(ctx: ServiceContext, req: TelemetryRequest) -> TelemetryResponse:
    repo = ctx.repo
    asset = resolve_asset(repo, req.asset_id)
    is_plant = asset.asset_type is AssetType.PLANT
    backend = ctx.telemetry
    rows, total = backend.fetch(
        req.start_utc,
        req.end_utc,
        req.limit,
        plant_id=asset.plant_id,
        inverter_id=None if is_plant else asset.inverter_id,
    )
    idx = repo.inverter_index()
    inverters = idx.filter(idx["plant_id"] == asset.plant_id).height if is_plant else 1
    slots = int((req.end_utc - req.start_utc).total_seconds() // 900)
    expected = slots * inverters
    records = [
        TelemetryRecord(
            timestamp_utc=r["ts_utc"],
            timestamp_local=r["ts_local"],
            asset_id=r["inverter_id"],
            plant_id=r["plant_id"],
            ac_power_kw=r["ac_power_kw"],
            dc_power_kw=r["dc_power_kw"],
            daily_yield_kwh=r["daily_yield_kwh"],
            irradiance_kw_m2=r["irradiance_kw_m2"],
            module_temperature_c=r["module_temperature_c"],
            ambient_temperature_c=r["ambient_temperature_c"],
            quality_flags=[c.removeprefix("dq_") for c in FLAG_COLUMNS if r.get(c)]
            + ([] if r["weather_available"] else ["weather_missing"]),
        )
        for r in rows.iter_rows(named=True)
    ]
    warnings = coverage_warnings(repo, req.start_utc.date(), req.end_utc.date())
    for note in backend.limitations:
        warnings.append(DQWarning(code="telemetry_backend", message=note))
    if total > req.limit:
        warnings.append(
            DQWarning(
                code="truncated",
                message=f"{total} records match; returned the first {req.limit} by time",
            )
        )
    if total < expected:
        warnings.append(
            DQWarning(
                code="missing_intervals",
                message=f"{expected - total} of {expected} expected inverter-intervals are missing",
            )
        )
    return TelemetryResponse(
        asset_id=asset.asset_id,
        asset_type=asset.asset_type,
        start_datetime_utc=req.start_utc,
        end_datetime_utc=req.end_utc,
        returned_records=len(records),
        matching_records=total,
        truncated=total > req.limit,
        expected_intervals=expected,
        missing_intervals=max(expected - total, 0),
        records=records,
        data_quality_warnings=warnings,
        coverage=repo.coverage,
    )
