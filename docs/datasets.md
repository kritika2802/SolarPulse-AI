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

## Profile of the real data (ingestion run `20261027T131425281141Z-369c0d`, 2026-10-27)

All four files matched the catalog file sizes and expected columns; no full-row or
business-key duplicates.

| File | Rows | Timestamp format | Range (local clock) | IDs |
|---|---:|---|---|---|
| Plant_1_Generation_Data.csv | 68,778 | `%d-%m-%Y %H:%M` | 2020-05-15 00:00 → 2020-06-17 23:45 | plant 4135001, 22 inverters |
| Plant_1_Weather_Sensor_Data.csv | 3,182 | `%Y-%m-%d %H:%M:%S` | same | 1 sensor |
| Plant_2_Generation_Data.csv | 67,698 | `%Y-%m-%d %H:%M:%S` | same | plant 4136001, 22 inverters |
| Plant_2_Weather_Sensor_Data.csv | 3,259 | `%Y-%m-%d %H:%M:%S` | same | 1 sensor |

Findings (observed; interpretations marked as such):
- **Sampling:** modal interval 15 min. Complete coverage would be 3,264 timestamps per series
  (34 × 96); generation has 71,808 expected inverter-rows per plant, so ~4.2% (P1) and ~5.7%
  (P2) are missing.
- **Weather is plant-level:** exactly one row per (PLANT_ID, DATE_TIME) → the join to
  generation is many-to-one on (PLANT_ID, DATE_TIME) and must not multiply rows.
- **Plant 1 DC_POWER scale:** median DC/AC = 10.22 (p05–p95 10.18–10.35) vs 1.022 for Plant 2.
  DAILY_YIELD equals the 15-min integral of AC_POWER (median ratio 1.000) but only 0.098 of
  the DC integral → *interpretation:* Plant 1 DC_POWER is stored ×10. Silver will add a
  corrected column and keep the original.
- **Units (interpretation, not documented by the publisher):** AC_POWER in kW and DAILY_YIELD
  in kWh are consistent with each other; IRRADIATION max 1.22 / 1.10 suggests kW/m².
- **Plant 2 TOTAL_YIELD** has zeros and counter magnitudes from 5.2×10⁵ to 2.2×10⁹ across
  inverters, with 1,162 decreases → not usable as a cumulative counter (and must never be a
  forecasting feature anyway: it encodes the target).
- **DAILY_YIELD reset lag:** non-zero at 00:00 in 161 (P1) / 516 (P2) rows.
- **Location:** longitude ≈ 80°E for both plants (inferred) — see `location-inference.md`.

Still unverified: official units and the timestamps' timezone (assumed IST).

## Attribution
"Solar Power Generation Data" by Ani Kannal, Kaggle.
Weather data (when used) by Open-Meteo.com, CC BY 4.0.
