# Project status

_Last updated: 2026-10-27_

## Milestone 0 — Discovery & architecture ✅
- [x] Repository and environment inspected
- [x] Architecture, plan and decisions agreed (ADRs 0001–0003)
- [x] Python 3.12 + uv lock; dependencies pinned

## Milestone 1a — Dataset acquisition (branch `feature/m1a-dataset-acquisition`) ✅
- [x] Dataset catalog with verification status (YAML + Pydantic)
- [x] Storage interface + local implementation (atomic writes, traversal protection)
- [x] Kaggle adapter (explicit, credential-presence check, subprocess, safe unzip, caps)
- [x] Local-directory import adapter
- [x] Raw landing + bronze ingestion with checksums, manifests, idempotency (ADR 0004)
- [x] Profiler (schema, duplicates, timestamp-format ambiguity, intervals, units checks)
- [x] Longitude inference with uncertainty (ADR 0005, docs/location-inference.md)
- [x] Labelled synthetic fixture with fault injection + ground truth
- [x] CLI with exit codes; 73 tests passing; ruff + mypy clean
- [x] Real Kaggle download (run on macOS, 2026-10-27; 4 files, sizes match catalog)
- [x] Real-data profile reviewed; catalog updated (only official units + timezone unverified)
- [x] Real-data longitude inference reviewed (~80°E both plants, inferred)

## Milestone 1b — Silver & gold ✅ (pending review)
- [x] Typed silver tables with lineage (source file, CSV line, ingestion run), ts_local + ts_utc
- [x] Quarantine with reasons; row conservation asserted
- [x] Data-driven DC scale correction (Plant 1 ÷10), raw retained
- [x] Flags: negative power, AC>DC, DAILY_YIELD carryover/decrease, TOTAL_YIELD unreliable, weather bounds
- [x] Configurable thresholds (physical / structural / heuristic) + quality gate (exit 9)
- [x] m:1 generation↔weather join with cardinality guard
- [x] Gold: daily inverter/plant, interval features, correlation, anomaly features, forecasting features
- [x] Pipeline run metadata; idempotent byte-identical reruns
- [x] `validate`, `process`, `report` commands; 99 tests passing
- [ ] Optional: pre-registered clear-day filter for longitude inference

## Milestone 2 — Analytics & forecasting ✅ (pending review; branch `feature/m2-analytics-forecasting`)
- [x] Request/response models with enforced limits (future MCP schemas)
- [x] GoldRepository: DuckDB, bound parameters, row caps, latest successful run only
- [x] Asset registry (plants + inverters)
- [x] Energy summary; asset performance comparison with trend + limitations
- [x] Expected generation: irradiance x temperature model (plants), peer median (inverters)
- [x] Anomaly detection: daily underperformance (merged), outages, drops, plant vs expected
- [x] Forecasting baselines, rolling-origin evaluation, model selection on validation, intervals
- [x] Pipeline health and data quality report services
- [x] `analyze` CLI commands; 144 tests passing
- [ ] Optional: inverter-level forecasting; weather-forecast features

## Milestone 3 — First MCP server (next)
- [ ] Official MCP Python SDK v2 server over STDIO
- [ ] Tools: get_energy_summary, get_asset_telemetry, get_pipeline_health
- [ ] Resources and prompts; protocol-level integration tests with the SDK client

## Later
M3–4 MCP server · M5 AI client · M6 Azure · M7 deploy · M8 portfolio
