from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from solarpulse.catalog.models import DatasetEntry
from solarpulse.ingestion.synthetic_generator import FixtureSpec
from solarpulse.processing.profiling import profile_dataset, render_markdown


@pytest.fixture(scope="module")
def profile(synthetic_entry: DatasetEntry, synthetic_dir: Path) -> dict[str, Any]:
    files = {p.name: p for p in synthetic_dir.glob("*.csv")}
    return profile_dataset(synthetic_entry, files, "run-1")


def _file(profile: dict[str, Any], name: str) -> dict[str, Any]:
    return next(f for f in profile["files"] if f["file_name"] == name)


def test_schema_matches_catalog(profile: dict[str, Any]) -> None:
    assert all(f["schema_check"]["matches"] for f in profile["files"])


def test_injected_faults_detected(profile: dict[str, Any], fixture_spec: FixtureSpec) -> None:
    gen = _file(profile, "Plant_2_Generation_Data.csv")
    # Duplicates are copies of random rows; at least one survives as an exact duplicate.
    assert 1 <= gen["duplicates"]["full_row"] <= fixture_spec.duplicate_rows
    assert gen["column_profiles"]["AC_POWER"]["numeric"]["negative_count"] >= 1
    intervals = gen["timestamp"]["per_source_key_intervals"]
    assert intervals["modal_interval_minutes"] == 15
    assert intervals["gaps_longer_than_modal"] >= 1  # dropped rows


def test_timestamp_formats_detected_per_plant(profile: dict[str, Any]) -> None:
    assert _file(profile, "Plant_1_Generation_Data.csv")["timestamp"]["detected_format"] == (
        "%d-%m-%Y %H:%M"
    )
    assert _file(profile, "Plant_2_Weather_Sensor_Data.csv")["timestamp"]["detected_format"] == (
        "%Y-%m-%d %H:%M:%S"
    )


def test_dc_ac_scale_issue_flagged_only_where_injected(profile: dict[str, Any]) -> None:
    p1 = _file(profile, "Plant_1_Generation_Data.csv")
    p2 = _file(profile, "Plant_2_Generation_Data.csv")
    assert p1["domain_checks"]["dc_to_ac_ratio"]["median"] == pytest.approx(10.3, rel=0.02)
    assert any("implausible" in x for x in p1["findings"])
    assert not any("DC/AC" in x for x in p2["findings"])


def test_weather_is_plant_level(profile: dict[str, Any]) -> None:
    wx = _file(profile, "Plant_1_Weather_Sensor_Data.csv")
    assert wx["domain_checks"]["plant_level_sensor"] is True
    assert wx["identifiers"]["source_key_count"] == 1
    assert "irradiation_unit_hint" in wx["domain_checks"]


def test_markdown_renders(profile: dict[str, Any]) -> None:
    md = render_markdown(profile)
    assert "# Dataset profile" in md and "Plant_1_Generation_Data.csv" in md
