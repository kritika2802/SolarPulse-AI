# Forecasting methodology

## Problem definition
- **Target:** plant AC energy (kWh) for local day D, integrated from 15-min AC power.
- **Prediction time:** end of day D−1. **Horizon:** 1–7 days (D … D+6).
- **Inputs:** only past daily energy of complete days. No TOTAL_YIELD (encodes the target and is
  unreliable in Plant 2) and no observed weather of the target day (that would require a weather
  *forecast*, which the dataset does not contain).

## Baselines
| Model | Prediction |
|---|---|
| persistence | last complete day's energy |
| rolling_mean_3d | mean of the last 3 complete days |
| rolling_mean_7d | mean of the last 7 complete days |

New models implement `Forecaster.predict(history, horizon)` and are registered in `MODELS`;
an LSTM (with weather forecasts as inputs) can be added without changing evaluation code.

## Evaluation (no leakage)
1. Rolling-origin backtest: at every origin, models see only complete days ≤ origin.
2. Targets are split by date (from `gold.forecasting_features`): train 05-17→06-04,
   validation 06-05→06-10, test 06-11→06-17. Incomplete target days are not scored.
3. Selection: lowest validation MAE at horizon 1. Test metrics are reported for every model and
   never used for selection.
4. Skill = 1 − MAE_model / MAE_persistence on test.
5. Prediction intervals: 10th–90th percentile of the selected model's train+validation residuals
   per horizon (nominal 80%); omitted below 8 residuals. Test coverage is reported.

## Results on the real data (h = 1, test n = 7 days per plant)
| Plant | Selected (validation MAE) | Test MAE kWh (MAPE) | Skill vs persistence | 80% interval test coverage |
|---|---|---|---|---|
| 4135001 | rolling_mean_7d (17,090.6) | 20,861.9 (14.99%) | −0.079 | 0.714 |
| 4136001 | rolling_mean_7d (15,181.3) | 15,559.4 (16.17%) | +0.069 | 0.857 |

Persistence test MAE: 19,331.1 kWh (Plant 1), 16,718.5 kWh (Plant 2).

**Interpretation:** with 34 days and no weather forecast, no baseline reliably beats persistence;
the model chosen on validation was slightly worse on test for Plant 1. Seven test days make all
of these numbers noisy. This is the honest benchmark any future model (e.g. LSTM + weather
forecast) must beat.
