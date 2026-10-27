"""A processed SYNTHETIC dataset with known injected faults, shared by analytics tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from solarpulse.catalog.models import Catalog
from solarpulse.ingestion.landing import download_dataset, ingest_to_bronze
from solarpulse.ingestion.sources.kaggle_source import LocalDirectorySource
from solarpulse.ingestion.synthetic_generator import FixtureSpec, PlantSpec, generate_kaggle_like
from solarpulse.processing.pipeline import run_pipeline
from solarpulse.services.context import ServiceContext
from solarpulse.storage.local_storage import LocalStorage

DATASET = "synthetic_solar_fixture"
DERATED_IDX, DERATE_DAYS = 2, (15, 16, 17)
OUTAGE = (4, 18, 11, 8)  # inverter idx 4, day 18, from 11:00 local, 8 x 15 min = 2 h


@pytest.fixture(scope="session")
def analytics_spec() -> FixtureSpec:
    return FixtureSpec(
        days=21,
        plants=[
            PlantSpec(
                "plant_1",
                9000001,
                23.0,
                77.0,
                8,
                "%d-%m-%Y %H:%M",
                dc_scale_factor=10.0,
                derated_inverter=DERATED_IDX,
                derate_factor=0.5,
                derate_days=DERATE_DAYS,
                outage=OUTAGE,
            ),
            PlantSpec("plant_2", 9000002, 17.0, 79.5, 8, "%Y-%m-%d %H:%M:%S"),
        ],
    )


@pytest.fixture(scope="session")
def ctx(
    tmp_path_factory: pytest.TempPathFactory, analytics_spec: FixtureSpec, catalog: Catalog
) -> ServiceContext:
    root = tmp_path_factory.mktemp("analytics")
    src = root / "fixture"
    generate_kaggle_like(src, analytics_spec)
    storage = LocalStorage(root / "data")
    entry = catalog.get(DATASET)
    download_dataset(entry, LocalDirectorySource(src), storage)
    ingest_to_bronze(entry, storage)
    run_pipeline(entry, storage)
    return ServiceContext(storage, DATASET)


@pytest.fixture(scope="session")
def inverter_ids(ctx: ServiceContext) -> dict[str, list[str]]:
    """Inverter ids per plant label in generation order (sorted index != generation order)."""
    import polars as pl

    root = ctx.storage.local_path("bronze")
    assert root is not None
    out: dict[str, list[str]] = {}
    for n, label in ((1, "plant_1"), (2, "plant_2")):
        f = next(Path(root).rglob(f"Plant_{n}_Generation_Data.csv"))
        out[label] = (
            pl.read_csv(f, infer_schema=False)["SOURCE_KEY"].unique(maintain_order=True).to_list()
        )
    return out
