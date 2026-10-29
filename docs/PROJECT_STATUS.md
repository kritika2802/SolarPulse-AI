# Project status

_Last updated: 2026-10-28_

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

## Milestone 3 — First MCP server ✅ (pending review; branch `feature/m3-mcp-server`)
- [x] Official SDK v2 `MCPServer` over STDIO (`solarpulse-mcp`, `python -m solarpulse.mcp_server`)
- [x] Tools: get_energy_summary, get_asset_telemetry, get_pipeline_health (read-only annotations)
- [x] Resources: data-dictionary, business-metrics, pipeline-catalog, forecasting-methodology, assets
- [x] Prompts: analyze_solar_asset, summarize_pipeline_failures
- [x] Contract tests via SDK Client + real STDIO subprocess test; 163 tests passing
- [x] Example client config with placeholders; docs/mcp-explained.md

## Milestone 4 — Complete MCP capabilities ✅ (pending review; branch `feature/m4-complete-mcp`)
- [x] Tools: detect_energy_anomalies, forecast_energy_generation, get_data_quality_report, compare_asset_performance
- [x] Dataset observability tools: list_available_datasets, get_dataset_profile, get_ingestion_status, get_data_quality_summary, get_available_date_ranges
- [x] Prompts: investigate_production_drop, evaluate_forecast_quality
- [x] Strict argument names + audit-log middleware; response-size caps (telemetry 500, anomalies max_results ≤100)
- [x] Storage failures mapped to safe errors (corrupt/missing Parquet)
- [x] Real example calls in docs/mcp-tool-examples.md (script-generated); 185 tests passing

## Milestone 5 — AI client integration ✅ (pending review; branch `feature/m5-ai-client`)
- [x] `solarpulse.agent`: separate MCP client (STDIO subprocess), no business-logic imports (tested)
- [x] Agent loop: read-only allowlist, budgets, truncation, untrusted-data wrapping, code-generated Evidence
- [x] Optional Claude adapter (`anthropic` 2.3.0, `agent` extra); key only from environment
- [x] Deterministic demo (4 scenarios) over real MCP; transcript in docs/agent-demo-transcript.md
- [x] Desktop client guide; 202 tests passing (+1 live-LLM test skipped without a key)
- [ ] Live run with a real model (needs the user's API key) and a desktop-client session

## Milestone 6a — Azure storage, identity, secrets ✅ (pending review; branch `feature/m6-azure`)
- [x] `AdlsStorage` (DefaultAzureCredential only, temp+rename writes, safe errors), `azure` extra
- [x] Storage factory + settings (`SOLARPULSE_STORAGE_BACKEND=local|adls`), verified local cache
- [x] Key Vault secret provider; Kaggle token passed only to the CLI child process
- [x] `solarpulse storage push` (dry run by default, idempotent, read-back verification)
- [x] Contract tests local vs ADLS fake; full pipeline -> MCP on ADLS fake; live test opt-in
- [x] Stage B guide: resources, RBAC, az commands (checked against az 2.91.0 help), cost bound, cleanup
- [ ] Stage B provisioning + live test (needs your approval and subscription)

## Milestone 6b — Streaming & analytics ✅ (pending review; branch `feature/m6b-streaming-analytics`)
- [x] TelemetryEvent v1 contract; `stream replay` (JSONL or Event Hubs), `stream land`, `stream consume`
- [x] Validated, quarantined, idempotent micro-batch landing in bronze
- [x] PySpark silver job (Databricks-ready) with parity to Polars — verified on real data (all flags equal)
- [x] ADX KQL (table, mapping, analytics, MCP query) + `KustoTelemetryBackend` (bound parameters)
- [x] Cost guide for the whole platform (docs/azure-costs.md); 257 tests passing
- [ ] Live validation of Event Hubs, Databricks and ADX (needs approval + subscription)

## Milestone 7 — Remote MCP, deployment & observability ✅ (pending review; branch `feature/m7-deployment`)
- [x] Streamable HTTP server (`solarpulse-mcp-http`): stateless JSON mode, `/healthz`, DNS-rebinding guard
- [x] Entra ID token verification (RS256, JWKS, iss/aud/exp) + RFC 9728 resource metadata
- [x] App-role authorization per tool/resource/prompt; filtered tool list; per-caller rate limit
- [x] Unsafe-config refusal (no auth on non-loopback); audit log with caller ids
- [x] Agent CLI `--url/--audience` (https only); end-to-end demo over HTTP tested
- [x] App Insights via OpenTelemetry (managed-identity auth), Dockerfile, local compose
- [x] Bicep (Container Apps, UAMI, scoped RBAC, Log Analytics cap) — compiles; Entra script
- [x] docs/remote-deployment.md, docs/security.md, ADR 0013; 288 tests passing (2 skipped)
- [ ] Image build/push and Azure deployment (needs Docker + your approval)

## Milestone 8 — Portfolio readiness ✅ (pending review; branch `feature/m8-portfolio`)
- [x] CI: lint/types, tests + synthetic end-to-end, pip-audit + bandit, Bicep + image build/smoke (actionlint clean; not yet run on GitHub)
- [x] Dependabot (uv, actions, docker); actions pinned to SHAs
- [x] Security review: pip-audit, bandit, gitleaks clean; runtime asserts replaced; ruff S101 scoped to tests
- [x] README rewrite with Mermaid architecture; docs/architecture.md (5 diagrams, rendered with mmdc)
- [x] Interview guide, CI guide, ADR 0014, MIT LICENSE

## Optional next steps (each needs your approval)
- [ ] Push to GitHub, enable branch protection + secret scanning, watch the first CI run
- [ ] Deploy Stage B (ADLS) and Stage D (Container Apps) and record verification
- [ ] Live Claude run of `agent ask` (ANTHROPIC_API_KEY)
