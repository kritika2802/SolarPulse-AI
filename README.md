# SolarPulse AI

[![ci](https://github.com/kritika2802/SolarPulse-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/kritika2802/SolarPulse-AI/actions/workflows/ci.yml)

A renewable-energy intelligence platform: a reproducible data pipeline for solar plant
telemetry, explainable analytics and forecasting, and a secure **Model Context Protocol (MCP)
server** that lets AI assistants explore the data, investigate anomalies and monitor the
pipeline — locally over STDIO or remotely on Azure with Microsoft Entra ID.

> Portfolio project. Everything runs locally and offline; Azure deployment is fully templated
> and documented but intentionally **not** provisioned. See [what is verified](#what-is-verified-and-what-is-not).

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    K[Kaggle solar dataset<br/>2 plants, 34 days, 15-min]
    S[Synthetic fixture<br/>labelled, fault-injected]
    EH[(Event Hubs<br/>replayed telemetry)]
  end
  subgraph Pipeline["Medallion pipeline (Polars · PySpark parity)"]
    L[raw landing<br/>checksums] --> B[bronze<br/>dedupe, manifests] --> SV[silver<br/>typed, flags, quarantine] --> G[gold<br/>daily, features]
    Q{{quality gate<br/>27 checks}}
    SV --- Q
  end
  subgraph Store["Storage (local or ADLS Gen2)"]
    P[(Parquet)]
  end
  subgraph Serve
    A[analytics & forecasting<br/>DuckDB, bound params]
    M[MCP server<br/>12 read-only tools · 5 resources · 4 prompts]
  end
  subgraph Clients
    CD[Claude Desktop / Claude Code<br/>STDIO]
    AG[SolarPulse agent<br/>demo or Claude]
    RC[remote clients<br/>HTTPS + Entra token]
  end
  K --> L
  S --> L
  EH --> B
  G --> P --> A --> M
  ADX[(Azure Data Explorer<br/>optional telemetry backend)] -.-> A
  M --> CD
  M --> AG
  M -->|Container Apps| RC
```

More diagrams (data flow, request/auth sequence, Azure deployment) in
[docs/architecture.md](docs/architecture.md).

## Highlights
- **Honest data engineering.** Raw → bronze → silver → gold with checksums, idempotent
  reruns, row-conservation checks and quarantine. Problems found in the real data are flagged,
  not hidden: Plant 1 DC power is ×10 (corrected, raw kept), Plant 2 `TOTAL_YIELD` is
  unreliable, `DAILY_YIELD` carries over past midnight, 4–6 % of intervals are missing.
- **Inference with uncertainty.** The dataset has no coordinates; plant longitude is inferred
  from solar noon (≈ 80.4°E ± 3.6° and 80.0°E ± 3.0°) and labelled *inferred*. Latitude is
  not guessed. ([ADR 0005](docs/adr/0005-inferred-plant-longitude.md))
- **Explainable analytics.** Expected-power regression, peer medians and robust z-scores;
  anomalies come with observed vs expected values, *possible* causes and confidence — never
  a claimed diagnosis.
- **Benchmarked forecasting.** Rolling-origin backtests against persistence with empirical
  intervals. Result on real data: nothing reliably beats persistence with 34 days and no weather
  forecast — reported as such.
- **Secure MCP by design.** Read-only tools with strict schemas and limits, no SQL/shell/file
  access, unknown-argument rejection, audit logging, untrusted-data wrapping for the agent.
  Remote mode adds Entra ID JWT validation, app roles, rate limiting and DNS-rebinding guards.
- **Azure-ready, cost-aware.** ADLS Gen2, Key Vault, Event Hubs, Databricks/PySpark, ADX,
  Container Apps, App Insights — all keyless via managed identity / `DefaultAzureCredential`,
  with Bicep and a cost guide (≈ $1–5/month for the recommended setup).

## Quick start (local, no cloud, no API keys)

```bash
uv sync --all-extras                       # Python 3.12, pinned deps from uv.lock
uv run pytest                              # ~290 offline tests on synthetic fixtures

# End-to-end on synthetic data
export SOLARPULSE_DATASET_ID=synthetic_solar_fixture
uv run solarpulse datasets generate-synthetic --days 21
uv run solarpulse datasets download synthetic_solar_fixture --from-dir data/fixtures/synthetic_solar_fixture
uv run solarpulse ingest --source synthetic_solar_fixture
uv run solarpulse process --dataset synthetic_solar_fixture
uv run solarpulse agent demo               # deterministic agent over the real MCP protocol
```

Real data (explicit download; needs Kaggle authentication, raw files are never committed):
```bash
uv run solarpulse datasets download solar_power_generation
uv run solarpulse ingest --source solar_power_generation
uv run solarpulse process --dataset solar_power_generation
uv run solarpulse analyze anomalies 2020-05-15 2020-06-17 --asset 4135001
```

Use it from an MCP client:
```bash
claude mcp add solarpulse -- uv --directory "$PWD" run solarpulse-mcp      # Claude Code, STDIO
SOLARPULSE_HTTP_AUTH_MODE=disabled uv run solarpulse-mcp-http             # HTTP on 127.0.0.1 only
```

## MCP surface
| Tools (read-only) | Role |
|---|---|
| `get_energy_summary`, `get_asset_telemetry`, `detect_energy_anomalies`, `forecast_energy_generation`, `get_data_quality_report`, `compare_asset_performance`, `get_available_date_ranges` | `SolarPulse.Read` |
| `get_pipeline_health`, `list_available_datasets`, `get_dataset_profile`, `get_ingestion_status`, `get_data_quality_summary` | `SolarPulse.Operate` |

Resources: data dictionary, business metrics, pipeline catalog, forecasting methodology, assets.
Prompts: analyze an asset, investigate a production drop, summarize pipeline failures, evaluate
forecast quality. Details: [docs/mcp-tools.md](docs/mcp-tools.md), real example calls:
[docs/mcp-tool-examples.md](docs/mcp-tool-examples.md).

## Repository layout
```
src/solarpulse/
  catalog/      dataset catalog (verified facts only)      ingestion/   Kaggle, local, synthetic
  processing/   silver, gold, quality checks, reports      storage/     local + ADLS, verified cache
  analytics/    DuckDB repository, models, forecasting     services/    use cases shared by CLI & MCP
  mcp_server/   tools, resources, prompts, auth, HTTP app  agent/       MCP client + agent loop
  streaming/    Event Hubs replay/landing                  spark/       PySpark silver job
infrastructure/ Bicep (Container Apps), Entra app roles, ADX KQL
docs/           guides, ADRs 0001–0014, security, costs, interview guide
tests/          unit · contract · integration · agent · remote (HTTP+Entra) · spark · cloud (opt-in)
```

## What is verified and what is not
| Verified (automated, in CI) | Not verified (needs a subscription and your approval) |
|---|---|
| Pipeline on synthetic and real data; Spark ⇄ Polars parity on real data | ADLS, Key Vault, Event Hubs, Databricks, ADX against live Azure |
| All MCP tools via SDK client and STDIO subprocess | Container Apps deployment, managed identity, App Insights ingestion |
| HTTP server with locally signed Entra-style tokens: 401/421, roles, rate limit | Real Entra tokens from your tenant |
| Bicep compiles; container image builds and answers MCP `initialize` (CI) | A live run with Claude (needs `ANTHROPIC_API_KEY`) |
| pip-audit, bandit, gitleaks: no findings (2026-10-28) | |

## Documentation
- Data: [datasets](docs/datasets.md) · [ingestion](docs/data-ingestion.md) · [pipeline](docs/data-pipeline.md) · [quality](docs/data-quality.md) · [location inference](docs/location-inference.md)
- Analytics: [analytics](docs/analytics.md) · [forecasting](docs/forecasting-methodology.md)
- MCP & AI: [MCP explained](docs/mcp-explained.md) · [tools](docs/mcp-tools.md) · [AI client](docs/ai-client-integration.md) · [agent transcript](docs/agent-demo-transcript.md)
- Azure: [storage](docs/azure-storage.md) · [deployment stages](docs/azure-deployment.md) · [streaming & ADX](docs/azure-streaming-analytics.md) · [remote MCP](docs/remote-deployment.md) · [costs](docs/azure-costs.md)
- Engineering: [architecture](docs/architecture.md) · [security](docs/security.md) · [security review](docs/security-review.md) · [CI](docs/ci.md) · [ADRs](docs/adr) · [interview guide](docs/interview-guide.md) · [status](docs/PROJECT_STATUS.md)

## Data licence
The Kaggle "Solar Power Generation Data" files are "© Original Authors" and are not
redistributed here; download them yourself under Kaggle's terms. Synthetic fixtures are
generated and clearly labelled. Code: MIT (see [LICENSE](LICENSE)).
