"""Dataset profiling: machine-readable JSON plus a human-readable Markdown report.

The profiler reads every column as text first, so it observes the data exactly as
delivered (no silent type coercion) and then measures what each conversion would do.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from solarpulse.catalog.models import DatasetEntry, ExpectedFile, FileRole
from solarpulse.processing.timestamps import detect_format
from solarpulse.storage.interfaces import Storage

TS_COL, PLANT_COL, KEY_COL = "DATE_TIME", "PLANT_ID", "SOURCE_KEY"


def _numeric_stats(s: pl.Series) -> dict[str, Any] | None:
    raw = s.drop_nulls()
    num = raw.cast(pl.Float64, strict=False)
    failures = int(num.is_null().sum())
    if raw.len() == 0 or failures / raw.len() > 0.01:
        return None
    vals = num.drop_nulls()
    return {
        "unparseable": failures,
        "min": float(vals.min()) if vals.len() else None,  # type: ignore[arg-type]
        "max": float(vals.max()) if vals.len() else None,  # type: ignore[arg-type]
        "mean": round(float(vals.mean()), 6) if vals.len() else None,  # type: ignore[arg-type]
        "negative_count": int((vals < 0).sum()),
        "zero_count": int((vals == 0).sum()),
    }


def _interval_analysis(df: pl.DataFrame, ts: str, group: str | None) -> dict[str, Any]:
    cols = [group] if group else []
    d = (
        df.select([*cols, pl.col(ts)])
        .drop_nulls()
        .unique()
        .sort([*cols, ts])
        .with_columns(
            (pl.col(ts).diff().over(group) if group else pl.col(ts).diff())
            .dt.total_minutes()
            .alias("_gap_min")
        )
        .drop_nulls("_gap_min")
    )
    if d.height == 0:
        return {"modal_interval_minutes": None}
    counts = d["_gap_min"].value_counts(sort=True)
    modal = int(counts["_gap_min"][0])
    top = [{"minutes": int(m), "count": int(c)} for m, c in counts.head(5).iter_rows()]
    gaps = d.filter(pl.col("_gap_min") > modal)
    return {
        "modal_interval_minutes": modal,
        "share_at_modal_interval": round(int(counts["count"][0]) / d.height, 4),
        "top_intervals": top,
        "gaps_longer_than_modal": gaps.height,
        "largest_gap_minutes": int(d["_gap_min"].max()),  # type: ignore[arg-type]
        "intervals_shorter_than_modal": int((d["_gap_min"] < modal).sum()),
    }


def profile_file(path: Path, expected: ExpectedFile | None) -> dict[str, Any]:
    raw = pl.read_csv(path, infer_schema=False)
    columns = raw.columns
    prof: dict[str, Any] = {
        "file_name": path.name,
        "role": expected.role.value if expected else "unknown",
        "row_count": raw.height,
        "columns": columns,
        "schema_check": None,
        "column_profiles": {},
        "duplicates": {"full_row": int(raw.height - raw.unique().height)},
        "timestamp": None,
        "identifiers": {},
        "domain_checks": {},
        "findings": [],
    }
    findings: list[str] = prof["findings"]
    if expected and expected.expected_columns:
        missing = [c for c in expected.expected_columns if c not in columns]
        extra = [c for c in columns if c not in expected.expected_columns]
        prof["schema_check"] = {
            "missing": missing,
            "extra": extra,
            "matches": not (missing or extra),
        }
        if missing or extra:
            findings.append(f"schema drift: missing={missing} extra={extra}")

    for col in columns:
        s = raw[col]
        empty = int((s.str.strip_chars() == "").sum())
        cp: dict[str, Any] = {
            "null_count": int(s.null_count()),
            "empty_string_count": empty,
            "distinct_count": int(s.n_unique()),
            "sample_values": s.drop_nulls().unique(maintain_order=True).head(3).to_list(),
        }
        if col not in (TS_COL, KEY_COL):
            stats = _numeric_stats(s)
            if stats is not None:
                cp["inferred_type"] = "numeric"
                cp["numeric"] = stats
            else:
                cp["inferred_type"] = "string"
        else:
            cp["inferred_type"] = "timestamp" if col == TS_COL else "identifier"
        prof["column_profiles"][col] = cp

    df = raw
    if TS_COL in columns:
        det = detect_format(raw[TS_COL])
        ts_info: dict[str, Any] = {
            "detected_format": det.chosen_format,
            "ambiguous": det.ambiguous,
            "reason": det.reason,
            "candidates": [c.__dict__ for c in det.candidates if c.parsed_share > 0],
            "timezone": "not stated by source (naive local clock time)",
        }
        if det.ambiguous:
            findings.append(f"ambiguous timestamp format: {det.reason}")
        if det.chosen_format:
            df = raw.with_columns(
                pl.col(TS_COL).str.strip_chars().str.to_datetime(det.chosen_format, strict=False)
            )
            t = df[TS_COL].drop_nulls()
            ts_info |= {
                "min": str(t.min()),
                "max": str(t.max()),
                "distinct_timestamps": int(t.n_unique()),
                "distinct_days": int(t.dt.date().n_unique()),
                "dataset_level_intervals": _interval_analysis(df, TS_COL, None),
            }
            if KEY_COL in columns:
                ts_info["per_source_key_intervals"] = _interval_analysis(df, TS_COL, KEY_COL)
        prof["timestamp"] = ts_info

        keys = [c for c in (TS_COL, PLANT_COL, KEY_COL) if c in columns]
        key_dupes = df.height - df.unique(subset=keys).height
        prof["duplicates"]["business_key"] = {"key": keys, "duplicate_rows": int(key_dupes)}
        if key_dupes:
            findings.append(f"{key_dupes} rows duplicate the business key {keys}")

    if PLANT_COL in columns:
        prof["identifiers"]["plant_ids"] = sorted(df[PLANT_COL].drop_nulls().unique().to_list())
    if KEY_COL in columns:
        prof["identifiers"]["source_key_count"] = int(df[KEY_COL].n_unique())
        if PLANT_COL in columns:
            per = df.group_by(PLANT_COL).agg(pl.col(KEY_COL).n_unique().alias("n")).sort(PLANT_COL)
            prof["identifiers"]["source_keys_per_plant"] = dict(per.iter_rows())

    role = expected.role if expected else None
    if role is FileRole.GENERATION:
        prof["domain_checks"] = _generation_checks(df, findings)
    elif role is FileRole.WEATHER_SENSOR:
        prof["domain_checks"] = _weather_checks(df, findings)
    return prof


def _f(col: str) -> pl.Expr:
    return pl.col(col).cast(pl.Float64, strict=False)


def _generation_checks(df: pl.DataFrame, findings: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if {"DC_POWER", "AC_POWER"} <= set(df.columns):
        both = df.select(_f("DC_POWER").alias("dc"), _f("AC_POWER").alias("ac")).filter(
            (pl.col("ac") > 0) & (pl.col("dc") > 0)
        )
        if both.height:
            ratio = both["dc"] / both["ac"]
            med = float(ratio.median())  # type: ignore[arg-type]
            out["dc_to_ac_ratio"] = {
                "median": round(med, 4),
                "p05": round(float(ratio.quantile(0.05)), 4),  # type: ignore[arg-type]
                "p95": round(float(ratio.quantile(0.95)), 4),  # type: ignore[arg-type]
                "rows": both.height,
            }
            # Physical expectation: inverter efficiency ~0.95-0.99 => DC/AC ~1.01-1.06.
            if med > 1.5:
                findings.append(
                    f"DC/AC median ratio {med:.2f} is physically implausible for one inverter; "
                    "likely a unit/scale difference between DC_POWER and AC_POWER"
                )
            elif med < 1.0:
                findings.append(f"DC/AC median ratio {med:.3f} < 1 (AC exceeds DC): check units")
    if {"TOTAL_YIELD", "SOURCE_KEY", "DATE_TIME"} <= set(df.columns):
        dec = (
            df.select("SOURCE_KEY", "DATE_TIME", _f("TOTAL_YIELD").alias("ty"))
            .drop_nulls()
            .sort("SOURCE_KEY", "DATE_TIME")
            .with_columns(pl.col("ty").diff().over("SOURCE_KEY").alias("d"))
            .filter(pl.col("d") < 0)
        )
        out["total_yield_decreases"] = dec.height
        if dec.height:
            findings.append(
                f"TOTAL_YIELD decreases {dec.height} times (cumulative counter resets?)"
            )
    return out


def _weather_checks(df: pl.DataFrame, findings: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "IRRADIATION" in df.columns:
        irr = df.select(_f("IRRADIATION").alias("v"))["v"].drop_nulls()
        mx = float(irr.max()) if irr.len() else None  # type: ignore[arg-type]
        out["irradiation_max"] = mx
        if mx is not None and mx <= 2.0:
            out["irradiation_unit_hint"] = (
                "max <= 2 suggests kW/m2 (or kWh/m2 per interval), not W/m2; unit unverified"
            )
            findings.append("IRRADIATION unit undocumented; magnitude suggests kW/m2-scale")
    if {"PLANT_ID", "DATE_TIME"} <= set(df.columns):
        per = df.group_by("PLANT_ID", "DATE_TIME").len()
        out["rows_per_plant_timestamp_max"] = int(per["len"].max())  # type: ignore[arg-type]
        out["plant_level_sensor"] = bool(per["len"].max() == 1)
    return out


def _cross_file(files: list[dict[str, Any]]) -> dict[str, Any]:
    """Evidence for the generation-weather join design (cardinality, overlap)."""
    out: dict[str, Any] = {}
    by_plant: dict[str, dict[str, Any]] = {}
    for f in files:
        ids = f["identifiers"].get("plant_ids") or []
        for pid in ids:
            by_plant.setdefault(str(pid), {})[f["role"]] = {
                "file": f["file_name"],
                "source_keys": f["identifiers"].get("source_keys_per_plant", {}).get(pid),
                "ts_min": (f["timestamp"] or {}).get("min"),
                "ts_max": (f["timestamp"] or {}).get("max"),
            }
    out["plants"] = by_plant
    return out


def profile_dataset(
    entry: DatasetEntry, files: dict[str, Path], ingestion_run_id: str | None
) -> dict[str, Any]:
    expected = {f.name: f for f in entry.files}
    profiles = [profile_file(p, expected.get(name)) for name, p in sorted(files.items())]
    return {
        "dataset_id": entry.dataset_id,
        "ingestion_run_id": ingestion_run_id,
        "profiled_at_utc": datetime.now(UTC).isoformat(),
        "observation_type": "observed (source data as delivered)",
        "files": profiles,
        "cross_file": _cross_file(profiles),
    }


def render_markdown(profile: dict[str, Any]) -> str:
    lines = [
        f"# Dataset profile: `{profile['dataset_id']}`",
        "",
        f"- Ingestion run: `{profile['ingestion_run_id']}`",
        f"- Profiled at (UTC): {profile['profiled_at_utc']}",
        "",
    ]
    for f in profile["files"]:
        ts = f["timestamp"] or {}
        lines += [
            f"## {f['file_name']} ({f['role']})",
            "",
            f"- Rows: {f['row_count']:,}",
            f"- Columns: {', '.join(f['columns'])}",
            f"- Schema matches catalog: {(f['schema_check'] or {}).get('matches')}",
            f"- Full-row duplicates: {f['duplicates']['full_row']}; business-key duplicates: "
            f"{(f['duplicates'].get('business_key') or {}).get('duplicate_rows')}",
            f"- Timestamp format: `{ts.get('detected_format')}` (ambiguous: {ts.get('ambiguous')})",
            f"- Range: {ts.get('min')} -> {ts.get('max')} ({ts.get('distinct_days')} days)",
            f"- Modal interval (per source key): "
            f"{(ts.get('per_source_key_intervals') or {}).get('modal_interval_minutes')} min; "
            f"gaps: {(ts.get('per_source_key_intervals') or {}).get('gaps_longer_than_modal')}",
            f"- Identifiers: {f['identifiers']}",
            "",
            "| Column | Type | Nulls | Distinct | Min | Max | Negatives |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for col, cp in f["column_profiles"].items():
            n = cp.get("numeric") or {}
            lines.append(
                f"| {col} | {cp['inferred_type']} | {cp['null_count']} | {cp['distinct_count']} "
                f"| {n.get('min', '')} | {n.get('max', '')} | {n.get('negative_count', '')} |"
            )
        lines += ["", f"Domain checks: `{f['domain_checks']}`", ""]
        if f["findings"]:
            lines += ["**Findings**", ""] + [f"- {x}" for x in f["findings"]] + [""]
    return "\n".join(lines)


def write_dataset_profile(entry: DatasetEntry, storage: Storage) -> tuple[str, dict[str, Any]]:
    """Profile the latest bronze files and store JSON + Markdown under _metadata/profiles."""
    import json

    from solarpulse.ingestion.landing import latest_bronze_files

    run, keys = latest_bronze_files(storage, entry.dataset_id)
    paths = {n: p for n, k in keys.items() if (p := storage.local_path(k)) is not None}
    profile = profile_dataset(entry, paths, run.ingestion_run_id)
    prefix = f"_metadata/profiles/{entry.dataset_id}/{run.ingestion_run_id}"
    storage.write_bytes(
        f"{prefix}/profile.json", json.dumps(profile, indent=2, default=str).encode()
    )
    storage.write_bytes(f"{prefix}/profile.md", render_markdown(profile).encode())
    return prefix, profile
