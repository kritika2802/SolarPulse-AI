from __future__ import annotations

from datetime import date, datetime, timedelta

import polars as pl
import pytest

from solarpulse.processing import gold
from solarpulse.processing.quality_config import QualityConfig

CFG = QualityConfig()


def _gen(
    inverters: dict[str, float], days: int = 1, negative_at: int | None = None
) -> pl.DataFrame:
    rows = []
    for inv, scale in inverters.items():
        for d in range(days):
            for i in range(96):
                ts = datetime(2020, 5, 15) + timedelta(days=d, minutes=15 * i)
                ac = scale * 4.0 if 24 <= i < 72 else 0.0  # 12 h of constant power
                if negative_at is not None and i == negative_at and inv == "A":
                    ac = -5.0
                rows.append(
                    {
                        "plant_id": 1,
                        "plant_label": "p",
                        "inverter_id": inv,
                        "ts_local": ts,
                        "date_local": ts.date(),
                        "ac_power_kw": ac,
                        "dc_power_kw": abs(ac) * 1.02,
                        "daily_yield_kwh": 0.0,
                        "dq_negative_power": ac < 0,
                        "dq_daily_yield_carryover": False,
                    }
                )
    return pl.DataFrame(rows)


def test_energy_integration_and_negative_exclusion() -> None:
    inv = gold.daily_inverter_generation(_gen({"A": 1.0}, negative_at=10), CFG)
    row = inv.row(0, named=True)
    assert row["energy_ac_kwh"] == pytest.approx(48 * 4.0 * 0.25)  # 48 kWh; negative excluded
    assert row["negative_power_rows"] == 1
    assert row["completeness"] == 1.0 and row["is_complete_day"]


def test_peer_ratio_identifies_underperformer() -> None:
    inv = gold.daily_inverter_generation(_gen({"A": 1.0, "B": 1.0, "C": 0.5}), CFG)
    ratios = dict(inv.select("inverter_id", "peer_ratio").iter_rows())
    assert ratios["A"] == pytest.approx(1.0) and ratios["C"] == pytest.approx(0.5)


def test_incomplete_day_flagged() -> None:
    g = _gen({"A": 1.0}).head(50)
    inv = gold.daily_inverter_generation(g, CFG)
    assert inv["completeness"][0] == pytest.approx(50 / 96)
    assert not inv["is_complete_day"][0]
    assert inv["peer_median_energy_kwh"][0] is None  # incomplete days are not peers


def _plant_daily(n_days: int) -> pl.DataFrame:
    days = [date(2020, 5, 15) + timedelta(days=i) for i in range(n_days)]
    return pl.DataFrame(
        {
            "plant_id": [1] * n_days,
            "plant_label": ["p"] * n_days,
            "date_local": days,
            "energy_ac_kwh": [100.0 + i for i in range(n_days)],
            "irradiation_kwh_m2": [6.0 + i / 10 for i in range(n_days)],
            "completeness": [1.0] * n_days,
            "is_complete_day": [True] * n_days,
        }
    )


def test_forecasting_features_have_no_leakage() -> None:
    feats, spec = gold.forecasting_features(_plant_daily(20))
    for r in feats.iter_rows(named=True):
        d = (r["target_date"] - date(2020, 5, 15)).days
        assert r["target_energy_kwh"] == 100.0 + d
        assert r["lag1_energy_kwh"] == 100.0 + d - 1  # strictly previous day
        assert r["lag2_energy_kwh"] == 100.0 + d - 2
        assert r["lag1_irradiation_kwh_m2"] == pytest.approx(6.0 + (d - 1) / 10)
    forbidden = {"total_yield_kwh", "irradiation_kwh_m2", "daily_yield_kwh", "energy_ac_kwh"}
    assert not forbidden & set(feats.columns)
    assert spec["horizon"] == "1 day ahead"


def test_split_is_chronological_and_disjoint() -> None:
    feats, _ = gold.forecasting_features(_plant_daily(30))
    by = {
        s: feats.filter(pl.col("split") == s)["target_date"]
        for s in ("train", "validation", "test")
    }
    assert all(len(v) for v in by.values())
    assert by["train"].max() < by["validation"].min()  # type: ignore[operator]
    assert by["validation"].max() < by["test"].min()  # type: ignore[operator]
