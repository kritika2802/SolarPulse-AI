"""Launch the real server as a subprocess and talk MCP over STDIO with the SDK client."""

from __future__ import annotations

import json
import sys
from typing import Any

import anyio
import pytest
from mcp import Client, StdioServerParameters

from solarpulse.services.context import ServiceContext
from tests.analytics.conftest import analytics_spec, ctx  # noqa: F401 - fixtures

pytestmark = pytest.mark.integration


def test_stdio_discovery_and_call(ctx: ServiceContext) -> None:  # noqa: F811
    root = ctx.storage.local_path("bronze")
    assert root is not None
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "solarpulse.mcp_server"],
        env={
            "SOLARPULSE_DATA_ROOT": str(root.parent),
            "SOLARPULSE_DATASET_ID": "synthetic_solar_fixture",
            "SOLARPULSE_LOG_LEVEL": "WARNING",
        },
    )

    async def main() -> dict[str, Any]:
        async with Client(params, read_timeout_seconds=30) as c:
            tools = await c.list_tools()
            result = await c.call_tool(
                "get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-05-16"}
            )
            assets = await c.read_resource("solar://assets")
            return {
                "protocol": c.protocol_version,
                "tools": [t.name for t in tools.tools],
                "result": result,
                "assets": assets,
            }

    out = anyio.run(main)
    assert out["protocol"]
    assert {"get_energy_summary", "get_asset_telemetry", "get_pipeline_health"} <= set(out["tools"])
    assert len(out["tools"]) == 12
    assert not out["result"].is_error
    assert out["result"].structured_content["assets_included"] == 2
    assert len(json.loads(out["assets"].contents[0].text)) == 2 + 16
