from __future__ import annotations

from datetime import date, datetime, timedelta

from solarpulse.domain.models import AnomalyRequest, Sensitivity
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import detect_energy_anomalies
from tests.analytics.conftest import DERATE_DAYS, DERATED_IDX, OUTAGE

START, END = date(2020, 5, 15), date(2020, 6, 4)
DAY0 = datetime(2020, 5, 15)


def _req(**kw: object) -> AnomalyRequest:
    return AnomalyRequest.model_validate({"start_date": START, "end_date": END, **kw})


def test_derated_days_merged_into_one_finding(
    ctx: ServiceContext, inverter_ids: dict[str, list[str]]
) -> None:
    inv = inverter_ids["plant_1"][DERATED_IDX]
    r = detect_energy_anomalies(ctx, _req(asset_id=inv))
    under = [a for a in r.anomalies if a.anomaly_type == "inverter_daily_underperformance"]
    assert len(under) == 1
    a = under[0]
    assert a.start_timestamp_local == DAY0 + timedelta(days=DERATE_DAYS[0])
    assert a.end_timestamp_local == DAY0 + timedelta(days=DERATE_DAYS[-1] + 1)
    assert a.deviation_pct < -40 and a.severity.value == "high"
    assert "3 consecutive" in a.explanation
    # Hedged language: causes are possibilities.
    assert all(isinstance(c, str) for c in a.possible_causes)
    assert "proven" not in a.explanation.lower()


def test_outage_detected_with_timestamps(
    ctx: ServiceContext, inverter_ids: dict[str, list[str]]
) -> None:
    idx, day, hour, slots = OUTAGE
    inv = inverter_ids["plant_1"][idx]
    r = detect_energy_anomalies(ctx, _req(asset_id=inv))
    outages = [a for a in r.anomalies if a.anomaly_type == "inverter_outage"]
    assert len(outages) == 1
    o = outages[0]
    start = DAY0 + timedelta(days=day, hours=hour)
    assert o.start_timestamp_local == start
    assert o.end_timestamp_local == start + timedelta(minutes=15 * slots)
    assert o.observed == 0.0 and o.expected > 0


def test_clean_plant_has_no_findings(ctx: ServiceContext) -> None:
    r = detect_energy_anomalies(ctx, _req(asset_id="9000002", sensitivity="low"))
    assert r.anomalies_detected == 0
    assert r.limitations and r.method["sensitivity"] == "low"


def test_sensitivity_is_monotonic(ctx: ServiceContext) -> None:
    counts = [
        detect_energy_anomalies(ctx, _req(sensitivity=s)).anomalies_detected
        for s in (Sensitivity.LOW, Sensitivity.MEDIUM, Sensitivity.HIGH)
    ]
    assert counts == sorted(counts)


def test_out_of_range_is_empty(ctx: ServiceContext) -> None:
    r = detect_energy_anomalies(
        ctx, AnomalyRequest(start_date=date(2021, 1, 1), end_date=date(2021, 1, 2))
    )
    assert r.anomalies_detected == 0 and not r.truncated
