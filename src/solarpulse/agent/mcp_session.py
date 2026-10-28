"""Connect an MCP client to the SolarPulse server."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import Client, StdioServerParameters


def stdio_parameters(data_root: Path, dataset_id: str) -> StdioServerParameters:
    """Launch ``python -m solarpulse.mcp_server`` as a child process.

    The SDK passes only a small allowlist of environment variables (PATH, HOME, ...) plus the
    ones given here, so secrets in the agent's environment (e.g. ANTHROPIC_API_KEY) are NOT
    inherited by the server process.
    """
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "solarpulse.mcp_server"],
        env={
            "SOLARPULSE_DATA_ROOT": str(data_root.resolve()),
            "SOLARPULSE_DATASET_ID": dataset_id,
            "SOLARPULSE_LOG_LEVEL": "WARNING",
        },
    )


@asynccontextmanager
async def connect_stdio(data_root: Path, dataset_id: str) -> AsyncIterator[Client]:
    async with Client(stdio_parameters(data_root, dataset_id), read_timeout_seconds=60) as client:
        yield client
