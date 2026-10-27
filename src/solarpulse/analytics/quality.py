"""Data quality report for an asset/date range, with a transparent score."""

from __future__ import annotations

import polars as pl

from solarpulse.analytics.assets import resolve_asset
from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.models import AssetType, DataQualityReport, DataQualityRequest

SLOTS_PER_DAY = 96
WEIGHTS = {"completeness": 0.5, "validity": 0.3, "consistency": 0.2}


def data_quality_report(repo: GoldRepository, req: DataQualityRequest) -> DataQualityReport:
    plant_id: int | None = None
    inverter_id: str | None = None
    if req.asset_id:
        a = resolve_asset(repo, req.asset_id)
        plant_id, inverter_id = a.plant_id, a.inverter_id
        asset_type = a.asset_type
    else:
        asset_type = None

    gen = repo.generation_flags(req.start_date, req.end_date, plant_id, inverter_id)
    wx = (
        repo.weather_flags(req.start_date, req.end_date, plant_id)
        if asset_type is not AssetType.INVERTER
        else None
    )
    cov = repo.coverage
    days_in_range = (
        (min(req.end_date, cov.last_date) - max(req.start_date, cov.first_date)).days + 1
        if cov.first_date and cov.last_date
        else 0
    )
    days_in_range = max(days_in_range, 0)
    series = repo.inverter_index()
    if plant_id is not None:
        series = series.filter(pl.col("plant_id") == plant_id)
    if inverter_id is not None:
        series = series.filter(pl.col("inverter_id") == inverter_id)
    gen_expected = series.height * days_in_range * SLOTS_PER_DAY
    gen_present = gen.height
    plants = series["plant_id"].n_unique()
    wx_expected = plants * days_in_range * SLOTS_PER_DAY if wx is not None else 0
    wx_present = wx.height if wx is not None else 0

    invalid = {
        "negative_power": int(gen["dq_negative_power"].sum()) if gen.height else 0,
        "ac_exceeds_dc": int(gen["dq_ac_exceeds_dc"].sum()) if gen.height else 0,
        "irradiance_negative": int(wx["dq_irradiance_negative"].sum())
        if wx is not None and wx.height
        else 0,
        "temperature_out_of_bounds": int(wx["dq_temperature_out_of_bounds"].sum())
        if wx is not None and wx.height
        else 0,
        "irradiance_above_bound_heuristic": int(wx["dq_irradiance_above_bound"].sum())
        if wx is not None and wx.height
        else 0,
    }
    inconsistent = {
        "daily_yield_carryover": int(gen["dq_daily_yield_carryover"].sum()) if gen.height else 0,
        "daily_yield_decrease": int(gen["dq_daily_yield_decrease"].sum()) if gen.height else 0,
    }
    unreliable_ty = (
        gen.filter(pl.col("dq_total_yield_unreliable"))["inverter_id"].n_unique()
        if gen.height
        else 0
    )
    q = repo.quarantine_counts()
    dupes = sum(v for k, v in q.items() if "duplicate" in k or "conflicting" in k)

    present = gen_present + wx_present
    expected = gen_expected + wx_expected
    completeness = present / expected if expected else None
    hard_invalid = (
        invalid["negative_power"]
        + invalid["ac_exceeds_dc"]
        + invalid["irradiance_negative"]
        + invalid["temperature_out_of_bounds"]
    )
    validity = 1 - hard_invalid / present if present else None
    consistency = 1 - sum(inconsistent.values()) / gen_present if gen_present else None
    score = None
    if completeness is not None and validity is not None and consistency is not None:
        score = round(
            100
            * (
                WEIGHTS["completeness"] * min(completeness, 1.0)
                + WEIGHTS["validity"] * validity
                + WEIGHTS["consistency"] * consistency
            ),
            2,
        )

    recs: list[str] = []
    if completeness is not None and completeness < 0.98:
        recs.append(
            f"Completeness is {completeness:.1%}: check logger/communication uptime and "
            "backfill missing intervals from the source system if available."
        )
    if inconsistent["daily_yield_carryover"]:
        recs.append(
            "DAILY_YIELD carries the previous day's value after midnight: use integrated "
            "AC power for daily energy (gold already does) and review the counter reset time."
        )
    if inconsistent["daily_yield_decrease"]:
        recs.append("DAILY_YIELD decreases within days: verify inverter counter firmware/config.")
    if unreliable_ty:
        recs.append(
            f"TOTAL_YIELD is unreliable for {unreliable_ty} inverter(s): do not use it for "
            "lifetime energy or as a model feature."
        )
    if invalid["negative_power"] or invalid["ac_exceeds_dc"]:
        recs.append("Review negative or AC>DC readings with the metering/inverter vendor.")
    if dupes:
        recs.append(
            f"{dupes} duplicate/conflicting rows were quarantined: "
            "fix at source or dedupe at ingestion."
        )
    plants_in_scope = set(series["plant_id"].unique().to_list())
    if any(
        d.get("corrected") and d.get("plant_id") in plants_in_scope
        for d in repo.run.notes.get("dc_scale", [])
    ):
        recs.append("A DC power scale factor was corrected: confirm units with the data owner.")
    if gen_present == 0:
        recs.append("No generation data in this range.")

    return DataQualityReport(
        start_date=req.start_date,
        end_date=req.end_date,
        asset_id=req.asset_id,
        completeness={
            "generation_rows_present": gen_present,
            "generation_rows_expected": gen_expected,
            "weather_rows_present": wx_present,
            "weather_rows_expected": wx_expected,
            "overall": round(completeness, 4) if completeness is not None else None,
            "days_in_range_with_coverage": days_in_range,
        },
        duplicate_count=dupes,
        quarantined_count=sum(q.values()),
        invalid_measurements={
            **invalid,
            **inconsistent,
            "inverters_with_unreliable_total_yield": unreliable_ty,
        },
        missing_intervals=max(expected - present, 0),
        quality_score=score,
        score_calculation={
            "formula": "100 x (0.5 x completeness + 0.3 x validity + 0.2 x consistency)",
            "completeness": "present rows / expected 15-min slots (generation + weather)",
            "validity": "1 - rows violating physical rules / present rows "
            "(heuristic flags excluded)",
            "consistency": "1 - DAILY_YIELD carryover/decrease rows / generation rows",
            "components": {
                "completeness": round(completeness, 4) if completeness is not None else None,
                "validity": round(validity, 6) if validity is not None else None,
                "consistency": round(consistency, 4) if consistency is not None else None,
            },
            "note": "Quarantined/duplicate counts are file-level (unparseable rows cannot be "
            "date-filtered) and are reported but not scored.",
        },
        recommendations=recs,
        coverage=repo.coverage,
    )
