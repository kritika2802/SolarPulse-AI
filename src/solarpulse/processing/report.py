"""Human-readable data quality + pipeline report built from stored metadata and gold tables."""

from __future__ import annotations

import json
from typing import Any

import polars as pl

from solarpulse.domain.exceptions import DataNotAvailableError
from solarpulse.processing.pipeline import list_pipeline_runs, read_table
from solarpulse.storage.interfaces import Storage


def build_report(storage: Storage, dataset_id: str) -> tuple[str, dict[str, Any]]:
    runs = [r for r in list_pipeline_runs(storage, dataset_id) if r.ingestion_run_id]
    if not runs:
        raise DataNotAvailableError(
            f"No pipeline runs for '{dataset_id}'. Run: solarpulse process --dataset {dataset_id}"
        )
    run = runs[-1]
    ir = run.ingestion_run_id or ""
    checks: list[dict[str, Any]] = json.loads(
        storage.read_bytes(f"_metadata/quality/{dataset_id}/{ir}/checks.json")
    )
    lines = [
        f"# Data quality and pipeline report: `{dataset_id}`",
        "",
        f"- Pipeline run: `{run.pipeline_run_id}` ({run.pipeline_name}) — **{run.status.value}**",
        f"- Ingestion run: `{ir}`",
        f"- Started / ended (UTC): {run.start_time_utc} / {run.end_time_utc}",
        f"- Records read / written to silver / quarantined: {run.records_read:,} / "
        f"{run.records_written:,} / {run.records_quarantined:,}",
        f"- Timestamp assumption: UTC{run.notes.get('timestamp_offset_hours', 0):+g} h — "
        f"{run.notes.get('timestamp_note')}",
        "",
        "## Quality checks",
        "",
        "| Status | Check | Kind | Table | Rows affected | Fraction |",
        "|---|---|---|---|---:|---:|",
    ]
    order = {"fail": 0, "warn": 1, "pass": 2}  # nosec B105
    for c in sorted(checks, key=lambda c: (order[c["status"]], c["check_id"], c["table"])):
        lines.append(
            f"| {c['status'].upper()} | {c['check_id']} | {c['kind']} | {c['table']} | "
            f"{c['rows_affected']:,} | {c['fraction']:.4%} |"
        )
    if run.notes.get("dc_scale"):
        lines += ["", "## DC scale decisions", ""]
        lines += [f"- plant {d['plant_id']}: {d['reason']}" for d in run.notes["dc_scale"]]
    if run.error_message:
        lines += ["", f"**Error:** {run.error_category}: {run.error_message}"]

    summary: dict[str, Any] = {"pipeline_run": run.model_dump(mode="json"), "checks": checks}
    if any(o.layer == "gold" for o in run.outputs):
        plant = read_table(storage, "gold", dataset_id, "daily_plant_generation", ir)
        agg = (
            plant.group_by("plant_id")
            .agg(
                pl.len().alias("days"),
                pl.col("is_complete_day").sum().alias("complete_days"),
                pl.col("energy_ac_kwh").sum().round(1).alias("total_energy_ac_kwh"),
                pl.col("energy_ac_kwh").mean().round(1).alias("mean_daily_energy_ac_kwh"),
                pl.col("specific_yield_proxy_kwh_per_kwh_m2")
                .median()
                .round(1)
                .alias("median_specific_yield_proxy"),
            )
            .sort("plant_id")
        )
        corr = read_table(storage, "gold", dataset_id, "weather_generation_correlation", ir)
        inv = read_table(storage, "gold", dataset_id, "daily_inverter_generation", ir)
        low = (
            inv.filter(pl.col("is_complete_day") & (pl.col("peer_ratio") < 0.9))
            .group_by("plant_id", "inverter_id")
            .len()
            .sort("len", descending=True)
            .head(5)
        )
        lines += ["", "## Gold summary (observed, derived from silver)", "", "```"]
        lines += [
            str(agg),
            str(corr.select("plant_id", "daylight_intervals", "pearson_ac_vs_irradiance")),
            "```",
        ]
        lines += [
            "",
            "Inverters with most complete days below 90% of their plant's peer median "
            "(candidates for investigation, not proven faults):",
            "",
            "```",
            str(low),
            "```",
        ]
        summary["plant_summary"] = agg.to_dicts()
    return "\n".join(lines) + "\n", summary
