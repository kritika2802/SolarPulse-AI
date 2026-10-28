"""Secret retrieval.

Secrets are fetched at the moment they are needed, kept in memory only, never logged and never
written to settings, manifests or files. In Azure, the workload's managed identity reads them
from Key Vault (role: *Key Vault Secrets User*, scoped to the vault). Locally, developers keep
using their tool's own credential store (e.g. ``kaggle auth login``).
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from solarpulse.config.settings import Settings
from solarpulse.domain.exceptions import CredentialsMissingError

logger = logging.getLogger(__name__)


class SecretProvider(Protocol):
    def get(self, name: str) -> str: ...


class KeyVaultSecretProvider:
    def __init__(self, vault_url: str, client: Any | None = None) -> None:
        if client is None:
            try:
                from azure.identity import DefaultAzureCredential
                from azure.keyvault.secrets import SecretClient
            except ImportError as exc:  # pragma: no cover
                raise CredentialsMissingError(
                    "Azure support is not installed: uv sync --extra azure"
                ) from exc
            client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
        self._client = client

    def get(self, name: str) -> str:
        try:
            value = self._client.get_secret(name).value
        except Exception as exc:
            # Log the secret NAME and error type only; never the value or the raw response.
            logger.warning(
                "key vault read failed",
                extra={"secret_name": name, "error_type": type(exc).__name__},
            )
            raise CredentialsMissingError(
                f"Secret '{name}' could not be read from Key Vault"
            ) from exc
        if not value:
            raise CredentialsMissingError(f"Secret '{name}' is empty")
        return str(value)


def kaggle_env_from_key_vault(
    settings: Settings, provider: SecretProvider | None = None
) -> dict[str, str] | None:
    """Environment for the Kaggle CLI subprocess when a Key Vault secret is configured."""
    if not (settings.key_vault_url and settings.kaggle_token_secret_name):
        return None
    provider = provider or KeyVaultSecretProvider(settings.key_vault_url)
    return {"KAGGLE_API_TOKEN": provider.get(settings.kaggle_token_secret_name)}
