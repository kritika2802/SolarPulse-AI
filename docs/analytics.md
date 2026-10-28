# Analytics services (Milestone 2)

All analytics are deterministic Python services that know nothing about MCP. Milestone 3 exposes
them as MCP tools with the **same** Pydantic request/response models.

```mermaid
flowchart LR
  CLI[CLI analyze ...] --> SVC
  MCP[MCP tools - M3] -.-> SVC
  SVC[services/*_service.py<br/>validated request -> typed response] --> AN[analytics/*]
  AN --> REPO[GoldRepository<br/>DuckDB, bound ? params, row cap]
  REPO --> G[(gold + silver Parquet<br/>latest successful run)]
```

| Service function (future MCP tool) | CLI | Module |
|---|---|---|
| `get_energy_summary` | `analyze summary START END [--asset]` | `analytics/production.py` |
| `get_asset_telemetry` | `analyze telemetry ASSET START_UTC END_UTC [--limit]` | `services/energy_service.py` |
| `detect_energy_anomalies` | `analyze anomalies START END [--asset] [--sensitivity]` | `analytics/anomalies.py` |
| `forecast_energy_generation` | `analyze forecast PLANT [--horizon]` | `analytics/forecasting.py` |
| `get_pipeline_health` | `analyze pipeline-health [--pipeline-name] [--lookback-hours]` | `analytics/pipeline_health.py` |
| `get_data_quality_report` | `analyze quality START END [--asset]` | `analytics/quality.py` |
| `compare_asset_performance` | `analyze compare ASSET START END` | `analytics/production.py` |

## Assets
- Plant: `asset_id` = PLANT_ID (`4135001`, `4136001`).
- Inverter: `asset_id` = SOURCE_KEY (15 characters).

## Input limits (enforced in `domain/models.py`)
| Limit | Value |
|---|---|
| Summary/anomaly/quality/compare date range | ≤ 366 days, start ≤ end |
| Telemetry window | ≤ 31 days, timezone-aware datetimes only |
| Telemetry rows returned | 1–500 (default 96 = one inverter-day), `truncated` flag + `matching_records` |
| Forecast horizon | 1–7 days, plants only |
| Pipeline-health lookback | 1–8784 h |
| asset_id | `^[A-Za-z0-9_-]{1,32}$` |
| Anomalies returned | `max_results` 1–100 (default 25, most severe first), `truncated` flag |
| Any repository query | ≤ 200,000 rows |

Errors: invalid arguments → exit 2 / `RequestValidationError`; unknown asset → `AssetNotFoundError`;
no processed data → `DataNotAvailableError`. Messages never contain stack traces or paths to secrets.

## "Expected" generation — two honest baselines
1. **Plant: irradiance model** `P = a·G + b·G·(T_module − 25)`, OLS on the first 14 days, daylight
   intervals with all inverters reporting, scaled by inverters reporting. Real data:
   R² = 0.983 (Plant 1), 0.685 (Plant 2 — its inverters behave inconsistently, so the model is
   weaker there; the R² is reported in every comparison).
2. **Inverter: peer median** of complete inverters at the same plant and day.

Neither is a standard performance ratio: installed capacity is unknown.

## Anomaly detection
| Type | Rule | Sensitivity low / medium / high |
|---|---|---|
| inverter_daily_underperformance | robust z (median/MAD) of daily energy vs ≥5 complete peers; consecutive days merged | z < −5 / −3.5 / −2.5 |
| inverter_outage | daylight, zero output while peers produce, ≥ N × 15 min | N = 4 / 2 / 1 |
| inverter_production_drop | daylight, < X of peer median, ≥ N × 15 min; suppressed on days already flagged as underperforming | X = 30% / 50% / 70% |
| plant_below / above_expected | robust z of daily actual/expected (irradiance model) | as z above |

Each finding has observed vs expected, deviation, score, severity, a plain-language explanation,
**possible** causes and a confidence label. Missing telemetry is never treated as an outage.

### Results on the real data (pipeline run `20261027T144152993752Z-34d373`, medium sensitivity)
384 findings: 93 multi-/single-day underperformance, 140 outages, 151 production drops. At medium
sensitivity, 356 belong to Plant 2 (consistent with its 0.751 AC-vs-irradiance correlation and
peer ratios); Plant 1 has 28, e.g. two inverters (`1BY6WEcLGh8j5v7`, `bvBOhCH3iADSZry`) dropping
to ~4% of peers on 7 and 14 June at the same hours — a shared pattern worth investigating, not a
proven cause. Inverter `Quc1TzYxW2pYoWX` (Plant 2) has a performance index of 0.61 over 33
scored days.

## Data quality score
`100 × (0.5·completeness + 0.3·validity + 0.2·consistency)` — components are returned with every
report. Real data: Plant 1 = 97.8, Plant 2 = 95.08 (consistency 0.891 due to DAILY_YIELD
carryover). Quarantine counts are file-level and reported, not scored.

## Measured latency (real data, local, single run, 2026-10-27)
summary 0.033 s · anomalies ~0.045 s · forecast ~0.008 s · quality ~0.016 s. Indicative only;
`tests/analytics/test_performance.py` guards against regressions with generous bounds.
