from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from solarpulse.analytics.expected import fit_expected_model
from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.exceptions import AssetNotFoundError, DataNotAvailableError
from solarpulse.domain.models import ComparePerformanceRequest, EnergySummaryRequest
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import compare_asset_performance, get_energy_summary
from solarpulse.storage.local_storage import LocalStorage
from tests.analytics.conftest import DERATE_DAYS, DERATED_IDX

START, END = date(2020, 5, 15), date(2020, 6, 4)


def test_summary_matches_gold(ctx: ServiceContext) -> None:
    s = get_energy_summary(ctx, EnergySummaryRequest(start_date=START, end_date=END))
    gold = ctx.repo.daily_plant(START, END)
    assert s.total_energy_kwh == pytest.approx(float(gold["energy_ac_kwh"].sum()), rel=1e-6)
    assert s.assets_included == 2 and s.days_with_data == 21
    assert s.expected_energy_kwh is not None and s.variance_pct is not None
    assert abs(s.variance_pct) < 5  # clear-sky synthetic follows the model closely


def test_empty_and_out_of_coverage_ranges(ctx: ServiceContext) -> None:
    s = get_energy_summary(
        ctx, EnergySummaryRequest(start_date=date(2021, 1, 1), end_date=date(2021, 1, 31))
    )
    assert s.total_energy_kwh is None and s.assets_included == 0
    codes = {w.code for w in s.data_quality_warnings}
    assert {"no_data", "range_outside_coverage"} <= codes


def test_inverter_summary_uses_peer_basis(
    ctx: ServiceContext, inverter_ids: dict[str, list[str]]
) -> None:
    inv = inverter_ids["plant_1"][DERATED_IDX]
    s = get_energy_summary(ctx, EnergySummaryRequest(start_date=START, end_date=END, asset_id=inv))
    assert s.asset_type and s.asset_type.value == "inverter"
    assert s.expected_basis and "peer" in s.expected_basis
    assert s.variance_kwh is not None and s.variance_kwh < 0  # derated on 3 days


def test_unknown_asset(ctx: ServiceContext) -> None:
    with pytest.raises(AssetNotFoundError):
        get_energy_summary(
            ctx, EnergySummaryRequest(start_date=START, end_date=END, asset_id="nope")
        )


def test_expected_model_recovers_generator_physics(ctx: ServiceContext) -> None:
    full = ctx.repo.plant_intervals(START, END)
    m = fit_expected_model(full, 9000002)
    # Generator: AC = 1.2 * GHI[W/m2] * (1 - 0.004 * (T_module - 25)) per inverter.
    assert m.temperature_coefficient_per_c == pytest.approx(-0.004, abs=0.0015)
    assert m.a_kw_per_kw_m2 == pytest.approx(8 * 1200, rel=0.03)
    assert m.r2 > 0.99


def test_compare_plant_is_near_one(ctx: ServiceContext) -> None:
    c = compare_asset_performance(
        ctx, ComparePerformanceRequest(asset_id="9000002", start_date=START, end_date=END)
    )
    assert c.performance_index == pytest.approx(1.0, abs=0.03)
    assert c.scored_days > 0 and c.trend["status"] == "ok"
    assert any("capacity is unknown" in x for x in c.data_limitations)


def test_compare_derated_inverter(ctx: ServiceContext, inverter_ids: dict[str, list[str]]) -> None:
    inv = inverter_ids["plant_1"][DERATED_IDX]
    c = compare_asset_performance(
        ctx, ComparePerformanceRequest(asset_id=inv, start_date=START, end_date=END)
    )
    by_day = {(d.date_local - START).days: d.peer_ratio for d in c.daily}
    for day in DERATE_DAYS:
        assert by_day[day] == pytest.approx(0.5, abs=0.05)
    assert by_day[0] == pytest.approx(1.0, abs=0.05)


def test_trend_needs_five_days(ctx: ServiceContext) -> None:
    c = compare_asset_performance(
        ctx,
        ComparePerformanceRequest(
            asset_id="9000002", start_date=date(2020, 5, 20), end_date=date(2020, 5, 22)
        ),
    )
    assert c.trend["status"] == "insufficient_data"


def test_repository_binds_parameters(ctx: ServiceContext) -> None:
    evil = "x' OR '1'='1"
    df = ctx.repo.daily_inverter(START, END, inverter_id=evil)
    assert df.height == 0  # treated as a literal value, not SQL
    assert isinstance(ctx.repo.daily_plant(START, END), pl.DataFrame)


def test_repository_without_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    repo = GoldRepository(LocalStorage(tmp_path), "synthetic_solar_fixture")
    with pytest.raises(DataNotAvailableError, match="process"):
        _ = repo.coverage
