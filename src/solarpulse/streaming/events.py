"""Telemetry event contract (schema version 1)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1
_NAMESPACE = uuid.UUID("6f1c0a52-6b5e-4b8e-9d3e-5d0a1c0b7e01")  # fixed: ids are reproducible


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = Field(SCHEMA_VERSION, ge=1, le=SCHEMA_VERSION)
    event_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    plant_id: int = Field(ge=1)
    inverter_id: str = Field(pattern=r"^[A-Za-z0-9_\-]{1,32}$")
    ts_utc: datetime
    ac_power_kw: float | None = Field(default=None, ge=-1e4, le=1e5)
    dc_power_kw: float | None = Field(default=None, ge=-1e4, le=1e5)
    daily_yield_kwh: float | None = Field(default=None, ge=0, le=1e7)
    irradiance_kw_m2: float | None = Field(default=None, ge=-0.1, le=2.0)
    module_temperature_c: float | None = Field(default=None, ge=-60, le=120)
    source: str = Field(pattern=r"^[a-z0-9_:\-]{1,64}$")
    replayed_historical: bool
    produced_at_utc: datetime

    @field_validator("ts_utc", "produced_at_utc")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return v.astimezone(UTC)

    @property
    def partition_key(self) -> str:
        """Events of one inverter stay ordered within one partition."""
        return f"{self.plant_id}:{self.inverter_id}"


def event_id(plant_id: int, inverter_id: str, ts_utc: datetime) -> str:
    """Deterministic id => replays are idempotent downstream (duplicates are detectable)."""
    return str(
        uuid.uuid5(_NAMESPACE, f"{plant_id}|{inverter_id}|{ts_utc.astimezone(UTC).isoformat()}")
    )


def from_telemetry_row(row: dict[str, Any], source: str, produced_at: datetime) -> TelemetryEvent:
    ts = row["ts_utc"]
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return TelemetryEvent(
        event_id=event_id(int(row["plant_id"]), str(row["inverter_id"]), ts),
        plant_id=int(row["plant_id"]),
        inverter_id=str(row["inverter_id"]),
        ts_utc=ts,
        ac_power_kw=row.get("ac_power_kw"),
        dc_power_kw=row.get("dc_power_kw"),
        daily_yield_kwh=row.get("daily_yield_kwh"),
        irradiance_kw_m2=row.get("irradiance_kw_m2"),
        module_temperature_c=row.get("module_temperature_c"),
        source=source,
        replayed_historical=True,
        produced_at_utc=produced_at,
    )
