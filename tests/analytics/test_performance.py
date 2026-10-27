"""Basic latency guards for representative queries (generous bounds; catch regressions only)."""

from __future__ import annotations

import time
from datetime import date

import pytest

from solarpulse.domain.models import AnomalyRequest, EnergySummaryRequest, ForecastRequest
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import detect_energy_anomalies, get_energy_summary
from solarpulse.services.forecast_service import forecast_energy_generation


@pytest.mark.parametrize(
    ("fn", "req", "budget_s"),
    [
        (
            get_energy_summary,
            EnergySummaryRequest(start_date=date(2020, 5, 15), end_date=date(2020, 6, 4)),
            2.0,
        ),
        (
            detect_energy_anomalies,
            AnomalyRequest(start_date=date(2020, 5, 15), end_date=date(2020, 6, 4)),
            3.0,
        ),
        (
            forecast_energy_generation,
            ForecastRequest(asset_id="9000001", forecast_horizon_days=7),
            3.0,
        ),
    ],
)
def test_latency(ctx: ServiceContext, fn: object, req: object, budget_s: float) -> None:
    t0 = time.perf_counter()
    fn(ctx, req)  # type: ignore[operator]
    assert time.perf_counter() - t0 < budget_s
