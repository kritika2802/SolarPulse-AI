from __future__ import annotations

import pytest

from solarpulse.config.settings import Settings
from solarpulse.mcp_server.auth import EntraTokenVerifier
from solarpulse.mcp_server.http_app import InsecureConfigurationError, check_configuration
from tests.remote.conftest import AUDIENCE, OTHER_KEY, make_token


@pytest.mark.anyio
async def test_valid_token_maps_roles_and_identity(verifier: EntraTokenVerifier) -> None:
    tok = await verifier.verify_token(make_token(["SolarPulse.Read"], scp="user_impersonation"))
    assert tok is not None
    assert tok.scopes == ["SolarPulse.Read", "user_impersonation"]
    assert tok.client_id == "test-client" and tok.subject and tok.resource == AUDIENCE


@pytest.mark.anyio
@pytest.mark.parametrize(
    "token_kwargs",
    [
        {"aud": "api://someone-else"},
        {"tenant": "99999999-2222-3333-4444-555555555555"},
        {"key": OTHER_KEY},
        {"exp_in": -3600},
        {"alg": "none"},
        {"alg": "HS256"},
    ],
    ids=["wrong-audience", "wrong-issuer", "wrong-signature", "expired", "alg-none", "alg-hs256"],
)
async def test_invalid_tokens_rejected(
    verifier: EntraTokenVerifier, token_kwargs: dict[str, object]
) -> None:
    assert await verifier.verify_token(make_token(["SolarPulse.Read"], **token_kwargs)) is None  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_garbage_rejected_without_logging_token(
    verifier: EntraTokenVerifier, caplog: pytest.LogCaptureFixture
) -> None:
    assert await verifier.verify_token("not.a.jwt") is None
    assert all("not.a.jwt" not in str(r.__dict__) for r in caplog.records)


@pytest.mark.parametrize(
    ("kwargs", "ok"),
    [
        ({"http_auth_mode": "disabled", "http_host": "127.0.0.1"}, True),
        ({"http_auth_mode": "disabled", "http_host": "0.0.0.0"}, False),
        (
            {
                "http_auth_mode": "disabled",
                "http_host": "0.0.0.0",
                "http_allow_unauthenticated_bind_all": True,
            },
            True,
        ),
        ({"http_auth_mode": "entra"}, False),
        (
            {
                "http_auth_mode": "entra",
                "entra_tenant_id": "11111111-2222-3333-4444-555555555555",
                "entra_audience": "api://x",
                "public_base_url": "https://x.example",
            },
            True,
        ),
    ],
)
def test_startup_safety_checks(kwargs: dict[str, object], ok: bool) -> None:
    s = Settings(**kwargs)  # type: ignore[arg-type]
    if ok:
        check_configuration(s)
    else:
        with pytest.raises(InsecureConfigurationError):
            check_configuration(s)
