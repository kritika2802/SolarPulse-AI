# SolarPulse-AI
An Azure-powered renewable energy intelligence platform with an MCP server for AI-driven data exploration, forecasting, and pipeline monitoring.

> Status: early development — see [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md).

## Quick start (local, no cloud required)

```bash
uv sync --all-extras                 # Python 3.12 + pinned deps from uv.lock
uv run pytest                        # offline tests on labelled SYNTHETIC fixtures

# Real data (explicit download; requires Kaggle auth, e.g. `uv run kaggle auth login`)
uv run solarpulse datasets download solar_power_generation
uv run solarpulse ingest --source solar_power_generation
uv run solarpulse datasets profile solar_power_generation
uv run solarpulse analyze infer-longitude solar_power_generation
uv run solarpulse process --dataset solar_power_generation   # silver + gold + quality gate
uv run solarpulse report  --dataset solar_power_generation

# Analytics (the same services the MCP tools will call)
uv run solarpulse analyze summary 2020-05-15 2020-06-17
uv run solarpulse analyze anomalies 2020-05-15 2020-06-17 --asset 4135001
uv run solarpulse analyze forecast 4135001 --horizon 3

# MCP server (STDIO) — see docs/mcp-explained.md and examples/mcp-client-config.json
uv run solarpulse-mcp

# AI client over MCP (deterministic demo needs no API key) — see docs/ai-client-integration.md
uv run solarpulse agent demo

# Remote MCP server (Streamable HTTP + Entra ID) — local, auth disabled, loopback only
uv sync --all-extras
SOLARPULSE_HTTP_AUTH_MODE=disabled uv run solarpulse-mcp-http   # http://127.0.0.1:8000/mcp
# Azure deployment (Container Apps + Bicep): docs/remote-deployment.md
```

Raw Kaggle data is never committed (license: "Data files © Original Authors").
See [docs/datasets.md](docs/datasets.md), [docs/data-ingestion.md](docs/data-ingestion.md),
[docs/location-inference.md](docs/location-inference.md), [docs/data-pipeline.md](docs/data-pipeline.md), [docs/data-quality.md](docs/data-quality.md), [docs/analytics.md](docs/analytics.md), [docs/mcp-tools.md](docs/mcp-tools.md), [docs/forecasting-methodology.md](docs/forecasting-methodology.md), [docs/remote-deployment.md](docs/remote-deployment.md), [docs/security.md](docs/security.md) and [docs/adr](docs/adr).
