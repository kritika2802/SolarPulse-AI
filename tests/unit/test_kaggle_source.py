from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from solarpulse.catalog.models import Catalog
from solarpulse.domain.exceptions import CredentialsMissingError, DownloadError
from solarpulse.ingestion.sources.kaggle_source import (
    KaggleDatasetSource,
    kaggle_credentials_present,
)


class FakeRunner:
    def __init__(
        self,
        returncode: int = 0,
        stdout: str = "",
        stderr: str = "",
        files: dict[str, bytes] | None = None,
        exc: Exception | None = None,
    ) -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr
        self.files = files or {}
        self.exc = exc
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((args, kwargs))
        if self.exc:
            raise self.exc
        dest = Path(args[args.index("-p") + 1])
        if self.files:
            with zipfile.ZipFile(dest / "dataset.zip", "w") as zf:
                for name, data in self.files.items():
                    zf.writestr(name, data)
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)


def _source(runner: FakeRunner, creds: str | None = "env:KAGGLE_API_TOKEN") -> KaggleDatasetSource:
    return KaggleDatasetSource(
        runner=runner, credential_check=lambda: creds, executable=lambda: "/usr/bin/kaggle"
    )


@pytest.mark.parametrize(
    ("env", "files", "expected"),
    [
        ({"KAGGLE_API_TOKEN": "x"}, [], "env:KAGGLE_API_TOKEN"),
        ({"KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"}, [], "env:KAGGLE_USERNAME/KAGGLE_KEY"),
        ({}, ["access_token"], "file:access_token"),
        ({}, ["credentials.json"], "file:credentials.json"),
        ({}, ["kaggle.json"], "file:kaggle.json"),
        ({}, [], None),
    ],
)
def test_credential_detection(
    tmp_path: Path, env: dict[str, str], files: list[str], expected: str | None
) -> None:
    (tmp_path / ".kaggle").mkdir()
    for f in files:
        (tmp_path / ".kaggle" / f).write_text("SECRET-VALUE")
    result = kaggle_credentials_present(env=env, home=tmp_path)
    assert result == expected
    assert result is None or "SECRET" not in result  # kind only, never the value


def test_missing_credentials_fails_before_running_cli(tmp_path: Path, catalog: Catalog) -> None:
    runner = FakeRunner()
    with pytest.raises(CredentialsMissingError, match="kaggle auth login"):
        _source(runner, creds=None).fetch(catalog.get("solar_power_generation"), tmp_path)
    assert runner.calls == []


def test_cli_invoked_with_argument_list_and_extracts(tmp_path: Path, catalog: Catalog) -> None:
    runner = FakeRunner(files={"Plant_1_Generation_Data.csv": b"a\n1\n"})
    out = _source(runner).fetch(catalog.get("solar_power_generation"), tmp_path)
    args, kwargs = runner.calls[0]
    assert args[:4] == [
        "/usr/bin/kaggle",
        "datasets",
        "download",
        "anikannal/solar-power-generation-data",
    ]
    assert "shell" not in kwargs and kwargs["timeout"] > 0
    assert [p.name for p in out] == ["Plant_1_Generation_Data.csv"]


def test_unauthorized_maps_to_credentials_error(tmp_path: Path, catalog: Catalog) -> None:
    runner = FakeRunner(returncode=1, stderr="401 - Unauthorized")
    with pytest.raises(CredentialsMissingError):
        _source(runner).fetch(catalog.get("solar_power_generation"), tmp_path)


def test_other_failure_maps_to_download_error(tmp_path: Path, catalog: Catalog) -> None:
    runner = FakeRunner(returncode=1, stderr="lots of output\n404 - Not Found")
    with pytest.raises(DownloadError, match="404 - Not Found"):
        _source(runner).fetch(catalog.get("solar_power_generation"), tmp_path)


def test_timeout_maps_to_download_error(tmp_path: Path, catalog: Catalog) -> None:
    runner = FakeRunner(exc=subprocess.TimeoutExpired(cmd="kaggle", timeout=1))
    with pytest.raises(DownloadError, match="timed out"):
        _source(runner).fetch(catalog.get("solar_power_generation"), tmp_path)


def test_success_without_files_is_an_error(tmp_path: Path, catalog: Catalog) -> None:
    with pytest.raises(DownloadError, match="no files"):
        _source(FakeRunner()).fetch(catalog.get("solar_power_generation"), tmp_path)


@pytest.mark.parametrize("dataset_id", ["short_term_solar_forecasting", "open_meteo_historical"])
def test_non_downloadable_entries_rejected(
    tmp_path: Path, catalog: Catalog, dataset_id: str
) -> None:
    runner = FakeRunner()
    with pytest.raises(DownloadError):
        _source(runner).fetch(catalog.get(dataset_id), tmp_path)
    assert runner.calls == []
