"""Deterministic SYNTHETIC fixtures in the Kaggle "Solar Power Generation Data" file layout.

These files are NOT observations. They exist so tests and demos run without Kaggle access
and so we can inject known faults (duplicates, gaps, negative values, unit-scale issues,
mixed timestamp formats) and known ground truth (the plant longitude) to verify that our
profiling and inference code detects/recovers them.

Every generated directory contains ``SYNTHETIC_DATA.txt`` describing the parameters.
"""

from __future__ import annotations

import json
import random
import string
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl

from solarpulse.analytics.solar_geometry import cos_zenith

GEN_COLUMNS = [
    "DATE_TIME",
    "PLANT_ID",
    "SOURCE_KEY",
    "DC_POWER",
    "AC_POWER",
    "DAILY_YIELD",
    "TOTAL_YIELD",
]
WEATHER_COLUMNS = [
    "DATE_TIME",
    "PLANT_ID",
    "SOURCE_KEY",
    "AMBIENT_TEMPERATURE",
    "MODULE_TEMPERATURE",
    "IRRADIATION",
]


@dataclass
class PlantSpec:
    label: str
    plant_id: int
    latitude: float
    longitude: float
    inverters: int
    timestamp_format: str
    dc_scale_factor: float = 1.0  # inject e.g. 10.0 to simulate a unit/scale defect
    # Fault injection for analytics tests (no extra random draws => reproducible baselines).
    derated_inverter: int | None = None  # index into this plant's inverters
    derate_factor: float = 1.0
    derate_days: tuple[int, ...] = ()
    outage: tuple[int, int, int, int] | None = None  # (inverter idx, day, start hour, n slots)


@dataclass
class FixtureSpec:
    seed: int = 42
    start: datetime = datetime(2020, 5, 15)  # noqa: DTZ001 - naive local clock, like the source
    days: int = 8
    interval_minutes: int = 15
    utc_offset_h: float = 5.5
    plants: list[PlantSpec] = field(
        default_factory=lambda: [
            PlantSpec("plant_1", 9000001, 23.0, 77.0, 3, "%d-%m-%Y %H:%M", dc_scale_factor=10.0),
            PlantSpec("plant_2", 9000002, 17.0, 79.5, 3, "%Y-%m-%d %H:%M:%S"),
        ]
    )
    duplicate_rows: int = 2
    dropped_rows: int = 3
    negative_ac_rows: int = 1
    overcast_days: tuple[int, ...] = (3,)


def _key(rng: random.Random) -> str:
    return "".join(rng.choices(string.ascii_letters + string.digits, k=15))


def generate_kaggle_like(out_dir: Path, spec: FixtureSpec | None = None) -> dict[str, Path]:
    spec = spec or FixtureSpec()
    rng = random.Random(spec.seed)  # noqa: S311 # nosec B311 - deterministic test data
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    steps = spec.days * 24 * 60 // spec.interval_minutes

    for n, plant in enumerate(spec.plants, start=1):
        sensor_key = _key(rng)
        inverters = [_key(rng) for _ in range(plant.inverters)]
        weather_rows: list[list[object]] = []
        gen_rows: list[list[object]] = []
        daily = dict.fromkeys(inverters, 0.0)
        total = {k: 6_000_000.0 + 1000 * i for i, k in enumerate(inverters)}
        for step in range(steps):
            ts = spec.start + timedelta(minutes=step * spec.interval_minutes)
            if ts.hour == 0 and ts.minute == 0:
                daily = dict.fromkeys(inverters, 0.0)
            day_index = (ts - spec.start).days
            cz = max(0.0, cos_zenith(ts, plant.latitude, plant.longitude, spec.utc_offset_h))
            cloud = 0.35 if day_index in spec.overcast_days else 1.0
            ghi = 1000.0 * cz * cloud * (1 + rng.gauss(0, 0.01)) if cz > 0 else 0.0
            ghi = max(0.0, ghi)
            ambient = 25 + 8 * cz + rng.gauss(0, 0.3)
            module = ambient + 0.03 * ghi
            stamp = ts.strftime(plant.timestamp_format)
            weather_rows.append(
                [
                    stamp,
                    plant.plant_id,
                    sensor_key,
                    round(ambient, 6),
                    round(module, 6),
                    round(ghi / 1000.0, 6),
                ]
            )
            for idx, k in enumerate(inverters):
                ac = max(0.0, ghi * 1.2 * (1 - 0.004 * (module - 25)) * (1 + rng.gauss(0, 0.01)))
                if idx == plant.derated_inverter and day_index in plant.derate_days:
                    ac *= plant.derate_factor
                if plant.outage is not None:
                    o_inv, o_day, o_hour, o_slots = plant.outage
                    slot = (ts.hour * 60 + ts.minute - o_hour * 60) // spec.interval_minutes
                    if idx == o_inv and day_index == o_day and 0 <= slot < o_slots:
                        ac = 0.0
                dc = ac * 1.03 * plant.dc_scale_factor
                daily[k] += ac * spec.interval_minutes / 60
                total[k] += ac * spec.interval_minutes / 60
                gen_rows.append(
                    [
                        stamp,
                        plant.plant_id,
                        k,
                        round(dc, 6),
                        round(ac, 6),
                        round(daily[k], 3),
                        round(total[k], 3),
                    ]
                )

        # Fault injection (deterministic).
        for _ in range(spec.negative_ac_rows):
            row = gen_rows[rng.randrange(len(gen_rows))]
            row[4] = -abs(float(row[4]) or 1.0)  # type: ignore[arg-type]
        for _ in range(spec.dropped_rows):
            gen_rows.pop(rng.randrange(len(gen_rows)))
        for _ in range(spec.duplicate_rows):
            gen_rows.append(list(gen_rows[rng.randrange(len(gen_rows))]))

        gen_name = f"Plant_{n}_Generation_Data.csv"
        wx_name = f"Plant_{n}_Weather_Sensor_Data.csv"
        pl.DataFrame(gen_rows, schema=GEN_COLUMNS, orient="row").write_csv(out_dir / gen_name)
        pl.DataFrame(weather_rows, schema=WEATHER_COLUMNS, orient="row").write_csv(
            out_dir / wx_name
        )
        written[gen_name] = out_dir / gen_name
        written[wx_name] = out_dir / wx_name

    meta = asdict(spec)
    meta["WARNING"] = "SYNTHETIC DATA - not real observations"
    (out_dir / "SYNTHETIC_DATA.txt").write_text(json.dumps(meta, indent=2, default=str))
    return written
