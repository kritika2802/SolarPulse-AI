"""Configurable data quality thresholds.

Every rule is classified:

* ``physical``  — violates physics or the meaning of the field (e.g. negative irradiance).
* ``structural``— violates the data contract (unparseable values, duplicate keys, joins).
* ``heuristic`` — merely suspicious; plausible in reality (e.g. very high irradiance from
  cloud-edge enhancement). Heuristics only ever *warn*.

Thresholds are fractions of affected rows: ``warn_fraction`` and ``error_fraction``.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class Threshold(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    warn_fraction: float = Field(0.0, ge=0, le=1)
    error_fraction: float | None = Field(None, ge=0, le=1)


class QualityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    interval_minutes: int = Field(15, ge=1, le=60)

    # Physical / validation bounds (units as interpreted, see docs/data-quality.md).
    irradiance_max_kw_m2: float = Field(1.5, gt=0, description="heuristic upper bound")
    ambient_temp_bounds_c: tuple[float, float] = (-40.0, 60.0)
    module_temp_bounds_c: tuple[float, float] = (-40.0, 100.0)
    ac_exceeds_dc_tolerance: float = Field(0.02, ge=0, le=0.5)
    daylight_irradiance_kw_m2: float = Field(0.05, ge=0)

    # DC/AC scale detection.
    dc_ac_ratio_plausible_max: float = Field(1.5, gt=1)
    scale_fit_tolerance: float = Field(0.2, gt=0, lt=1)

    # Completeness required for a day to count as "complete".
    complete_day_fraction: float = Field(0.9, gt=0, le=1)

    # Row-fraction thresholds per check id.
    thresholds: dict[str, Threshold] = Field(
        default_factory=lambda: {
            "quarantined_rows": Threshold(warn_fraction=0.0, error_fraction=0.05),
            "negative_power": Threshold(warn_fraction=0.0, error_fraction=0.05),
            "ac_exceeds_dc": Threshold(warn_fraction=0.0, error_fraction=0.10),
            "daily_yield_carryover": Threshold(warn_fraction=0.0),
            "daily_yield_decrease": Threshold(warn_fraction=0.0),
            "total_yield_unreliable": Threshold(warn_fraction=0.0),
            "irradiance_negative": Threshold(warn_fraction=0.0, error_fraction=0.01),
            "irradiance_above_bound": Threshold(warn_fraction=0.0),
            "temperature_out_of_bounds": Threshold(warn_fraction=0.0, error_fraction=0.01),
            "missing_intervals": Threshold(warn_fraction=0.02, error_fraction=0.25),
            "generation_without_weather": Threshold(warn_fraction=0.01, error_fraction=0.25),
            "dc_scale_corrected": Threshold(warn_fraction=0.0),
        }
    )

    def threshold(self, check_id: str) -> Threshold:
        return self.thresholds.get(check_id, Threshold())


def load_quality_config(path: Path | None = None) -> QualityConfig:
    if path is None:
        return QualityConfig()
    return QualityConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
