# ADR 0005: Infer plant longitude from solar-noon timing; do not guess coordinates

- Status: accepted (2026-10-27)

## Context
The Kaggle dataset states only "two solar power plants in India". Picking a well-known solar
park would be fabrication. Weather enrichment needs coordinates.

## Decision
Infer longitude per plant from the irradiance-weighted daily centroid (solar noon), corrected by
the equation of time, assuming IST (UTC+5:30, India's single zone). Label the output
`inferred` with statistical and systematic uncertainty. Do not infer latitude.

## Consequences
Weather enrichment can use an evidence-based longitude band; latitude remains unknown, so any
enrichment must be presented as approximate. Method is validated against synthetic data with
known ground truth before being applied to real data.
