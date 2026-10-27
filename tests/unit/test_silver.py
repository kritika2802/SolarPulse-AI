from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from solarpulse.domain.exceptions import IntegrityError
from solarpulse.processing.quality_checks import CheckStatus
from solarpulse.processing.quality_config import QualityConfig
from solarpulse.processing.scale_detection import detect_dc_scale
from solarpulse.processing.silver import (
    build_generation_silver,
    build_weather_silver,
    join_generation_weather,
)

CFG = QualityConfig()
GEN_HEADER = "DATE_TIME,PLANT_ID,SOURCE_KEY,DC_POWER,AC_POWER,DAILY_YIELD,TOTAL_YIELD"
WX_HEADER = "DATE_TIME,PLANT_ID,SOURCE_KEY,AMBIENT_TEMPERATURE,MODULE_TEMPERATURE,IRRADIATION"


def _write(tmp_path: Path, name: str, header: str, rows: list[str]) -> Path:
    p = tmp_path / name
    p.write_text("\n".join([header, *rows]) + "\n")
    return p


def _checks(result: object) -> dict[str, object]:
    return {c.check_id: c for c in result.checks}  # type: ignore[attr-defined]


def test_quarantine_reasons_and_row_conservation(tmp_path: Path) -> None:
    rows = [
        "2020-05-15 06:00:00,1,INV_A,10.3,10.0,2.5,1000",
        "2020-05-15 06:00:00,1,INV_A,10.3,10.0,2.5,1000",  # exact duplicate
        "not-a-date,1,INV_A,10.3,10.0,2.5,1000",  # unparseable timestamp
        "2020-05-15 06:15:00,1,INV_A,abc,10.0,2.5,1000",  # unparseable numeric
        "2020-05-15 06:30:00,1,,10.3,10.0,2.5,1000",  # missing key
        "2020-05-15 06:45:00,1,INV_A,10.3,10.0,5.0,1002",  # conflicting business key...
        "2020-05-15 06:45:00,1,INV_A,99.0,10.0,5.0,1002",  # ...with different values
        "2020-05-15 07:00:00,1,INV_A,10.3,10.0,7.5,1005",
    ]
    res = build_generation_silver(_write(tmp_path, "g.csv", GEN_HEADER, rows), "run", "p", 5.5, CFG)
    assert res.data.height + res.quarantine.height == len(rows)
    reasons = res.quarantine["quarantine_reason"].to_list()
    assert sorted(reasons) == sorted(
        [
            "exact_duplicate",
            "unparseable_timestamp",
            "unparseable_numeric",
            "missing_source_key",
            "conflicting_business_key",
            "conflicting_business_key",
        ]
    )
    assert res.quarantine["source_line"].to_list() == sorted(
        res.quarantine["source_line"].to_list()
    )
    assert set(res.data["source_line"].to_list()) == {2, 9}  # CSV line numbers kept
    assert "DATE_TIME" in res.quarantine.columns  # original text preserved


def test_utc_conversion_uses_offset(tmp_path: Path) -> None:
    p = _write(tmp_path, "g.csv", GEN_HEADER, ["15-05-2020 06:00,1,INV_A,10.3,10.0,2.5,1000"])
    row = build_generation_silver(p, "run", "p", 5.5, CFG).data.row(0, named=True)
    assert row["ts_local"] == datetime(2020, 5, 15, 6, 0)
    assert row["ts_utc"].replace(tzinfo=None) == datetime(2020, 5, 15, 0, 30)
    assert row["source_timestamp_format"] == "%d-%m-%Y %H:%M"


def test_negative_power_is_flagged_not_deleted(tmp_path: Path) -> None:
    p = _write(
        tmp_path,
        "g.csv",
        GEN_HEADER,
        [
            "2020-05-15 06:00:00,1,INV_A,10.3,10.0,2.5,1000",
            "2020-05-15 06:15:00,1,INV_A,-1.0,-1.0,2.5,1000",
        ],
    )
    res = build_generation_silver(p, "run", "p", 5.5, CFG)
    assert res.data.height == 2
    assert res.data["dq_negative_power"].to_list() == [False, True]
    assert _checks(res)["negative_power"].status is CheckStatus.WARN  # type: ignore[attr-defined]


def test_daily_yield_carryover_and_reset_not_counted_as_decrease(tmp_path: Path) -> None:
    rows = [
        "2020-05-15 00:00:00,1,INV_A,0,0,9000,1000",  # yesterday's value carried over
        "2020-05-15 00:15:00,1,INV_A,0,0,9000,1000",
        "2020-05-15 06:00:00,1,INV_A,10.3,10.0,0,1000",  # reset -> not a "decrease"
        "2020-05-15 06:15:00,1,INV_A,10.3,10.0,2.5,1002",
        "2020-05-15 06:30:00,1,INV_A,10.3,10.0,1.0,1005",  # genuine decrease
    ]
    data = build_generation_silver(
        _write(tmp_path, "g.csv", GEN_HEADER, rows), "r", "p", 5.5, CFG
    ).data
    assert data["dq_daily_yield_carryover"].to_list() == [True, True, False, False, False]
    assert data["dq_daily_yield_decrease"].to_list() == [False, False, False, False, True]


