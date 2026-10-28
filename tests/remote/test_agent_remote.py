"""The agent CLI talks to a remote (HTTP + Entra) MCP server exactly as it does over STDIO."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from typer.testing import CliRunner

from solarpulse.agent.mcp_session import validate_remote_url
from solarpulse.cli import app
from solarpulse.config.settings import get_settings
from tests.remote.conftest import AUDIENCE, make_token

pytestmark = pytest.mark.integration
DATASET = "synthetic_solar_fixture"


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOLARPULSE_DATASET_ID", DATASET)
    monkeypatch.delenv("SOLARPULSE_ENTRA_AUDIENCE", raising=False)
    get_settings.cache_clear()


def test_agent_demo_over_remote_http(
    server_factory: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = server_factory()
    monkeypatch.setenv("SOLARPULSE_MCP_ACCESS_TOKEN", make_token(["SolarPulse.Read"]))
    result = CliRunner().invoke(
        app,
        [
            "agent",
            "demo",
            "--scenario",
            "investigate_anomaly",
            "--json",
            "--url",
            url + "/mcp",
            "--audience",
            AUDIENCE,
        ],
    )
    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    assert data["stop_reason"] == "end_turn"
    assert [s["tool"] for s in data["steps"]][:2] == [
        "get_available_date_ranges",
        "detect_energy_anomalies",
    ]
    assert all(not s["is_error"] for s in data["steps"])


def test_agent_remote_requires_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOLARPULSE_MCP_ACCESS_TOKEN", "unused")
    result = CliRunner().invoke(app, ["agent", "demo", "--url", "https://mcp.example.test/mcp"])
    assert result.exit_code == 2


@pytest.mark.parametrize("url", ["http://mcp.example.test/mcp", "ftp://x", "http://localhost:1"])
def test_plain_http_rejected_before_any_token_is_fetched(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SOLARPULSE_MCP_ACCESS_TOKEN", raising=False)
    with pytest.raises(ValueError):
        validate_remote_url(url)
    result = CliRunner().invoke(app, ["agent", "demo", "--url", url, "--audience", AUDIENCE])
    assert result.exit_code == 2
