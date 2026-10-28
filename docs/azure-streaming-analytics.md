# Stage C — streaming and analytics on Azure (Milestone 6b)

**Nothing here has been provisioned.** Code paths are tested locally with SDK fakes or local
Spark; Azure-side steps are documented for you to run after approving the cost
(see [azure-costs.md](azure-costs.md)).

```mermaid
flowchart LR
  subgraph Ingest
    R["solarpulse stream replay<br/>(historical, labelled)"] -->|AMQP, Entra ID| EH[(Event Hubs<br/>partition key plant:inverter)]
    DEV["IoT devices<br/>(real plants)"] -.->|MQTT/AMQP| IOT[IoT Hub] -.->|built-in endpoint| EH
  end
  EH -->|"stream consume<br/>(validate, dedupe)"| B[(ADLS bronze<br/>stream_telemetry)]
  EH -->|data connection| ADX[(Azure Data Explorer<br/>Telemetry table)]
  B --> DBX["Databricks job<br/>silver_generation.py"] --> S[(ADLS silver / Delta)]
  ADX -->|"KQL, bound parameters"| MCP[solarpulse-mcp<br/>get_asset_telemetry]
  S --> MCP
```

## 1. Event Hubs (streaming telemetry)
**When to use it instead of batch downloads:** when telemetry arrives continuously (seconds to
minutes latency) from many producers and several consumers need it (bronze landing, ADX,
alerting). The Kaggle files are historical, so batch remains the system of record; streaming is
demonstrated by *replaying* those rows as events, clearly labelled `replayed_historical=true`.

- **Event contract:** `streaming/events.py` (`TelemetryEvent` v1): strict schema, timezone-aware
  UTC timestamps, bounds, deterministic `event_id` = uuid5(plant, inverter, timestamp).
- **Producer:** `solarpulse stream replay START END --to-file x.jsonl` (dry run) or
  `--to-eventhub`. Batches per partition key (`plant:inverter`) so each inverter's events stay
  ordered; full batches are flushed automatically. At most 50,000 events per run.
- **Consumer:** `solarpulse stream consume` (Event Hubs) or `solarpulse stream land --from-file`
  (local simulation). Each micro-batch is validated; invalid events go to
  `quarantine/stream_telemetry/`; duplicates (same `event_id`) are skipped, so at-least-once
  delivery becomes effectively-once landing. Offsets should be checkpointed *after* landing — add
  `azure-eventhub-checkpointstoreblob` for production.
- **Identity:** `DefaultAzureCredential`; roles *Azure Event Hubs Data Sender* (replay) and
  *Azure Event Hubs Data Receiver* (consume) on the event hub. No connection strings/SAS.
- **Config:** `SOLARPULSE_EVENTHUB_NAMESPACE=<ns>.servicebus.windows.net`,
  `SOLARPULSE_EVENTHUB_NAME=telemetry`, `SOLARPULSE_EVENTHUB_CONSUMER_GROUP=$Default`.

### IoT Hub vs Event Hubs
For real plants, devices would connect to **IoT Hub** (per-device identity and credentials,
MQTT/AMQP, device twins, cloud-to-device commands, revocation). IoT Hub exposes an
Event-Hubs-compatible endpoint, so the same consumer, ADX connection and schema apply. Use plain
Event Hubs when producers are trusted services (e.g. a SCADA/historian gateway), not devices.

## 2. Azure Databricks (distributed processing)
`src/solarpulse/spark/silver_generation.py` is the PySpark version of the Polars silver step for
generation data (typing, quarantine, data-driven DC scale correction, all `dq_*` flags, UTC
conversion). It imports only `pyspark`, so the file can be uploaded as a job task as-is.

