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

## Milestone 1b — Silver & gold (next)
- [ ] Typed silver tables, quality flags, quarantine
- [ ] Plant 1 DC_POWER ÷10 correction column (original kept); TOTAL_YIELD flagged unreliable (P2)
- [ ] DAILY_YIELD-vs-AC-integral and midnight-reset checks in the profiler/validator
- [ ] Optional: pre-registered clear-day filter for longitude inference, validated on synthetic clouds
- [ ] Generation ↔ weather join (plant + timestamp, cardinality-checked)
- [ ] Gold daily plant/inverter metrics, feature tables
- [ ] `validate`, `process`, `report` commands

## Later
M2 analytics & forecasting · M3–4 MCP server · M5 AI client · M6 Azure · M7 deploy · M8 portfolio
