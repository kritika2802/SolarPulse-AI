# Forecasting methodology

- **Target:** plant AC energy (kWh) for local day D; prediction made at end of D−1; horizon 1–7 days.
- **Inputs:** past daily energy of complete days only. Excluded: TOTAL_YIELD (encodes the target,
  unreliable in Plant 2) and same-day observed weather (would require a weather forecast).
- **Baselines:** persistence (last complete day), rolling mean of 3 and of 7 complete days.
- **Evaluation:** rolling-origin backtest; targets split by date into train / validation / test;
  the model with the lowest validation MAE at horizon 1 is selected; test metrics (MAE, RMSE,
  MAPE, skill vs persistence) are reported for every model and never used for selection.
- **Prediction intervals:** 10th–90th percentile of the selected model's train+validation
  residuals per horizon (nominal 80%); omitted when fewer than 8 residuals exist; empirical test
  coverage is reported.
- **Limitations:** 34 days of history; ~7 test days per plant; no weather forecast; forecasts lie
  after the end of the historical data and cannot be verified.
- **Extensibility:** new models implement `Forecaster.predict(history, horizon)` (e.g. an LSTM
  with weather-forecast inputs) and are evaluated with the same protocol.
