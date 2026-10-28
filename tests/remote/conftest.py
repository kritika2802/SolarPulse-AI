"""Real HTTP server (uvicorn on 127.0.0.1) with Entra-style tokens signed by a local test key."""

from __future__ import annotations

import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest

jwt = pytest.importorskip("jwt", reason="optional 'http' extra not installed")
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from solarpulse.config.settings import Settings  # noqa: E402
from solarpulse.mcp_server.auth import EntraTokenVerifier  # noqa: E402
from tests.analytics.conftest import analytics_spec, ctx, inverter_ids  # noqa: E402, F401

TENANT = "11111111-2222-3333-4444-555555555555"
AUDIENCE = "api://solarpulse-test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(
    roles: list[str] | None = None,
    *,
    aud: str = AUDIENCE,
    tenant: str = TENANT,
    key: Any = KEY,
    exp_in: int = 600,
    alg: str = "RS256",
    **extra: Any,
) -> str:
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
        "aud": aud,
        "iat": now,
        "nbf": now,
        "exp": now + exp_in,
        "azp": "test-client",
        "oid": str(uuid.uuid4()),
        "tid": tenant,
        "roles": roles or [],
        **extra,
    }
    if alg == "none":
        return jwt.encode(claims, key=None, algorithm="none")
    if alg == "HS256":
        return jwt.encode(claims, key="shared-secret-0123456789abcdef0123456789", algorithm="HS256")
    return jwt.encode(claims, key=key, algorithm=alg, headers={"kid": "test"})


@pytest.fixture(scope="session")
def verifier() -> EntraTokenVerifier:
    return EntraTokenVerifier(TENANT, AUDIENCE, key_resolver=lambda _t: KEY.public_key())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def server_factory(ctx: Any, verifier: EntraTokenVerifier) -> Iterator[Callable[..., str]]:  # noqa: F811
    import uvicorn

    from solarpulse.mcp_server.http_app import create_http_app

    started: list[tuple[uvicorn.Server, threading.Thread]] = []

    def start(rate_limit: int = 60) -> str:
        port = _free_port()
        settings = Settings(
            http_host="127.0.0.1",
            http_port=port,
            http_auth_mode="entra",
            entra_tenant_id=TENANT,
            entra_audience=AUDIENCE,
            public_base_url="https://mcp.example.test",
            http_allowed_hosts=[f"127.0.0.1:{port}"],
            rate_limit_per_minute=rate_limit,
        )
        app = create_http_app(settings, ctx=ctx, token_verifier=verifier)
        srv = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
        )
        th = threading.Thread(target=srv.run, daemon=True)
        th.start()
        for _ in range(100):
            if srv.started:
                break
            time.sleep(0.05)
        started.append((srv, th))
        return f"http://127.0.0.1:{port}"

    yield start
    for srv, th in started:
        srv.should_exit = True
        th.join(timeout=5)
