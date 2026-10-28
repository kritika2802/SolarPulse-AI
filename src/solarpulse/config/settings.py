"""Application settings.

Only non-secret configuration lives here. Secrets (Kaggle tokens, Azure keys) are never
read into settings; external tools discover them from their own documented locations.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, overridable with ``SOLARPULSE_*`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="SOLARPULSE_", env_file=".env", extra="ignore")

    data_root: Path = Field(default=Path("data"), description="Root of local analytical storage.")
    dataset_id: str = Field(
        default="solar_power_generation",
        pattern=r"^[a-z][a-z0-9_]{2,63}$",
        description="Dataset served by the analytics services / MCP server.",
    )
    # ---- storage backend (Milestone 6) ----
    storage_backend: Literal["local", "adls"] = "local"
    adls_account_url: str | None = Field(
        default=None,
        pattern=r"^https://[a-z0-9]{3,24}\.dfs\.core\.windows\.net/?$",
        description="ADLS Gen2 DFS endpoint, e.g. https://<account>.dfs.core.windows.net",
    )
    adls_file_system: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$",
        description="ADLS Gen2 file system (container) name.",
    )
    adls_prefix: str = Field(
        default="",
        pattern=r"^([a-z0-9_\-]+(/[a-z0-9_\-]+)*)?$",
        description="Optional folder prefix inside the file system.",
    )
    cache_dir: Path = Field(
        default=Path(".cache/solarpulse"),
        description="Local cache for remote files (verified by checksum before use).",
    )
    # ---- streaming (Milestone 6b) ----
    eventhub_namespace: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z][a-zA-Z0-9-]{4,48}[a-zA-Z0-9]\.servicebus\.windows\.net$",
        description="Fully qualified Event Hubs namespace (no keys/connection strings).",
    )
    eventhub_name: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._\-]{0,255}$")
    eventhub_consumer_group: str = Field(default="$Default", pattern=r"^[$a-zA-Z0-9._\-]{1,50}$")
    # ---- telemetry backend (Milestone 6b) ----
    telemetry_backend: Literal["local", "adx"] = "local"
    adx_cluster_url: str | None = Field(
        default=None, pattern=r"^https://[a-z0-9\-]{4,22}\.[a-z0-9]+\.kusto\.windows\.net/?$"
    )
    adx_database: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_\-]{1,64}$")
    # ---- remote MCP server over HTTP (Milestone 7) ----
    http_host: str = Field(default="127.0.0.1", pattern=r"^[0-9a-zA-Z.:\-]{1,64}$")
    http_port: int = Field(default=8000, ge=1, le=65535)
    http_auth_mode: Literal["entra", "disabled"] = "entra"
    http_allow_unauthenticated_bind_all: bool = Field(
        default=False,
        description="Only for local containers: allow auth=disabled on 0.0.0.0 (port must be "
        "published to 127.0.0.1 only). Never set this in Azure.",
    )
    entra_tenant_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )
    entra_audience: str | None = Field(
        default=None,
        pattern=r"^(api://[A-Za-z0-9.\-/]{1,200}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$",
        description="Expected 'aud' claim (the API's application ID URI or client id).",
    )
    public_base_url: str | None = Field(
        default=None,
        pattern=r"^https://[A-Za-z0-9.\-]{1,253}(:[0-9]{1,5})?/?$",
        description="Public HTTPS URL of this server (used in OAuth protected-resource metadata).",
    )
    http_allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1:*", "localhost:*"],
        description="Host header allowlist (DNS-rebinding protection).",
    )
    rate_limit_per_minute: int = Field(default=60, ge=1, le=6000)
    # ---- secrets (Milestone 6) ----
    key_vault_url: str | None = Field(
        default=None, pattern=r"^https://[a-zA-Z0-9-]{3,24}\.vault\.azure\.net/?$"
    )
    kaggle_token_secret_name: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z0-9-]{1,127}$",
        description="Key Vault secret holding a Kaggle API token (used only by the download step).",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    download_timeout_seconds: int = Field(default=600, ge=10, le=3600)
    max_download_bytes: int = Field(
        default=500 * 1024 * 1024,
        ge=1024,
        description="Hard cap on the size of any downloaded archive (guards resource use).",
    )

    @field_validator("adls_file_system")
    @classmethod
    def _no_double_hyphen(cls, v: str | None) -> str | None:
        if v is not None and "--" in v:
            raise ValueError("container names cannot contain consecutive hyphens")
        return v


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
