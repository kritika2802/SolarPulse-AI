"""Asset registry derived from the data.

* plant asset_id    = PLANT_ID as text (e.g. "4135001")
* inverter asset_id = SOURCE_KEY (15 characters, e.g. "1BY6WEcLGh8j5v7")
"""

from __future__ import annotations

from dataclasses import dataclass

from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.exceptions import AssetNotFoundError
from solarpulse.domain.models import AssetType


@dataclass(frozen=True)
class Asset:
    asset_id: str
    asset_type: AssetType
    plant_id: int
    plant_label: str | None
    inverter_id: str | None = None


def list_assets(repo: GoldRepository) -> list[Asset]:
    idx = repo.inverter_index()
    plants = {(int(p), lbl) for p, lbl, _ in idx.iter_rows()}
    out = [Asset(str(p), AssetType.PLANT, p, lbl) for p, lbl in sorted(plants)]
    out += [Asset(inv, AssetType.INVERTER, int(p), lbl, inv) for p, lbl, inv in idx.iter_rows()]
    return out


def resolve_asset(repo: GoldRepository, asset_id: str) -> Asset:
    for a in list_assets(repo):
        if a.asset_id == asset_id:
            return a
    raise AssetNotFoundError(
        f"Unknown asset_id '{asset_id}'. Use a plant id (e.g. 4135001) or an inverter source key."
    )
