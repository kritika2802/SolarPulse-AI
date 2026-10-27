"""Application settings.

Only non-secret configuration lives here. Secrets (Kaggle tokens, Azure keys) are never
read into settings; external tools discover them from their own documented locations.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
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
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    download_timeout_seconds: int = Field(default=600, ge=10, le=3600)
    max_download_bytes: int = Field(
        default=500 * 1024 * 1024,
        ge=1024,
        description="Hard cap on the size of any downloaded archive (guards resource use).",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
