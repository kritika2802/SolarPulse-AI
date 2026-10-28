from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from solarpulse.storage.local_storage import LocalStorage
from solarpulse.streaming.consumer import land_micro_batch
from solarpulse.streaming.events import TelemetryEvent, event_id
from solarpulse.streaming.producer import EventHubSink, build_events

T0 = datetime(2020, 5, 20, 6, 0, tzinfo=UTC)


def _rows(n: int = 4) -> list[dict[str, Any]]:
    return [
        {
            "plant_id": 1,
            "inverter_id": inv,
            "ts_utc": T0 + timedelta(minutes=15 * i),
            "ac_power_kw": 10.0 * i,
            "dc_power_kw": 10.3 * i,
            "daily_yield_kwh": 2.5 * i,
            "irradiance_kw_m2": 0.1 * i,
            "module_temperature_c": 30.0,
        }
        for i in range(n)
        for inv in ("A", "B")
    ]


def test_event_ids_are_deterministic_and_labelled() -> None:
    a = build_events(_rows(), "replay:test", produced_at=T0)
    b = build_events(_rows(), "replay:test", produced_at=T0 + timedelta(days=1))
    assert [e.event_id for e in a] == [e.event_id for e in b]
    assert all(e.replayed_historical for e in a)
    assert a[0].event_id == event_id(1, "A", T0)
    assert [e.ts_utc for e in a] == sorted(e.ts_utc for e in a)


def test_naive_or_invalid_events_rejected() -> None:
    good = build_events(_rows(1), "replay:test", produced_at=T0)[0].model_dump(mode="json")
    with pytest.raises(ValueError):
        TelemetryEvent.model_validate({**good, "ts_utc": "2020-05-20T06:00:00"})
    with pytest.raises(ValueError):
        TelemetryEvent.model_validate({**good, "irradiance_kw_m2": 50})
    with pytest.raises(ValueError):
        TelemetryEvent.model_validate({**good, "unexpected": 1})


class FakeBatch:
    def __init__(self, key: str, capacity: int) -> None:
        self.key, self.capacity, self.items = key, capacity, []

    def add(self, data: str) -> None:
        if len(self.items) >= self.capacity:
            raise ValueError("EventDataBatch has reached its size limit")
        self.items.append(data)


class FakeProducer:
    def __init__(self, capacity: int = 3) -> None:
        self.capacity, self.sent = capacity, []

    def create_batch(self, partition_key: str | None = None) -> FakeBatch:
        return FakeBatch(partition_key or "", self.capacity)

    def send_batch(self, batch: FakeBatch) -> None:
        self.sent.append(batch)


def test_event_hub_sink_batches_per_partition_key() -> None:
    producer = FakeProducer(capacity=3)
    sink = EventHubSink(producer, event_data_factory=lambda body: body)
    events = build_events(_rows(4), "replay:test", produced_at=T0)
    assert sink.send(events) == 8
    assert {b.key for b in producer.sent} == {"1:A", "1:B"}
    assert [len(b.items) for b in producer.sent] == [3, 1, 3, 1]  # full batches are flushed
    for b in producer.sent:  # order preserved within a partition
        ts = [json.loads(x)["ts_utc"] for x in b.items]
        assert ts == sorted(ts)


def test_landing_validates_deduplicates_and_quarantines(tmp_path: Any) -> None:
    storage = LocalStorage(tmp_path / "data")
    events = [e.model_dump_json() for e in build_events(_rows(2), "replay:test", produced_at=T0)]
    bad = ['{"not": "an event"}', "not json at all"]
    r1 = land_micro_batch(storage, [*events, events[0], *bad], batch_id="b1")
    assert (r1.received, r1.accepted, r1.duplicates, r1.rejected) == (7, 4, 1, 2)
    assert r1.bronze_keys == ["bronze/stream_telemetry/date=2020-05-20/batch=b1.jsonl"]
    assert r1.quarantine_key and storage.exists(r1.quarantine_key)
    r2 = land_micro_batch(storage, events, batch_id="b2")  # replaying again is idempotent
    assert (r2.accepted, r2.duplicates) == (0, 4) and r2.bronze_keys == []
    lines = storage.read_bytes(r1.bronze_keys[0]).decode().splitlines()
    assert len(lines) == 4 and all(TelemetryEvent.model_validate_json(x) for x in lines)
