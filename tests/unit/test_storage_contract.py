"""The same behavioural contract for every Storage backend (local and ADLS via SDK fake)."""

from __future__ import annotations

from pathlib import Path

import pytest

from solarpulse.domain.exceptions import DataNotAvailableError, IntegrityError
from solarpulse.ingestion.checksums import sha256_bytes
from solarpulse.storage.cache import local_copy
from solarpulse.storage.interfaces import Storage
from solarpulse.storage.local_storage import LocalStorage

pytest.importorskip("azure.core", reason="optional 'azure' extra not installed")
from solarpulse.storage.adls_storage import AdlsStorage
from tests.fakes.adls import FakeDataLakeService


@pytest.fixture(params=["local", "adls", "adls_prefixed"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Storage:
    if request.param == "local":
        return LocalStorage(tmp_path / "data")
    prefix = "env/dev" if request.param == "adls_prefixed" else ""
    return AdlsStorage(FakeDataLakeService(), "solarpulse", prefix)


def test_round_trip_and_listing(store: Storage) -> None:
    store.write_bytes("bronze/ds/run=1/a.csv", b"a")
    store.write_bytes("bronze/ds/run=1/b.csv", b"b")
    store.write_bytes("gold/ds/t/data.parquet", b"g")
    assert store.exists("bronze/ds/run=1/a.csv") and not store.exists("bronze/ds/run=1/x.csv")
    assert store.read_bytes("bronze/ds/run=1/b.csv") == b"b"
    assert store.list_keys("bronze/ds") == ["bronze/ds/run=1/a.csv", "bronze/ds/run=1/b.csv"]
    assert store.list_keys("nothing/here") == []
    assert "gold/ds/t/data.parquet" in store.list_keys("")


def test_overwrite_is_atomic_and_leaves_no_temp(store: Storage) -> None:
    store.write_bytes("k/x.json", b"1")
    store.write_bytes("k/x.json", b"2")
    assert store.read_bytes("k/x.json") == b"2"
    assert store.list_keys("k") == ["k/x.json"]


def test_missing_object_raises_domain_error(store: Storage) -> None:
    with pytest.raises(DataNotAvailableError):
        store.read_bytes("missing/file.csv")


@pytest.mark.parametrize("key", ["../escape", "/abs", "a//b", "a\\b", "a/../b"])
def test_traversal_rejected(store: Storage, key: str) -> None:
    with pytest.raises(ValueError):
        store.write_bytes(key, b"x")
    with pytest.raises(ValueError):
        store.read_bytes(key)


def test_upload_file(store: Storage, tmp_path: Path) -> None:
    src = tmp_path / "f.csv"
    src.write_bytes(b"x,y\n1,2\n")
    store.upload_file(src, "raw/f.csv")
    assert store.read_bytes("raw/f.csv") == src.read_bytes()


def test_adls_uses_temp_then_rename() -> None:
    svc = FakeDataLakeService()
    AdlsStorage(svc, "solarpulse", "p").write_bytes("a/b.txt", b"hi")
    ops = svc.file_systems["solarpulse"].ops
    assert (
        ops[0][0] == "upload" and ops[0][1].startswith("p/a/b.txt.") and ops[0][1].endswith(".tmp")
    )
    assert ops[1] == ("rename", f"{ops[0][1]}->p/a/b.txt")
    assert set(svc.file_systems["solarpulse"].files) == {"p/a/b.txt"}


def test_local_copy_verifies_checksums(tmp_path: Path) -> None:
    remote = AdlsStorage(FakeDataLakeService(), "solarpulse")
    remote.write_bytes("gold/x/data.parquet", b"payload")
    good = sha256_bytes(b"payload")
    p = local_copy(remote, "gold/x/data.parquet", tmp_path / "cache", good)
    assert p.read_bytes() == b"payload" and p.parent == tmp_path / "cache"
    assert local_copy(remote, "gold/x/data.parquet", tmp_path / "cache", good) == p  # cache hit
    p.write_bytes(b"tampered")  # corrupted cache is not trusted: re-downloaded and verified
    assert (
        local_copy(remote, "gold/x/data.parquet", tmp_path / "cache", good).read_bytes()
        == b"payload"
    )
    with pytest.raises(IntegrityError):
        local_copy(remote, "gold/x/data.parquet", tmp_path / "cache2", sha256_bytes(b"other"))


def test_local_copy_zero_copy_for_local(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path / "data")
    store.write_bytes("a/b.bin", b"z")
    assert local_copy(store, "a/b.bin", tmp_path / "cache") == store.local_path("a/b.bin")


def test_sync_is_idempotent_and_dry_run_by_default(tmp_path: Path) -> None:
    from solarpulse.storage.sync import sync

    src = LocalStorage(tmp_path / "data")
    src.write_bytes("bronze/a.csv", b"1")
    src.write_bytes("gold/t/data.parquet", b"2")
    src.write_bytes("raw/x.csv", b"secret-ish raw")
    dst = AdlsStorage(FakeDataLakeService(), "solarpulse")
    dry = sync(src, dst)
    assert dry.planned == ["bronze/a.csv", "gold/t/data.parquet"] and dst.list_keys("") == []
    first = sync(src, dst, dry_run=False)
    assert first.copied == ["bronze/a.csv", "gold/t/data.parquet"] and first.bytes_copied == 2
    second = sync(src, dst, dry_run=False)
    assert second.copied == [] and len(second.skipped_identical) == 2
    assert "raw/x.csv" not in dst.list_keys("")
