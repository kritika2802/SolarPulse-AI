# What would it cost to run everything live?

**Read this first.** I could not query live Azure prices (the retail-prices API is blocked from
my environments), so the figures below come from published list prices quoted by third-party
pages dated September–October 2026 (sources at the end) or are explicit assumptions. Prices vary
by region, currency and agreement and change over time. Check the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) for your region
before approving anything, and set a budget alert.

## The key idea: hourly-billed vs pay-per-use services
- **Pay-per-use (≈ $0 when idle):** ADLS Gen2, Container Apps (consumption, scale to zero),
  Key Vault, Log Analytics at our volume, Databricks *job* compute, ADF.
- **Billed per hour while they exist, even idle:** Event Hubs throughput units, a paid ADX
  cluster, any always-on VM or cluster, a NAT gateway, some container-registry tiers.
  These are what make a bill grow — so create them for a demo and delete them afterwards.

## Per-service estimate for this project's size
| Service | Milestone | How it is billed | Our usage | Estimate |
|---|---|---|---|---|
| ADLS Gen2 (hot, LRS) | 6a | GB-month + operations | ~0.03 GB, a few hundred ops/run | **< $1/month** (pessimistic assumptions) |
| Key Vault (standard) | 6a | per 10,000 operations | a few reads per pipeline run | **≈ $0** (cents) |
| Event Hubs Standard | 6b | per throughput unit-hour + per million events | 1 TU; ~136k events per full replay | **≈ $0.03/hour → ≈ $22/month if left on 24/7**; events ≈ $0.03 per million |
| Azure Data Explorer **free cluster** | 6b | free (limits apply) | ~0.1 GB | **$0** |
| ADX paid cluster (if you outgrow free) | 6b | compute hours + markup + storage | smallest dev SKU | hourly; **avoid unless needed** (not priced here) |
| Azure Databricks (Premium) jobs compute | 6b | $0.30 per DBU-hour + VM per hour | single-node job, ~5–10 min per run | **cents per run** (DBU rate per VM size: check calculator) |
| Databricks workspace network | 6b | possible **NAT gateway** (hourly) in some default configurations | – | **verify before creating**; can be ~$30+/month if present |
| Azure Data Factory (optional) | 6b | per activity run + runtime hours | a few runs | **< $1/month** |
| Container Apps (consumption) | 7 | vCPU-s, GiB-s, requests; free grant 180k vCPU-s, 360k GiB-s, 2M requests per month | demo traffic, scale to zero | **$0** within the free grant |
| Container registry | 7 | Basic tier billed daily | 1 image | **a few $/month** — or use GitHub Container Registry |
| Log Analytics / Application Insights | 7 | ≈ $2.30 per GB ingested | ≪ 1 GB of logs | **≈ $0–$2/month** |
| Anthropic API (agent `ask`, optional) | 5 | per token | a few questions | pay-as-you-go, set a Console spending limit |

## Three ways to run it
| Scenario | What stays up | Rough monthly cost |
|---|---|---|
| **Everything always on** | all of the above 24/7, incl. Event Hubs TU, Databricks workspace (with NAT gateway), registry | **≈ $35–70/month**, mostly Event Hubs + NAT gateway + registry |
| **Recommended portfolio setup** | ADLS, ADX free cluster, Key Vault, Container Apps (scale to zero), Log Analytics; Event Hubs and Databricks created only for a demo and deleted afterwards | **≈ $1–5/month**, plus a few dollars per demo day |
| **Demo day only** | create Stage B–D in the morning, `az group delete` in the evening | **< $5 for the day** |

## Cost controls built into the plan
1. One resource group per stage → one-command cleanup (`az group delete --name ... --yes`).
2. `az consumption budget create` with a low monthly amount (e.g. $5–10) and email alerts.
3. No always-on compute: Databricks job compute with auto-termination; Container Apps scale to zero.
4. Event Hubs: 1 throughput unit, deleted after demos.
5. ADX: the free cluster unless you have a reason to pay.
6. Nothing is created by code in this repository; every resource needs a manual command you approve.

## Sources (accessed 2026-10-28)
- Event Hubs Standard ≈ $0.03 per TU-hour, ≈ $0.028 per million events:
  [C3X, Sep 2026](https://c3x.dev/blog/azure-event-hubs-vs-service-bus-cost/)
- ADX free cluster terms and limits:
  [Microsoft Learn](https://learn.microsoft.com/en-us/azure/data-explorer/start-for-free)
- Databricks Premium Jobs Compute $0.30/DBU-hour; Standard tier retired:
  [usage.ai, Oct 2026](https://www.usage.ai/blogs/azure/databricks-pricing/)
- Container Apps consumption rates and free grant (from the Azure Retail Prices API, East US):
  [DevZero, Oct 2026](https://www.devzero.io/blog/azure-container-apps-pricing)
- Log Analytics ≈ $2.30/GB: [monitoringcost.com](https://monitoringcost.com/azure-monitor-cost)
- NAT gateway in Databricks default networking: not verified here — check the Databricks
  networking docs and the calculator before creating a workspace.
