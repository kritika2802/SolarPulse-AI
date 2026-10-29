"""Server middleware: strict argument names and audit logging for tool calls.

Why strict arguments? The SDK silently ignores unknown tool arguments. A model that sends
``assetid`` instead of ``asset_id`` would then receive an all-plant answer that *looks* valid.
Rejecting unknown names with a readable tool error lets the model correct itself.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent

logger = logging.getLogger("solarpulse.mcp.audit")


class StrictToolArguments(ServerMiddleware[Any]):
    def __init__(self) -> None:
        self._server: MCPServer | None = None
        self._allowed: dict[str, set[str]] | None = None

    def bind(self, server: MCPServer) -> None:
        self._server = server

    async def _allowed_args(self) -> dict[str, set[str]]:
        if self._allowed is None:
            if self._server is None:
                raise RuntimeError("middleware not bound to a server")
            tools = await self._server.list_tools()
            self._allowed = {
                t.name: set((t.input_schema or {}).get("properties", {})) for t in tools
            }
        return self._allowed

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if ctx.method == "tools/call" and isinstance(ctx.params, dict):
            name = ctx.params.get("name")
            args = ctx.params.get("arguments") or {}
            allowed = (await self._allowed_args()).get(name) if isinstance(name, str) else None
            if allowed is not None and isinstance(args, dict):
                unknown = sorted(k for k in args if k not in allowed)
                if unknown:
                    logger.info(
                        "rejected unknown tool arguments",
                        extra={"tool": name, "unknown_args": unknown[:10]},
                    )
                    return CallToolResult(
                        content=[
                            TextContent(
                                type="text",
                                text=f"Invalid arguments: unknown argument(s) {unknown[:10]}; "
                                f"allowed: {sorted(allowed)}",
                            )
                        ],
                        is_error=True,
                    )
        return await call_next(ctx)


class AuditLog(ServerMiddleware[Any]):
    """One structured stderr line per request: method, tool, duration, error flag and, over
    HTTP, the caller's client id and object id (pseudonymous GUIDs, never the token).

    Argument values are deliberately NOT logged (they may contain user data)."""

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if ctx.request_id is None:
            return await call_next(ctx)
        started = time.perf_counter()
        target = ctx.params.get("name") if isinstance(ctx.params, dict) else None
        outcome = "ok"
        try:
            result = await call_next(ctx)
            if (isinstance(result, CallToolResult) and result.is_error) or (
                isinstance(result, dict) and result.get("isError")
            ):
                outcome = "tool_error"
            return result
        except Exception as exc:
            outcome = f"protocol_error:{type(exc).__name__}"
            raise
        finally:
            token = get_access_token()
            logger.info(
                "mcp request",
                extra={
                    "method": ctx.method,
                    "client_id": token.client_id if token else None,
                    "subject": token.subject if token else None,
                    "target": target if isinstance(target, str) else None,
                    "outcome": outcome,
                    "duration_ms": round(1000 * (time.perf_counter() - started), 1),
                },
            )
