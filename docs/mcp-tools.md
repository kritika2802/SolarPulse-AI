# MCP capability reference

All 12 tools are **read-only** (`readOnlyHint=true`, `destructiveHint=false`,
`idempotentHint=true`, `openWorldHint=false`) and return structured content with an output schema.
Real example calls (successful and failing): [mcp-tool-examples.md](mcp-tool-examples.md),
regenerated with `uv run python scripts/mcp_tool_examples.py`.

## Tools
| Tool | Arguments (limits) | Returns |
|---|---|---|
| `get_energy_summary` | `start_date`, `end_date` (≤366 days), `asset_id?` | total/avg kWh, expected (model), variance, warnings |
| `get_asset_telemetry` | `asset_id`, `start_datetime_utc`, `end_datetime_utc` (tz-aware, ≤31 days), `limit` 1–500 (default 96) | records with quality flags, missing intervals, truncation |
| `get_pipeline_health` | `pipeline_name?` (`^[a-z0-9_]{1,64}$`), `lookback_hours` 1–8784 | run counts, failures, freshness, issues |
| `detect_energy_anomalies` | dates, `asset_id?`, `sensitivity` low/medium/high, `max_results` 1–100 (default 25) | findings with observed/expected, severity, explanation, possible causes, confidence |
| `forecast_energy_generation` | `asset_id` (plant, digits only), `forecast_horizon_days` 1–7 | forecasts, intervals (if enough residuals), test metrics, limitations |
| `get_data_quality_report` | dates, `asset_id?` | completeness, duplicates, invalid measurements, score + formula, recommendations |
| `compare_asset_performance` | `asset_id`, dates | daily actual vs expected, performance index, trend, limitations |
| `list_available_datasets` | – | catalog with license/redistribution/verification and local status |
| `get_dataset_profile` | `dataset_id` (catalog id) | per-file profile summary (no raw sample values) |
| `get_ingestion_status` | `dataset_id`, `limit` 1–50 | ingestion runs with checksums/fingerprints, downloads |
| `get_data_quality_summary` | `dataset_id` | quality-gate counts and non-passing checks of the latest run |
| `get_available_date_ranges` | `dataset_id` | per-plant first/last dates, complete days, incomplete dates |

`asset_id` = `^[A-Za-z0-9_-]{1,32}$` (plant id or inverter source key; list via `solar://assets`).

## Resources
`solar://data-dictionary` (JSON) · `solar://business-metrics` (Markdown) ·
`solar://pipeline-catalog` (JSON) · `solar://forecasting-methodology` (Markdown) · `solar://assets` (JSON)

## Prompts
| Prompt | Arguments | Guides the model through |
|---|---|---|
| `analyze_solar_asset` | asset_id, start_date, end_date | summary → optional telemetry → report |
| `investigate_production_drop` | asset_id, day | date coverage → anomalies → comparison → telemetry → quality → hypotheses |
| `summarize_pipeline_failures` | lookback_hours | pipeline catalog → health → failures → next steps |
| `evaluate_forecast_quality` | plant_id, horizon_days | methodology → forecast → metrics vs persistence → limitations |

## Error model
| Situation | Result |
|---|---|
| Schema violation (type, pattern, min/max) | `isError=true`, SDK validation message (echoes the rejected value) |
| Unknown argument name | `isError=true`, `unknown argument(s) [...]; allowed: [...]` (SolarPulse middleware) |
| Business-rule violation (range, timezone) | `isError=true`, `Invalid arguments: ...` (no values echoed) |
| Unknown asset / dataset, no data, unreadable storage | `isError=true`, `<ErrorType>: <safe message>` |
| Unexpected exception | `isError=true`, only `Error executing tool <name>`; details in server log |
| Empty date range or out-of-coverage dates | success with zero/None values and warnings — not an error |

## Deliberately absent
No download, ingest, process, delete, SQL, shell, file-path or URL tools. Data acquisition and
processing stay behind explicit CLI commands (ADR 0009).
