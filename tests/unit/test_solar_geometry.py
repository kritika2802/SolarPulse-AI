from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from solarpulse.analytics.location_inference import infer_plant_longitudes
from solarpulse.analytics.solar_geometry import (
    cos_zenith,
    equation_of_time_minutes,
    infer_longitude,
    longitude_from_noon,
)
from solarpulse.catalog.models import DatasetEntry
from solarpulse.domain.exceptions import InferenceError
from solarpulse.ingestion.synthetic_generator import FixtureSpec


@pytest.mark.parametrize(
    ("doy", "expected", "tol"),
    [(42, -14.2, 0.6), (306, 16.4, 0.6), (135, 3.6, 0.6), (169, -0.9, 0.6)],
)
def test_equation_of_time_reference_values(doy: int, expected: float, tol: float) -> None:
    assert equation_of_time_minutes(doy) == pytest.approx(expected, abs=tol)


def test_noon_longitude_round_trip() -> None:
    # Solar noon at Greenwich on an equinox-ish day with UTC clock ~= 12:00 - EoT.
    doy = 80
    noon = 720 - equation_of_time_minutes(doy)
    assert longitude_from_noon(noon, doy, 0.0) == pytest.approx(0.0, abs=1e-9)
    # 82.5°E is IST's reference meridian: noon on IST clock ~ 12:00 - EoT.
    assert longitude_from_noon(noon, doy, 5.5) == pytest.approx(82.5, abs=1e-9)


def test_sun_is_highest_near_computed_noon() -> None:
    day = datetime(2020, 6, 1)
    samples = [day + timedelta(minutes=m) for m in range(0, 24 * 60)]
    best = max(samples, key=lambda t: cos_zenith(t, 20.0, 77.0, 5.5))
    noon_min = best.hour * 60 + best.minute
    assert longitude_from_noon(noon_min, 153, 5.5) == pytest.approx(77.0, abs=0.3)


def test_infers_known_longitudes_from_synthetic_fixture(
    synthetic_entry: DatasetEntry, synthetic_dir: Path, fixture_spec: FixtureSpec
) -> None:
    files = {p.name: p for p in synthetic_dir.glob("*.csv")}
    results = infer_plant_longitudes(synthetic_entry, files)
    truth = {p.label: p.longitude for p in fixture_spec.plants}
    for r in results:
        assert r["label"] == "inferred"
        assert r["longitude_deg"] == pytest.approx(truth[r["plant_label"]], abs=0.3)
        assert r["within_india_range"]
        assert r["systematic_uncertainty_deg"] == pytest.approx(1.875)
        assert "not inferred" in r["latitude"]
        # The injected overcast day is excluded.
        assert r["n_days_used"] == r["n_days_total"] - len(fixture_spec.overcast_days)


def test_requires_three_usable_days() -> None:
    ts = [datetime(2020, 5, 15) + timedelta(minutes=15 * i) for i in range(96 * 2)]
    df = pl.DataFrame({"ts_local": ts, "irradiance": [1.0] * len(ts)})
    with pytest.raises(InferenceError):
        infer_longitude(df)


def test_never_positive_irradiance_rejected() -> None:
    ts = [datetime(2020, 5, 15) + timedelta(minutes=15 * i) for i in range(96 * 4)]
    df = pl.DataFrame({"ts_local": ts, "irradiance": [0.0] * len(ts)})
    with pytest.raises(InferenceError, match="never positive"):
        infer_longitude(df)
