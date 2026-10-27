"""Business data dictionary (served as the MCP resource ``solar://data-dictionary``).

``origin`` tells an AI client how much to trust a value:
* ``observed``        - measured by plant equipment, as delivered (after typing only)
* ``corrected``       - observed value with a documented, reversible correction
* ``derived``         - deterministic calculation from observed values
* ``model_estimate``  - output of a statistical model (never an observation)
* ``assumption``      - a documented assumption, not verified by the publisher
"""

from __future__ import annotations

from typing import Any

FIELDS: list[dict[str, Any]] = [
    {
        "name": "plant_id",
        "table": "silver.*",
        "unit": None,
        "origin": "observed",
        "description": "Plant identifier from the source (4135001, 4136001).",
    },
    {
        "name": "inverter_id",
        "table": "silver.generation",
        "unit": None,
        "origin": "observed",
        "description": "Inverter identifier (SOURCE_KEY, 15 characters); used as asset_id.",
    },
    {
        "name": "ts_local",
        "table": "silver.*",
        "unit": "local clock",
        "origin": "observed",
        "description": "Timestamp as recorded by the logger (naive).",
    },
    {
        "name": "ts_utc",
        "table": "silver.*",
        "unit": "UTC",
        "origin": "assumption",
        "description": "ts_local minus 5:30, assuming India Standard Time (not stated by publisher).",
    },
    {
        "name": "ac_power_kw",
        "table": "silver.generation",
        "unit": "kW (interpreted)",
        "origin": "observed",
        "description": "Inverter AC output power, 15-min sample.",
    },
    {
        "name": "dc_power_raw",
        "table": "silver.generation",
        "unit": "as delivered",
        "origin": "observed",
        "description": "DC power exactly as delivered (Plant 1 is ~10x scaled).",
    },
    {
        "name": "dc_power_kw",
        "table": "silver.generation",
        "unit": "kW (interpreted)",
        "origin": "corrected",
        "description": "DC power after data-driven power-of-ten scale correction (Plant 1 divided by 10).",
    },
    {
        "name": "daily_yield_kwh",
        "table": "silver.generation",
        "unit": "kWh",
        "origin": "observed",
        "description": "Inverter counter of energy since midnight; may carry yesterday's value early in the day.",
    },
    {
        "name": "total_yield_kwh",
        "table": "silver.generation",
        "unit": "kWh",
        "origin": "observed",
        "description": "Lifetime counter; unreliable for Plant 2 (zeros, resets). Not used for analytics.",
    },
    {
        "name": "irradiance_kw_m2",
        "table": "silver.weather",
        "unit": "kW/m2 (interpreted)",
        "origin": "observed",
        "description": "Plant irradiance sensor; one sensor per plant.",
    },
    {
        "name": "ambient_temperature_c",
        "table": "silver.weather",
        "unit": "degC",
        "origin": "observed",
        "description": "Ambient air temperature at the plant sensor.",
    },
    {
        "name": "module_temperature_c",
        "table": "silver.weather",
        "unit": "degC",
        "origin": "observed",
        "description": "PV module temperature at the plant sensor.",
    },
    {
        "name": "dq_*",
        "table": "silver.*",
        "unit": "boolean",
        "origin": "derived",
        "description": "Data quality flags; rows are flagged, not deleted (see business metrics).",
    },
    {
        "name": "energy_ac_kwh",
        "table": "gold.daily_*",
        "unit": "kWh",
        "origin": "derived",
        "description": "Sum of AC power x 0.25 h over non-negative rows; missing intervals add nothing.",
    },
    {
        "name": "completeness",
        "table": "gold.daily_*",
        "unit": "fraction",
        "origin": "derived",
        "description": "Rows present / 96 expected 15-min slots per series per day.",
    },
    {
        "name": "peer_ratio",
        "table": "gold.daily_inverter_generation",
        "unit": "ratio",
        "origin": "derived",
        "description": "Inverter energy / median energy of complete peers, same plant and day.",
    },
    {
        "name": "specific_yield_proxy_kwh_per_kwh_m2",
        "table": "gold.daily_plant_generation",
        "unit": "kWh per kWh/m2",
        "origin": "derived",
        "description": "Plant energy / irradiation; proportional to performance ratio up to unknown capacity.",
    },
    {
        "name": "expected_kwh",
        "table": "analytics",
        "unit": "kWh",
        "origin": "model_estimate",
        "description": "Irradiance x temperature model (plants) or peer median (inverters).",
    },
    {
        "name": "performance_index",
        "table": "analytics",
        "unit": "ratio",
        "origin": "derived",
        "description": "Actual / expected over complete days; 1.0 = behaves like the reference.",
    },
]


def data_dictionary() -> dict[str, Any]:
    return {
        "dataset": "solar_power_generation (Kaggle, Ani Kannal; two plants in India, 2020-05-15..06-17)",
        "origin_legend": {
            "observed": "measured by plant equipment, as delivered",
            "corrected": "observed with a documented, reversible correction",
            "derived": "deterministic calculation from observed values",
            "model_estimate": "statistical model output, never an observation",
            "assumption": "documented assumption, not verified by the publisher",
        },
        "units_note": "The publisher does not document units; kW/kWh/kW/m2 are interpretations "
        "supported by internal consistency checks (DAILY_YIELD equals the AC integral).",
        "fields": FIELDS,
    }
