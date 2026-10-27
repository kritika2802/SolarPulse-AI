"""Dataset catalog models.

The catalog is the single source of truth for *what* we may acquire and *what we know*
about it. Every entry states which facts were verified, how, and when — unverified
fields are explicit rather than silently guessed.
"""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum
from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from solarpulse.domain.exceptions import DatasetNotFoundError

_DATASET_ID = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_KAGGLE_REF = re.compile(r"^[A-Za-z0-9\-_.]+/[A-Za-z0-9\-_.]+$")
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,200}$")


class SourceType(StrEnum):
    KAGGLE_DATASET = "kaggle_dataset"
    KAGGLE_COMPETITION = "kaggle_competition"
    HTTP_API = "http_api"
    LOCAL_FILE = "local_file"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    UNVERIFIED = "unverified"


class FileRole(StrEnum):
    GENERATION = "generation"
    WEATHER_SENSOR = "weather_sensor"
    OTHER = "other"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Verification(_Strict):
    status: VerificationStatus
    verified_on: date | None = None
    method: str
    unverified_fields: list[str] = Field(default_factory=list)


class ExpectedFile(_Strict):
    name: str
    role: FileRole
    plant_label: str | None = None
    size_bytes: int | None = Field(default=None, ge=0)
    expected_columns: list[str] = Field(default_factory=list)
    columns_verified: bool = False

    @field_validator("name")
    @classmethod
    def _safe_name(cls, v: str) -> str:
        if not _SAFE_FILENAME.match(v) or ".." in v:
            raise ValueError(f"unsafe file name: {v!r}")
        return v


class DatasetEntry(_Strict):
    dataset_id: str
    name: str
    publisher: str
    source_type: SourceType
    source_url: HttpUrl
    kaggle_ref: str | None = None
    description: str
    categories: list[str]
    measurement_types: list[str] = Field(default_factory=list)
    time_resolution: str | None = None
    time_coverage: str | None = None
    geographic_coverage: str | None = None
    file_formats: list[str] = Field(default_factory=list)
    approx_download_bytes: int | None = Field(default=None, ge=0)
    license: str
    redistribution_permitted: bool | None = None
    attribution: str
    access_requirements: str
    known_limitations: list[str] = Field(default_factory=list)
    intended_use: str
    download_instructions: str
    downloadable_via_cli: bool = False
    files: list[ExpectedFile] = Field(default_factory=list)
    timestamp_utc_offset_hours: float | None = Field(
        default=None,
        ge=-12,
        le=14,
        description="Offset of the source's naive timestamps from UTC (an assumption if the "
        "publisher does not state it; see timestamp_timezone_note).",
    )
    timestamp_timezone_note: str | None = None
    verification: Verification

    @field_validator("dataset_id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        if not _DATASET_ID.match(v):
            raise ValueError("dataset_id must be snake_case, 3-64 chars")
        return v

    @model_validator(mode="after")
    def _kaggle_ref_rules(self) -> DatasetEntry:
        needs_ref = self.source_type is SourceType.KAGGLE_DATASET
        if needs_ref and not (self.kaggle_ref and _KAGGLE_REF.match(self.kaggle_ref)):
            raise ValueError("kaggle_dataset entries need kaggle_ref '<owner>/<slug>'")
        if self.downloadable_via_cli and self.source_type is not SourceType.KAGGLE_DATASET:
            raise ValueError("only kaggle_dataset entries are CLI-downloadable in this version")
        return self


class Catalog(_Strict):
    version: int
    datasets: list[DatasetEntry]

    @model_validator(mode="after")
    def _unique_ids(self) -> Catalog:
        ids = [d.dataset_id for d in self.datasets]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate dataset_id(s): {sorted(dupes)}")
        return self

    def get(self, dataset_id: str) -> DatasetEntry:
        for entry in self.datasets:
            if entry.dataset_id == dataset_id:
                return entry
        raise DatasetNotFoundError(
            f"Unknown dataset '{dataset_id}'. Known: {', '.join(self.ids())}"
        )

    def ids(self) -> list[str]:
        return [d.dataset_id for d in self.datasets]


def load_catalog(path: Path | None = None) -> Catalog:
    """Load and validate the catalog (packaged YAML by default)."""
    if path is None:
        text = resources.files("solarpulse.catalog").joinpath("datasets.yaml").read_text("utf-8")
    else:
        text = path.read_text(encoding="utf-8")
    return Catalog.model_validate(yaml.safe_load(text))
