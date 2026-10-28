# ADR 0011: ADLS Gen2 adapter with token-only auth, rename-based atomic writes and verified cache

- Status: accepted (2026-10-28)

## Decision
- Implement `AdlsStorage` against `azure-storage-file-datalake` with `DefaultAzureCredential`
  only (no keys/SAS/connection strings).
- Write via temporary object + rename for atomicity.
- Readers that need files (DuckDB, Polars) use `storage.cache.local_copy`, which verifies the
  manifest SHA-256 for both local and remote objects.
- A `storage push` command copies local outputs to ADLS idempotently with read-back verification.
- The adapter is tested against an in-memory SDK fake with the same contract tests as local
  storage; live tests are opt-in.

## Alternatives considered
- DuckDB's Azure extension reading `abfss://` directly: fewer copies, but adds a second auth path
  and makes integrity checks harder. Can be revisited for large data.
- `adlfs`/fsspec: extra abstraction layer we do not need for a handful of objects.

## Consequences
Business logic is unchanged across backends. Remote reads cost one download per object per
cache miss; acceptable for MB-scale gold tables.
