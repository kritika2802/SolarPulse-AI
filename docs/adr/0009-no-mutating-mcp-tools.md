# ADR 0009: No mutating or acquisition tools over MCP; strict tool arguments

- Status: accepted (2026-10-27)

## Context
The dataset-ingestion brief allows a download/ingestion tool only "if there is a clear need".
An AI client could otherwise trigger network downloads, heavy processing or storage writes,
possibly due to prompt injection in retrieved data.

## Decision
- Expose only read-only observability tools (`list_available_datasets`, `get_dataset_profile`,
  `get_ingestion_status`, `get_data_quality_summary`, `get_available_date_ranges`).
- Downloads, ingestion and processing remain explicit CLI commands run by a human.
- Reject unknown tool argument names (the SDK silently drops them) via server middleware, so
  a misspelt filter cannot silently widen a query.
- Cap response sizes (telemetry ≤ 500 rows, anomalies ≤ 100, ingestion runs ≤ 50) because the
  SDK serialises structured output as indented JSON text as well.

## Consequences
The MCP surface cannot change data or incur cost. Operators re-run pipelines outside MCP. If a
future need arises, a mutating tool must have allowlisted inputs, rate limits, an explicit
confirmation step and audit logging.
