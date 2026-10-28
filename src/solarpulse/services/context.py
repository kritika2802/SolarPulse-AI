from __future__ import annotations

from dataclasses import dataclass, field

from solarpulse.analytics.repository import GoldRepository
from solarpulse.config.settings import get_settings
from solarpulse.storage.factory import create_storage
from solarpulse.storage.interfaces import Storage

DEFAULT_DATASET = "solar_power_generation"


@dataclass
class ServiceContext:
    storage: Storage
    dataset_id: str = DEFAULT_DATASET
    _repo: GoldRepository | None = field(default=None, repr=False)

    @property
    def repo(self) -> GoldRepository:
        if self._repo is None:
            self._repo = GoldRepository(self.storage, self.dataset_id)
        return self._repo

    @classmethod
    def from_settings(cls, dataset_id: str | None = None) -> ServiceContext:
        s = get_settings()
        return cls(create_storage(s), dataset_id or s.dataset_id)
