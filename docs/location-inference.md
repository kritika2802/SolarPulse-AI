# Inferring plant longitude from data

The Kaggle "Solar Power Generation Data" publisher says only that the two plants are in India.
We do **not** assign coordinates by guessing. Instead we infer **longitude** from the data and
label it `inferred` with an explicit uncertainty budget.

## Physics
Solar noon (sun highest) occurs on a clock at

```
noon_clock_min = 720 - 4·longitude - EoT + 60·utc_offset_h
```

- 4 minutes of clock time per degree of longitude (360° / 1440 min).
- EoT = equation of time (NOAA/Spencer approximation), between about +3.7 min (mid-May) and
  -1 min (mid-June) during the dataset's window.
- India uses a single time zone (IST = UTC+5:30, meridian 82.5°E, no DST), which is what makes
  the clock assumption defensible.

Solving for longitude: `longitude = (720 - EoT + 60·utc_offset_h - noon_clock_min) / 4`.

## Method (`solarpulse.analytics.solar_geometry.infer_longitude`)
1. Parse timestamps with the detected explicit format (avoids day/month mix-ups).
2. Per day, find the daylight window (irradiance > 5% of that day's max).
3. Exclude days that are overcast (max < 50% of the 90th-percentile daily max) or have gaps
   inside the daylight window.
4. Daily solar-noon estimate = irradiance-weighted time centroid. Cross-check = midpoint of
   the first and last daylight samples (cruder: quantised to the sampling interval).
5. Longitude per day; final estimate = median across usable days.

## Uncertainty budget
| Component | Value | Why |
|---|---|---|
| Statistical | robust SE of the median (1.253·1.4826·MAD/√n) | day-to-day noise, clouds |
| Interval labelling (systematic) | ±(sampling/2)/4 ° = ±1.875° for 15 min | unknown whether a timestamp marks the start, centre or end of an averaging interval |
| Conservative bound | 2·statistical + systematic | reported headline ± |

Not included and documented as assumptions: logger clock offset/drift, tilted non-south-facing
sensor orientation, one-sided shading.

## Why not latitude?
Latitude changes day length and peak irradiance, but both are confounded with sensor tilt,
clouds, soiling and calibration; 34 days near the June solstice give too little leverage.

## Validation (synthetic ground truth)
`tests/unit/test_solar_geometry.py` generates clear-sky data at known longitudes (77.0°E and
79.5°E) and requires recovery within ±0.3°. Local result on 2026-10-27 with the default fixture
(seed 42, 8 days, one injected overcast day): 77.009°E and 79.515°E, 7/8 days used. These
are synthetic numbers, not results for the real plants.

## Using the result
`uv run solarpulse analyze infer-longitude solar_power_generation` writes
`data/_metadata/location_inference/<dataset>/<ingestion_run>.json`.
Any downstream weather enrichment must carry the `inferred` label and the uncertainty.

## Results on the real data (ingestion run `20261027T131425281141Z-369c0d`)

| Plant | Longitude (inferred) | Statistical ± | Systematic ± | Conservative ± | Days used | Midpoint cross-check |
|---|---:|---:|---:|---:|---:|---:|
| 4135001 (Plant 1) | 80.44°E | 0.86° | 1.875° | 3.60° | 31/34 | 79.77°E |
| 4136001 (Plant 2) | 80.01°E | 0.54° | 1.875° | 2.96° | 31/34 | 77.89°E |

Both estimates lie inside India's longitude range. Latitude is unknown, so this defines a
north–south band, not a location.

### What the daily values show
Daily estimates scatter widely (Plant 1: 66.4°–94.1°; Plant 2: 71.6°–100.4°) because partial
cloud shifts the irradiance centroid; the late-May/June window overlaps the pre-monsoon period.
Plant 2's clearest days (22–28 May) agree within about ±0.5° around 80°E.

### Exploratory check (not yet part of the method)
Ranking days by profile roughness (Σ|second difference| / Σ irradiance) and keeping the
smoothest quarter gave: Plant 2 → 80.00°E (MAD 0.39° over 7 days); Plant 1 → 79.02°E (MAD
1.88°). Plant 1's sensor is far rougher even on its best days (roughness 0.08 vs 0.01), so its
estimate is the weaker of the two. To avoid tuning the method until it produces a preferred
number, a clear-day filter will only be adopted if it is specified in advance and validated on
synthetic data with injected partial clouds.

### Implication for weather enrichment
A longitude band without latitude is not enough to query a point-based weather API
responsibly. Open-Meteo enrichment for these plants stays disabled unless a latitude source
is found; plant sensor data remains the primary weather signal.
