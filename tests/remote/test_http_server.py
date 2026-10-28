"""End-to-end over real HTTP: authentication, role-based authorization, metadata, limits."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import anyio
import httpx
import pytest

from solarpulse.agent.mcp_session import connect_http
from tests.remote.conftest import make_token

pytestmark = pytest.mark.integration
READ_TOOLS = {
    "get_energy_summary",
    "get_asset_telemetry",
    "detect_energy_anomalies",
    "forecast_energy_generation",
    "get_data_quality_report",
    "compare_asset_performance",
    "get_available_date_ranges",
}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "0"},
    },
}
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _session(url: str, token: str, fn: Callable[[Any], Any]) -> Any:
    async def main() -> Any:
        async with connect_http(url + "/mcp", token) as c:
            return await fn(c)

    return anyio.run(main)


def test_health_and_metadata_without_token(server_factory: Callable[..., str]) -> None:
    url = server_factory()
    r = httpx.get(url + "/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    meta = httpx.get(url + "/.well-known/oauth-protected-resource/mcp")
    assert meta.status_code == 200
    body = meta.json()
    assert body["resource"] == "https://mcp.example.test/mcp"
    assert body["authorization_servers"] == [
        "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
    ]


@pytest.mark.parametrize("auth", [None, "Bearer not-a-token", "Bearer " + "x" * 40])
def test_requests_without_valid_token_get_401(
    server_factory: Callable[..., str], auth: str | None
) -> None:
    url = server_factory()
    headers = dict(HEADERS) | ({"Authorization": auth} if auth else {})
    r = httpx.post(url + "/mcp", json=INIT, headers=headers)
    assert r.status_code == 401
    assert "resource_metadata" in r.headers.get("www-authenticate", "")


def test_wrong_audience_and_expired_tokens_get_401(server_factory: Callable[..., str]) -> None:
    url = server_factory()
    for tok in (
        make_token(["SolarPulse.Read"], aud="api://other"),
        make_token(["SolarPulse.Read"], exp_in=-600),
    ):
        r = httpx.post(
            url + "/mcp", json=INIT, headers=HEADERS | {"Authorization": f"Bearer {tok}"}
        )
        assert r.status_code == 401


def test_dns_rebinding_host_rejected(server_factory: Callable[..., str]) -> None:
    url = server_factory()
    tok = make_token(["SolarPulse.Read"])
    r = httpx.post(
        url + "/mcp",
        json=INIT,
        headers=HEADERS | {"Authorization": f"Bearer {tok}", "Host": "evil.example"},
    )
    assert r.status_code == 421


def test_reader_sees_and_calls_only_read_tools(server_factory: Callable[..., str]) -> None:
    url = server_factory()
    tok = make_token(["SolarPulse.Read"])

    async def fn(c: Any) -> Any:
        tools = {t.name for t in (await c.list_tools()).tools}
        ok = await c.call_tool(
            "get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-05-16"}
        )
        denied = await c.call_tool("get_pipeline_health", {})
        res = await c.read_resource("solar://assets")
        return tools, ok, denied, res

    tools, ok, denied, res = _session(url, tok, fn)
    assert tools == READ_TOOLS
    assert not ok.is_error and ok.structured_content["assets_included"] == 2
    assert denied.is_error and "requires the SolarPulse.Operate role" in denied.content[0].text
    assert res.contents


def test_operator_with_reader_role_sees_all_tools(server_factory: Callable[..., str]) -> None:
    url = server_factory()
    tok = make_token(["SolarPulse.Read", "SolarPulse.Operate"])

    async def fn(c: Any) -> Any:
        tools = {t.name for t in (await c.list_tools()).tools}
        health = await c.call_tool("get_pipeline_health", {"lookback_hours": 24})
        return tools, health

    tools, health = _session(url, tok, fn)
    assert len(tools) == 12 and not health.is_error


def test_token_without_roles_cannot_read_anything(server_factory: Callable[..., str]) -> None:
    url = server_factory()

    async def fn(c: Any) -> Any:
        tools = (await c.list_tools()).tools
        call = await c.call_tool(
            "get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-05-16"}
        )
        return tools, call

    tools, call = _session(url, make_token([]), fn)
    assert tools == [] and call.is_error and "Forbidden" in call.content[0].text


def test_rate_limit_per_principal(server_factory: Callable[..., str]) -> None:
    url = server_factory(rate_limit=2)
    tok = make_token(["SolarPulse.Read"])

    async def fn(c: Any) -> Any:
        args = {"start_date": "2020-05-15", "end_date": "2020-05-16"}
        return [await c.call_tool("get_energy_summary", args) for _ in range(3)]

    results = _session(url, tok, fn)
    assert [r.is_error for r in results] == [False, False, True]
    assert "Rate limit exceeded" in results[2].content[0].text


def test_plain_http_refused_for_remote_urls() -> None:
    async def main() -> None:
        async with connect_http("http://mcp.example.com/mcp", "t"):
            pass

    with pytest.raises(ValueError, match="https"):
        anyio.run(main)


def test_health_probe_works_with_platform_host_header(server_factory: Callable[..., str]) -> None:
    """Container Apps probes call /healthz with the replica IP as Host; it must not be blocked
    by the MCP endpoint's Host allowlist (which protects /mcp only)."""
    url = server_factory()
    r = httpx.get(url + "/healthz", headers={"Host": "10.0.0.7:8000"})
    assert r.status_code == 200


def test_audit_log_records_caller_but_not_token(
    server_factory: Callable[..., str], caplog: pytest.LogCaptureFixture
) -> None:
    url = server_factory()
    token = make_token(["SolarPulse.Read"])
    with caplog.at_level("INFO", logger="solarpulse.mcp.audit"):
        _session(url, token, lambda c: c.call_tool("get_available_date_ranges", {}))
    records = [
        r
        for r in caplog.records
        if r.name == "solarpulse.mcp.audit" and getattr(r, "method", "") == "tools/call"
    ]
    assert records
    rec = records[-1]
    assert rec.client_id == "test-client"  # type: ignore[attr-defined]
    assert rec.subject  # type: ignore[attr-defined]
    assert all(token not in str(r.__dict__) for r in caplog.records)
