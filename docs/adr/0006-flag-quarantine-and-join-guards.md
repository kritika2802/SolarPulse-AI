# ADR 0006: Flag suspicious rows, quarantine unprocessable rows, guard joins

- Status: accepted (2026-10-27)

## Context
Real telemetry contains values that look wrong but may be real (negative night power, high
irradiance, counter quirks) and rows that cannot be interpreted at all.

## Decision
1. Quarantine only unprocessable rows (parse failures, missing keys, exact duplicates,
   conflicting business keys), preserving original text and lineage.
2. Everything else stays in silver with `dq_*` flags; aggregations decide what to exclude
   (e.g. negative power excluded from energy) and say so.
3. Corrections are data-driven and reversible: DC scale is detected per plant from evidence
   and the raw value is retained.
4. Joins declare cardinality (`m:1`) and assert row counts.
5. Heuristic checks can never fail the pipeline; physical/structural checks can, and a failure
   blocks gold publication while keeping silver for investigation.

## Consequences
No silent data loss; every exclusion is explainable. Analysts must respect flags, which the
gold layer does for them.
