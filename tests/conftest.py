from __future__ import annotations

from pathlib import Path

import pytest

from solarpulse.catalog.models import Catalog, DatasetEntry, load_catalog
from solarpulse.config.settings import get_settings
from solarpulse.ingestion.synthetic_generator import FixtureSpec, generate_kaggle_like
from solarpulse.storage.local_storage import LocalStorage


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return load_catalog()


@pytest.fixture(scope="session")
def synthetic_entry(catalog: Catalog) -> DatasetEntry:
    return catalog.get("synthetic_solar_fixture")


@pytest.fixture(scope="session")
def fixture_spec() -> FixtureSpec:
    return FixtureSpec()


@pytest.fixture(scope="session")
def synthetic_dir(tmp_path_factory: pytest.TempPathFactory, fixture_spec: FixtureSpec) -> Path:
    out = tmp_path_factory.mktemp("synthetic")
    generate_kaggle_like(out, fixture_spec)
    return out


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOLARPULSE_DATA_ROOT", str(tmp_path / "cli-data"))
    monkeypatch.setenv("SOLARPULSE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SOLARPULSE_STORAGE_BACKEND", "local")
    get_settings.cache_clear()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
