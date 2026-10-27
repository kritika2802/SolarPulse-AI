from __future__ import annotations

import pytest
from pydantic import ValidationError

from solarpulse.domain.models import (
    AnomalyRequest,
    EnergySummaryRequest,
    ForecastRequest,
    PipelineHealthRequest,
    TelemetryRequest,
)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_date": "2020-06-02", "end_date": "2020-06-01"},
        {"start_date": "2020-01-01", "end_date": "2021-01-02"},
        {"start_date": "2020-06-01", "end_date": "2020-06-02", "asset_id": "a b"},
        {"start_date": "2020-06-01", "end_date": "2020-06-02", "asset_id": "x" * 33},
        {"start_date": "2020-06-01", "end_date": "2020-06-02", "asset_id": "1' OR '1'='1"},
        {"start_date": "2020-06-01", "end_date": "2020-06-02", "unexpected": 1},
        {"start_date": "not-a-date", "end_date": "2020-06-02"},
    ],
)
def test_date_range_requests_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EnergySummaryRequest.model_validate(kwargs)


def test_sensitivity_enum() -> None:
    with pytest.raises(ValidationError):
        AnomalyRequest.model_validate(
            {"start_date": "2020-06-01", "end_date": "2020-06-02", "sensitivity": "extreme"}
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_datetime_utc": "2020-06-01T00:00:00", "end_datetime_utc": "2020-06-02T00:00:00Z"},
        {"start_datetime_utc": "2020-06-02T00:00:00Z", "end_datetime_utc": "2020-06-01T00:00:00Z"},
        {"start_datetime_utc": "2020-05-01T00:00:00Z", "end_datetime_utc": "2020-06-02T00:00:00Z"},
        {
            "start_datetime_utc": "2020-06-01T00:00:00Z",
            "end_datetime_utc": "2020-06-02T00:00:00Z",
            "limit": 1001,
        },
        {
            "start_datetime_utc": "2020-06-01T00:00:00Z",
            "end_datetime_utc": "2020-06-02T00:00:00Z",
            "limit": 0,
        },
    ],
)
def test_telemetry_limits(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TelemetryRequest.model_validate({"asset_id": "A", **kwargs})


def test_telemetry_converts_offsets_to_utc() -> None:
    r = TelemetryRequest.model_validate(
        {
            "asset_id": "A",
            "start_datetime_utc": "2020-06-01T05:30:00+05:30",
            "end_datetime_utc": "2020-06-01T06:30:00+05:30",
        }
    )
    assert r.start_utc.isoformat() == "2020-06-01T00:00:00+00:00"


@pytest.mark.parametrize("h", [0, 8])
def test_forecast_horizon_bounds(h: int) -> None:
    with pytest.raises(ValidationError):
        ForecastRequest(asset_id="1", forecast_horizon_days=h)


def test_pipeline_health_bounds() -> None:
    with pytest.raises(ValidationError):
        PipelineHealthRequest(lookback_hours=0)
    with pytest.raises(ValidationError):
        PipelineHealthRequest(pipeline_name="../etc")
