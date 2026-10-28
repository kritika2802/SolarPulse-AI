# Azure storage (ADLS Gen2)

SolarPulse reads and writes through one small `Storage` interface. Two implementations:

| Backend | Class | Used for |
|---|---|---|
| `local` (default) | `LocalStorage` | development, tests, the MCP server on your laptop |
| `adls` | `AdlsStorage` | Azure Data Lake Storage Gen2 (hierarchical namespace) |

Switching backends is configuration only — no business-logic change:

```bash
uv sync --extra azure
az login                                    # developer identity; in Azure: managed identity
export SOLARPULSE_STORAGE_BACKEND=adls
export SOLARPULSE_ADLS_ACCOUNT_URL=https://<account>.dfs.core.windows.net
export SOLARPULSE_ADLS_FILE_SYSTEM=solarpulse
export SOLARPULSE_ADLS_PREFIX=dev           # optional folder inside the container
```

## Layout (identical on both backends)
```
<prefix>/raw/<dataset>/<download_id>/...            optional (see licensing below)
<prefix>/bronze/<dataset>/ingest_run=<id>/<file>.csv
<prefix>/silver/<dataset>/<table>/ingest_run=<id>/data.parquet (+ _manifest.json)
<prefix>/gold/<dataset>/<table>/ingest_run=<id>/data.parquet   (+ _manifest.json)
<prefix>/_metadata/{downloads,ingestion_runs,pipeline_runs,quality,profiles,...}/
```

## Design decisions (ADR 0011)
- **Authentication:** only `DefaultAzureCredential` (managed identity in Azure, `az login` or
  environment-based workload identity locally). The adapter accepts no account keys, SAS tokens
  or connection strings, so none can leak through configuration. Recommended: disable Shared Key
  on the account (`--allow-shared-key-access false`).
- **Authorisation (least privilege):** RBAC on the *container* scope, not the account:
  *Storage Blob Data Contributor* for the pipeline identity; *Storage Blob Data Reader* is enough
  for the read-only MCP server.
- **Atomic writes:** upload to `<key>.<random>.tmp`, then rename onto the final path (atomic
  with a hierarchical namespace). Readers never see half-written objects; `.tmp` objects are
  hidden from listings.
- **Local cache with verification:** DuckDB, Polars and the CSV parsers read local files. For
  ADLS, objects are downloaded into `SOLARPULSE_CACHE_DIR` under their SHA-256 and checked
  against the hash recorded in the manifest; a mismatch raises `IntegrityError` (surfaced to
  MCP clients as `StorageReadError`). Cached files are re-verified before reuse.
- **Retries:** transient failures are handled by the Azure SDK's built-in retry policy; our
  operations are idempotent (overwrite-by-rename, fingerprint-deduplicated ingestion), so a
  retried call cannot create duplicates.
- **Duplicate processing:** unchanged — ingestion fingerprints and run-partitioned outputs work
  the same on ADLS.
- **Errors:** missing objects → `DataNotAvailableError`; other SDK failures →
  `StorageReadError`. Messages contain logical keys only — no URLs, tokens or SDK responses.

## Moving existing local data to ADLS
```bash
uv run solarpulse storage push              # dry run: lists what would be copied
uv run solarpulse storage push --execute    # copy + read-back SHA-256 verification
```
Copies `bronze/`, `silver/`, `gold/`, `_metadata/` with keys unchanged, so manifests and lineage
stay valid; identical objects are skipped, so re-running is safe. `raw/` is only copied with
`--include-raw`.

**Licensing:** the Kaggle files are "© Original Authors". Copying them into *your own private*
container for processing is not redistribution, but never make the container public and never
share SAS links to raw or bronze data.

## Secrets (Key Vault)
Only one secret exists in this pipeline: a Kaggle API token, needed when the **download** step
runs in Azure. If `SOLARPULSE_KEY_VAULT_URL` and `SOLARPULSE_KAGGLE_TOKEN_SECRET_NAME` are set,
the token is read with the workload identity (role *Key Vault Secrets User* on that vault) and
passed **only** to the Kaggle CLI child process environment — never logged, never on the command
line, never written anywhere. Locally, keep using `kaggle auth login`.

## Tests
- `tests/unit/test_storage_contract.py` runs the same contract against `LocalStorage` and
  `AdlsStorage` (with and without prefix) using an in-memory fake of the DataLake SDK.
- `tests/integration/test_adls_pipeline.py` runs download → bronze → silver/gold → MCP tool on the
  ADLS fake and checks the results equal the local backend's.
- `tests/cloud/test_adls_live.py` (marker `azure`) is skipped unless
  `SOLARPULSE_TEST_ADLS_ACCOUNT_URL` and `SOLARPULSE_TEST_ADLS_FILE_SYSTEM` are set.

What the fake cannot prove: real RBAC behaviour, network failures and rename semantics of the
service. Those need the live test, after Stage B is provisioned (with your approval).
