# ADR 0012: Event replay, Spark parity job and an ADX telemetry backend

- Status: accepted (2026-10-28)

## Decision
- Stream by **replaying** historical silver rows as `TelemetryEvent` v1 (labelled
  `replayed_historical`), with deterministic event ids so landing is idempotent.
- Keep the Polars pipeline as the reference implementation and add a PySpark job whose output
  is asserted equal to it (parity test), instead of maintaining two diverging pipelines.
- Make telemetry queries pluggable (`TelemetryBackend`): local DuckDB by default, ADX optional.
  Gold analytics stay on Parquet; ADX serves raw, recent, high-volume telemetry.
- All Azure access via Entra ID (DefaultAzureCredential) and data-plane RBAC roles; no keys.

## Consequences
Streaming, Spark and ADX can be demonstrated without paying for them, and the same code runs
in Azure. ADX and Databricks paths remain unvalidated until provisioned.
