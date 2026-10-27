# ADR 0004: Raw landing + immutable bronze with checksum fingerprints

- Status: accepted (2026-10-27)

## Decision
1. Adapters fetch into a private temp dir; files are validated (expected files, size caps,
   safe zip extraction) before promotion to `raw/<dataset>/<download_id>/`.
2. `_download_manifest.json` is written last and is the completeness marker; readers ignore
   download folders without it (no half-written downloads are ever "complete").
3. `ingest` re-verifies raw checksums, computes a dataset fingerprint (sha256 over sorted
   `file:sha256` lines) and copies to `bronze/<dataset>/ingest_run=<id>/` only if the
   fingerprint is new; otherwise records `skipped_identical`.
4. Lineage (`_metadata/downloads`, `_metadata/ingestion_runs`) is stored apart from data and
   contains no secrets.

## Consequences
Re-running is safe and cheap; tampering/corruption between steps is detected; every bronze file
traces to a download, a source URL and a checksum. Maps directly onto ADLS paths + ADF.
