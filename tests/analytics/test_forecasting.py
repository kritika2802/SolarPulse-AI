from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from solarpulse.analytics.forecasting import (
    Persistence,
    RollingMean,
    backtest,
    evaluate_and_select,
)
from solarpulse.domain.exceptions import InferenceError, RequestValidationError
from solarpulse.domain.models import ForecastRequest
from solarpulse.services.context import ServiceContext
from solarpulse.services.forecast_service import forecast_energy_generation

D0 = date(2020, 5, 15)


def _series(values: list[float], incomplete: set[int] | None = None) -> pl.DataFrame:
    incomplete = incomplete or set()
    return pl.DataFrame(
        {
            "date_local": [D0 + timedelta(days=i) for i in range(len(values))],
            "energy_ac_kwh": values,
            "is_complete_day": [i not in incomplete for i in range(len(values))],
        }
    )


def test_baselines() -> None:
    hist = [(D0 + timedelta(days=i), float(v)) for i, v in enumerate([10, 20, 30, 40])]
    assert Persistence().predict(hist, 2) == [40.0, 40.0]
    assert RollingMean(3, "r3").predict(hist, 1) == [30.0]
    with pytest.raises(InferenceError):
        Persistence().predict([], 1)


def test_backtest_uses_only_past_data() -> None:
    values = [float(100 + i) for i in range(20)]
    splits = {D0 + timedelta(days=i): "train" for i in range(20)}
    bt = backtest(_series(values), splits, horizon=2)
    for _target, _, actual, pred in bt.results["persistence"][1]:
        assert pred == actual - 1  # yesterday's value, never today's
    for _target, _, actual, pred in bt.results["persistence"][2]:
        assert pred == actual - 2


def test_incomplete_days_excluded_from_history_and_scoring() -> None:
    values = [float(100 + i) for i in range(10)]
    splits = {D0 + timedelta(days=i): "train" for i in range(10)}
    bt = backtest(_series(values, incomplete={5}), splits, horizon=1)
    targets = {t for t, *_ in bt.results["persistence"][1]}
    assert D0 + timedelta(days=5) not in targets
    day6 = next(p for t, _, _, p in bt.results["persistence"][1] if t == D0 + timedelta(days=6))
    assert day6 == 104.0  # last COMPLETE day before day 6 is day 4


def test_selection_on_validation_and_no_intervals_when_few_residuals() -> None:
    values = [100.0, 100.0, 100.0, 50.0, 150.0, 50.0, 150.0, 50.0, 150.0, 50.0]
    splits = {D0 + timedelta(days=i): ("validation" if i >= 6 else "train") for i in range(8)}
    splits |= {D0 + timedelta(days=i): "test" for i in (8, 9)}
    ev = evaluate_and_select(backtest(_series(values), splits, 1), 1)
    assert ev["selected_model"] != "persistence"  # alternating series punishes persistence
    assert ev["intervals"][1] is None  # < 8 train+validation residuals


def test_forecast_service_plant(ctx: ServiceContext) -> None:
    r = forecast_energy_generation(
        ctx, ForecastRequest(asset_id="9000001", forecast_horizon_days=3)
    )
    assert len(r.forecasts) == 3 and r.forecast_origin_date == date(2020, 6, 4)
    assert [p.horizon_days for p in r.forecasts] == [1, 2, 3]
    assert r.model_name in r.model_selection
    tm = r.evaluation["test_metrics"]["persistence"]["h1"]
    assert tm["n"] > 0 and tm["mae_kwh"] >= 0
    for p in r.forecasts:
        if p.lower_kwh is not None:
            assert p.lower_kwh <= p.upper_kwh  # type: ignore[operator]


def test_forecast_rejects_inverter(ctx: ServiceContext, inverter_ids: dict[str, list[str]]) -> None:
    with pytest.raises(RequestValidationError):
        forecast_energy_generation(ctx, ForecastRequest(asset_id=inverter_ids["plant_1"][0]))
