"""Raw landing (download) and bronze ingestion.

Layout (logical storage keys)::

    raw/<dataset_id>/<download_id>/<file>                 transient landing copy
    raw/<dataset_id>/<download_id>/_download_manifest.json  written LAST = completeness marker
    bronze/<dataset_id>/ingest_run=<run_id>/<file>        immutable, byte-identical source copy
    _metadata/downloads/<dataset_id>/<download_id>.json
    _metadata/ingestion_runs/<dataset_id>/<run_id>.json

Why both raw and bronze? Raw is "what the last download produced"; bronze is the curated,
immutable history with lineage. Bronze ingestion is idempotent: a dataset fingerprint
(sha256 over sorted file checksums) detects identical content and records a
``skipped_identical`` run instead of storing a second copy.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from pathlib import Path

import polars as pl

from solarpulse.catalog.models import DatasetEntry
from solarpulse.domain.exceptions import DataNotAvailableError, IntegrityError, SolarPulseError
from solarpulse.ingestion.checksums import sha256_bytes, sha256_file
from solarpulse.ingestion.manifests import (
    Clock,
    DownloadManifest,
    FileRecord,
    IngestionRun,
    RunStatus,
    new_run_id,
    utc_now,
)
from solarpulse.ingestion.sources.base import AcquisitionSource
from solarpulse.storage.interfaces import Storage

logger = logging.getLogger(__name__)

DOWNLOAD_MANIFEST = "_download_manifest.json"


def _count_csv_rows(path: Path) -> int | None:
    if path.suffix.lower() != ".csv":
        return None
    return int(pl.scan_csv(path, infer_schema=False).select(pl.len()).collect().item())


def _file_records(entry: DatasetEntry, paths: list[Path]) -> list[FileRecord]:
    expected = {f.name: f for f in entry.files}
    records = []
    for p in paths:
        exp = expected.get(p.name)
        size = p.stat().st_size
        records.append(
            FileRecord(
                file_name=p.name,
                size_bytes=size,
                sha256=sha256_file(p),
                row_count=_count_csv_rows(p),
                expected_by_catalog=exp is not None,
                catalog_size_bytes=exp.size_bytes if exp else None,
                size_matches_catalog=(exp.size_bytes == size) if exp and exp.size_bytes else None,
            )
        )
    return records


def fingerprint(files: list[FileRecord]) -> str:
    lines = sorted(f"{f.file_name}:{f.sha256}" for f in files)
    return sha256_bytes("\n".join(lines).encode())


def _write_json(storage: Storage, key: str, model: DownloadManifest | IngestionRun) -> None:
    storage.write_bytes(key, model.model_dump_json(indent=2).encode())


def download_dataset(
    entry: DatasetEntry, source: AcquisitionSource, storage: Storage, clock: Clock = utc_now
) -> DownloadManifest:
    """Fetch via ``source`` into a private temp dir, validate, then promote to raw/."""
    download_id = new_run_id(clock)
    manifest = DownloadManifest(
        download_id=download_id,
        dataset_id=entry.dataset_id,
        source=source.name,
        source_url=str(entry.source_url),
        started_at_utc=clock(),
        status=RunStatus.FAILED,
    )
    meta_key = f"_metadata/downloads/{entry.dataset_id}/{download_id}.json"
    staging = Path(tempfile.mkdtemp(prefix="solarpulse-dl-"))
    try:
        paths = source.fetch(entry, staging)
        names = {p.name for p in paths}
        if len(names) != len(paths):
            raise IntegrityError("download contains duplicate file names in different folders")
        manifest.files = _file_records(entry, paths)
        manifest.missing_expected_files = sorted({f.name for f in entry.files} - names)
        manifest.unexpected_files = sorted(names - {f.name for f in entry.files})
        if manifest.missing_expected_files:
            raise IntegrityError(
                f"expected files missing: {', '.join(manifest.missing_expected_files)}"
            )
        for rec in manifest.files:
            if rec.size_matches_catalog is False:
                manifest.warnings.append(
                    f"{rec.file_name}: size {rec.size_bytes} differs from catalog "
                    f"{rec.catalog_size_bytes} (dataset may have been updated)"
                )
        prefix = f"raw/{entry.dataset_id}/{download_id}"
        for p in paths:
            storage.upload_file(p, f"{prefix}/{p.name}")
        manifest.status = RunStatus.SUCCEEDED
        manifest.completed_at_utc = clock()
        _write_json(storage, f"{prefix}/{DOWNLOAD_MANIFEST}", manifest)  # completeness marker
        return manifest
    except SolarPulseError as exc:
        manifest.error_category = type(exc).__name__
        manifest.error_message = str(exc)
        manifest.completed_at_utc = clock()
        raise
    finally:
        _write_json(storage, meta_key, manifest)
        shutil.rmtree(staging, ignore_errors=True)


def latest_download(storage: Storage, dataset_id: str) -> DownloadManifest:
    keys = [k for k in storage.list_keys(f"raw/{dataset_id}") if k.endswith(DOWNLOAD_MANIFEST)]
    if not keys:
        raise DataNotAvailableError(
            f"No completed download for '{dataset_id}'. "
            f"Run: solarpulse datasets download {dataset_id}"
        )
    manifests = [DownloadManifest.model_validate_json(storage.read_bytes(k)) for k in keys]
    return max(manifests, key=lambda m: (m.completed_at_utc or m.started_at_utc, m.download_id))


def list_ingestion_runs(storage: Storage, dataset_id: str) -> list[IngestionRun]:
    keys = storage.list_keys(f"_metadata/ingestion_runs/{dataset_id}")
    runs = [IngestionRun.model_validate_json(storage.read_bytes(k)) for k in keys]
    return sorted(runs, key=lambda r: (r.started_at_utc, r.ingestion_run_id))


def ingest_to_bronze(entry: DatasetEntry, storage: Storage, clock: Clock = utc_now) -> IngestionRun:
    """Copy the latest complete raw download to bronze, verifying checksums. Idempotent."""
    run_id = new_run_id(clock)
    run = IngestionRun(
        ingestion_run_id=run_id,
        dataset_id=entry.dataset_id,
        source_url=str(entry.source_url),
        download_id=None,
        started_at_utc=clock(),
        status=RunStatus.FAILED,
    )
    meta_key = f"_metadata/ingestion_runs/{entry.dataset_id}/{run_id}.json"
    try:
        dl = latest_download(storage, entry.dataset_id)
        run.download_id = dl.download_id
        raw_prefix = f"raw/{entry.dataset_id}/{dl.download_id}"
        for rec in dl.files:  # re-verify: raw files must not have changed since download
            data_path = storage.local_path(f"{raw_prefix}/{rec.file_name}")
            actual = (
                sha256_file(data_path)
                if data_path is not None
                else sha256_bytes(storage.read_bytes(f"{raw_prefix}/{rec.file_name}"))
            )
            if actual != rec.sha256:
                raise IntegrityError(f"checksum mismatch for raw file {rec.file_name}")
        run.files = dl.files
        run.dataset_fingerprint = fingerprint(dl.files)

        previous = [
            r
            for r in list_ingestion_runs(storage, entry.dataset_id)
            if r.status is RunStatus.SUCCEEDED and r.dataset_fingerprint == run.dataset_fingerprint
        ]
        if previous:
            run.status = RunStatus.SKIPPED_IDENTICAL
            run.identical_to_run_id = previous[-1].ingestion_run_id
            run.bronze_prefix = previous[-1].bronze_prefix
            logger.info("identical content already in bronze", extra={"run_id": run_id})
        else:
            bronze_prefix = f"bronze/{entry.dataset_id}/ingest_run={run_id}"
            for rec in dl.files:
                src = storage.local_path(f"{raw_prefix}/{rec.file_name}")
                if src is not None:
                    storage.upload_file(src, f"{bronze_prefix}/{rec.file_name}")
                else:
                    storage.write_bytes(
                        f"{bronze_prefix}/{rec.file_name}",
                        storage.read_bytes(f"{raw_prefix}/{rec.file_name}"),
                    )
            run.bronze_prefix = bronze_prefix
            run.status = RunStatus.SUCCEEDED
        run.completed_at_utc = clock()
        return run
    except SolarPulseError as exc:
        run.error_category = type(exc).__name__
        run.error_message = str(exc)
        run.completed_at_utc = clock()
        raise
    finally:
        _write_json(storage, meta_key, run)


def latest_bronze_files(storage: Storage, dataset_id: str) -> tuple[IngestionRun, dict[str, str]]:
    """Return the latest successful/identical run and a ``file_name -> storage key`` map."""
    runs = [
        r
        for r in list_ingestion_runs(storage, dataset_id)
        if r.status in (RunStatus.SUCCEEDED, RunStatus.SKIPPED_IDENTICAL) and r.bronze_prefix
    ]
    if not runs:
        raise DataNotAvailableError(
            f"No bronze data for '{dataset_id}'. Run: solarpulse ingest --source {dataset_id}"
        )
    run = runs[-1]
    return run, {f.file_name: f"{run.bronze_prefix}/{f.file_name}" for f in run.files}


def latest_bronze_local_files(
    storage: Storage, dataset_id: str, cache_dir: Path | None = None
) -> tuple[IngestionRun, dict[str, Path]]:
    """Latest bronze files as local paths, each verified against its manifest SHA-256.

    Local storage returns the real files; remote storage (ADLS) downloads into ``cache_dir``.
    """
    from solarpulse.config.settings import get_settings
    from solarpulse.storage.cache import local_copy

    run, keys = latest_bronze_files(storage, dataset_id)
    cache = cache_dir or get_settings().cache_dir
    sums = {f.file_name: f.sha256 for f in run.files}
    return run, {n: local_copy(storage, k, cache, sums.get(n)) for n, k in keys.items()}


def dump_json(obj: object) -> str:
    return json.dumps(obj, indent=2, default=str)
