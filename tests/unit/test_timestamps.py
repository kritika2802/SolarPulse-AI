from __future__ import annotations

import polars as pl

from solarpulse.processing.timestamps import detect_format


def test_day_first_unambiguous_when_day_exceeds_12() -> None:
    det = detect_format(pl.Series(["15-05-2020 00:00", "15-05-2020 00:15", "16-05-2020 00:00"]))
    assert det.chosen_format == "%d-%m-%Y %H:%M" and not det.ambiguous


def test_ambiguous_dates_resolved_by_plausible_span() -> None:
    # Consecutive 15-min readings over 05..07 May written day-first.
    values = [
        f"{d:02d}-05-2020 {h:02d}:{m:02d}"
        for d in (5, 6, 7)
        for h in range(24)
        for m in (0, 15, 30, 45)
    ]
    det = detect_format(pl.Series(values))
    assert det.ambiguous
    assert det.chosen_format == "%d-%m-%Y %H:%M"  # month-first would span ~2 months
    spans = {c.fmt: c.span_days for c in det.candidates if c.parsed_share == 1.0}
    assert spans["%m-%d-%Y %H:%M"] > spans["%d-%m-%Y %H:%M"]


def test_iso_with_seconds() -> None:
    det = detect_format(pl.Series(["2020-05-15 00:00:00", "2020-05-15 00:15:00"]))
    assert det.chosen_format == "%Y-%m-%d %H:%M:%S"


def test_unparseable_reports_best_share() -> None:
    det = detect_format(pl.Series(["2020-05-15 00:00:00", "garbage"]))
    assert det.chosen_format is None and "50.00%" in det.reason
