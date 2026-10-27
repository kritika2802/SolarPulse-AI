from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from solarpulse.catalog.models import Catalog, SourceType, VerificationStatus, load_catalog
from solarpulse.domain.exceptions import DatasetNotFoundError


def test_packaged_catalog_loads_and_ids_are_unique(catalog: Catalog) -> None:
    assert len(catalog.ids()) == len(set(catalog.ids()))
    assert "solar_power_generation" in catalog.ids()


def test_primary_dataset_records_verified_facts(catalog: Catalog) -> None:
    e = catalog.get("solar_power_generation")
    assert e.source_type is SourceType.KAGGLE_DATASET
    assert e.kaggle_ref == "anikannal/solar-power-generation-data"
    assert e.redistribution_permitted is False
    assert e.verification.status is VerificationStatus.PARTIALLY_VERIFIED
    assert set(e.verification.unverified_fields) == {"official_units", "timezone"}
    assert all(f.columns_verified for f in e.files)
    assert {f.name for f in e.files} == {
        "Plant_1_Generation_Data.csv",
        "Plant_1_Weather_Sensor_Data.csv",
        "Plant_2_Generation_Data.csv",
        "Plant_2_Weather_Sensor_Data.csv",
    }
    assert sum(f.size_bytes or 0 for f in e.files) == 11_233_523


def test_unknown_dataset_raises(catalog: Catalog) -> None:
    with pytest.raises(DatasetNotFoundError):
        catalog.get("does_not_exist")


def _entry(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "dataset_id": "abc_dataset",
        "name": "n",
        "publisher": "p",
        "source_type": "kaggle_dataset",
        "source_url": "https://example.org/x",
        "kaggle_ref": "owner/slug",
        "description": "d",
        "categories": ["c"],
        "license": "l",
        "attribution": "a",
        "access_requirements": "r",
        "intended_use": "u",
        "download_instructions": "i",
        "verification": {"status": "unverified", "method": "m"},
    }
    base.update(over)
    return base


@pytest.mark.parametrize(
    "override",
    [
        {"dataset_id": "Bad-Id"},
        {"kaggle_ref": None},
        {"kaggle_ref": "no-slash"},
        {"files": [{"name": "../etc/passwd", "role": "other"}]},
        {"files": [{"name": "/abs.csv", "role": "other"}]},
        {"source_type": "http_api", "downloadable_via_cli": True},
        {"unexpected_field": 1},
    ],
)
def test_invalid_entries_rejected(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Catalog.model_validate({"version": 1, "datasets": [_entry(**override)]})


def test_duplicate_ids_rejected() -> None:
    with pytest.raises(ValidationError):
        Catalog.model_validate({"version": 1, "datasets": [_entry(), _entry()]})


def test_load_from_explicit_path(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("version: 1\ndatasets: []\n")
    assert load_catalog(p).datasets == []
