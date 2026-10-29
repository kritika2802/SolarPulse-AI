"""Remote MCP server: Streamable HTTP + Microsoft Entra ID (Milestone 7).

Differences from STDIO (see docs/mcp-explained.md and docs/security.md):
* the server is a network service, so EVERY request must carry a valid Entra access token;
* authorization is role-based (``SolarPulse.Read`` / ``SolarPulse.Operate``);
* Host-header allowlisting protects against DNS rebinding; request bodies are size-capped;
* stateless mode: no server-side session affinity is needed, so replicas can scale to zero and out.

Safety rule: the server refuses to start with authentication disabled unless it is bound to
loopback (or the explicit local-container override is set).
"""

from __future__ import annotations

import logging
from typing import Any

from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from solarpulse import __version__
from solarpulse.config.settings import Settings, get_settings
from solarpulse.logging_config import configure_logging
from solarpulse.mcp_server.auth import EntraTokenVerifier, entra_issuer
from solarpulse.mcp_server.authorization import RateLimit, RoleAuthorization
from solarpulse.mcp_server.server import create_server
from solarpulse.services.context import ServiceContext

logger = logging.getLogger("solarpulse.mcp.http")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class InsecureConfigurationError(RuntimeError):
    pass


def check_configuration(s: Settings) -> None:
    if s.http_auth_mode == "disabled":
        if s.http_host not in LOOPBACK and not s.http_allow_unauthenticated_bind_all:
            raise InsecureConfigurationError(
                "Refusing to serve without authentication on a non-loopback address. "
                "Use SOLARPULSE_HTTP_AUTH_MODE=entra (see docs/remote-deployment.md)."
            )
        return
    missing = [
        n
        for n, v in (
            ("SOLARPULSE_ENTRA_TENANT_ID", s.entra_tenant_id),
            ("SOLARPULSE_ENTRA_AUDIENCE", s.entra_audience),
            ("SOLARPULSE_PUBLIC_BASE_URL", s.public_base_url),
        )
        if not v
    ]
    if missing:
        raise InsecureConfigurationError(f"Entra authentication requires: {', '.join(missing)}")


def create_http_app(
    settings: Settings | None = None,
    ctx: ServiceContext | None = None,
    token_verifier: Any | None = None,
) -> Any:
    s = settings or get_settings()
    check_configuration(s)
    auth = None
    if s.http_auth_mode == "entra":
        if not (s.entra_tenant_id and s.entra_audience and s.public_base_url):
            raise InsecureConfigurationError("Entra settings missing")  # unreachable: checked
        token_verifier = token_verifier or EntraTokenVerifier(s.entra_tenant_id, s.entra_audience)
        auth = AuthSettings(
            issuer_url=entra_issuer(s.entra_tenant_id),
            resource_server_url=s.public_base_url.rstrip("/") + "/mcp",
            required_scopes=None,  # role checks happen per tool in RoleAuthorization
            # EntraTokenVerifier already enforces aud == SOLARPULSE_ENTRA_AUDIENCE (an
            # api:// URI, not the server URL), so the SDK's URL-based check is not used.
            validate_token_resource=False,
        )
    else:
        token_verifier = None
    server = create_server(
        ctx,
        auth=auth,
        token_verifier=token_verifier,
        extra_middleware=[RoleAuthorization(), RateLimit(s.rate_limit_per_minute)],
    )

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)  # type: ignore[untyped-decorator]
    async def healthz(_: Request) -> JSONResponse:
        # Liveness only: no data access, no details that would help an attacker.
        return JSONResponse({"status": "ok", "version": __version__})

    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(s.http_allowed_hosts),
            allowed_origins=[],
        ),
        host=s.http_host,
    )


def main() -> None:
    import uvicorn

    from solarpulse.observability import configure_observability

    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    configure_observability()
    app = create_http_app(s)
    logger.info(
        "starting MCP HTTP server",
        extra={"host": s.http_host, "port": s.http_port, "auth": s.http_auth_mode},
    )
    # proxy_headers: Container Apps terminates TLS at its ingress and forwards X-Forwarded-*.
    uvicorn.run(
        app,
        host=s.http_host,
        port=s.http_port,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_config=None,
        server_header=False,
    )


if __name__ == "__main__":
    main()
