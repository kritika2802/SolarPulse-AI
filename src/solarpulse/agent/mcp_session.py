"""Connect an MCP client to the SolarPulse server."""

from __future__ import annotations

import os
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


def entra_access_token(audience: str) -> str:
    """Token for the remote MCP server. Prefer an explicit token from the environment (CI,
    demos); otherwise ask Entra via DefaultAzureCredential (az login / managed identity)."""
    explicit = os.environ.get("SOLARPULSE_MCP_ACCESS_TOKEN")
    if explicit:
        return explicit
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential().get_token(f"{audience.rstrip('/')}/.default").token


def validate_remote_url(url: str) -> str:
    """Bearer tokens must never travel in clear text: https only (http just for loopback)."""
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1")):
        raise ValueError("remote MCP URLs must use https:// (http only for 127.0.0.1)")
    return url


@asynccontextmanager
async def connect_http(url: str, token: str) -> AsyncIterator[Client]:
    """Connect over Streamable HTTP with a bearer token (never logged)."""
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    validate_remote_url(url)
    async with (
        httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx2.Timeout(30.0, read=300.0),
        ) as http,
        Client(streamable_http_client(url, http_client=http), read_timeout_seconds=60) as c,
    ):
        yield c
