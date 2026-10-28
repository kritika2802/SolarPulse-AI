"""Land streamed telemetry in bronze as validated, de-duplicated micro-batches.

Layout::

    bronze/stream_telemetry/date=<YYYY-MM-DD>/batch=<batch_id>.jsonl   accepted events
    quarantine/stream_telemetry/batch=<batch_id>.jsonl                  rejected + reason
    _metadata/stream_batches/<batch_id>.json                            counts and lineage

Idempotency: event ids are deterministic (uuid5 of plant, inverter, timestamp); ids already
landed are skipped, so replaying the same events twice does not duplicate bronze data.
Checkpointing: with Event Hubs, offsets are checkpointed *after* the batch is written
(at-least-once delivery + id de-duplication = effectively-once landing).
"""

from __future__ import annotations

import json
import secrets
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from solarpulse.storage.interfaces import Storage
from solarpulse.streaming.events import TelemetryEvent

SEEN_INDEX = "_metadata/stream_batches/_seen_event_ids.json"


@dataclass
class BatchResult:
    batch_id: str
    received: int
    accepted: int
    duplicates: int
    rejected: int
    bronze_keys: list[str] = field(default_factory=list)
    quarantine_key: str | None = None


def _load_seen(storage: Storage) -> set[str]:
    if storage.exists(SEEN_INDEX):
        return set(json.loads(storage.read_bytes(SEEN_INDEX)))
    return set()


def land_micro_batch(
    storage: Storage, raw_events: list[Any], batch_id: str | None = None
) -> BatchResult:
    """``raw_events``: decoded JSON objects or JSON strings, as received from the stream."""
    batch_id = batch_id or f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(3)}"
    seen = _load_seen(storage)
    accepted: list[TelemetryEvent] = []
    rejected: list[dict[str, Any]] = []
    duplicates = 0
    batch_ids: set[str] = set()
    for raw in raw_events:
        try:
            obj = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
            ev = TelemetryEvent.model_validate(obj)
        except (ValidationError, ValueError, TypeError) as exc:
            reason = (
                exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else type(exc).__name__
            )
            rejected.append(
                {"reason": reason[:200], "event": raw if isinstance(raw, dict) else str(raw)[:2000]}
            )
            continue
        if ev.event_id in seen or ev.event_id in batch_ids:
            duplicates += 1
            continue
        batch_ids.add(ev.event_id)
        accepted.append(ev)

    result = BatchResult(batch_id, len(raw_events), len(accepted), duplicates, len(rejected))
    by_day: dict[str, list[TelemetryEvent]] = defaultdict(list)
    for ev in accepted:
        by_day[ev.ts_utc.date().isoformat()].append(ev)
    for day, evs in sorted(by_day.items()):
        key = f"bronze/stream_telemetry/date={day}/batch={batch_id}.jsonl"
        storage.write_bytes(key, ("\n".join(e.model_dump_json() for e in evs) + "\n").encode())
        result.bronze_keys.append(key)
    if rejected:
        result.quarantine_key = f"quarantine/stream_telemetry/batch={batch_id}.jsonl"
        storage.write_bytes(
            result.quarantine_key,
            ("\n".join(json.dumps(r, default=str) for r in rejected) + "\n").encode(),
        )
    # Record lineage first, then the seen-index (a crash in between only causes re-landing,
    # which the next run de-duplicates).
    storage.write_bytes(
        f"_metadata/stream_batches/{batch_id}.json", json.dumps(asdict(result), indent=2).encode()
    )
    storage.write_bytes(SEEN_INDEX, json.dumps(sorted(seen | batch_ids)).encode())
    return result


def consume_event_hub(
    consumer: Any,
    storage: Storage,
    max_batches: int,
    max_batch_size: int = 300,
    max_wait_time: float = 10.0,
) -> list[BatchResult]:
    """Receive with ``EventHubConsumerClient.receive_batch`` and land each batch.

    ``consumer`` is an ``azure.eventhub.EventHubConsumerClient`` (role: *Azure Event Hubs Data
    Receiver*). For production, pass a checkpoint store (``azure-eventhub-checkpointstoreblob``)
    to the client and call ``partition_context.update_checkpoint()`` after landing — omitted
    here to keep the example dependency-free."""
    results: list[BatchResult] = []

    def on_batch(partition_context: Any, events: list[Any]) -> None:
        if not events:
            return
        results.append(land_micro_batch(storage, [e.body_as_str() for e in events]))
        if hasattr(partition_context, "update_checkpoint"):
            partition_context.update_checkpoint()
        if len(results) >= max_batches:
            consumer.close()

    with consumer:
        consumer.receive_batch(
            on_event_batch=on_batch,
            max_batch_size=max_batch_size,
            max_wait_time=max_wait_time,
            starting_position="-1",
        )
    return results