def test_total_yield_unreliable_is_inverter_level(tmp_path: Path) -> None:
    rows = [
        "2020-05-15 06:00:00,1,INV_A,1,1,1,500",
        "2020-05-15 06:15:00,1,INV_A,1,1,2,0",  # drops to zero
        "2020-05-15 06:00:00,1,INV_B,1,1,1,500",
        "2020-05-15 06:15:00,1,INV_B,1,1,2,501",
    ]
    data = build_generation_silver(
        _write(tmp_path, "g.csv", GEN_HEADER, rows), "r", "p", 5.5, CFG
    ).data
    flags = dict(
        data.group_by("inverter_id").agg(pl.col("dq_total_yield_unreliable").all()).iter_rows()
    )
    assert flags == {"INV_A": True, "INV_B": False}


@pytest.mark.parametrize(
    ("ratio", "factor", "corrected"),
    [(1.02, 1.0, False), (10.22, 10.0, True), (102.0, 100.0, True), (3.0, 1.0, False)],
)
def test_dc_scale_detection(ratio: float, factor: float, corrected: bool) -> None:
    df = pl.DataFrame(
        {
            "plant_id": [1] * 5,
            "ac_power_kw": [10.0, 20.0, 30.0, 40.0, 0.0],
            "dc_power_raw": [10.0 * ratio, 20.0 * ratio, 30.0 * ratio, 40.0 * ratio, 0.0],
        }
    )
    (d,) = detect_dc_scale(df)
    assert d.factor == factor and d.corrected is corrected
    assert d.rows_used == 4  # night rows ignored


def test_weather_bounds_flags(tmp_path: Path) -> None:
    rows = [
        "2020-05-15 12:00:00,1,S,30,50,0.9",
        "2020-05-15 12:15:00,1,S,30,50,-0.1",  # physical violation
        "2020-05-15 12:30:00,1,S,30,50,1.6",  # heuristic
        "2020-05-15 12:45:00,1,S,75,50,0.9",  # ambient out of bounds
    ]
    res = build_weather_silver(_write(tmp_path, "w.csv", WX_HEADER, rows), "r", "p", 5.5, CFG)
    d = res.data
    assert d["dq_irradiance_negative"].to_list() == [False, True, False, False]
    assert d["dq_irradiance_above_bound"].to_list() == [False, False, True, False]
    assert d["dq_temperature_out_of_bounds"].to_list() == [False, False, False, True]
    c = _checks(res)
    assert c["irradiance_negative"].status is CheckStatus.FAIL  # type: ignore[attr-defined]
    assert c["irradiance_above_bound"].status is CheckStatus.WARN  # type: ignore[attr-defined]


def _frames(tmp_path: Path, wx_rows: list[str]) -> tuple[pl.DataFrame, pl.DataFrame]:
    gen_rows = [
        f"2020-05-15 12:{m:02d}:00,1,{inv},10.3,10.0,1,1000" for inv in ("A", "B") for m in (0, 15)
    ]
    gen = build_generation_silver(
        _write(tmp_path, "g.csv", GEN_HEADER, gen_rows), "r", "p", 5.5, CFG
    )
    wx = build_weather_silver(_write(tmp_path, "w.csv", WX_HEADER, wx_rows), "r", "p", 5.5, CFG)
    return gen.data, wx.data


def test_join_is_many_to_one_and_preserves_rows(tmp_path: Path) -> None:
    gen, wx = _frames(tmp_path, ["2020-05-15 12:00:00,1,S,30,50,0.9"])
    joined, check = join_generation_weather(gen, wx, CFG)
    assert joined.height == gen.height == 4
    assert joined["weather_available"].sum() == 2
    assert check.rows_affected == 2


def test_join_refuses_duplicate_weather_keys(tmp_path: Path) -> None:
    gen, wx = _frames(tmp_path, ["2020-05-15 12:00:00,1,S,30,50,0.9"])
    dup = pl.concat([wx, wx.with_columns(pl.lit("S2").alias("sensor_id"))])
    with pytest.raises(IntegrityError, match="not unique"):
        join_generation_weather(gen, dup, CFG)


def test_missing_intervals_counts_gaps(tmp_path: Path) -> None:
    start = datetime(2020, 5, 15)
    rows = [
        f"{(start + timedelta(minutes=15 * i)):%Y-%m-%d %H:%M:%S},1,S,30,40,0.5"
        for i in range(96)
        if i not in (10, 11, 12)
    ]
    res = build_weather_silver(_write(tmp_path, "w.csv", WX_HEADER, rows), "r", "p", 5.5, CFG)
    assert _checks(res)["missing_intervals"].rows_affected == 3  # type: ignore[attr-defined]
