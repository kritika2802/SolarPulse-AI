"""Milestone 4 tools: analytics (anomalies, forecast, quality, comparison) and read-only dataset
observability. No tool downloads, ingests, processes or deletes anything: those operations stay
behind explicit CLI commands so an AI client can never trigger network access or heavy compute.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from solarpulse.domain.models import (
    MAX_ANOMALY_RESULTS,
    MAX_FORECAST_HORIZON_DAYS,
    MAX_INGESTION_RUNS,
    MAX_SUMMARY_DAYS,
    AnomalyReport,
    AnomalyRequest,
    ComparePerformanceRequest,
    DataQualityReport,
    DataQualityRequest,
    DataQualitySummary,
    DatasetList,
    DatasetProfile,
    DatasetRequest,
    DateRanges,
    ForecastRequest,
    ForecastResponse,
    IngestionStatus,
    IngestionStatusRequest,
    PerformanceComparison,
    Sensitivity,
)
from solarpulse.mcp_server.errors import run_plain, run_service
from solarpulse.mcp_server.tools import READ_ONLY, AssetIdArg
from solarpulse.services import dataset_service as ds
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import compare_asset_performance as _compare
from solarpulse.services.energy_service import detect_energy_anomalies as _anomalies
from solarpulse.services.forecast_service import forecast_energy_generation as _forecast
from solarpulse.services.quality_service import get_data_quality_report as _quality

StartDate = Annotated[date, Field(description="First local date, inclusive (YYYY-MM-DD).")]
EndDate = Annotated[date, Field(description="Last local date, inclusive (YYYY-MM-DD).")]
DatasetIdArg = Annotated[
    str,
    Field(
        pattern=r"^[a-z][a-z0-9_]{2,63}$",
        description="Catalog dataset id, e.g. 'solar_power_generation' "
        "(see list_available_datasets).",
    ),
]


def register_extended_tools(server: MCPServer, ctx: ServiceContext) -> None:
    # ------------------------------------------------------------------ analytics
    @server.tool(
        title="Detect energy anomalies",
        description=(
            "Explainable statistical anomaly detection: inverter underperformance vs peers, "
            "daylight outages/production drops, and plant output vs an irradiance model. Returns "
            "observed vs expected values, severity, explanation, POSSIBLE causes (not diagnoses), "
            f"confidence and limitations, most severe first (max_results <= {MAX_ANOMALY_RESULTS}; "
            f"`truncated` tells you if more exist). Range <= {MAX_SUMMARY_DAYS} days."
        ),
        annotations=READ_ONLY,
    )
    def detect_energy_anomalies(
        start_date: StartDate,
        end_date: EndDate,
        asset_id: AssetIdArg | None = None,
        sensitivity: Annotated[
            Sensitivity, Field(description="low = fewest, most extreme findings; high = most.")
        ] = Sensitivity.MEDIUM,
        max_results: Annotated[
            int, Field(ge=1, le=MAX_ANOMALY_RESULTS, description="Maximum findings to return.")
        ] = 25,
    ) -> AnomalyReport:
        return run_service(
            ctx,
            _anomalies,
            AnomalyRequest,
            start_date=start_date,
            end_date=end_date,
            asset_id=asset_id,
            sensitivity=sensitivity,
            max_results=max_results,
        )

    @server.tool(
        title="Forecast energy generation",
        description=(
            "Daily plant energy forecast for 1-"
            f"{MAX_FORECAST_HORIZON_DAYS} days after the last available date, using baseline "
            "models selected on validation data. Returns forecasts, prediction intervals when "
            "enough backtest residuals exist, test-set metrics vs persistence, and limitations. "
            "Plants only."
        ),
        annotations=READ_ONLY,
    )
    def forecast_energy_generation(
        asset_id: Annotated[
            str, Field(pattern=r"^[0-9]{1,12}$", description="Plant id, e.g. '4135001'.")
        ],
        forecast_horizon_days: Annotated[
            int, Field(ge=1, le=MAX_FORECAST_HORIZON_DAYS, description="Days ahead to forecast.")
        ] = 1,
    ) -> ForecastResponse:
        return run_service(
            ctx,
            _forecast,
            ForecastRequest,
            asset_id=asset_id,
            forecast_horizon_days=forecast_horizon_days,
        )

    @server.tool(
        title="Data quality report",
        description=(
            "Completeness, duplicates, invalid measurements, missing intervals, a quality score "
            "with its formula, and remediation recommendations for all data or one asset."
        ),
        annotations=READ_ONLY,
    )
    def get_data_quality_report(
        start_date: StartDate, end_date: EndDate, asset_id: AssetIdArg | None = None
    ) -> DataQualityReport:
        return run_service(
            ctx,
            _quality,
            DataQualityRequest,
            start_date=start_date,
            end_date=end_date,
            asset_id=asset_id,
        )

    @server.tool(
        title="Compare asset performance",
        description=(
            "Actual vs expected generation for one plant (irradiance model) or inverter (peer "
            "median): daily values, overall performance index, trend over time and data "
            "limitations (missing telemetry, weather, unknown capacity)."
        ),
        annotations=READ_ONLY,
    )
    def compare_asset_performance(
        asset_id: AssetIdArg, start_date: StartDate, end_date: EndDate
    ) -> PerformanceComparison:
        return run_service(
            ctx,
            _compare,
            ComparePerformanceRequest,
            asset_id=asset_id,
            start_date=start_date,
            end_date=end_date,
        )

    # ----------------------------------------------------- dataset observability
    @server.tool(
        title="List available datasets",
        description=(
            "Catalogued datasets with license, redistribution rights, verification status and "
            "local status (downloaded / ingested / processed). Read-only; never downloads."
        ),
        annotations=READ_ONLY,
    )
    def list_available_datasets() -> DatasetList:
        return run_plain(ctx, ds.list_available_datasets)

    @server.tool(
        title="Dataset profile",
        description=(
            "Latest source-data profile for a dataset: per-file rows, columns, timestamp format "
            "and range, sampling interval, duplicates, identifiers, domain checks and findings."
        ),
        annotations=READ_ONLY,
    )
    def get_dataset_profile(dataset_id: DatasetIdArg) -> DatasetProfile:
        return run_service(ctx, ds.get_dataset_profile, DatasetRequest, dataset_id=dataset_id)

    @server.tool(
        title="Ingestion status",
        description=(
            "Recent bronze ingestion runs and downloads with checksums, fingerprints, "
            f"deduplication and errors (newest first, at most {MAX_INGESTION_RUNS})."
        ),
        annotations=READ_ONLY,
    )
    def get_ingestion_status(
        dataset_id: DatasetIdArg,
        limit: Annotated[
            int, Field(ge=1, le=MAX_INGESTION_RUNS, description="Runs to return.")
        ] = 10,
    ) -> IngestionStatus:
        return run_service(
            ctx, ds.get_ingestion_status, IngestionStatusRequest, dataset_id=dataset_id, limit=limit
        )

    @server.tool(
        title="Data quality summary",
        description=(
            "Pipeline-level quality gate result for the latest run: counts by status and every "
            "warning/failing check (physical, structural or heuristic), plus scale corrections."
        ),
        annotations=READ_ONLY,
    )
    def get_data_quality_summary(dataset_id: DatasetIdArg) -> DataQualitySummary:
        return run_service(ctx, ds.get_data_quality_summary, DatasetRequest, dataset_id=dataset_id)

    @server.tool(
        title="Available date ranges",
        description=(
            "First/last local dates with data per plant, complete-day counts and incomplete "
            "dates. Call this before choosing date ranges for other tools."
        ),
        annotations=READ_ONLY,
    )
    def get_available_date_ranges(dataset_id: DatasetIdArg) -> DateRanges:
        return run_service(ctx, ds.get_available_date_ranges, DatasetRequest, dataset_id=dataset_id)
