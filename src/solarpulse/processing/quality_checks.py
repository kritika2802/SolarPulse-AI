"""Data quality check results."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict

from solarpulse.processing.quality_config import QualityConfig


class CheckKind(StrEnum):
    PHYSICAL = "physical"
    STRUCTURAL = "structural"
    HEURISTIC = "heuristic"


class CheckStatus(StrEnum):
    PASS = "pass"  # noqa: S105 - not a password
    WARN = "warn"
    FAIL = "fail"


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    table: str
    kind: CheckKind
    description: str
    rows_affected: int
    rows_total: int
    fraction: float
    status: CheckStatus
    warn_fraction: float
    error_fraction: float | None
    details: dict[str, Any] = {}


def evaluate(
    cfg: QualityConfig,
    check_id: str,
    table: str,
    kind: CheckKind,
    description: str,
    rows_affected: int,
    rows_total: int,
    details: dict[str, Any] | None = None,
) -> CheckResult:
    t = cfg.threshold(check_id)
    fraction = rows_affected / rows_total if rows_total else 0.0
    status = CheckStatus.PASS
    if rows_affected > 0 and fraction >= t.warn_fraction:
        status = CheckStatus.WARN
    # Heuristic checks can never fail the pipeline.
    if (
        kind is not CheckKind.HEURISTIC
        and t.error_fraction is not None
        and fraction > t.error_fraction
    ):
        status = CheckStatus.FAIL
    return CheckResult(
        check_id=check_id,
        table=table,
        kind=kind,
        description=description,
        rows_affected=rows_affected,
        rows_total=rows_total,
        fraction=round(fraction, 6),
        status=status,
        warn_fraction=t.warn_fraction,
        error_fraction=t.error_fraction,
        details=details or {},
    )
