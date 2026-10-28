"""Read-only dataset discovery and ingestion observability."""

from __future__ import annotations

import json
from typing import Any

import polars as pl

from solarpulse.catalog.models import DatasetEntry, load_catalog
from solarpulse.domain.exceptions import DataNotAvailableError
from solarpulse.domain.models import (
    MAX_INGESTION_RUNS,
    DataQualitySummary,
    DatasetList,
    DatasetProfile,
    DatasetRequest,
    DatasetSummary,
    DateRanges,
    FileProfileSummary,
    IngestionRunSummary,
    IngestionStatus,
    IngestionStatusRequest,
)
from solarpulse.ingestion.landing import list_ingestion_runs
from solarpulse.ingestion.manifests import DownloadManifest, RunStatus
from solarpulse.processing.pipeline import PipelineStatus, list_pipeline_runs
from solarpulse.services.context import ServiceContext
from solarpulse.storage.interfaces import Storage


def _entry(dataset_id: str) -> DatasetEntry:
    return load_catalog().get(dataset_id)  # raises DatasetNotFoundError for unknown ids


def _local_status(storage: Storage, dataset_id: str) -> dict[str, Any]:
    ingests = list_ingestion_runs(storage, dataset_id)
    runs = list_pipeline_runs(storage, dataset_id)
    ok_ingest = [
        r for r in ingests if r.status in (RunStatus.SUCCEEDED, RunStatus.SKIPPED_IDENTICAL)
    ]
    ok_runs = [r for r in runs if r.status is not PipelineStatus.FAILED]
    return {
        "downloaded": bool(storage.list_keys(f"raw/{dataset_id}")),
        "ingested_to_bronze": bool(ok_ingest),
        "processed_to_gold": any(any(o.layer == "gold" for o in r.outputs) for r in ok_runs),
        "latest_ingestion_run_id": ok_ingest[-1].ingestion_run_id if ok_ingest else None,
        "latest_pipeline_run_id": runs[-1].pipeline_run_id if runs else None,
        "latest_pipeline_status": runs[-1].status.value if runs else None,
    }


def list_available_datasets(ctx: ServiceContext) -> DatasetList:
    out = []
    for e in load_catalog().datasets:
        out.append(
            DatasetSummary(
                dataset_id=e.dataset_id,
                name=e.name,
                source_type=e.source_type.value,
                source_url=str(e.source_url),
                license=e.license,
                redistribution_permitted=e.redistribution_permitted,
                verification_status=e.verification.status.value,
                unverified_fields=e.verification.unverified_fields,
                downloadable_via_cli=e.downloadable_via_cli,
                local_status=_local_status(ctx.storage, e.dataset_id),
                known_limitations=e.known_limitations[:10],
            )
        )
    return DatasetList(served_dataset_id=ctx.dataset_id, datasets=out)


def get_dataset_profile(ctx: ServiceContext, req: DatasetRequest) -> DatasetProfile:
    _entry(req.dataset_id)
    keys = [
        k
        for k in ctx.storage.list_keys(f"_metadata/profiles/{req.dataset_id}")
        if k.endswith("profile.json")
    ]
    if not keys:
        raise DataNotAvailableError(
            f"No profile for '{req.dataset_id}'. Run: solarpulse datasets profile {req.dataset_id}"
        )
    profiles = [json.loads(ctx.storage.read_bytes(k)) for k in keys]
    p = max(profiles, key=lambda x: x.get("profiled_at_utc", ""))
    files = []
    for f in p["files"]:
        ts = f.get("timestamp") or {}
        per_key = ts.get("per_source_key_intervals") or ts.get("dataset_level_intervals") or {}
        files.append(
            FileProfileSummary(
                file_name=f["file_name"],
                role=f["role"],
                row_count=f["row_count"],
                columns=f["columns"],
                schema_matches_catalog=(f.get("schema_check") or {}).get("matches"),
                timestamp_format=ts.get("detected_format"),
                timestamp_ambiguous=ts.get("ambiguous"),
                first_timestamp_local=ts.get("min"),
                last_timestamp_local=ts.get("max"),
                modal_interval_minutes=per_key.get("modal_interval_minutes"),
                duplicate_rows=int(f["duplicates"]["full_row"]),
                identifiers={
                    k: v for k, v in f["identifiers"].items() if k != "source_keys_per_plant"
                },
                domain_checks=f.get("domain_checks", {}),
                findings=f.get("findings", [])[:20],
            )
        )
    return DatasetProfile(
        dataset_id=req.dataset_id,
        ingestion_run_id=p.get("ingestion_run_id") or "",
        profiled_at_utc=p["profiled_at_utc"],
        files=files,
    )


