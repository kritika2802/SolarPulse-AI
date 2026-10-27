"""End-to-end local flow through the real CLI (no network, no credentials)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from solarpulse.cli import app

runner = CliRunner()
pytestmark = pytest.mark.integration


def test_list_shows_catalog() -> None:
    result = runner.invoke(app, ["datasets", "list"])
    assert result.exit_code == 0
    assert "solar_power_generation" in result.output


def test_unknown_dataset_exit_code() -> None:
    result = runner.invoke(app, ["datasets", "inspect", "nope"])
    assert result.exit_code == 3


def test_kaggle_download_without_credentials_exit_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for var in ("KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    result = runner.invoke(app, ["datasets", "download", "solar_power_generation"])
    assert result.exit_code == 4
    assert "kaggle auth login" in result.output


def test_profile_before_ingest_exit_code() -> None:
    result = runner.invoke(app, ["datasets", "profile", "synthetic_solar_fixture"])
    assert result.exit_code == 7


def test_full_synthetic_flow(tmp_path: Path) -> None:
    fixture = tmp_path / "fx"
    steps = [
        ["datasets", "generate-synthetic", "--out", str(fixture)],
        ["datasets", "download", "synthetic_solar_fixture", "--from-dir", str(fixture)],
        ["ingest", "--source", "synthetic_solar_fixture"],
        ["datasets", "profile", "synthetic_solar_fixture"],
        ["analyze", "infer-longitude", "synthetic_solar_fixture"],
    ]
    outputs = []
    for args in steps:
        result = runner.invoke(app, args)
        assert result.exit_code == 0, (args, result.output)
        outputs.append(result.stdout)
    assert json.loads(outputs[2])["status"] == "succeeded"
    assert "implausible" in outputs[3]
    assert "77.0" in outputs[4] or "76.9" in outputs[4] or "77.1" in outputs[4]
    again = runner.invoke(app, ["ingest", "--source", "synthetic_solar_fixture"])
    assert json.loads(again.stdout)["status"] == "skipped_identical"
