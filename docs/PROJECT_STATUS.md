# Project status

_Last updated: 2026-10-27_

## Milestone 0 — Discovery & architecture ✅
- [x] Repository and environment inspected
- [x] Architecture, plan and decisions agreed (ADRs 0001–0003)
- [x] Python 3.12 + uv lock; dependencies pinned

## Milestone 1a — Dataset acquisition (branch `feature/m1a-dataset-acquisition`) 🟡
- [x] Dataset catalog with verification status (YAML + Pydantic)
- [x] Storage interface + local implementation (atomic writes, traversal protection)
- [x] Kaggle adapter (explicit, credential-presence check, subprocess, safe unzip, caps)
- [x] Local-directory import adapter
- [x] Raw landing + bronze ingestion with checksums, manifests, idempotency (ADR 0004)
- [x] Profiler (schema, duplicates, timestamp-format ambiguity, intervals, units checks)
- [x] Longitude inference with uncertainty (ADR 0005, docs/location-inference.md)
- [x] Labelled synthetic fixture with fault injection + ground truth
- [x] CLI with exit codes; 73 tests passing; ruff + mypy clean
- [ ] Real Kaggle download (requires user's Kaggle auth on macOS)
- [ ] Real-data profile reviewed; catalog `unverified_fields` resolved
- [ ] Real-data longitude inference reviewed

## Milestone 1b — Silver & gold (next)
- [ ] Typed silver tables, quality flags, quarantine
- [ ] Generation ↔ weather join (plant + timestamp, cardinality-checked)
- [ ] Gold daily plant/inverter metrics, feature tables
- [ ] `validate`, `process`, `report` commands

## Later
M2 analytics & forecasting · M3–4 MCP server · M5 AI client · M6 Azure · M7 deploy · M8 portfolio
