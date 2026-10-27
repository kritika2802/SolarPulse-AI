# ADR 0003: Polars for transforms, DuckDB for serving queries, Parquet storage; Delta deferred

- Status: accepted (2026-10-27)

## Context
Local-first pipeline, later ported to Databricks. MCP tools must only run bounded,
parameterized queries.

## Decision
- Polars (lazy, expression API close to PySpark) for bronze->silver->gold.
- DuckDB over gold Parquet for parameterized read queries from services (Milestone 2+).
- Parquet as the analytical format. Delta Lake deferred to the Databricks stage, where its
  ACID MERGE/time-travel benefits are real; locally, immutable run-partitioned Parquet plus
  manifests give idempotency and lineage without the extra runtime.

## Consequences
Simple local runtime; the Spark port is a translation of expressions, not a redesign.
