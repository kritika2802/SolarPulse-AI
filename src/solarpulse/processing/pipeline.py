"""Local batch pipeline: bronze -> silver -> gold, with quality gate and run metadata.

Storage layout (all partitioned by the bronze ingestion run => reruns are idempotent)::

    silver/<ds>/<table>/ingest_run=<id>/data.parquet (+ _manifest.json)
    gold/<ds>/<table>/ingest_run=<id>/data.parquet   (+ _manifest.json)
    _metadata/quality/<ds>/<ingest_run>/checks.json
    _metadata/pipeline_runs/<ds>/<pipeline_run_id>.json

Quality gate: if any physical/structural check FAILs, silver (with flags and quarantine) is
still written for investigation, but gold is NOT published and the run is marked failed.
"""

from __future__ import annotations

import io
import json
import logging
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from solarpulse import __version__
from solarpulse.catalog.models import DatasetEntry, FileRole
from solarpulse.domain.exceptions import QualityGateError, SolarPulseError
from solarpulse.ingestion.checksums import sha256_bytes
from solarpulse.ingestion.landing import latest_bronze_local_files
from solarpulse.ingestion.manifests import Clock, new_run_id, utc_now
from solarpulse.processing import gold
from solarpulse.processing.quality_checks import CheckResult, CheckStatus
from solarpulse.processing.quality_config import QualityConfig
from solarpulse.processing.silver import (
    SilverResult,
    build_generation_silver,
    build_weather_silver,
    join_generation_weather,
)
from solarpulse.storage.interfaces import Storage

logger = logging.getLogger(__name__)


class PipelineStatus(StrEnum):
    SUCCEEDED = "succeeded"
    SUCCEEDED_WITH_WARNINGS = "succeeded_with_warnings"
    FAILED = "failed"


class OutputRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layer: str
    table: str
    key: str
    rows: int
    columns: list[str]
    sha256: str


class PipelineRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pipeline_run_id: str
    pipeline_name: str
    dataset_id: str
    ingestion_run_id: str | None = None
    start_time_utc: datetime
    end_time_utc: datetime | None = None
    status: PipelineStatus = PipelineStatus.FAILED
    stages: list[str]
    records_read: int = 0
    records_written: int = 0
    records_quarantined: int = 0
    quality_summary: dict[str, int] = Field(default_factory=dict)
    outputs: list[OutputRecord] = Field(default_factory=list)
    notes: dict[str, Any] = Field(default_factory=dict)
    error_category: str | None = None
    error_message: str | None = None
    code_version: str = __version__


