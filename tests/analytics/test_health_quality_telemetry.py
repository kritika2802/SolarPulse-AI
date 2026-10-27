from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from solarpulse.catalog.models import Catalog
from solarpulse.domain.exceptions import QualityGateError
from solarpulse.domain.models import (
    DataQualityRequest,
    PipelineHealthRequest,
    TelemetryRequest,
)
from solarpulse.processing.pipeline import run_pipeline
from solarpulse.processing.quality_config import QualityConfig, Threshold
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import get_asset_telemetry
from solarpulse.services.pipeline_service import get_pipeline_health
from solarpulse.services.quality_service import get_data_quality_report


def test_quality_report_score_is_reproducible(ctx: ServiceContext) -> None:
    r = get_data_quality_report(
        ctx, DataQualityRequest(start_date=date(2020, 5, 15), end_date=date(2020, 6, 4))
    )
    c = r.score_calculation["components"]
    expected = 100 * (0.5 * c["completeness"] + 0.3 * c["validity"] + 0.2 * c["consistency"])
    assert r.quality_score == pytest.approx(expected, abs=0.02)
    assert r.duplicate_count == 4  # 2 injected exact duplicates per generation file
    assert r.invalid_measurements["negative_power"] == 2
    assert r.recommendations


def test_telemetry_bounded_and_flagged(
    ctx: ServiceContext, inverter_ids: dict[str, list[str]]
) -> None:
    inv = inverter_ids["plant_1"][0]
    req = TelemetryRequest(
        asset_id=inv,
        start_datetime_utc=datetime(2020, 5, 20, tzinfo=UTC),
        end_datetime_utc=datetime(2020, 5, 21, tzinfo=UTC),
        limit=10,
    )
    r = get_asset_telemetry(ctx, req)
    assert r.returned_records == 10 and r.truncated and r.matching_records > 10
    assert r.expected_intervals == 96
    assert all("dc_scale_corrected" in rec.quality_flags for rec in r.records)
    assert r.records[0].timestamp_utc == datetime(2020, 5, 20, tzinfo=UTC)
    assert r.records[0].timestamp_local == datetime(2020, 5, 20, 5, 30)


def test_pipeline_health_counts_and_failures(ctx: ServiceContext, catalog: Catalog) -> None:
    strict = QualityConfig(
        thresholds={"quarantined_rows": Threshold(warn_fraction=0, error_fraction=0)}
    )
    with pytest.raises(QualityGateError):
        run_pipeline(catalog.get(ctx.dataset_id), ctx.storage, strict)
    h = get_pipeline_health(ctx, PipelineHealthRequest(lookback_hours=24))
    assert h.failure_count == 1 and h.warning_count >= 1
    assert h.recent_failures[0].error_category == "QualityGateError"
    assert any("most recent run failed" in i for i in h.possible_issues)
    future = get_pipeline_health(
        ctx,
        PipelineHealthRequest(lookback_hours=1),
        now=lambda: datetime.now(UTC) + timedelta(days=3),
    )
    assert future.runs == [] and any("no pipeline runs" in i for i in future.possible_issues)
    assert any("no successful run in the last" in i for i in future.possible_issues)
