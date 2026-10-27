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
