from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from solarpulse.catalog.models import Catalog
from solarpulse.config.secrets import KeyVaultSecretProvider, kaggle_env_from_key_vault
from solarpulse.config.settings import Settings
from solarpulse.domain.exceptions import CredentialsMissingError
from solarpulse.storage.factory import StorageConfigurationError, create_storage
from solarpulse.storage.local_storage import LocalStorage
from tests.unit.test_kaggle_source import FakeRunner


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("adls_account_url", "http://acct.dfs.core.windows.net"),
        ("adls_account_url", "https://acct.blob.core.windows.net"),
        ("adls_account_url", "https://evil.example.com/?x=acct.dfs.core.windows.net"),
        ("adls_file_system", "Bad_Name"),
        ("adls_file_system", "a--b"),
        ("adls_prefix", "../up"),
        ("key_vault_url", "https://vault.example.com"),
        ("storage_backend", "s3"),
    ],
)
def test_invalid_azure_settings(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(**{field: value})


def test_factory(tmp_path: Path) -> None:
    assert isinstance(create_storage(Settings(data_root=tmp_path)), LocalStorage)
    with pytest.raises(StorageConfigurationError):
        create_storage(Settings(storage_backend="adls"))


class FakeSecret:
    def __init__(self, value: str | None) -> None:
        self.value = value


class FakeSecretClient:
    def __init__(self, secrets: dict[str, str | None]) -> None:
        self.secrets = secrets

    def get_secret(self, name: str) -> FakeSecret:
        if name not in self.secrets:
            raise RuntimeError(f"404 secret {name} not found; raw body with internals")
        return FakeSecret(self.secrets[name])


def test_key_vault_provider(caplog: pytest.LogCaptureFixture) -> None:
    kv = KeyVaultSecretProvider(
        "https://x.vault.azure.net",
        client=FakeSecretClient({"kaggle-token": "tok-123", "empty": ""}),
    )
    assert kv.get("kaggle-token") == "tok-123"
    with pytest.raises(CredentialsMissingError, match="empty"):
        kv.get("empty")
    with pytest.raises(CredentialsMissingError) as exc:
        kv.get("missing")
    assert "internals" not in str(exc.value)
    assert all(
        "tok-123" not in r.getMessage() and "tok-123" not in str(r.__dict__) for r in caplog.records
    )


def test_kaggle_env_only_when_configured() -> None:
    assert kaggle_env_from_key_vault(Settings()) is None
    s = Settings(
        key_vault_url="https://myvault.vault.azure.net", kaggle_token_secret_name="kaggle-token"
    )
    env = kaggle_env_from_key_vault(
        s, provider=KeyVaultSecretProvider("u", FakeSecretClient({"kaggle-token": "tok"}))
    )
    assert env == {"KAGGLE_API_TOKEN": "tok"}


def test_kaggle_source_passes_key_vault_token_to_child_only(
    tmp_path: Path, catalog: Catalog
) -> None:
    import os

    from solarpulse.ingestion.sources.kaggle_source import KaggleDatasetSource

    runner = FakeRunner(files={"Plant_1_Generation_Data.csv": b"a\n1\n"})
    src = KaggleDatasetSource(
        runner=runner,
        credential_check=lambda: None,
        executable=lambda: "/usr/bin/kaggle",
        extra_env=lambda: {"KAGGLE_API_TOKEN": "tok"},
    )
    src.fetch(catalog.get("solar_power_generation"), tmp_path)
    _, kwargs = runner.calls[0]
    assert kwargs["env"]["KAGGLE_API_TOKEN"] == "tok"
    assert "tok" not in " ".join(runner.calls[0][0])  # never on the command line
    assert os.environ.get("KAGGLE_API_TOKEN") != "tok"  # parent environment untouched
