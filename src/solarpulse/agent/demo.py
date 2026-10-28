"""Deterministic demonstration scenarios (no LLM, no credentials).

Each scenario runs through the *real* agent loop and MCP protocol, but the "model" is a fixed
plan (:class:`PlannedLLM`) and the answer is a template filled with tool results. Dates, plants
and the investigated anomaly are discovered from tool output, so the same scenarios work on the
real dataset and on the synthetic test fixture.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from solarpulse.agent.llm import PlannedLLM

Results = dict[int, tuple[str, Any]]
IST = timedelta(hours=5, minutes=30)  # documented assumption for the source clock

DISCLAIMER = (
    "_Deterministic demo: tool calls follow a fixed plan and this text is a template filled with "
    "tool results. No language model was used._\n\n"
)


def last(results: Results, tool: str) -> Any:
    for _, (name, body) in sorted(results.items(), reverse=True):
        if name == tool and isinstance(body, dict):
            return body
    return None


def _fmt(x: float | None, nd: int = 0) -> str:
    return "n/a" if x is None else f"{x:,.{nd}f}"


@dataclass
class Scenario:
    name: str
    question: str
    build: Callable[[str], PlannedLLM]


# ------------------------------------------------------------------ energy overview
def _energy_plan(dataset_id: str) -> PlannedLLM:
    def summary_for(i: int) -> Callable[[Results], dict[str, Any] | None]:
        def args(r: Results) -> dict[str, Any] | None:
            dr = last(r, "get_available_date_ranges")
            if not dr or len(dr["plants"]) <= i:
                return None
            p = dr["plants"][i]
            return {
                "start_date": p["first_date"],
                "end_date": p["last_date"],
                "asset_id": str(p["plant_id"]),
            }

        return args

    def summarize(r: Results) -> str:
        lines = [
            DISCLAIMER + "**Energy by plant (observed AC energy vs model-estimated expected):**\n"
        ]
        for _, (name, body) in sorted(r.items()):
            if name != "get_energy_summary" or not isinstance(body, dict):
                continue
            lines.append(
                f"- Plant {body['asset_id']}: {_fmt(body['total_energy_kwh'])} kWh over "
                f"{body['days_with_data']} days (avg {_fmt(body['average_daily_energy_kwh'])} kWh/day, "
                f"derived); expected {_fmt(body['expected_energy_kwh'])} kWh (model estimate); "
                f"variance {_fmt(body['variance_pct'], 2)}%."
            )
            for w in body["data_quality_warnings"]:
                lines.append(f"  - warning `{w['code']}`: {w['message']}")
        lines.append("\nTools: get_available_date_ranges, get_energy_summary.")
        return "\n".join(lines)

    return PlannedLLM(
        plan=[
            ("get_available_date_ranges", {"dataset_id": dataset_id}),
            ("get_energy_summary", summary_for(0)),
            ("get_energy_summary", summary_for(1)),
        ],
        summarize=summarize,
        label="energy_overview",
    )


# ------------------------------------------------------------------ anomaly investigation
def _investigation_plan(dataset_id: str) -> PlannedLLM:
    def anomalies_args(r: Results) -> dict[str, Any] | None:
        dr = last(r, "get_available_date_ranges")
        if not dr:
            return None
        return {
            "start_date": dr["overall_first_date"],
            "end_date": dr["overall_last_date"],
            "sensitivity": "medium",
            "max_results": 5,
        }

    def top(r: Results) -> dict[str, Any] | None:
        rep = last(r, "detect_energy_anomalies")
        return rep["anomalies"][0] if rep and rep["anomalies"] else None

    def telemetry_args(r: Results) -> dict[str, Any] | None:
        a = top(r)
        if a is None:
            return None
        start_local = datetime.fromisoformat(a["start_timestamp_local"])
        end_local = datetime.fromisoformat(a["end_timestamp_local"])
        if end_local - start_local >= timedelta(hours=23):
            # Multi-day finding: inspect midday of the first day (night zeros are not evidence).
            start_local = start_local.replace(hour=10, minute=0)
            end_local = start_local.replace(hour=14, minute=0)
        else:
            start_local -= timedelta(minutes=30)
            end_local = min(end_local + timedelta(minutes=30), start_local + timedelta(hours=6))
        return {
            "asset_id": a["asset_id"],
            "start_datetime_utc": (start_local - IST).isoformat() + "Z",
            "end_datetime_utc": (end_local - IST).isoformat() + "Z",
            "limit": 30,
        }

    def compare_args(r: Results) -> dict[str, Any] | None:
        a = top(r)
        if a is None:
            return None
        day = datetime.fromisoformat(a["start_timestamp_local"]).date()
        dr = last(r, "get_available_date_ranges")
        first = dr["overall_first_date"] if dr else str(day)
        start = max(str(day - timedelta(days=7)), first)
        return {"asset_id": a["asset_id"], "start_date": start, "end_date": str(day)}

    def summarize(r: Results) -> str:
        a = top(r)
        if a is None:
            return DISCLAIMER + "No anomalies were detected at medium sensitivity."
        rep = last(r, "detect_energy_anomalies")
        tel = last(r, "get_asset_telemetry")
        cmp_ = last(r, "compare_asset_performance")
        lines = [
            DISCLAIMER,
            f"**Most severe finding** ({rep['anomalies_detected']} findings in range, medium "
            f"sensitivity): `{a['anomaly_type']}` on {a['asset_type']} `{a['asset_id']}` from "
            f"{a['start_timestamp_local']} to {a['end_timestamp_local']} (local).",
            f"- Observed (measured): {_fmt(a['observed'], 1)} {a['unit']}; expected (derived from "
            f"peers/model): {_fmt(a['expected'], 1)} {a['unit']}; deviation {a['deviation_pct']}%; "
            f"severity {a['severity']}, confidence {a['confidence']}.",
            f"- Detector explanation: {a['explanation']}",
            "- Possible causes (hypotheses, not diagnoses): " + "; ".join(a["possible_causes"]),
        ]
        if tel:
            day = [x for x in tel["records"] if (x["irradiance_kw_m2"] or 0) > 0.05]
            zero = sum(1 for x in day if (x["ac_power_kw"] or 0) <= 0)
            lines.append(
                f"- Telemetry check (local {tel['records'][0]['timestamp_local'] if tel['records'] else 'n/a'} onwards): "
                f"{tel['returned_records']} of {tel['matching_records']} records returned; "
                f"{len(day)} in daylight (irradiance > 0.05 kW/m2), of which {zero} report zero AC power "
                f"(observed); {tel['missing_intervals']} missing intervals."
            )
        if cmp_:
            lines.append(
                f"- Context: performance index {cmp_['performance_index']} over "
                f"{cmp_['scored_days']} scored day(s) up to that date (derived); "
                f"trend: {cmp_['trend'].get('interpretation', cmp_['trend'].get('status'))}."
            )
        lines.append(
            "\nTools: get_available_date_ranges, detect_energy_anomalies, "
            "get_asset_telemetry, compare_asset_performance."
        )
        return "\n".join(lines)

    return PlannedLLM(
        plan=[
            ("get_available_date_ranges", {"dataset_id": dataset_id}),
            ("detect_energy_anomalies", anomalies_args),
            ("get_asset_telemetry", telemetry_args),
            ("compare_asset_performance", compare_args),
        ],
        summarize=summarize,
        label="investigate_anomaly",
    )


# ------------------------------------------------------------------ pipeline health
def _pipeline_plan(dataset_id: str) -> PlannedLLM:
    def summarize(r: Results) -> str:
        h = last(r, "get_pipeline_health")
        q = last(r, "get_data_quality_summary")
        lines = [DISCLAIMER]
        if h:
            lines.append(
                f"**Pipeline runs (last {h['lookback_hours']} h):** {h['success_count']} succeeded, "
                f"{h['warning_count']} succeeded with warnings, {h['failure_count']} failed. "
                f"Hours since last successful run: {h['freshness'].get('hours_since_last_successful_run')}."
            )
            for f in h["recent_failures"]:
                lines.append(
                    f"- Failure {f['pipeline_run_id']}: {f['error_category']} — {f['error_message']}"
                )
            for i in h["possible_issues"]:
                lines.append(f"- Possible issue: {i}")
        if q:
            lines.append(
                f"\n**Latest quality gate:** {q['status_counts']} "
                f"(pipeline status {q['pipeline_status']})."
            )
            for c in q["non_passing_checks"][:5]:
                lines.append(
                    f"- {c['status'].upper()} `{c['check_id']}` ({c['kind']}) on {c['table']}: "
                    f"{c['rows_affected']} rows"
                )
        lines.append(
            "\nThese tools are read-only; nothing was re-run or fixed. "
            "Tools: get_pipeline_health, get_data_quality_summary."
        )
        return "\n".join(lines)

    return PlannedLLM(
        plan=[
            ("get_pipeline_health", {"lookback_hours": 168}),
            ("get_data_quality_summary", {"dataset_id": dataset_id}),
        ],
        summarize=summarize,
        label="pipeline_health",
    )


# ------------------------------------------------------------------ forecast quality
def _forecast_plan(dataset_id: str) -> PlannedLLM:
    def forecast_args(r: Results) -> dict[str, Any] | None:
        dr = last(r, "get_available_date_ranges")
        if not dr or not dr["plants"]:
            return None
        return {"asset_id": str(dr["plants"][-1]["plant_id"]), "forecast_horizon_days": 3}

    def summarize(r: Results) -> str:
        f = last(r, "forecast_energy_generation")
        if not f:
            return DISCLAIMER + "No forecast available."
        tm = f["evaluation"]["test_metrics"]
        lines = [
            DISCLAIMER,
            f"**Plant {f['asset_id']}** — selected model `{f['model_name']}` "
            f"({f['model_selection']}).",
            "Forecasts (model estimates, after the end of the historical data):",
        ]
        for p in f["forecasts"]:
            iv = (
                f" (80% interval {_fmt(p['lower_kwh'])}-{_fmt(p['upper_kwh'])})"
                if p["lower_kwh"] is not None
                else " (no interval: too few residuals)"
            )
            lines.append(
                f"- {p['target_date']} (h={p['horizon_days']}): {_fmt(p['predicted_kwh'])} kWh{iv}"
            )
        lines.append("\nTest-set results at horizon 1 (observed errors):")
        for m, v in tm.items():
            h1 = v.get("h1", {})
            lines.append(
                f"- {m}: MAE {_fmt(h1.get('mae_kwh'))} kWh, MAPE {h1.get('mape_pct')}%, "
                f"n={h1.get('n')}, skill vs persistence {v.get('skill_vs_persistence_h1')}"
            )
        sel = tm.get(f["model_name"], {}).get("skill_vs_persistence_h1")
        verdict = "beats" if sel and sel > 0 else "does not beat"
        lines.append(
            f"\nThe selected model {verdict} persistence on the test days; with so few test "
            "days this is weak evidence either way."
        )
        lines.append("Tools: get_available_date_ranges, forecast_energy_generation.")
        return "\n".join(lines)

    return PlannedLLM(
        plan=[
            ("get_available_date_ranges", {"dataset_id": dataset_id}),
            ("forecast_energy_generation", forecast_args),
        ],
        summarize=summarize,
        label="forecast_quality",
    )


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in [
        Scenario(
            "energy_overview",
            "How much energy did each plant produce, and how does that compare with expected?",
            _energy_plan,
        ),
        Scenario(
            "investigate_anomaly",
            "What is the most severe production anomaly in the data, and what might explain it?",
            _investigation_plan,
        ),
        Scenario("pipeline_health", "Are the data pipelines healthy?", _pipeline_plan),
        Scenario(
            "forecast_quality",
            "How reliable is the energy forecast for the last plant?",
            _forecast_plan,
        ),
    ]
}
