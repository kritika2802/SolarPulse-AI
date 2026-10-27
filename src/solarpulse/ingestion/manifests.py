"""Lineage records for downloads and ingestion runs (stored apart from the data)."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from solarpulse import __version__

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_run_id(clock: Clock = utc_now) -> str:
    return f"{clock().strftime('%Y%m%dT%H%M%S%fZ')}-{secrets.token_hex(3)}"


class RunStatus(StrEnum):
    SUCCEEDED = "succeeded"
    SKIPPED_IDENTICAL = "skipped_identical"
    FAILED = "failed"


class FileRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str
    size_bytes: int
    sha256: str
    row_count: int | None = None
    expected_by_catalog: bool
    catalog_size_bytes: int | None = None
    size_matches_catalog: bool | None = None


class DownloadManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    download_id: str
    dataset_id: str
    source: str
    source_url: str
    started_at_utc: datetime
    completed_at_utc: datetime | None = None
    status: RunStatus
    files: list[FileRecord] = Field(default_factory=list)
    missing_expected_files: list[str] = Field(default_factory=list)
    unexpected_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_category: str | None = None
    error_message: str | None = None
    code_version: str = __version__


class IngestionRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingestion_run_id: str
    dataset_id: str
    source_url: str
    download_id: str | None
    started_at_utc: datetime
    completed_at_utc: datetime | None = None
    status: RunStatus
    dataset_fingerprint: str | None = None
    bronze_prefix: str | None = None
    identical_to_run_id: str | None = None
    files: list[FileRecord] = Field(default_factory=list)
    error_category: str | None = None
    error_message: str | None = None
    code_version: str = __version__