def get_ingestion_status(ctx: ServiceContext, req: IngestionStatusRequest) -> IngestionStatus:
    _entry(req.dataset_id)
    runs = list_ingestion_runs(ctx.storage, req.dataset_id)
    recent = list(reversed(runs))[: min(req.limit, MAX_INGESTION_RUNS)]
    ok = [r for r in runs if r.status is RunStatus.SUCCEEDED]
    dl_keys = ctx.storage.list_keys(f"_metadata/downloads/{req.dataset_id}")
    downloads = sorted(
        (DownloadManifest.model_validate_json(ctx.storage.read_bytes(k)) for k in dl_keys),
        key=lambda m: m.started_at_utc,
        reverse=True,
    )[: req.limit]
    return IngestionStatus(
        dataset_id=req.dataset_id,
        total_runs=len(runs),
        returned_runs=len(recent),
        latest_successful_run_id=ok[-1].ingestion_run_id if ok else None,
        runs=[
            IngestionRunSummary(
                ingestion_run_id=r.ingestion_run_id,
                status=r.status.value,
                started_at_utc=r.started_at_utc,
                completed_at_utc=r.completed_at_utc,
                download_id=r.download_id,
                dataset_fingerprint=r.dataset_fingerprint,
                identical_to_run_id=r.identical_to_run_id,
                files=[
                    {
                        "file_name": f.file_name,
                        "size_bytes": f.size_bytes,
                        "sha256": f.sha256,
                        "row_count": f.row_count,
                    }
                    for f in r.files
                ],
                error_category=r.error_category,
                error_message=r.error_message,
            )
            for r in recent
        ],
        downloads=[
            {
                "download_id": d.download_id,
                "status": d.status.value,
                "source": d.source,
                "started_at_utc": d.started_at_utc,
                "files": len(d.files),
                "warnings": d.warnings[:10],
                "error_category": d.error_category,
                "error_message": d.error_message,
            }
            for d in downloads
        ],
    )


def get_data_quality_summary(ctx: ServiceContext, req: DatasetRequest) -> DataQualitySummary:
    _entry(req.dataset_id)
    runs = [r for r in list_pipeline_runs(ctx.storage, req.dataset_id) if r.ingestion_run_id]
    if not runs:
        raise DataNotAvailableError(
            f"No pipeline runs for '{req.dataset_id}'. "
            f"Run: solarpulse process --dataset {req.dataset_id}"
        )
    run = runs[-1]
    key = f"_metadata/quality/{req.dataset_id}/{run.ingestion_run_id}/checks.json"
    checks = json.loads(ctx.storage.read_bytes(key)) if ctx.storage.exists(key) else []
    counts: dict[str, int] = {}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return DataQualitySummary(
        dataset_id=req.dataset_id,
        pipeline_run_id=run.pipeline_run_id,
        ingestion_run_id=run.ingestion_run_id or "",
        pipeline_status=run.status.value,
        status_counts=counts,
        non_passing_checks=[
            {
                k: c[k]
                for k in (
                    "status",
                    "check_id",
                    "kind",
                    "table",
                    "rows_affected",
                    "fraction",
                    "description",
                )
            }
            for c in checks
            if c["status"] != "pass"
        ],
        dc_scale_decisions=run.notes.get("dc_scale", []),
    )


def get_available_date_ranges(ctx: ServiceContext, req: DatasetRequest) -> DateRanges:
    _entry(req.dataset_id)
    sub = ServiceContext(ctx.storage, req.dataset_id) if req.dataset_id != ctx.dataset_id else ctx
    repo = sub.repo
    cov = repo.coverage
    if cov.first_date is None or cov.last_date is None:
        raise DataNotAvailableError(f"No gold data for '{req.dataset_id}'")
    daily = repo.daily_plant(cov.first_date, cov.last_date)
    plants = (
        daily.group_by("plant_id", "plant_label")
        .agg(
            pl.col("date_local").min().alias("first_date"),
            pl.col("date_local").max().alias("last_date"),
            pl.len().alias("days_with_data"),
            pl.col("is_complete_day").sum().alias("complete_days"),
            pl.col("date_local")
            .filter(~pl.col("is_complete_day"))
            .sort()
            .alias("incomplete_dates"),
        )
        .sort("plant_id")
    )
    return DateRanges(
        dataset_id=req.dataset_id,
        pipeline_run_id=cov.pipeline_run_id,
        timestamp_basis="local plant dates (source clock; assumed UTC+5:30)",
        plants=[
            {**r, "incomplete_dates": [str(d) for d in r["incomplete_dates"]]}
            for r in plants.iter_rows(named=True)
        ],
        overall_first_date=cov.first_date,
        overall_last_date=cov.last_date,
    )


__all__ = [
    "get_available_date_ranges",
    "get_data_quality_summary",
    "get_dataset_profile",
    "get_ingestion_status",
    "list_available_datasets",
]