**Parity (measured, local Spark 3.5.9, 2026-10-28):**
| File | Spark rows / quarantine | Polars rows / quarantine | DC factor | All 6 flag counts equal |
|---|---|---|---|---|
| Plant_1_Generation_Data.csv (real) | 68,778 / 0 | 68,778 / 0 | 10.0 | yes |
| Plant_2_Generation_Data.csv (real) | 67,698 / 0 | 67,698 / 0 | 1.0 | yes |
`tests/spark/test_silver_parity.py` also checks row-by-row DC values, UTC timestamps and CSV line
numbers on the synthetic fixture (which contains duplicates and malformed rows).

**Portability:** parsing uses `try_to_timestamp` / `try_cast`, so the job also behaves correctly
under Spark 4's ANSI mode (malformed values are quarantined, not fatal). Tested locally on 3.5;
not yet run on a Databricks runtime.

**Running it on Databricks (outline):**
1. Workspace (Premium), Unity Catalog *storage credential* backed by a managed identity with
   *Storage Blob Data Contributor* on the container, and an *external location* for
   `abfss://solarpulse@<acct>.dfs.core.windows.net/`.
2. Job with one Python-file task, **job compute** (not all-purpose), single node, smallest
   available VM, auto-terminating when the job ends.
3. Parameters: `--input .../bronze/solar_power_generation/ingest_run=<id>/Plant_1_Generation_Data.csv
   --timestamp-format "%d-%m-%Y %H:%M" --plant-label plant_1 --output .../silver/generation
   --quarantine .../silver/quarantine_generation --format delta`.
4. Delta here gives ACID overwrite and time travel for reruns (ADR 0003 deferred Delta to this
   stage).

**Orchestration with Azure Data Factory (optional):** a pipeline with (1) a Web/Function
activity that runs the download with the Kaggle token from Key Vault, (2) a Databricks
Python activity per file, (3) a failure path that stops gold publication — the same
quality-gate rule as the local pipeline. ADF bills per activity run and integration-runtime
time, so a few runs per day stay cheap, but it is not needed for this project's size.

## 3. Azure Data Explorer (time-series analytics)
- `infrastructure/adx/01_tables.kql` — `Telemetry` table matching `TelemetryEvent` v1, JSON
  ingestion mapping `TelemetryEventV1`, retention policy.
- `infrastructure/adx/02_queries.kql` — daily energy, inverter-vs-peer median, time-series
  anomaly decomposition, freshness/duplicates.
- `infrastructure/adx/03_telemetry_query_used_by_solarpulse.kql` — the exact query the MCP
  server runs.
- **Backend switch:** `SOLARPULSE_TELEMETRY_BACKEND=adx`, `SOLARPULSE_ADX_CLUSTER_URL`,
  `SOLARPULSE_ADX_DATABASE` make `get_asset_telemetry` read from ADX
  (`KustoTelemetryBackend`); every other tool keeps using gold Parquet. Query text is constant;
  values are bound with `declare query_parameters` + `ClientRequestProperties`; the inverter id
  is re-validated before the call. Telemetry served from ADX carries a warning that silver
  quality flags are not available there.
- **Not validated against a live cluster.** The KQL and the parameter value formats follow the
  official docs but have not been executed. Expect small fixes on first run.
- **Free cluster:** Microsoft offers a free ADX cluster (no subscription needed, ~100 GB
  uncompressed, Event Hub connector supported, 1-year term, no SLA, *no managed identity*, not
  for personal/regulated data). It fits this project; the KustoTelemetryBackend would then use
  your user login (`az login`) rather than a managed identity.

## Tests added in 6b
| Test | Proves |
|---|---|
| `tests/unit/test_streaming.py` | deterministic ids, schema rejection, per-partition batching with overflow, validation + quarantine + idempotent landing |
| `tests/unit/test_kusto_backend.py` | constant KQL, bound parameters, injection attempt rejected before any call, sanitised errors |
| `tests/spark/test_silver_parity.py` | Spark == Polars on the synthetic fixture; malformed rows quarantined, not fatal |
| `tests/integration/test_pipeline.py::test_cli_stream_replay_and_land` | replay → JSONL → land → re-land deduplicated |
