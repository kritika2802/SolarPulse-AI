# ADR 0007: Explainable statistical baselines before ML

- Status: accepted (2026-10-27)

## Context
34 days of data, unknown capacity, no weather forecasts. Results will be explained to users via
an AI client, so every number must be traceable.

## Decision
- Expected generation: irradiance x temperature OLS model per plant (calibrated on a fixed early
  window) and peer medians for inverters.
- Anomalies: robust z-scores (median/MAD) and peer-ratio rules with fixed, documented
  sensitivity presets; consecutive findings merged.
- Forecasting: persistence and rolling means with rolling-origin, date-split evaluation, and
  empirical intervals only when enough residuals exist.
- All analytics read through a repository with fixed SQL and bound parameters.

## Consequences
Fast, deterministic, testable against synthetic ground truth, and easy to explain. Accuracy is
modest; the forecasting interface allows an LSTM later, evaluated on the same protocol.
