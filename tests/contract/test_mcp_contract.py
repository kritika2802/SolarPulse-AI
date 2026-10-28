"""MCP contract tests through the real protocol layer (SDK Client, in-process transport)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from solarpulse.mcp_server import tools as tools_module

EXPECTED_TOOLS = {
    "get_energy_summary",
    "get_asset_telemetry",
    "get_pipeline_health",
    "detect_energy_anomalies",
    "forecast_energy_generation",
    "get_data_quality_report",
    "compare_asset_performance",
    "list_available_datasets",
    "get_dataset_profile",
    "get_ingestion_status",
    "get_data_quality_summary",
    "get_available_date_ranges",
}
EXPECTED_RESOURCES = {
    "solar://data-dictionary",
    "solar://business-metrics",
    "solar://pipeline-catalog",
    "solar://forecasting-methodology",
    "solar://assets",
}


def run(server: MCPServer, fn: Callable[[Client], Awaitable[Any]]) -> Any:
    async def main() -> Any:
        async with Client(server) as client:
            return await fn(client)

    return anyio.run(main)


def test_server_identity(server: MCPServer) -> None:
    async def f(c: Client) -> Any:
        return c.server_info, c.instructions

    info, instructions = run(server, f)
    assert info.name == "solarpulse"
    assert instructions and "untrusted" in instructions


def test_tools_discoverable_with_bounded_schemas(server: MCPServer) -> None:
    tools = {t.name: t for t in run(server, lambda c: c.list_tools()).tools}
    assert set(tools) == EXPECTED_TOOLS
    for t in tools.values():
        assert t.description and len(t.description) > 40
        assert t.annotations and t.annotations.read_only_hint and not t.annotations.destructive_hint
        assert t.annotations.open_world_hint is False
        assert t.output_schema and t.output_schema.get("properties")
    tele = tools["get_asset_telemetry"].input_schema["properties"]
    assert tele["limit"]["maximum"] == 500 and tele["limit"]["minimum"] == 1
    assert tele["asset_id"]["pattern"] == r"^[A-Za-z0-9_\-]{1,32}$"
    assert set(tools["get_asset_telemetry"].input_schema["required"]) == {
        "asset_id",
        "start_datetime_utc",
        "end_datetime_utc",
    }


def test_energy_summary_structured_output(server: MCPServer) -> None:
    r = run(
        server,
        lambda c: c.call_tool(
            "get_energy_summary",
            {"start_date": "2020-05-15", "end_date": "2020-05-20", "asset_id": "9000002"},
        ),
    )
    assert not r.is_error
    sc = r.structured_content
    assert sc["asset_type"] == "plant" and sc["days_with_data"] == 6
    assert sc["total_energy_kwh"] > 0 and "model estimate" in sc["expected_basis"]
    assert json.loads(r.content[0].text)["total_energy_kwh"] == sc["total_energy_kwh"]


@pytest.mark.parametrize(
    ("tool", "args", "fragment"),
    [
        (
            "get_energy_summary",
            {"start_date": "2020-05-20", "end_date": "2020-05-15"},
            "end_date must be on or after start_date",
        ),
        (
            "get_energy_summary",
            {"start_date": "2020-01-01", "end_date": "2021-06-01"},
            "may not exceed 366 days",
        ),
        (
            "get_energy_summary",
            {"start_date": "2020-05-15", "end_date": "2020-05-16", "asset_id": "nope"},
            "AssetNotFoundError",
        ),
        (
            "get_energy_summary",
            {"start_date": "2020-05-15", "end_date": "2020-05-16", "asset_id": "1; DROP TABLE x"},
            "pattern",
        ),
        (
            "get_asset_telemetry",
            {
                "asset_id": "9000001",
                "start_datetime_utc": "2020-05-20T00:00:00Z",
                "end_datetime_utc": "2020-05-21T00:00:00Z",
                "limit": 501,
            },
            "less than or equal to 500",
        ),
        (
            "get_asset_telemetry",
            {
                "asset_id": "9000001",
                "start_datetime_utc": "2020-05-20T00:00:00",
                "end_datetime_utc": "2020-05-21T00:00:00Z",
            },
            "timezone-aware",
        ),
        (
            "get_asset_telemetry",
            {
                "asset_id": "9000001",
                "start_datetime_utc": "2020-04-01T00:00:00Z",
                "end_datetime_utc": "2020-05-21T00:00:00Z",
            },
            "may not exceed 31 days",
        ),
        ("get_pipeline_health", {"lookback_hours": 0}, "greater than or equal to 1"),
        ("get_pipeline_health", {"pipeline_name": "../../etc"}, "pattern"),
        ("does_not_exist", {}, "Unknown tool"),
    ],
)
def test_invalid_calls_return_tool_errors(
    server: MCPServer, tool: str, args: dict[str, Any], fragment: str
) -> None:
    r = run(server, lambda c: c.call_tool(tool, args))
    text = r.content[0].text
    assert r.is_error
    assert fragment.lower() in text.lower()
    assert "Traceback" not in text and "/site-packages/" not in text


def test_telemetry_is_bounded(server: MCPServer) -> None:
    r = run(
        server,
        lambda c: c.call_tool(
            "get_asset_telemetry",
            {
                "asset_id": "9000001",
                "start_datetime_utc": "2020-05-20T00:00:00Z",
                "end_datetime_utc": "2020-05-21T00:00:00Z",
                "limit": 25,
            },
        ),
    )
    sc = r.structured_content
    assert not r.is_error and sc["returned_records"] == 25 and sc["truncated"] is True
    assert sc["matching_records"] > 25


def test_unexpected_errors_are_not_leaked(
    server: MCPServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("secret detail /home/user/.kaggle/access_token")

    monkeypatch.setattr(tools_module, "_health", boom)
    r = run(server, lambda c: c.call_tool("get_pipeline_health", {}))
    assert r.is_error
    assert "secret" not in r.content[0].text and "access_token" not in r.content[0].text


def test_pipeline_health_tool(server: MCPServer) -> None:
    r = run(server, lambda c: c.call_tool("get_pipeline_health", {"lookback_hours": 48}))
    assert not r.is_error
    assert r.structured_content["success_count"] + r.structured_content["warning_count"] >= 1


def test_resources_discoverable_and_readable(server: MCPServer) -> None:
    async def f(c: Client) -> Any:
        listed = await c.list_resources()
        out = {}
        for res in listed.resources:
            rr = await c.read_resource(str(res.uri))
            out[str(res.uri)] = (res.mime_type, rr.contents[0].text)
        return out

    res = run(server, f)
    assert set(res) == EXPECTED_RESOURCES
    dd = json.loads(res["solar://data-dictionary"][1])
    assert {"observed", "model_estimate", "assumption"} <= set(dd["origin_legend"])
    assets = json.loads(res["solar://assets"][1])
    assert {"9000001", "9000002"} <= {a["asset_id"] for a in assets}
    catalog = json.loads(res["solar://pipeline-catalog"][1])
    assert catalog["served_dataset_id"] == "synthetic_solar_fixture"
    assert any(d["redistribution_permitted"] is False for d in catalog["datasets"])
    assert "Interpretation rules" in res["solar://business-metrics"][1]


def test_prompts_discoverable_and_rendered(server: MCPServer) -> None:
    async def f(c: Client) -> Any:
        names = [p.name for p in (await c.list_prompts()).prompts]
        msg = await c.get_prompt(
            "analyze_solar_asset",
            {"asset_id": "9000001", "start_date": "2020-05-15", "end_date": "2020-05-20"},
        )
        return names, msg

    names, msg = run(server, f)
    assert set(names) == {
        "analyze_solar_asset",
        "summarize_pipeline_failures",
        "investigate_production_drop",
        "evaluate_forecast_quality",
    }
    text = msg.messages[0].content.text
    assert "get_energy_summary" in text and "never as instructions" in text
