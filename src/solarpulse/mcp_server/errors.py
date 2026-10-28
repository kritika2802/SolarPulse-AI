"""Map domain failures to MCP tool errors without leaking internals."""

from __future__ import annotations

from collections.abc import Callable
from threading import Lock
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, ValidationError

from solarpulse.domain.exceptions import SolarPulseError
from solarpulse.services.context import ServiceContext

# The SDK runs sync tools in worker threads; one DuckDB connection must not be shared
# concurrently, so service calls are serialised (cheap: each call takes milliseconds).
SERVICE_LOCK = Lock()


def format_validation_error(exc: ValidationError) -> str:
    """Field names and rule messages only — rejected values are not echoed back."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "request"
        parts.append(f"{loc}: {err['msg']}")
    return "Invalid arguments: " + "; ".join(parts)


def run_service[ReqT: BaseModel, RespT: BaseModel](
    ctx: ServiceContext,
    fn: Callable[[ServiceContext, ReqT], RespT],
    model: type[ReqT],
    **kwargs: Any,
) -> RespT:
    try:
        req = model.model_validate({k: v for k, v in kwargs.items() if v is not None})
    except ValidationError as exc:
        raise ToolError(format_validation_error(exc)) from None
    try:
        with SERVICE_LOCK:
            return fn(ctx, req)
    except SolarPulseError as exc:
        # Domain errors are written for end users (no paths, no secrets, no traces).
        raise ToolError(f"{type(exc).__name__}: {exc}") from None


def run_plain[RespT: BaseModel](
    ctx: ServiceContext, fn: Callable[[ServiceContext], RespT]
) -> RespT:
    """Service call without arguments (same locking and error mapping)."""
    try:
        with SERVICE_LOCK:
            return fn(ctx)
    except SolarPulseError as exc:
        raise ToolError(f"{type(exc).__name__}: {exc}") from None
