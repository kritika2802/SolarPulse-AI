"""Regenerate docs/mcp-tool-examples.md from REAL calls against the local MCP server.

Usage:  uv run python scripts/mcp_tool_examples.py
Requires the real dataset to be downloaded, ingested and processed (see README).
Outputs are abbreviated (long lists cut to 2 items) but otherwise verbatim.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio
from mcp import Client

from solarpulse.mcp_server.server import create_server

CALLS: list[tuple[str, dict[str, Any], str]] = [
    ("get_available_date_ranges", {"dataset_id": "solar_power_generation"}, "ok"),
    ("get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-06-17"}, "ok"),
    (
        "get_asset_telemetry",
        {
            "asset_id": "1BY6WEcLGh8j5v7",
            "start_datetime_utc": "2020-06-14T05:30:00Z",
            "end_datetime_utc": "2020-06-14T06:00:00Z",
            "limit": 2,
        },
        "ok",
    ),
    (
        "detect_energy_anomalies",
        {
            "start_date": "2020-06-14",
            "end_date": "2020-06-14",
            "asset_id": "4135001",
            "max_results": 2,
        },
        "ok",
    ),
    (
        "compare_asset_performance",
        {"asset_id": "Quc1TzYxW2pYoWX", "start_date": "2020-06-01", "end_date": "2020-06-17"},
        "ok",
    ),
    ("forecast_energy_generation", {"asset_id": "4136001", "forecast_horizon_days": 2}, "ok"),
    (
        "get_data_quality_report",
        {"start_date": "2020-05-15", "end_date": "2020-06-17", "asset_id": "4136001"},
        "ok",
    ),
    ("get_pipeline_health", {"lookback_hours": 24}, "ok"),
    ("list_available_datasets", {}, "ok"),
    ("get_dataset_profile", {"dataset_id": "solar_power_generation"}, "ok"),
    ("get_ingestion_status", {"dataset_id": "solar_power_generation", "limit": 1}, "ok"),
    ("get_data_quality_summary", {"dataset_id": "solar_power_generation"}, "ok"),
    ("get_energy_summary", {"start_date": "2020-06-17", "end_date": "2020-05-15"}, "error"),
    (
        "get_energy_summary",
        {"start_date": "2020-05-15", "end_date": "2020-05-16", "assetid": "4135001"},
        "error",
    ),
    (
        "get_asset_telemetry",
        {
            "asset_id": "4135001",
            "start_datetime_utc": "2020-06-01T00:00:00",
            "end_datetime_utc": "2020-06-02T00:00:00Z",
        },
        "error",
    ),
    (
        "get_asset_telemetry",
        {
            "asset_id": "4135001",
            "start_datetime_utc": "2020-06-01T00:00:00Z",
            "end_datetime_utc": "2020-06-02T00:00:00Z",
            "limit": 5000,
        },
        "error",
    ),
    (
        "detect_energy_anomalies",
        {"start_date": "2020-05-15", "end_date": "2020-05-16", "asset_id": "nope"},
        "error",
    ),
    ("forecast_energy_generation", {"asset_id": "1BY6WEcLGh8j5v7"}, "error"),
    ("get_dataset_profile", {"dataset_id": "../../etc/passwd"}, "error"),
]


def _abbrev(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_abbrev(x) for x in obj[:2]] + (
            [f"... {len(obj) - 2} more"] if len(obj) > 2 else []
        )
    if isinstance(obj, dict):
        return {k: _abbrev(v) for k, v in obj.items()}
    return obj


async def main() -> str:
    out = [
        "# MCP tool examples (real output)",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `scripts/mcp_tool_examples.py` "
        "against "
        "the real Kaggle dataset through the SDK `Client` (in-process transport). Long lists are "
        "cut to 2 items; nothing else is edited.",
        "",
    ]
    async with Client(create_server()) as c:
        for name, args, _kind in CALLS:
            r = await c.call_tool(name, args)
            body = (
                json.dumps(_abbrev(r.structured_content), indent=2, default=str)
                if not r.is_error
                else r.content[0].text
            )
            label = "error" if r.is_error else "success"
            out += [
                f"## `{name}` — {label}",
                "",
                "```json",
                json.dumps(args),
                "```",
                "",
                "```" + ("json" if not r.is_error else "text"),
                body,
                "```",
                "",
            ]
    return "\n".join(out)


if __name__ == "__main__":
    md = anyio.run(main)
    Path("docs/mcp-tool-examples.md").write_text(md, encoding="utf-8")
    print("wrote docs/mcp-tool-examples.md")
