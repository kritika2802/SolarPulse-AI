from __future__ import annotations

from datetime import timedelta

from solarpulse.analytics.assets import resolve_asset
from solarpulse.analytics.forecasting import MODELS, backtest, evaluate_and_select
from solarpulse.domain.exceptions import RequestValidationError
from solarpulse.domain.models import AssetType, ForecastPoint, ForecastRequest, ForecastResponse
from solarpulse.services.context import ServiceContext


def _split_ranges(splits: dict[object, str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for name in ("train", "validation", "test"):
        ds = sorted(str(d) for d, s in splits.items() if s == name)
        out[name] = [ds[0], ds[-1]] if ds else []
    return out


def forecast_energy_generation(ctx: ServiceContext, req: ForecastRequest) -> ForecastResponse:
    repo = ctx.repo
    asset = resolve_asset(repo, req.asset_id)
    if asset.asset_type is not AssetType.PLANT:
        raise RequestValidationError(
            "forecasting currently supports plant assets only (e.g. 4135001)"
        )
    cov = repo.coverage
    assert cov.first_date and cov.last_date
    series = repo.daily_plant(cov.first_date, cov.last_date, asset.plant_id)
    feats = repo.forecasting_features(asset.plant_id)
    splits = dict(feats.select("target_date", "split").iter_rows())
    h = req.forecast_horizon_days
    bt = backtest(series, splits, h)
    ev = evaluate_and_select(bt, h)
    model = MODELS[ev["selected_model"]]()
    history = [
        (d, e)
        for d, e, ok in series.select("date_local", "energy_ac_kwh", "is_complete_day").iter_rows()
        if ok
    ]
    preds = model.predict(history, h)
    origin = cov.last_date
    points = []
    for i, p in enumerate(preds, start=1):
        iv = ev["intervals"].get(i)
        # residual = predicted - actual  =>  actual in [p - q90, p - q10]
        lower = max(p - iv[1], 0.0) if iv else None
        upper = max(p - iv[0], 0.0) if iv else None
        points.append(
            ForecastPoint(
                target_date=origin + timedelta(days=i),
                horizon_days=i,
                predicted_kwh=round(p, 1),
                lower_kwh=round(lower, 1) if lower is not None else None,
                upper_kwh=round(upper, 1) if upper is not None else None,
            )
        )
    has_intervals = any(pt.lower_kwh is not None for pt in points)
    return ForecastResponse(
        asset_id=asset.asset_id,
        asset_type=asset.asset_type,
        forecast_origin_date=origin,
        forecast_horizon_days=h,
        model_name=ev["selected_model"],
        model_selection="lowest validation MAE at horizon 1 among: " + ", ".join(MODELS),
        forecasts=points,
        evaluation={
            "protocol": "rolling-origin backtest; complete target days only; test split never "
            "used for selection",
            "split": _split_ranges(splits),
            "validation_mae_h1": ev["validation_mae_h1"],
            "test_metrics": ev["test_metrics"],
            "interval_test_coverage": ev["interval_test_coverage"],
        },
        interval_method=(
            "empirical 10th-90th percentile of backtest residuals on train+validation (nominal 80%)"
            if has_intervals
            else None
        ),
        limitations=[
            "Baselines use only past daily energy; no weather forecast is used, so weather "
            "changes are not anticipated.",
            "34 days of history: metrics rest on few test days and are noisy.",
            "Forecast dates lie after the end of the historical dataset; there are no actuals "
            "to compare them with.",
            "Incomplete days (missing telemetry) are excluded from history and scoring.",
        ],
        coverage=cov,
    )
