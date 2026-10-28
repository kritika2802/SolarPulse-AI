from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from solarpulse.analytics.repository import GoldRepository
from solarpulse.analytics.telemetry_backends import (
    KustoTelemetryBackend,
    LocalTelemetryBackend,
    TelemetryBackend,
)
from solarpulse.catalog.models import load_catalog
from solarpulse.config.settings import get_settings
from solarpulse.storage.factory import StorageConfigurationError, create_storage
from solarpulse.storage.interfaces import Storage

DEFAULT_DATASET = "solar_power_generation"


@dataclass
class ServiceContext:
    storage: Storage
    dataset_id: str = DEFAULT_DATASET
    _repo: GoldRepository | None = field(default=None, repr=False)
    _telemetry: TelemetryBackend | None = field(default=None, repr=False)

    @property
    def repo(self) -> GoldRepository:
        if self._repo is None:
            self._repo = GoldRepository(self.storage, self.dataset_id)
        return self._repo

    @property
    def telemetry(self) -> TelemetryBackend:
        if self._telemetry is None:
            s = get_settings()
            if s.telemetry_backend == "adx":
                if not (s.adx_cluster_url and s.adx_database):
                    raise StorageConfigurationError(
                        "telemetry_backend=adx requires SOLARPULSE_ADX_CLUSTER_URL and "
                        "SOLARPULSE_ADX_DATABASE"
                    )
                offset = load_catalog().get(self.dataset_id).timestamp_utc_offset_hours or 0.0
                self._telemetry = KustoTelemetryBackend.from_default_credential(
                    s.adx_cluster_url, s.adx_database, timedelta(hours=offset)
                )
            else:
                self._telemetry = LocalTelemetryBackend(self.repo)
        return self._telemetry

    @classmethod
    def from_settings(cls, dataset_id: str | None = None) -> ServiceContext:
        s = get_settings()
        return cls(create_storage(s), dataset_id or s.dataset_id)
