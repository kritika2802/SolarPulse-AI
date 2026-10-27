"""Detect power-of-ten scale errors between DC and AC power, per plant, from the data.

Physics: an inverter converts DC to AC with ~95-99% efficiency, so DC/AC should be ~1.01-1.06.
If the median ratio is far above that *and* sits close to a power of ten, the most plausible
explanation is a storage scale factor (e.g. DC stored in units 10x smaller). We correct only
in that case, keep the raw value, and record the evidence. Any other ratio is reported, not
"fixed".
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

import polars as pl


@dataclass
class ScaleDecision:
    plant_id: int
    median_ratio: float | None
    rows_used: int
    factor: float
    corrected: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_dc_scale(
    df: pl.DataFrame, plausible_max: float = 1.5, tolerance: float = 0.2
) -> list[ScaleDecision]:
    """``df`` needs plant_id, dc_power_raw, ac_power_kw."""
    decisions: list[ScaleDecision] = []
    for (plant_id,), part in df.group_by(["plant_id"], maintain_order=True):
        both = part.filter((pl.col("ac_power_kw") > 0) & (pl.col("dc_power_raw") > 0))
        if both.height == 0:
            decisions.append(ScaleDecision(plant_id, None, 0, 1.0, False, "no daylight rows"))
            continue
        ratio = float((both["dc_power_raw"] / both["ac_power_kw"]).median())  # type: ignore[arg-type]
        if ratio <= plausible_max:
            decisions.append(ScaleDecision(plant_id, ratio, both.height, 1.0, False, "plausible"))
            continue
        factor = 10.0 ** round(math.log10(ratio))
        residual = ratio / factor
        if abs(residual - 1.0) <= tolerance and factor > 1:
            decisions.append(
                ScaleDecision(
                    plant_id,
                    ratio,
                    both.height,
                    factor,
                    True,
                    f"median DC/AC {ratio:.3f} ≈ {factor:g} x {residual:.3f}; "
                    f"DC divided by {factor:g}",
                )
            )
        else:
            decisions.append(
                ScaleDecision(
                    plant_id,
                    ratio,
                    both.height,
                    1.0,
                    False,
                    f"median DC/AC {ratio:.3f} implausible but not a power-of-ten scale; "
                    "left uncorrected",
                )
            )
    return decisions
