# Data pipeline (bronze → silver → gold)

```mermaid
flowchart LR
  B[(bronze CSV<br/>immutable)] --> S1[type + parse<br/>explicit formats]
  S1 --> Q{processable?}
  Q -- no --> QZ[(silver/quarantine_*)]
  Q -- yes --> F[flags dq_*<br/>DC scale fix]
  F --> SG[(silver/generation)]
  F --> SW[(silver/weather)]
  SG & SW --> J[m:1 join on plant_id + ts_local<br/>row-count guard]
  J --> SJ[(silver/telemetry_joined)]
  SG & SW & SJ --> GATE{quality gate}
  GATE -- fail --> X[gold not published<br/>run = failed]
  GATE -- pass --> G[(gold tables)]
```

## Commands
```bash
uv run solarpulse validate --dataset solar_power_generation   # bronze -> silver + checks
uv run solarpulse process  --dataset solar_power_generation   # + gold
uv run solarpulse report   --dataset solar_power_generation   # Markdown report
```

## Time
`ts_local` = source clock (naive). `ts_utc` = `ts_local − 5:30`, from the catalog's
`timestamp_utc_offset_hours` — an **assumption** (IST) that is not stated by the publisher.
Joins use `ts_local` because both files share the same logger clock.

## Join design
Weather is plant-level (profile: max one row per plant and timestamp), so
generation ⟶ weather is many-to-one on `(plant_id, ts_local)`. Polars `validate="m:1"` refuses
the join if weather keys are not unique, and the row count is asserted unchanged.
Generation rows without a weather reading stay in the table with `weather_available = false`
(4 rows on the real data).

## Gold tables
| Table | Grain | Purpose |
|---|---|---|
| daily_inverter_generation | plant × inverter × day | energy (Σ AC × 0.25 h), completeness, reported vs integrated yield, `peer_ratio` vs median of complete peers |
| daily_plant_generation | plant × day | energy, irradiation (kWh/m²), temps, `specific_yield_proxy` (energy / irradiation; not a PR — capacity unknown) |
| plant_interval_features | plant × 15 min | plant AC total with weather, for correlation and anomaly work |
| weather_generation_correlation | plant | daylight Pearson r of plant AC vs irradiance/temperatures |
| inverter_anomaly_features | inverter × 15 min (daylight) | AC vs same-timestamp peer median, AC per irradiance |
| forecasting_features | plant × target day | day-ahead target and lagged features, chronological split |

"Expected" generation in gold is peer-based (same plant, same timestamp/day), which is reliable
without capacity data. Irradiance-model expectations come in Milestone 2.

## Forecasting dataset
- Target: plant AC energy on day D. Prediction time: end of D−1 (local). Horizon: 1 day.
- Features: lag-1/lag-2 energy, 3-day rolling mean (ending D−1), lag-1 irradiation and
  completeness, day of year.
- Excluded: TOTAL_YIELD (encodes the cumulative target; unreliable in Plant 2), same-day
  observed weather (would require a weather *forecast* at prediction time), DAILY_YIELD of D.
- Split (real data): train 2020-05-17 → 06-04, validation 06-05 → 06-10, test 06-11 → 06-17.
  64 rows; `target_reliable` marks complete days (51 of 64). Small by nature — 34 days.

## Idempotency and lineage
Outputs are partitioned by bronze `ingest_run`; rerunning overwrites the same keys with
byte-identical Parquet (verified by test). Each output has `_manifest.json` (rows, schema,
sha256, pipeline run, bronze file checksums). Each run writes
`_metadata/pipeline_runs/<ds>/<id>.json` with `pipeline_run_id, pipeline_name,
start_time_utc, end_time_utc, status, records_read, records_written, error_category,
error_message` — the dataset `get_pipeline_health` will read in Milestone 3.

## Azure mapping (design, not implemented)
| Local | Azure |
|---|---|
| `datasets download` + `ingest` | ADF pipeline: Copy activity (HTTP/Kaggle via Function or self-hosted runtime) → ADLS `bronze/`, manifest via Function |
| silver/gold in Polars | Databricks job (PySpark expressions mirror the Polars ones), Delta tables partitioned by `ingest_run` |
| quality gate | Databricks task fails → ADF dependency stops gold publish; alert via Azure Monitor |
| `_metadata/*.json` | ADLS `_metadata/` + Log Analytics custom table for run history |
| streaming telemetry | Event Hubs / IoT Hub → structured streaming into bronze (Stage C) |
