# Datasets

The authoritative, machine-readable catalog is `src/solarpulse/catalog/datasets.yaml`
(validated by `solarpulse.catalog.models`). Every entry records how and when it was verified
and which fields remain unverified.

| dataset_id | Source | Status | Redistribution | CLI download |
|---|---|---|---|---|
| `solar_power_generation` | Kaggle `anikannal/solar-power-generation-data` | partially verified (API metadata, 2026-10-27) | No ("Data files © Original Authors") | yes |
| `short_term_solar_forecasting` | Kaggle competition | unverified (requires sign-in and rules) | unknown | no |
| `open_meteo_historical` | Open-Meteo archive API | partially verified (docs) | CC BY 4.0 with attribution | no (later) |
| `synthetic_solar_fixture` | generated in this repo | verified (our code) | yes | n/a (`generate-synthetic`) |

## solar_power_generation — verified facts
- Publisher: Ani Kannal. License: "Data files © Original Authors" → raw files are git-ignored.
- 11,233,523 bytes total; last updated 2020-08-18.
- Files: Plant_1_Generation_Data.csv (4,839,076 B), Plant_1_Weather_Sensor_Data.csv
  (287,847 B), Plant_2_Generation_Data.csv (5,805,157 B), Plant_2_Weather_Sensor_Data.csv
  (301,443 B).
- 34 days; generation recorded per inverter; weather sensor recorded at plant level.
- Location: India only. Longitude is inferred from data (see `location-inference.md`).

## Still to verify by profiling (after download)
Column names/types, exact time range, sampling interval, units (power, irradiation), timezone
of timestamps, duplicates, identifier cardinality. Results go to
`data/_metadata/profiles/<dataset>/<run>/profile.(json|md)` and will be summarised here.

## Attribution
"Solar Power Generation Data" by Ani Kannal, Kaggle.
Weather data (when used) by Open-Meteo.com, CC BY 4.0.
