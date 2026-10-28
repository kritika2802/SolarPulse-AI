"""Whole flow on the ADLS backend (SDK fake): acquisition -> bronze -> silver/gold -> MCP tool.
Proves business logic is storage-agnostic. No Azure account or network needed."""

from __future__ import annotations

from pathlib import Path

import anyio
import pytest
from mcp import Client

from solarpulse.catalog.models import DatasetEntry
from solarpulse.ingestion.landing import download_dataset, ingest_to_bronze
from solarpulse.ingestion.sources.kaggle_source import LocalDirectorySource
from solarpulse.mcp_server.server import create_server
from solarpulse.processing.pipeline import run_pipeline
from solarpulse.services.context import ServiceContext
from solarpulse.storage.local_storage import LocalStorage

pytest.importorskip("azure.core", reason="optional 'azure' extra not installed")
from solarpulse.analytics.repository import GoldRepository
from solarpulse.storage.adls_storage import AdlsStorage
from tests.fakes.adls import FakeDataLakeService

pytestmark = pytest.mark.integration


def _process(storage: object, entry: DatasetEntry, src: Path, cache: Path) -> None:
    download_dataset(entry, LocalDirectorySource(src), storage)  # type: ignore[arg-type]
    ingest_to_bronze(entry, storage)  # type: ignore[arg-type]
    run_pipeline(entry, storage, cache_dir=cache)  # type: ignore[arg-type]


def _summary(storage: object, cache: Path) -> dict[str, object]:
    ctx = ServiceContext(storage, "synthetic_solar_fixture")  # type: ignore[arg-type]
    ctx._repo = GoldRepository(storage, "synthetic_solar_fixture", cache_dir=cache)  # type: ignore[arg-type]

    async def main() -> dict[str, object]:
        async with Client(create_server(ctx)) as c:
            r = await c.call_tool(
                "get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-05-22"}
            )
            assert not r.is_error, r.content[0].text
            return dict(r.structured_content)

    return anyio.run(main)


def test_adls_backend_matches_local(
    synthetic_entry: DatasetEntry, synthetic_dir: Path, tmp_path: Path
) -> None:
    svc = FakeDataLakeService()
    adls = AdlsStorage(svc, "solarpulse", "dev")
    _process(adls, synthetic_entry, synthetic_dir, tmp_path / "cache-adls")
    local = LocalStorage(tmp_path / "local")
    _process(local, synthetic_entry, synthetic_dir, tmp_path / "cache-local")

    remote_keys = adls.list_keys("")
    assert any(k.startswith("bronze/") for k in remote_keys)
    assert any(k.startswith("gold/") and k.endswith("data.parquet") for k in remote_keys)
    assert all(not k.endswith(".tmp") for k in svc.file_systems["solarpulse"].files)

    a = _summary(adls, tmp_path / "cache-adls")
    b = _summary(local, tmp_path / "cache-local")
    for k in ("total_energy_kwh", "expected_energy_kwh", "days_with_data", "assets_included"):
        assert a[k] == b[k], k
    # Remote gold files were materialised in the cache, verified by checksum.
    assert list((tmp_path / "cache-adls").glob("*.parquet"))
