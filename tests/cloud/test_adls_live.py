"""Live ADLS Gen2 test. Skipped unless explicitly configured; never runs in ordinary CI.

Requires: `uv sync --extra azure`, `az login` (or a managed identity) with
"Storage Blob Data Contributor" on a TEST file system, and:
  SOLARPULSE_TEST_ADLS_ACCOUNT_URL=https://<account>.dfs.core.windows.net
  SOLARPULSE_TEST_ADLS_FILE_SYSTEM=<test-container>
Objects are written under pytest/<random>/ and are NOT deleted (the adapter has no delete
operation by design); remove them with: az storage fs directory delete ... --name pytest
"""

from __future__ import annotations

import os
import secrets

import pytest

pytestmark = [
    pytest.mark.azure,
    pytest.mark.skipif(
        not (
            os.environ.get("SOLARPULSE_TEST_ADLS_ACCOUNT_URL")
            and os.environ.get("SOLARPULSE_TEST_ADLS_FILE_SYSTEM")
        ),
        reason="live ADLS test not configured",
    ),
]


def test_live_round_trip() -> None:
    from solarpulse.storage.adls_storage import AdlsStorage

    store = AdlsStorage.from_default_credential(
        os.environ["SOLARPULSE_TEST_ADLS_ACCOUNT_URL"],
        os.environ["SOLARPULSE_TEST_ADLS_FILE_SYSTEM"],
        f"pytest/{secrets.token_hex(4)}",
    )
    store.write_bytes("a/b.txt", b"hello")
    store.write_bytes("a/b.txt", b"hello again")
    assert store.read_bytes("a/b.txt") == b"hello again"
    assert store.list_keys("a") == ["a/b.txt"]
