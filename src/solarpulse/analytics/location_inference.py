"""Apply longitude inference to each plant's weather-sensor file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from solarpulse.analytics.solar_geometry import infer_longitude
from solarpulse.catalog.models import DatasetEntry, FileRole
from solarpulse.domain.exceptions import InferenceError
from solarpulse.processing.timestamps import detect_format


def infer_plant_longitudes(
    entry: DatasetEntry, files: dict[str, Path], utc_offset_h: float = 5.5
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for spec in entry.files:
        if spec.role is not FileRole.WEATHER_SENSOR or spec.name not in files:
            continue
        raw = pl.read_csv(files[spec.name], infer_schema=False)
        det = detect_format(raw["DATE_TIME"])
        if det.chosen_format is None:
            raise InferenceError(f"{spec.name}: cannot parse timestamps ({det.reason})")
        df = raw.select(
            pl.col("DATE_TIME")
            .str.strip_chars()
            .str.to_datetime(det.chosen_format)
            .alias("ts_local"),
            pl.col("IRRADIATION").cast(pl.Float64, strict=False).alias("irradiance"),
            pl.col("PLANT_ID"),
        )
        plant_ids = df["PLANT_ID"].unique().to_list()
        inference = infer_longitude(df, utc_offset_h=utc_offset_h)
        results.append(
            {
                "plant_label": spec.plant_label,
                "plant_ids": plant_ids,
                "source_file": spec.name,
                "timestamp_format": det.chosen_format,
                **inference.to_dict(),
            }
        )
    if not results:
        raise InferenceError("no weather-sensor files available for inference")
    return results
