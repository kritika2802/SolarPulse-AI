from __future__ import annotations

import pytest
from mcp.server.mcpserver import MCPServer

from solarpulse.mcp_server.server import create_server
from solarpulse.services.context import ServiceContext
from tests.analytics.conftest import analytics_spec, ctx, inverter_ids  # noqa: F401 - fixtures


@pytest.fixture(scope="session")
def server(ctx: ServiceContext) -> MCPServer:  # noqa: F811
    return create_server(ctx)
