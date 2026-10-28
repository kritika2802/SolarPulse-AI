"""Replay historical telemetry as events to a sink (JSON Lines file or Azure Event Hubs)."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from solarpulse.streaming.events import TelemetryEvent, from_telemetry_row

MAX_REPLAY_EVENTS = 50_000


class EventSink(Protocol):
    def send(self, events: list[TelemetryEvent]) -> int: ...


class JsonlSink:
    """Dry-run sink: one JSON event per line (what would be sent to Event Hubs)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def send(self, events: list[TelemetryEvent]) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            for e in events:
                fh.write(e.model_dump_json() + "\n")
        return len(events)


class EventHubSink:
    """Sends events with ``azure-eventhub``. One batch per partition key keeps each inverter's
    events ordered within a partition. Authentication: ``DefaultAzureCredential`` (role:
    *Azure Event Hubs Data Sender* on the event hub)."""

    def __init__(
        self, producer: Any, event_data_factory: Callable[[str], Any] | None = None
    ) -> None:
        self._producer = producer
        if event_data_factory is None:
            from azure.eventhub import EventData

            event_data_factory = EventData
        self._make = event_data_factory

    @classmethod
    def from_default_credential(
        cls, fully_qualified_namespace: str, eventhub_name: str
    ) -> EventHubSink:
        from azure.eventhub import EventHubProducerClient
        from azure.identity import DefaultAzureCredential

        producer = EventHubProducerClient(
            fully_qualified_namespace=fully_qualified_namespace,
            eventhub_name=eventhub_name,
            credential=DefaultAzureCredential(),
        )
        return cls(producer)

    def send(self, events: list[TelemetryEvent]) -> int:
        by_key: dict[str, list[TelemetryEvent]] = defaultdict(list)
        for e in events:
            by_key[e.partition_key].append(e)
        sent = 0
        for key, group in by_key.items():
            batch = self._producer.create_batch(partition_key=key)
            for e in group:
                data = self._make(e.model_dump_json())
                try:
                    batch.add(data)
                except ValueError:  # batch full: send and start a new one
                    self._producer.send_batch(batch)
                    batch = self._producer.create_batch(partition_key=key)
                    batch.add(data)
                sent += 1
            self._producer.send_batch(batch)
        return sent

    def close(self) -> None:
        self._producer.close()


def build_events(
    rows: Iterable[dict[str, Any]], source: str, produced_at: datetime | None = None
) -> list[TelemetryEvent]:
    produced = produced_at or datetime.now(UTC)
    events = [from_telemetry_row(r, source, produced) for r in rows]
    if len(events) > MAX_REPLAY_EVENTS:
        raise ValueError(f"replay limited to {MAX_REPLAY_EVENTS} events per run")
    return sorted(events, key=lambda e: (e.ts_utc, e.plant_id, e.inverter_id))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
