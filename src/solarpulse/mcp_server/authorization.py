"""Role-based authorization and rate limiting for authenticated (HTTP) sessions.

Permissions come from Entra app roles (or delegated scopes) in the access token:

* ``SolarPulse.Read``     - energy, telemetry, anomalies, forecast, quality report, comparison,
                            resources and prompts.
* ``SolarPulse.Operate``  - pipeline and dataset observability tools (operator view).

Over STDIO there is no token: the process runs as the local user who launched it, so these
checks do not apply (the local trust model, see docs/security.md). Over HTTP every request is
authenticated by the SDK's bearer middleware before it reaches this code.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp_types import CallToolResult, ListToolsResult, TextContent

logger = logging.getLogger("solarpulse.mcp.authz")

READ = "SolarPulse.Read"
OPERATE = "SolarPulse.Operate"
OPERATOR_TOOLS = {
    "get_pipeline_health",
    "list_available_datasets",
    "get_dataset_profile",
    "get_ingestion_status",
    "get_data_quality_summary",
}
READ_METHODS = {
    "resources/list",
    "resources/read",
    "resources/templates/list",
    "prompts/list",
    "prompts/get",
}


def required_permission(tool: str) -> str:
    return OPERATE if tool in OPERATOR_TOOLS else READ


def _error(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)


class RoleAuthorization(ServerMiddleware[Any]):
    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        token = get_access_token()
        if token is None:  # STDIO / in-process: local trust model
            return await call_next(ctx)
        perms = set(token.scopes)
        if ctx.method == "tools/call" and isinstance(ctx.params, dict):
            tool = str(ctx.params.get("name"))
            need = required_permission(tool)
            if need not in perms:
                logger.info("forbidden", extra={"tool": tool, "required": need})
                return _error(f"Forbidden: '{tool}' requires the {need} role.")
        elif ctx.method in READ_METHODS and READ not in perms:
            from mcp.shared.exceptions import MCPError

            raise MCPError(-32003, f"Forbidden: requires the {READ} role.")
        result = await call_next(ctx)
        if ctx.method == "tools/list":
            result = _filter_tools(result, perms)
        return result


def _filter_tools(result: HandlerResult, perms: set[str]) -> HandlerResult:
    """Only advertise tools the caller may call (least surprise for the model)."""
    if isinstance(result, ListToolsResult):
        result.tools = [t for t in result.tools if required_permission(t.name) in perms]
    elif isinstance(result, dict) and isinstance(result.get("tools"), list):
        result["tools"] = [
            t for t in result["tools"] if required_permission(str(t.get("name"))) in perms
        ]
    return result


class RateLimit(ServerMiddleware[Any]):
    """Sliding-window limit on tools/call per authenticated principal (per replica).

    Protects the data backends from runaway agents. A global limit belongs in front of the
    service (e.g. Azure API Management) when running several replicas."""

    def __init__(self, per_minute: int, clock: Any = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._calls: dict[str, deque[float]] = defaultdict(deque)

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        token = get_access_token()
        if token is None or ctx.method != "tools/call":
            return await call_next(ctx)
        key = f"{token.client_id}|{token.subject}"
        now = self._clock()
        window = self._calls[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            logger.info("rate limited", extra={"client_id": token.client_id})
            return _error(f"Rate limit exceeded: at most {self.per_minute} tool calls per minute.")
        window.append(now)
        return await call_next(ctx)