def _parquet_bytes(df: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.write_parquet(buf, compression="zstd", statistics=True)
    return buf.getvalue()


def _write_table(
    storage: Storage,
    layer: str,
    dataset_id: str,
    table: str,
    ingest_run: str,
    df: pl.DataFrame,
    lineage: dict[str, Any],
) -> OutputRecord:
    prefix = f"{layer}/{dataset_id}/{table}/ingest_run={ingest_run}"
    data = _parquet_bytes(df)
    rec = OutputRecord(
        layer=layer,
        table=table,
        key=f"{prefix}/data.parquet",
        rows=df.height,
        columns=df.columns,
        sha256=sha256_bytes(data),
    )
    storage.write_bytes(rec.key, data)
    storage.write_bytes(
        f"{prefix}/_manifest.json",
        json.dumps(
            {**rec.model_dump(), "schema": {c: str(t) for c, t in df.schema.items()}, **lineage},
            indent=2,
            default=str,
        ).encode(),
    )
    return rec


def read_table(
    storage: Storage, layer: str, dataset_id: str, table: str, ingest_run: str
) -> pl.DataFrame:
    key = f"{layer}/{dataset_id}/{table}/ingest_run={ingest_run}/data.parquet"
    return pl.read_parquet(io.BytesIO(storage.read_bytes(key)))


def _concat(frames: list[pl.DataFrame]) -> pl.DataFrame:
    return pl.concat(frames, how="vertical") if frames else pl.DataFrame()


def run_pipeline(
    entry: DatasetEntry,
    storage: Storage,
    cfg: QualityConfig | None = None,
    stages: tuple[str, ...] = ("silver", "gold"),
    clock: Clock = utc_now,
    cache_dir: Path | None = None,
) -> PipelineRun:
    cfg = cfg or QualityConfig()
    run = PipelineRun(
        pipeline_run_id=new_run_id(clock),
        pipeline_name=f"{entry.dataset_id}_{'_'.join(stages)}",
        dataset_id=entry.dataset_id,
        start_time_utc=clock(),
        stages=list(stages),
    )
    meta_key = f"_metadata/pipeline_runs/{entry.dataset_id}/{run.pipeline_run_id}.json"
    try:
        ingest, local_files = latest_bronze_local_files(storage, entry.dataset_id, cache_dir)
        run.ingestion_run_id = ingest.ingestion_run_id
        offset = entry.timestamp_utc_offset_hours
        if offset is None:
            raise SolarPulseError(f"catalog entry {entry.dataset_id} has no timestamp offset")
        run.notes["timestamp_offset_hours"] = offset
        run.notes["timestamp_note"] = entry.timestamp_timezone_note

        gen_results: list[SilverResult] = []
        wx_results: list[SilverResult] = []
        for spec in entry.files:
            path = local_files.get(spec.name)
            if path is None:
                raise SolarPulseError(f"bronze file missing: {spec.name}")
            if spec.role is FileRole.GENERATION:
                gen_results.append(
                    build_generation_silver(
                        path, ingest.ingestion_run_id, spec.plant_label, offset, cfg
                    )
                )
            elif spec.role is FileRole.WEATHER_SENSOR:
                wx_results.append(
                    build_weather_silver(
                        path, ingest.ingestion_run_id, spec.plant_label, offset, cfg
                    )
                )

        gen = _concat([r.data for r in gen_results])
        wx = _concat([r.data for r in wx_results])
        q_gen = _concat([r.quarantine for r in gen_results])
        q_wx = _concat([r.quarantine for r in wx_results])
        joined, join_check = join_generation_weather(gen, wx, cfg)
        checks: list[CheckResult] = [c for r in gen_results + wx_results for c in r.checks]
        checks.append(join_check)
        run.notes["dc_scale"] = [d for r in gen_results for d in r.notes.get("dc_scale", [])]

        run.records_read = sum(f.row_count or 0 for f in ingest.files)
        run.records_quarantined = q_gen.height + q_wx.height
        lineage = {
            "pipeline_run_id": run.pipeline_run_id,
            "ingestion_run_id": ingest.ingestion_run_id,
            "bronze_files": {f.file_name: f.sha256 for f in ingest.files},
        }
        ds, ir = entry.dataset_id, ingest.ingestion_run_id
        silver_tables = {
            "generation": gen,
            "weather": wx,
            "telemetry_joined": joined,
            "quarantine_generation": q_gen,
            "quarantine_weather": q_wx,
        }
        for name, df in silver_tables.items():
            run.outputs.append(_write_table(storage, "silver", ds, name, ir, df, lineage))
        if gen.height + q_gen.height + wx.height + q_wx.height != run.records_read:
            raise SolarPulseError("row conservation violated across silver + quarantine")

        storage.write_bytes(
            f"_metadata/quality/{ds}/{ir}/checks.json",
            json.dumps([c.model_dump(mode="json") for c in checks], indent=2).encode(),
        )
        summary = {s.value: sum(1 for c in checks if c.status is s) for s in CheckStatus}
        run.quality_summary = summary
        failed = [c for c in checks if c.status is CheckStatus.FAIL]
        if failed:
            raise QualityGateError(
                "quality gate failed: " + "; ".join(f"{c.check_id}@{c.table}" for c in failed)
            )

        if "gold" in stages:
            inv_daily = gold.daily_inverter_generation(gen, cfg)
            wx_daily = gold.daily_weather(wx, cfg)
            plant_daily = gold.daily_plant_generation(inv_daily, wx_daily, cfg)
            plant_15 = gold.plant_interval_features(joined)
            corr = gold.weather_generation_correlation(plant_15, cfg)
            anomaly = gold.inverter_anomaly_features(joined, cfg)
            features, fc_spec = gold.forecasting_features(plant_daily)
            gold_tables = {
                "daily_inverter_generation": inv_daily,
                "daily_plant_generation": plant_daily,
                "plant_interval_features": plant_15,
                "weather_generation_correlation": corr,
                "inverter_anomaly_features": anomaly,
                "forecasting_features": features,
            }
            for name, df in gold_tables.items():
                extra = {"forecasting_spec": fc_spec} if name == "forecasting_features" else {}
                run.outputs.append(_write_table(storage, "gold", ds, name, ir, df, lineage | extra))

        run.records_written = sum(
            o.rows
            for o in run.outputs
            if o.layer == "silver" and o.table in ("generation", "weather")
        )
        run.status = (
            PipelineStatus.SUCCEEDED_WITH_WARNINGS
            if summary.get("warn")
            else PipelineStatus.SUCCEEDED
        )
        return run
    except SolarPulseError as exc:
        run.status = PipelineStatus.FAILED
        run.error_category = type(exc).__name__
        run.error_message = str(exc)
        raise
    finally:
        run.end_time_utc = clock()
        storage.write_bytes(meta_key, run.model_dump_json(indent=2).encode())


def list_pipeline_runs(storage: Storage, dataset_id: str) -> list[PipelineRun]:
    runs = [
        PipelineRun.model_validate_json(storage.read_bytes(k))
        for k in storage.list_keys(f"_metadata/pipeline_runs/{dataset_id}")
    ]
    return sorted(runs, key=lambda r: (r.start_time_utc, r.pipeline_run_id))
