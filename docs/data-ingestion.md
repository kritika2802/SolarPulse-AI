# Data ingestion

```mermaid
flowchart LR
  A[datasets download<br/>Kaggle CLI or --from-dir] -->|temp dir, safe unzip, size caps| R[(raw/&lt;ds&gt;/&lt;download_id&gt;<br/>+ _download_manifest.json)]
  R -->|ingest: re-verify sha256,<br/>fingerprint dedupe| B[(bronze/&lt;ds&gt;/ingest_run=&lt;id&gt;)]
  B --> P[datasets profile<br/>JSON + Markdown]
  B --> L[analyze infer-longitude]
  A -.-> M[(_metadata/downloads)]
  B -.-> I[(_metadata/ingestion_runs)]
```

## Commands
```bash
uv sync --all-extras                                   # once
uv run solarpulse datasets list
uv run solarpulse datasets inspect solar_power_generation
uv run solarpulse datasets download solar_power_generation   # explicit; needs Kaggle auth
uv run solarpulse ingest --source solar_power_generation
uv run solarpulse datasets profile solar_power_generation
uv run solarpulse analyze infer-longitude solar_power_generation
```
`python -m solarpulse ...` works identically.

Offline alternative: download the ZIP from the Kaggle website and run
`uv run solarpulse datasets download solar_power_generation --from-dir ~/Downloads/<folder>`.

## Exit codes
0 ok · 1 unexpected · 2 usage · 3 unknown dataset · 4 missing credentials · 5 download failed ·
6 integrity error · 7 data not available · 8 inference not possible.

## Guarantees
- Downloads only happen via an explicit command — never at import, startup or in unit tests.
- Credentials: only their *presence* is checked; values are never read, logged or stored.
- Subprocess invoked with an argument list (no shell), with a timeout.
- Zip extraction rejects absolute paths, `..`, symlinks and archives above the size cap.
- Completeness marker written last; idempotent bronze via fingerprints; checksum re-verification.
- See ADR 0004 for rationale.
