# Data quality

Configurable thresholds: `solarpulse.processing.quality_config.QualityConfig`
(override with `--quality-config my.yaml`). Results per run:
`data/_metadata/quality/<dataset>/<ingestion_run>/checks.json`, rendered by `solarpulse report`.

## Check kinds and statuses
| Kind | Meaning | Can fail the pipeline? |
|---|---|---|
| physical | violates physics/field meaning (negative irradiance, AC > DC) | yes, above `error_fraction` |
| structural | violates the data contract (quarantine, gaps, joins, scale) | yes, above `error_fraction` |
| heuristic | suspicious but plausible (high irradiance, negative night power, counter quirks) | **never** — warn only |

Status = `pass` (no rows affected), `warn` (rows affected ≥ `warn_fraction`), `fail`
(non-heuristic and fraction > `error_fraction`). Any `fail` → gold is not published.

## Checks
| check_id | Kind | Rule | Default warn / error |
|---|---|---|---|
| quarantined_rows | structural | unparseable timestamp/number, missing key, exact duplicate, conflicting business key | >0 / >5% |
| missing_intervals | structural | expected = series × days × 96 slots; affected = expected − present | ≥2% / >25% |
| generation_without_weather | structural | generation rows with no plant weather row at the same timestamp | ≥1% / >25% |
| dc_scale_corrected | structural | per-plant power-of-ten DC/AC scale detected and corrected | >0 / – |
| ac_exceeds_dc | physical | AC > DC × 1.02 after scale correction | >0 / >10% |
| irradiance_negative | physical | irradiance < 0 | >0 / >1% |
| temperature_out_of_bounds | physical | ambient ∉ [−40, 60] °C or module ∉ [−40, 100] °C | >0 / >1% |
| negative_power | heuristic | AC or DC < 0 (kept; excluded from energy) | >0 / – |
| irradiance_above_bound | heuristic | irradiance > 1.5 kW/m² (cloud-edge enhancement is real) | >0 / – |
| daily_yield_carryover | heuristic | DAILY_YIELD > 0 before any AC energy that day | >0 / – |
| daily_yield_decrease | heuristic | DAILY_YIELD drops within a day, excluding resets | >0 / – |
| total_yield_unreliable | heuristic | inverter's TOTAL_YIELD has zeros or decreases | >0 / – |

## Quarantine vs flag
- **Quarantine** (`silver/<ds>/quarantine_*`): rows that cannot be processed safely. The
  original text values, source file, CSV line and ingestion run are kept with a reason.
  Conflicting business-key duplicates are *all* quarantined because we cannot know which is right.
- **Flag** (`dq_*` columns in silver): everything else. Nothing suspicious is silently deleted.
- Row conservation is asserted: bronze rows = silver rows + quarantined rows.

## Results on the real dataset (pipeline run `20261027T132418239486Z-f35fcd`)
142,917 rows read → 142,917 in silver, 0 quarantined. 17 checks pass, 10 warn, 0 fail.

| Warning | Observed |
|---|---|
| dc_scale_corrected (Plant 1) | median DC/AC 10.220 → DC ÷ 10 (raw kept in `dc_power_raw`) |
| missing_intervals | generation 4.22% (P1), 5.72% (P2); weather P1 2.51% |
| daily_yield_carryover | 162 rows (P1), 6,152 rows (P2, 9.1%: yesterday's value held until ~05:00) |
| daily_yield_decrease | 278 (P1), 1,219 (P2) |
| total_yield_unreliable | all 22 Plant 2 inverters |
| ac_exceeds_dc | 2 rows (P1) |

`DAILY_YIELD` agrees with the integrated AC power: median reported/integrated ratio 1.000
(P1 0.99995, P2 1.0002) on complete inverter-days, which supports AC in kW and yield in kWh.
