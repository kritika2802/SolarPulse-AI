from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from solarpulse.analytics.telemetry_backends import COUNT_QUERY, ROWS_QUERY, KustoTelemetryBackend
from solarpulse.domain.exceptions import StorageReadError


class FakeProps:
    def __init__(self) -> None:
        self.params: dict[str, str] = {}

    def set_parameter(self, name: str, value: str) -> None:
        self.params[name] = value


class FakeTable:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data

    def to_dict(self) -> dict[str, Any]:
        return {"data": self.data}


class FakeResponse:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.primary_results = [FakeTable(data)]


class FakeKusto:
    def __init__(self, rows: list[dict[str, Any]], fail: bool = False) -> None:
        self.rows, self.fail, self.calls = rows, fail, []

    def execute_query(self, db: str, query: str, props: FakeProps) -> FakeResponse:
        self.calls.append((db, query, dict(props.params)))
        if self.fail:
            raise RuntimeError("cluster unreachable: https://secret-cluster...")
        return FakeResponse([{"Count": len(self.rows)}] if query == COUNT_QUERY else self.rows)


START = datetime(2020, 5, 20, tzinfo=UTC)


def _backend(client: FakeKusto) -> KustoTelemetryBackend:
    return KustoTelemetryBackend(
        client, "solarpulse", timedelta(hours=5, minutes=30), properties_factory=FakeProps
    )


def test_query_text_is_constant_and_values_are_parameters() -> None:
    rows = [
        {
            "ts_utc": START,
            "plant_id": 1,
            "inverter_id": "A",
            "ac_power_kw": -1.0,
            "dc_power_kw": 0.0,
            "daily_yield_kwh": 0.0,
            "irradiance_kw_m2": None,
            "module_temperature_c": 25.0,
        }
    ]
    client = FakeKusto(rows)
    df, total = _backend(client).fetch(START, START + timedelta(hours=1), 10, 1, "A")
    assert total == 1 and df.height == 1
    (_, q1, p1), (_, q2, _) = client.calls
    assert q1 == COUNT_QUERY and q2 == ROWS_QUERY
    assert "A" not in q2 and "2020" not in q2  # no value interpolated into the text
    assert p1 == {
        "start_utc": "datetime(2020-05-20T00:00:00Z)",
        "end_utc": "datetime(2020-05-20T01:00:00Z)",
        "plant": "1",
        "inverter": "'A'",
        "max_rows": "10",
    }
    row = df.row(0, named=True)
    assert row["ts_local"] == datetime(2020, 5, 20, 5, 30)
    assert row["dq_negative_power"] is True and row["weather_available"] is False


def test_unsafe_inverter_id_rejected_before_query() -> None:
    client = FakeKusto([])
    with pytest.raises(ValueError):
        _backend(client).fetch(START, START + timedelta(hours=1), 10, 1, "A'; .drop table x")
    assert client.calls == []


def test_errors_are_sanitised() -> None:
    with pytest.raises(StorageReadError) as exc:
        _backend(FakeKusto([], fail=True)).fetch(START, START + timedelta(hours=1), 10, 1, None)
    assert "secret-cluster" not in str(exc.value)
