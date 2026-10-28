"""Request/response models for the service layer.

These are transport-agnostic: the CLI uses them today and the MCP tools will expose the same
schemas in Milestone 3. Validation here is the single place where limits are enforced.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_SUMMARY_DAYS = 366
MAX_TELEMETRY_DAYS = 31
MAX_TELEMETRY_LIMIT = 500
MAX_ANOMALY_RESULTS = 100
MAX_FORECAST_HORIZON_DAYS = 7
MAX_LOOKBACK_HOURS = 24 * 366

AssetId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-]{1,32}$")]


class _Req(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class _Resp(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssetType(StrEnum):
    PLANT = "plant"
    INVERTER = "inverter"


class Sensitivity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# ---------------------------------------------------------------- requests
class DateRangeRequest(_Req):
    start_date: date
    end_date: date
    asset_id: AssetId | None = None

    @model_validator(mode="after")
    def _check_range(self) -> DateRangeRequest:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days + 1 > MAX_SUMMARY_DAYS:
            raise ValueError(f"date range may not exceed {MAX_SUMMARY_DAYS} days")
        return self


class EnergySummaryRequest(DateRangeRequest):
    pass


class DataQualityRequest(DateRangeRequest):
    pass


class AnomalyRequest(DateRangeRequest):
    sensitivity: Sensitivity = Sensitivity.MEDIUM
    max_results: int = Field(25, ge=1, le=MAX_ANOMALY_RESULTS)


class ComparePerformanceRequest(DateRangeRequest):
    asset_id: AssetId  # required here


class TelemetryRequest(_Req):
    asset_id: AssetId
    start_datetime_utc: datetime
    end_datetime_utc: datetime
    limit: int = Field(96, ge=1, le=MAX_TELEMETRY_LIMIT)

    @model_validator(mode="after")
    def _check(self) -> TelemetryRequest:
        for v in (self.start_datetime_utc, self.end_datetime_utc):
            if v.tzinfo is None:
                raise ValueError(
                    "datetimes must be timezone-aware (UTC), e.g. 2020-05-20T06:00:00Z"
                )
        if self.end_datetime_utc <= self.start_datetime_utc:
            raise ValueError("end_datetime_utc must be after start_datetime_utc")
        span = self.end_datetime_utc - self.start_datetime_utc
        if span.total_seconds() > MAX_TELEMETRY_DAYS * 86400:
            raise ValueError(f"telemetry window may not exceed {MAX_TELEMETRY_DAYS} days")
        return self

    @property
    def start_utc(self) -> datetime:
        return self.start_datetime_utc.astimezone(UTC)

    @property
    def end_utc(self) -> datetime:
        return self.end_datetime_utc.astimezone(UTC)


class ForecastRequest(_Req):
    asset_id: AssetId
    forecast_horizon_days: int = Field(1, ge=1, le=MAX_FORECAST_HORIZON_DAYS)


class PipelineHealthRequest(_Req):
    pipeline_name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,64}$")] | None = None
    lookback_hours: int = Field(24 * 7, ge=1, le=MAX_LOOKBACK_HOURS)


# --------------------------------------------------------------- responses
class DataCoverage(_Resp):
    dataset_id: str
    pipeline_run_id: str
    ingestion_run_id: str
    first_date: date | None
    last_date: date | None


class DQWarning(_Resp):
    code: str
    message: str


class EnergySummary(_Resp):
    start_date: date
    end_date: date
    asset_id: str | None
    asset_type: AssetType | None
    assets_included: int
    days_with_data: int
    total_energy_kwh: float | None
    average_daily_energy_kwh: float | None
    expected_energy_kwh: float | None
    expected_basis: str | None
    variance_kwh: float | None
    variance_pct: float | None
    data_quality_warnings: list[DQWarning]
    coverage: DataCoverage


class TelemetryRecord(_Resp):
    timestamp_utc: datetime
    timestamp_local: datetime
    asset_id: str
    plant_id: int
    ac_power_kw: float | None
    dc_power_kw: float | None
    daily_yield_kwh: float | None
    irradiance_kw_m2: float | None
    module_temperature_c: float | None
    ambient_temperature_c: float | None
    quality_flags: list[str]


class TelemetryResponse(_Resp):
    asset_id: str
    asset_type: AssetType
    start_datetime_utc: datetime
    end_datetime_utc: datetime
    returned_records: int
    matching_records: int
    truncated: bool
    expected_intervals: int
    missing_intervals: int
    records: list[TelemetryRecord]
    data_quality_warnings: list[DQWarning]
    coverage: DataCoverage


class Anomaly(_Resp):
    anomaly_type: str
    asset_id: str
    asset_type: AssetType
    plant_id: int
    start_timestamp_local: datetime
    end_timestamp_local: datetime
    observed: float
    expected: float
    unit: str
    deviation_pct: float
    score: float
    severity: Severity
    explanation: str
    possible_causes: list[str]
    confidence: str


class AnomalyReport(_Resp):
    start_date: date
    end_date: date
    asset_id: str | None
    sensitivity: Sensitivity
    method: dict[str, Any]
    anomalies_detected: int
    anomalies: list[Anomaly]
    truncated: bool
    limitations: list[str]
    coverage: DataCoverage


class DailyPerformance(_Resp):
    date_local: date
    actual_kwh: float
    actual_kwh_model_basis: float | None
    expected_kwh: float | None
    performance_index: float | None
    peer_ratio: float | None
    completeness: float
    irradiation_kwh_m2: float | None


class PerformanceComparison(_Resp):
    asset_id: str
    asset_type: AssetType
    start_date: date
    end_date: date
    metric_definitions: dict[str, str]
    actual_kwh: float
    scored_days: int
    actual_kwh_scored_days: float | None
    expected_kwh_scored_days: float | None
    performance_index: float | None
    median_peer_ratio: float | None
    trend: dict[str, Any]
    daily: list[DailyPerformance]
    data_limitations: list[str]
    coverage: DataCoverage


class ForecastPoint(_Resp):
    target_date: date
    horizon_days: int
    predicted_kwh: float
    lower_kwh: float | None
    upper_kwh: float | None


class ForecastResponse(_Resp):
    asset_id: str
    asset_type: AssetType
    forecast_origin_date: date
    forecast_horizon_days: int
    model_name: str
    model_selection: str
    forecasts: list[ForecastPoint]
    evaluation: dict[str, Any]
    interval_method: str | None
    limitations: list[str]
    coverage: DataCoverage


class PipelineRunSummary(_Resp):
    pipeline_run_id: str
    pipeline_name: str
    status: str
    start_time_utc: datetime
    end_time_utc: datetime | None
    records_read: int
    records_written: int
    records_quarantined: int
    error_category: str | None
    error_message: str | None


class PipelineHealth(_Resp):
    pipeline_name: str | None
    lookback_hours: int
    evaluated_at_utc: datetime
    runs: list[PipelineRunSummary]
    success_count: int
    warning_count: int
    failure_count: int
    recent_failures: list[PipelineRunSummary]
    freshness: dict[str, Any]
    possible_issues: list[str]


class DataQualityReport(_Resp):
    start_date: date
    end_date: date
    asset_id: str | None
    completeness: dict[str, Any]
    duplicate_count: int
    quarantined_count: int
    invalid_measurements: dict[str, int]
    missing_intervals: int
    quality_score: float | None
    score_calculation: dict[str, Any]
    recommendations: list[str]
    coverage: DataCoverage


# ------------------------------------------------------- dataset observability
DatasetIdArg = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{2,63}$")]
MAX_INGESTION_RUNS = 50


class DatasetRequest(_Req):
    dataset_id: DatasetIdArg


class IngestionStatusRequest(_Req):
    dataset_id: DatasetIdArg
    limit: int = Field(10, ge=1, le=MAX_INGESTION_RUNS)


class DatasetSummary(_Resp):
    dataset_id: str
    name: str
    source_type: str
    source_url: str
    license: str
    redistribution_permitted: bool | None
    verification_status: str
    unverified_fields: list[str]
    downloadable_via_cli: bool
    local_status: dict[str, Any]
    known_limitations: list[str]


class DatasetList(_Resp):
    served_dataset_id: str
    datasets: list[DatasetSummary]


class FileProfileSummary(_Resp):
    file_name: str
    role: str
    row_count: int
    columns: list[str]
    schema_matches_catalog: bool | None
    timestamp_format: str | None
    timestamp_ambiguous: bool | None
    first_timestamp_local: str | None
    last_timestamp_local: str | None
    modal_interval_minutes: int | None
    duplicate_rows: int
    identifiers: dict[str, Any]
    domain_checks: dict[str, Any]
    findings: list[str]


class DatasetProfile(_Resp):
    dataset_id: str
    ingestion_run_id: str
    profiled_at_utc: str
    files: list[FileProfileSummary]


class IngestionRunSummary(_Resp):
    ingestion_run_id: str
    status: str
    started_at_utc: datetime
    completed_at_utc: datetime | None
    download_id: str | None
    dataset_fingerprint: str | None
    identical_to_run_id: str | None
    files: list[dict[str, Any]]
    error_category: str | None
    error_message: str | None


class IngestionStatus(_Resp):
    dataset_id: str
    total_runs: int
    returned_runs: int
    latest_successful_run_id: str | None
    runs: list[IngestionRunSummary]
    downloads: list[dict[str, Any]]


class DataQualitySummary(_Resp):
    dataset_id: str
    pipeline_run_id: str
    ingestion_run_id: str
    pipeline_status: str
    status_counts: dict[str, int]
    non_passing_checks: list[dict[str, Any]]
    dc_scale_decisions: list[dict[str, Any]]


class DateRanges(_Resp):
    dataset_id: str
    pipeline_run_id: str
    timestamp_basis: str
    plants: list[dict[str, Any]]
    overall_first_date: date | None
    overall_last_date: date | None
