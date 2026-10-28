# MCP tool examples (real output)

Generated 2026-10-28 08:27 UTC by `scripts/mcp_tool_examples.py` against the real Kaggle dataset through the SDK `Client` (in-process transport). Long lists are cut to 2 items; nothing else is edited.

## `get_available_date_ranges` — success

```json
{"dataset_id": "solar_power_generation"}
```

```json
{
  "dataset_id": "solar_power_generation",
  "pipeline_run_id": "20261027T145247390545Z-ba28e2",
  "timestamp_basis": "local plant dates (source clock; assumed UTC+5:30)",
  "plants": [
    {
      "plant_id": 4135001,
      "plant_label": "plant_1",
      "first_date": "2020-05-15",
      "last_date": "2020-06-17",
      "days_with_data": 34,
      "complete_days": 31,
      "incomplete_dates": [
        "2020-05-20",
        "2020-05-21",
        "... 1 more"
      ]
    },
    {
      "plant_id": 4136001,
      "plant_label": "plant_2",
      "first_date": "2020-05-15",
      "last_date": "2020-06-17",
      "days_with_data": 34,
      "complete_days": 24,
      "incomplete_dates": [
        "2020-05-20",
        "2020-05-21",
        "... 8 more"
      ]
    }
  ],
  "overall_first_date": "2020-05-15",
  "overall_last_date": "2020-06-17"
}
```

## `get_energy_summary` — success

```json
{"start_date": "2020-05-15", "end_date": "2020-06-17"}
```

