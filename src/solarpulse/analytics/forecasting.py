"""Day-ahead / multi-day plant energy forecasting baselines with honest evaluation.

Extensibility: any model implementing :class:`Forecaster` can be registered in ``MODELS``
(e.g. a future LSTM that also consumes weather *forecasts*). Evaluation, interval estimation and
model selection are model-agnostic.

Evaluation protocol (no leakage)
--------------------------------
* Rolling-origin backtest: for origin date o, a model sees only days <= o and predicts
  o+1 .. o+H. Only complete ("reliable") target days are scored.
* Split by target date from the gold forecasting table: train / validation / test.
* Model selection: lowest MAE at horizon 1 on **validation** targets.
* Reported metrics: **test** targets for every model (never used for selection).
* Prediction intervals: empirical 10th/90th percentiles of the selected model's residuals on
  train+validation targets for each horizon (split-conformal style). Omitted if < 8 residuals.
  Empirical coverage on test is reported so the interval quality is visible.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Protocol

import polars as pl

from solarpulse.domain.exceptions import InferenceError

MIN_RESIDUALS_FOR_INTERVALS = 8


class Forecaster(Protocol):
    @property
    def name(self) -> str: ...

    def predict(self, history: list[tuple[date, float]], horizon: int) -> list[float]:
        """``history`` = complete days only, ascending, all <= origin."""
        ...


@dataclass(frozen=True)
class Persistence:
    name: str = "persistence"

    def predict(self, history: list[tuple[date, float]], horizon: int) -> list[float]:
        if not history:
            raise InferenceError("no history")
        return [history[-1][1]] * horizon


@dataclass(frozen=True)
class RollingMean:
    window: int
    name: str = ""

    def predict(self, history: list[tuple[date, float]], horizon: int) -> list[float]:
        if not history:
            raise InferenceError("no history")
        vals = [v for _, v in history[-self.window :]]
        return [sum(vals) / len(vals)] * horizon


MODELS: dict[str, Callable[[], Forecaster]] = {
    "persistence": Persistence,
    "rolling_mean_3d": lambda: RollingMean(3, "rolling_mean_3d"),
    "rolling_mean_7d": lambda: RollingMean(7, "rolling_mean_7d"),
}


def _metrics(errors: list[float], actuals: list[float]) -> dict[str, Any]:
    n = len(errors)
    if n == 0:
        return {"n": 0}
    mae = sum(abs(e) for e in errors) / n
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    out: dict[str, Any] = {"n": n, "mae_kwh": round(mae, 1), "rmse_kwh": round(rmse, 1)}
    if all(a > 0 for a in actuals):
        out["mape_pct"] = round(
            100 * sum(abs(e) / a for e, a in zip(errors, actuals, strict=True)) / n, 2
        )
    return out


def _quantile(values: list[float], q: float) -> float:
    s = sorted(values)
    pos = q * (len(s) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


@dataclass
class Backtest:
    # model -> horizon -> list of (target_date, split, actual, predicted)
    results: dict[str, dict[int, list[tuple[date, str, float, float]]]]


def backtest(
    series: pl.DataFrame, splits: dict[date, str], horizon: int, min_history: int = 3
) -> Backtest:
    """``series``: date_local, energy_ac_kwh, is_complete_day (one plant)."""
    s = series.sort("date_local")
    complete = [
        (d, e)
        for d, e, ok in s.select("date_local", "energy_ac_kwh", "is_complete_day").iter_rows()
        if ok
    ]
    actual = dict(complete)
    dates = s["date_local"].to_list()
    res: dict[str, dict[int, list[tuple[date, str, float, float]]]] = {
        name: {h: [] for h in range(1, horizon + 1)} for name in MODELS
    }
    for origin in dates:
        hist = [(d, e) for d, e in complete if d <= origin]
        if len(hist) < min_history:
            continue
        for name, factory in MODELS.items():
            preds = factory().predict(hist, horizon)
            for h, pred in enumerate(preds, start=1):
                target = origin + timedelta(days=h)
                if target in actual and target in splits:
                    res[name][h].append((target, splits[target], actual[target], pred))
    return Backtest(res)


def evaluate_and_select(bt: Backtest, horizon: int) -> dict[str, Any]:
    def errs(name: str, h: int, which: set[str]) -> tuple[list[float], list[float]]:
        rows = [r for r in bt.results[name][h] if r[1] in which]
        return [p - a for _, _, a, p in rows], [a for _, _, a, _ in rows]

    val_mae = {}
    for name in MODELS:
        e, _ = errs(name, 1, {"validation"})
        val_mae[name] = sum(abs(x) for x in e) / len(e) if e else math.inf
    best = min(val_mae, key=lambda k: (val_mae[k], k))

    test: dict[str, Any] = {}
    for name in MODELS:
        test[name] = {f"h{h}": _metrics(*errs(name, h, {"test"})) for h in range(1, horizon + 1)}
    p_mae = test["persistence"]["h1"].get("mae_kwh")
    for name in MODELS:
        m = test[name]["h1"].get("mae_kwh")
        test[name]["skill_vs_persistence_h1"] = (
            round(1 - m / p_mae, 3) if m is not None and p_mae else None
        )

    intervals: dict[int, tuple[float, float] | None] = {}
    coverage: dict[str, Any] = {}
    for h in range(1, horizon + 1):
        resid, _ = errs(best, h, {"train", "validation"})
        if len(resid) >= MIN_RESIDUALS_FOR_INTERVALS:
            lo, hi = _quantile(resid, 0.1), _quantile(resid, 0.9)
            intervals[h] = (lo, hi)
            t_err, _ = errs(best, h, {"test"})
            if t_err:
                inside = sum(1 for e in t_err if lo <= e <= hi)
                coverage[f"h{h}"] = {
                    "nominal": 0.8,
                    "empirical": round(inside / len(t_err), 3),
                    "n": len(t_err),
                }
        else:
            intervals[h] = None
    return {
        "selected_model": best,
        "validation_mae_h1": {
            k: (round(v, 1) if v != math.inf else None) for k, v in val_mae.items()
        },
        "test_metrics": test,
        "intervals": intervals,
        "interval_test_coverage": coverage,
    }
