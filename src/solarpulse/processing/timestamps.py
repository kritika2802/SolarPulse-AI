"""Timestamp format detection with explicit ambiguity handling.

Day-first vs month-first strings (``06-05-2020``) can both parse successfully. Instead of
trusting a library default, we try every candidate format and, if several parse 100% of
values, pick the one that yields the most *plausible* series: the smallest time span and
the most regular sampling. The evidence is returned so the decision is auditable.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

CANDIDATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d-%m-%Y %H:%M",
    "%m-%d-%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%m-%d-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
)


@dataclass
class FormatCandidate:
    fmt: str
    parsed_share: float
    span_days: float | None = None
    modal_interval_share: float | None = None


@dataclass
class FormatDetection:
    chosen_format: str | None
    ambiguous: bool
    candidates: list[FormatCandidate] = field(default_factory=list)
    reason: str = ""


def _evaluate(values: pl.Series, fmt: str) -> FormatCandidate:
    parsed = values.str.to_datetime(format=fmt, strict=False)
    non_null = values.drop_nulls().len()
    ok = parsed.drop_nulls()
    share = ok.len() / non_null if non_null else 0.0
    cand = FormatCandidate(fmt=fmt, parsed_share=round(share, 6))
    if ok.len() >= 2:
        uniq = ok.unique().sort()
        span = uniq.max() - uniq.min()  # type: ignore[operator]
        cand.span_days = round(span.total_seconds() / 86400, 3)  # type: ignore[union-attr]
        diffs = uniq.diff().drop_nulls()
        if diffs.len():
            counts = diffs.value_counts(sort=True)
            cand.modal_interval_share = round(counts["count"][0] / diffs.len(), 4)
    return cand


def detect_format(
    values: pl.Series, candidates: tuple[str, ...] = CANDIDATE_FORMATS
) -> FormatDetection:
    values = values.cast(pl.String).str.strip_chars()
    evaluated = [_evaluate(values, f) for f in candidates]
    full = [c for c in evaluated if c.parsed_share == 1.0]
    if not full:
        best = max(evaluated, key=lambda c: c.parsed_share)
        return FormatDetection(
            None,
            False,
            evaluated,
            f"no candidate parses all values (best {best.fmt} = {best.parsed_share:.2%})",
        )
    if len(full) == 1:
        return FormatDetection(full[0].fmt, False, evaluated, "single format parses all values")
    ranked = sorted(full, key=lambda c: (c.span_days or 0.0, -(c.modal_interval_share or 0.0)))
    best = ranked[0]
    return FormatDetection(
        best.fmt,
        True,
        evaluated,
        f"{len(full)} formats parse all values; chose {best.fmt} (span {best.span_days} d, "
        f"modal-interval share {best.modal_interval_share}) as the most plausible series",
    )