```json
{
  "start_date": "2020-05-15",
  "end_date": "2020-06-17",
  "asset_id": null,
  "asset_type": null,
  "assets_included": 2,
  "days_with_data": 34,
  "total_energy_kwh": 9376020.976,
  "average_daily_energy_kwh": 275765.323,
  "expected_energy_kwh": 9444005.298,
  "expected_basis": "irradiance x module-temperature model per plant, calibrated on the first 14 days (model estimate, not an observation)",
  "variance_kwh": -67984.321,
  "variance_pct": -0.72,
  "data_quality_warnings": [
    {
      "code": "incomplete_days",
      "message": "13 plant-days below 90% completeness; energy is understated on those days (missing intervals contribute nothing)"
    },
    {
      "code": "dc_scale_corrected",
      "message": "DC power was rescaled for at least one plant; AC energy is unaffected"
    }
  ],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `get_asset_telemetry` — success

```json
{"asset_id": "1BY6WEcLGh8j5v7", "start_datetime_utc": "2020-06-14T05:30:00Z", "end_datetime_utc": "2020-06-14T06:00:00Z", "limit": 2}
```

```json
{
  "asset_id": "1BY6WEcLGh8j5v7",
  "asset_type": "inverter",
  "start_datetime_utc": "2020-06-14T05:30:00Z",
  "end_datetime_utc": "2020-06-14T06:00:00Z",
  "returned_records": 2,
  "matching_records": 2,
  "truncated": false,
  "expected_intervals": 2,
  "missing_intervals": 0,
  "records": [
    {
      "timestamp_utc": "2020-06-14T07:30:00+02:00",
      "timestamp_local": "2020-06-14T11:00:00",
      "asset_id": "1BY6WEcLGh8j5v7",
      "plant_id": 4135001,
      "ac_power_kw": 210.9,
      "dc_power_kw": 215.53750000000002,
      "daily_yield_kwh": 2393.625,
      "irradiance_kw_m2": 0.6406613233333333,
      "module_temperature_c": 47.27521346666666,
      "ambient_temperature_c": 27.08106873333334,
      "quality_flags": [
        "dc_scale_corrected"
      ]
    },
    {
      "timestamp_utc": "2020-06-14T07:45:00+02:00",
      "timestamp_local": "2020-06-14T11:15:00",
      "asset_id": "1BY6WEcLGh8j5v7",
      "plant_id": 4135001,
      "ac_power_kw": 0.0,
      "dc_power_kw": 0.0,
      "daily_yield_kwh": 2402.0,
      "irradiance_kw_m2": 0.6502135673333332,
      "module_temperature_c": 43.94926386666667,
      "ambient_temperature_c": 26.94870613333333,
      "quality_flags": [
        "dc_scale_corrected"
      ]
    }
  ],
  "data_quality_warnings": [],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `detect_energy_anomalies` — success

```json
{"start_date": "2020-06-14", "end_date": "2020-06-14", "asset_id": "4135001", "max_results": 2}
```

```json
{
  "start_date": "2020-06-14",
  "end_date": "2020-06-14",
  "asset_id": "4135001",
  "sensitivity": "medium",
  "method": {
    "detectors": [
      "inverter_daily_underperformance: robust z of daily energy vs complete peers",
      "inverter_outage / inverter_production_drop: daylight intervals below 50% of same-timestamp peer median, >= 2 x 15 min",
      "... 1 more"
    ],
    "sensitivity": "medium",
    "z_threshold": 3.5,
    "min_peers": 5,
    "merging": "consecutive flagged inverter-days are merged into one finding; intraday production drops on days already flagged as underperforming are suppressed (outages with zero output are kept)",
    "suppressed_intraday_drops": 2,
    "counts_by_type": {
      "inverter_daily_underperformance": 2
    }
  },
  "anomalies_detected": 2,
  "anomalies": [
    {
      "anomaly_type": "inverter_daily_underperformance",
      "asset_id": "bvBOhCH3iADSZry",
      "asset_type": "inverter",
      "plant_id": 4135001,
      "start_timestamp_local": "2020-06-14T00:00:00",
      "end_timestamp_local": "2020-06-15T00:00:00",
      "observed": 3979.1,
      "expected": 7336.8,
      "unit": "kWh",
      "deviation_pct": -45.77,
      "score": -28.11,
      "severity": "medium",
      "explanation": "Over day the inverter produced 3979 kWh vs 7337 kWh for the peer median (-45.8%); most extreme robust z = -28.1 against at least 21 peers under the same weather.",
      "possible_causes": [
        "soiling or shading affecting this inverter's strings",
        "string/DC-side fault (e.g. blown fuse, disconnected string)",
        "... 2 more"
      ],
      "confidence": "medium"
    },
    {
      "anomaly_type": "inverter_daily_underperformance",
      "asset_id": "1BY6WEcLGh8j5v7",
      "asset_type": "inverter",
      "plant_id": 4135001,
      "start_timestamp_local": "2020-06-14T00:00:00",
      "end_timestamp_local": "2020-06-15T00:00:00",
      "observed": 4021.3,
      "expected": 7336.8,
      "unit": "kWh",
      "deviation_pct": -45.19,
      "score": -27.75,
      "severity": "medium",
      "explanation": "Over day the inverter produced 4021 kWh vs 7337 kWh for the peer median (-45.2%); most extreme robust z = -27.8 against at least 21 peers under the same weather.",
      "possible_causes": [
        "soiling or shading affecting this inverter's strings",
        "string/DC-side fault (e.g. blown fuse, disconnected string)",
        "... 2 more"
      ],
      "confidence": "medium"
    }
  ],
  "truncated": false,
  "limitations": [
    "Statistical evidence only; causes listed are possibilities, not diagnoses.",
    "Missing telemetry rows are not treated as outages (no data != zero output).",
    "... 3 more"
  ],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `compare_asset_performance` — success

```json
{"asset_id": "Quc1TzYxW2pYoWX", "start_date": "2020-06-01", "end_date": "2020-06-17"}
```

```json
{
  "asset_id": "Quc1TzYxW2pYoWX",
  "asset_type": "inverter",
  "start_date": "2020-06-01",
  "end_date": "2020-06-17",
  "metric_definitions": {
    "performance_index": "sum of inverter energy / sum of daily peer-median energy over scored (complete) days; daily value equals peer_ratio",
    "expected_basis": "median energy of complete peer inverters, same plant and day"
  },
  "actual_kwh": 61363.023,
  "scored_days": 17,
  "actual_kwh_scored_days": 61363.023,
  "expected_kwh_scored_days": 103066.007,
  "performance_index": 0.5954,
  "median_peer_ratio": 0.7304,
  "trend": {
    "status": "ok",
    "method": "OLS slope of daily performance index vs day number (complete days only)",
    "complete_days": 17,
    "slope_per_day": -0.002787,
    "slope_per_day_pct": -0.2787,
    "slope_95ci_approx": [
      -0.026272,
      0.020697
    ],
    "interpretation": "no clear trend (interval includes zero)",
    "note": "approximate interval (+/-2 SE); not a formal significance test; weather varies"
  },
  "daily": [
    {
      "date_local": "2020-06-01",
      "actual_kwh": 3657.273,
      "actual_kwh_model_basis": 3657.273,
      "expected_kwh": 4178.04,
      "performance_index": 0.8754,
      "peer_ratio": 0.8754,
      "completeness": 0.9896,
      "irradiation_kwh_m2": null
    },
    {
      "date_local": "2020-06-02",
      "actual_kwh": 4931.58,
      "actual_kwh_model_basis": 4931.58,
      "expected_kwh": 6119.792,
      "performance_index": 0.8058,
      "peer_ratio": 0.8058,
      "completeness": 1.0,
      "irradiation_kwh_m2": null
    },
    "... 15 more"
  ],
  "data_limitations": [
    "Installed capacity is unknown, so a standard performance ratio (PR) cannot be computed.",
    "Missing telemetry lowers actual energy; days below 90% completeness are excluded from the trend and the overall index.",
    "... 2 more"
  ],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `forecast_energy_generation` — success

```json
{"asset_id": "4136001", "forecast_horizon_days": 2}
```

```json
{
  "asset_id": "4136001",
  "asset_type": "plant",
  "forecast_origin_date": "2020-06-17",
  "forecast_horizon_days": 2,
  "model_name": "rolling_mean_7d",
  "model_selection": "lowest validation MAE at horizon 1 among: persistence, rolling_mean_3d, rolling_mean_7d",
  "forecasts": [
    {
      "target_date": "2020-06-18",
      "horizon_days": 1,
      "predicted_kwh": 104461.5,
      "lower_kwh": 72566.5,
      "upper_kwh": 118647.0
    },
    {
      "target_date": "2020-06-19",
      "horizon_days": 2,
      "predicted_kwh": 104461.5,
      "lower_kwh": 69077.8,
      "upper_kwh": 123638.2
    }
  ],
  "evaluation": {
    "protocol": "rolling-origin backtest; complete target days only; test split never used for selection",
    "split": {
      "train": [
        "2020-05-17",
        "2020-06-04"
      ],
      "validation": [
        "2020-06-05",
        "2020-06-10"
      ],
      "test": [
        "2020-06-11",
        "2020-06-17"
      ]
    },
    "validation_mae_h1": {
      "persistence": 18192.5,
      "rolling_mean_3d": 16583.4,
      "rolling_mean_7d": 15181.3
    },
    "test_metrics": {
      "persistence": {
        "h1": {
          "n": 7,
          "mae_kwh": 16718.5,
          "rmse_kwh": 17466.9,
          "mape_pct": 16.41
        },
        "h2": {
          "n": 7,
          "mae_kwh": 18679.5,
          "rmse_kwh": 24393.9,
          "mape_pct": 18.99
        },
        "skill_vs_persistence_h1": 0.0
      },
      "rolling_mean_3d": {
        "h1": {
          "n": 7,
          "mae_kwh": 18272.7,
          "rmse_kwh": 21943.8,
          "mape_pct": 18.57
        },
        "h2": {
          "n": 7,
          "mae_kwh": 19629.0,
          "rmse_kwh": 25056.3,
          "mape_pct": 20.1
        },
        "skill_vs_persistence_h1": -0.093
      },
      "rolling_mean_7d": {
        "h1": {
          "n": 7,
          "mae_kwh": 15559.4,
          "rmse_kwh": 18877.5,
          "mape_pct": 16.17
        },
        "h2": {
          "n": 7,
          "mae_kwh": 15737.6,
          "rmse_kwh": 19593.0,
          "mape_pct": 16.55
        },
        "skill_vs_persistence_h1": 0.069
      }
    },
    "interval_test_coverage": {
      "h1": {
        "nominal": 0.8,
        "empirical": 0.857,
        "n": 7
      },
      "h2": {
        "nominal": 0.8,
        "empirical": 0.857,
        "n": 7
      }
    }
  },
  "interval_method": "empirical 10th-90th percentile of backtest residuals on train+validation (nominal 80%)",
  "limitations": [
    "Baselines use only past daily energy; no weather forecast is used, so weather changes are not anticipated.",
    "34 days of history: metrics rest on few test days and are noisy.",
    "... 2 more"
  ],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `get_data_quality_report` — success

```json
{"start_date": "2020-05-15", "end_date": "2020-06-17", "asset_id": "4136001"}
```

```json
{
  "start_date": "2020-05-15",
  "end_date": "2020-06-17",
  "asset_id": "4136001",
  "completeness": {
    "generation_rows_present": 67698,
    "generation_rows_expected": 71808,
    "weather_rows_present": 3259,
    "weather_rows_expected": 3264,
    "overall": 0.9452,
    "days_in_range_with_coverage": 34
  },
  "duplicate_count": 0,
  "quarantined_count": 0,
  "invalid_measurements": {
    "negative_power": 0,
    "ac_exceeds_dc": 0,
    "irradiance_negative": 0,
    "temperature_out_of_bounds": 0,
    "irradiance_above_bound_heuristic": 0,
    "daily_yield_carryover": 6152,
    "daily_yield_decrease": 1219,
    "inverters_with_unreliable_total_yield": 22
  },
  "missing_intervals": 4115,
  "quality_score": 95.08,
  "score_calculation": {
    "formula": "100 x (0.5 x completeness + 0.3 x validity + 0.2 x consistency)",
    "completeness": "present rows / expected 15-min slots (generation + weather)",
    "validity": "1 - rows violating physical rules / present rows (heuristic flags excluded)",
    "consistency": "1 - DAILY_YIELD carryover/decrease rows / generation rows",
    "components": {
      "completeness": 0.9452,
      "validity": 1.0,
      "consistency": 0.8911
    },
    "note": "Quarantined/duplicate counts are file-level (unparseable rows cannot be date-filtered) and are reported but not scored."
  },
  "recommendations": [
    "Completeness is 94.5%: check logger/communication uptime and backfill missing intervals from the source system if available.",
    "DAILY_YIELD carries the previous day's value after midnight: use integrated AC power for daily energy (gold already does) and review the counter reset time.",
    "... 2 more"
  ],
  "coverage": {
    "dataset_id": "solar_power_generation",
    "pipeline_run_id": "20261027T145247390545Z-ba28e2",
    "ingestion_run_id": "20261027T131425281141Z-369c0d",
    "first_date": "2020-05-15",
    "last_date": "2020-06-17"
  }
}
```

## `get_pipeline_health` — success

```json
{"lookback_hours": 24}
```

```json
{
  "pipeline_name": null,
  "lookback_hours": 24,
  "evaluated_at_utc": "2026-10-28T08:27:33.637565Z",
  "runs": [
    {
      "pipeline_run_id": "20261027T145247390545Z-ba28e2",
      "pipeline_name": "solar_power_generation_silver_gold",
      "status": "succeeded_with_warnings",
      "start_time_utc": "2026-10-27T14:52:47.390701Z",
      "end_time_utc": "2026-10-27T14:52:47.533688Z",
      "records_read": 142917,
      "records_written": 142917,
      "records_quarantined": 0,
      "error_category": null,
      "error_message": null
    },
    {
      "pipeline_run_id": "20261027T145247014540Z-508443",
      "pipeline_name": "solar_power_generation_silver",
      "status": "succeeded_with_warnings",
      "start_time_utc": "2026-10-27T14:52:47.014701Z",
      "end_time_utc": "2026-10-27T14:52:47.209144Z",
      "records_read": 142917,
      "records_written": 142917,
      "records_quarantined": 0,
      "error_category": null,
      "error_message": null
    },
    "... 4 more"
  ],
  "success_count": 0,
  "warning_count": 6,
  "failure_count": 0,
  "recent_failures": [],
  "freshness": {
    "last_successful_run_end_utc": "2026-10-27T14:52:47.533688Z",
    "hours_since_last_successful_run": 17.58,
    "last_ingestion_completed_utc": "2026-10-27T13:14:25.290343Z",
    "latest_data_date_local": {
      "solar_power_generation": "2020-06-17"
    },
    "note": "Datasets are historical (2020); data recency is not expected to be current."
  },
  "possible_issues": [
    "6 run(s) passed with data quality warnings"
  ]
}
```

## `list_available_datasets` — success

```json
{}
```

```json
{
  "served_dataset_id": "solar_power_generation",
  "datasets": [
    {
      "dataset_id": "solar_power_generation",
      "name": "Solar Power Generation Data",
      "source_type": "kaggle_dataset",
      "source_url": "https://www.kaggle.com/datasets/anikannal/solar-power-generation-data",
      "license": "Data files \u00a9 Original Authors",
      "redistribution_permitted": false,
      "verification_status": "partially_verified",
      "unverified_fields": [
        "official_units",
        "timezone"
      ],
      "downloadable_via_cli": true,
      "local_status": {
        "downloaded": true,
        "ingested_to_bronze": true,
        "processed_to_gold": true,
        "latest_ingestion_run_id": "20261027T131425281141Z-369c0d",
        "latest_pipeline_run_id": "20261027T145247390545Z-ba28e2",
        "latest_pipeline_status": "succeeded_with_warnings"
      },
      "known_limitations": [
        "Only 34 days; too short for seasonal forecasting.",
        "No plant coordinates, capacity, or timezone metadata.",
        "... 6 more"
      ]
    },
    {
      "dataset_id": "short_term_solar_forecasting",
      "name": "Short-term solar power forecasting (Kaggle competition)",
      "source_type": "kaggle_competition",
      "source_url": "https://www.kaggle.com/competitions/short-term-solar-power-forecasting/data",
      "license": "Competition rules (must be accepted on Kaggle; not verified)",
      "redistribution_permitted": null,
      "verification_status": "unverified",
      "unverified_fields": [
        "files",
        "columns",
        "... 3 more"
      ],
      "downloadable_via_cli": false,
      "local_status": {
        "downloaded": false,
        "ingested_to_bronze": false,
        "processed_to_gold": false,
        "latest_ingestion_run_id": null,
        "latest_pipeline_run_id": null,
        "latest_pipeline_status": null
      },
      "known_limitations": [
        "File list",
        "schema and license not verified."
      ]
    },
    "... 2 more"
  ]
}
```

## `get_dataset_profile` — success

```json
{"dataset_id": "solar_power_generation"}
```

```json
{
  "dataset_id": "solar_power_generation",
  "ingestion_run_id": "20261027T131425281141Z-369c0d",
  "profiled_at_utc": "2026-10-27T13:14:25.576877+00:00",
  "files": [
    {
      "file_name": "Plant_1_Generation_Data.csv",
      "role": "generation",
      "row_count": 68778,
      "columns": [
        "DATE_TIME",
        "PLANT_ID",
        "... 5 more"
      ],
      "schema_matches_catalog": true,
      "timestamp_format": "%d-%m-%Y %H:%M",
      "timestamp_ambiguous": false,
      "first_timestamp_local": "2020-05-15 00:00:00",
      "last_timestamp_local": "2020-06-17 23:45:00",
      "modal_interval_minutes": 15,
      "duplicate_rows": 0,
      "identifiers": {
        "plant_ids": [
          "4135001"
        ],
        "source_key_count": 22
      },
      "domain_checks": {
        "dc_to_ac_ratio": {
          "median": 10.2202,
          "p05": 10.1801,
          "p95": 10.3466,
          "rows": 36827
        },
        "total_yield_decreases": 0
      },
      "findings": [
        "DC/AC median ratio 10.22 is physically implausible for one inverter; likely a unit/scale difference between DC_POWER and AC_POWER"
      ]
    },
    {
      "file_name": "Plant_1_Weather_Sensor_Data.csv",
      "role": "weather_sensor",
      "row_count": 3182,
      "columns": [
        "DATE_TIME",
        "PLANT_ID",
        "... 4 more"
      ],
      "schema_matches_catalog": true,
      "timestamp_format": "%Y-%m-%d %H:%M:%S",
      "timestamp_ambiguous": false,
      "first_timestamp_local": "2020-05-15 00:00:00",
      "last_timestamp_local": "2020-06-17 23:45:00",
      "modal_interval_minutes": 15,
      "duplicate_rows": 0,
      "identifiers": {
        "plant_ids": [
          "4135001"
        ],
        "source_key_count": 1
      },
      "domain_checks": {
        "irradiation_max": 1.2216518466666668,
        "irradiation_unit_hint": "max <= 2 suggests kW/m2 (or kWh/m2 per interval), not W/m2; unit unverified",
        "rows_per_plant_timestamp_max": 1,
        "plant_level_sensor": true
      },
      "findings": [
        "IRRADIATION unit undocumented; magnitude suggests kW/m2-scale"
      ]
    },
    "... 2 more"
  ]
}
```

## `get_ingestion_status` — success

```json
{"dataset_id": "solar_power_generation", "limit": 1}
```

```json
{
  "dataset_id": "solar_power_generation",
  "total_runs": 1,
  "returned_runs": 1,
  "latest_successful_run_id": "20261027T131425281141Z-369c0d",
  "runs": [
    {
      "ingestion_run_id": "20261027T131425281141Z-369c0d",
      "status": "succeeded",
      "started_at_utc": "2026-10-27T13:14:25.281298Z",
      "completed_at_utc": "2026-10-27T13:14:25.290343Z",
      "download_id": "20261027T131419360515Z-bbe650",
      "dataset_fingerprint": "d547f2202874f07d30bdb06becf576eb254d9a3eea4a124e0a77acc6bcaa7cda",
      "identical_to_run_id": null,
      "files": [
        {
          "file_name": "Plant_1_Generation_Data.csv",
          "size_bytes": 4839076,
          "sha256": "882f75f1c295946633617646cc92343ddb6fb821a2546c82f7e5cc737a13624e",
          "row_count": 68778
        },
        {
          "file_name": "Plant_1_Weather_Sensor_Data.csv",
          "size_bytes": 287847,
          "sha256": "91325041328745c288cb809aebd8b1b59cde54284500902ead1fb393499d6806",
          "row_count": 3182
        },
        "... 2 more"
      ],
      "error_category": null,
      "error_message": null
    }
  ],
  "downloads": [
    {
      "download_id": "20261027T131419360515Z-bbe650",
      "status": "succeeded",
      "source": "kaggle",
      "started_at_utc": "2026-10-27T13:14:19.360671Z",
      "files": 4,
      "warnings": [],
      "error_category": null,
      "error_message": null
    }
  ]
}
```

## `get_data_quality_summary` — success

```json
{"dataset_id": "solar_power_generation"}
```

```json
{
  "dataset_id": "solar_power_generation",
  "pipeline_run_id": "20261027T145247390545Z-ba28e2",
  "ingestion_run_id": "20261027T131425281141Z-369c0d",
  "pipeline_status": "succeeded_with_warnings",
  "status_counts": {
    "pass": 17,
    "warn": 10
  },
  "non_passing_checks": [
    {
      "status": "warn",
      "check_id": "ac_exceeds_dc",
      "kind": "physical",
      "table": "generation:Plant_1_Generation_Data.csv",
      "rows_affected": 2,
      "fraction": 2.9e-05,
      "description": "AC > DC x (1+0.02) after scale correction"
    },
    {
      "status": "warn",
      "check_id": "dc_scale_corrected",
      "kind": "structural",
      "table": "generation:Plant_1_Generation_Data.csv",
      "rows_affected": 68778,
      "fraction": 1.0,
      "description": "DC power rescaled by a detected power-of-ten factor"
    },
    "... 8 more"
  ],
  "dc_scale_decisions": [
    {
      "plant_id": 4135001,
      "median_ratio": 10.220230930408809,
      "rows_used": 36827,
      "factor": 10.0,
      "corrected": true,
      "reason": "median DC/AC 10.220 \u2248 10 x 1.022; DC divided by 10"
    },
    {
      "plant_id": 4136001,
      "median_ratio": 1.0220433028314686,
      "rows_used": 32036,
      "factor": 1.0,
      "corrected": false,
      "reason": "plausible"
    }
  ]
}
```

## `get_energy_summary` — error

```json
{"start_date": "2020-06-17", "end_date": "2020-05-15"}
```

```text
Error executing tool get_energy_summary: Invalid arguments: request: Value error, end_date must be on or after start_date
```

## `get_energy_summary` — error

```json
{"start_date": "2020-05-15", "end_date": "2020-05-16", "assetid": "4135001"}
```

```text
Invalid arguments: unknown argument(s) ['assetid']; allowed: ['asset_id', 'end_date', 'start_date']
```

## `get_asset_telemetry` — error

```json
{"asset_id": "4135001", "start_datetime_utc": "2020-06-01T00:00:00", "end_datetime_utc": "2020-06-02T00:00:00Z"}
```

```text
Error executing tool get_asset_telemetry: Invalid arguments: request: Value error, datetimes must be timezone-aware (UTC), e.g. 2020-05-20T06:00:00Z
```

## `get_asset_telemetry` — error

```json
{"asset_id": "4135001", "start_datetime_utc": "2020-06-01T00:00:00Z", "end_datetime_utc": "2020-06-02T00:00:00Z", "limit": 5000}
```

```text
Error executing tool get_asset_telemetry: 1 validation error for get_asset_telemetryArguments
limit
  Input should be less than or equal to 500 [type=less_than_equal, input_value=5000, input_type=int]
    For further information visit https://errors.pydantic.dev/2.14/v/less_than_equal
```

## `detect_energy_anomalies` — error

```json
{"start_date": "2020-05-15", "end_date": "2020-05-16", "asset_id": "nope"}
```

```text
Error executing tool detect_energy_anomalies: AssetNotFoundError: Unknown asset_id 'nope'. Use a plant id (e.g. 4135001) or an inverter source key.
```

## `forecast_energy_generation` — error

```json
{"asset_id": "1BY6WEcLGh8j5v7"}
```

```text
Error executing tool forecast_energy_generation: 1 validation error for forecast_energy_generationArguments
asset_id
  String should match pattern '^[0-9]{1,12}$' [type=string_pattern_mismatch, input_value='1BY6WEcLGh8j5v7', input_type=str]
    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch
```

## `get_dataset_profile` — error

```json
{"dataset_id": "../../etc/passwd"}
```

```text
Error executing tool get_dataset_profile: 1 validation error for get_dataset_profileArguments
dataset_id
  String should match pattern '^[a-z][a-z0-9_]{2,63}$' [type=string_pattern_mismatch, input_value='../../etc/passwd', input_type=str]
    For further information visit https://errors.pydantic.dev/2.14/v/string_pattern_mismatch
```
