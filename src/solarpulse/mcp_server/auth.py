"""Microsoft Entra ID bearer-token validation for the remote (HTTP) MCP server.

The MCP server is an OAuth 2.0 *resource server*: it never sees passwords and never issues
tokens. Clients obtain an access token from Entra ID for this API (audience = the app's
application ID URI) and send it as ``Authorization: Bearer <token>``. We validate:

* signature against Entra's published signing keys (JWKS), RS256 only (no ``none``/HS*),
* ``iss`` = ``https://login.microsoftonline.com/<tenant>/v2.0`` (v2 tokens only),
* ``aud`` = the configured audience, ``exp``/``nbf`` with small clock skew,
* the token carries ``roles`` (app roles) and/or ``scp`` (delegated scopes); these become the
  permissions checked by :mod:`solarpulse.mcp_server.authorization`.

Invalid tokens yield ``None`` (=> HTTP 401). Tokens and claims are never logged; only the
failure category is.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import anyio
from mcp.server.auth.provider import AccessToken

logger = logging.getLogger("solarpulse.mcp.auth")

KeyResolver = Callable[[str], Any]  # token -> signing key


def entra_issuer(tenant_id: str) -> str:
    return f"https://login.microsoftonline.com/{tenant_id}/v2.0"


def entra_jwks_url(tenant_id: str) -> str:
    return f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"


class EntraTokenVerifier:
    """Implements the MCP SDK ``TokenVerifier`` protocol."""

    def __init__(
        self,
        tenant_id: str,
        audience: str,
        key_resolver: KeyResolver | None = None,
        leeway_seconds: int = 60,
    ) -> None:
        import jwt  # optional 'http' extra

        self._jwt = jwt
        self.issuer = entra_issuer(tenant_id)
        self.audience = audience
        self.leeway = leeway_seconds
        if key_resolver is None:
            client = jwt.PyJWKClient(entra_jwks_url(tenant_id), cache_keys=True, lifespan=3600)
            key_resolver = lambda token: client.get_signing_key_from_jwt(token).key  # noqa: E731
        self._resolve_key = key_resolver

    def _verify_sync(self, token: str) -> AccessToken | None:
        jwt = self._jwt
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise jwt.InvalidAlgorithmError("unexpected algorithm")
            claims: dict[str, Any] = jwt.decode(
                token,
                key=self._resolve_key(token),
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                leeway=self.leeway,
                options={"require": ["exp", "iat", "iss", "aud"]},
            )
        except Exception as exc:  # any failure => unauthenticated; log the category only
            logger.info("token rejected", extra={"reason": type(exc).__name__})
            return None
        roles = [r for r in claims.get("roles", []) if isinstance(r, str)]
        scopes = [s for s in str(claims.get("scp", "")).split() if s]
        return AccessToken(
            token=token,
            client_id=str(claims.get("azp") or claims.get("appid") or "unknown"),
            scopes=sorted(set(roles) | set(scopes)),
            expires_at=int(claims["exp"]),
            resource=self.audience,
            subject=str(claims.get("oid") or claims.get("sub") or ""),
            claims={"iss": claims["iss"], "tid": claims.get("tid")},
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        # JWKS fetch / RSA verification are blocking: keep them off the event loop.
        return await anyio.to_thread.run_sync(self._verify_sync, token)
