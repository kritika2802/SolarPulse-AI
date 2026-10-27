from __future__ import annotations

from pathlib import Path

import pytest

from solarpulse.ingestion.checksums import sha256_bytes, sha256_file
from solarpulse.storage.interfaces import Storage
from solarpulse.storage.local_storage import LocalStorage


def test_implements_protocol(storage: LocalStorage) -> None:
    assert isinstance(storage, Storage)


def test_write_read_list(storage: LocalStorage) -> None:
    storage.write_bytes("a/b/c.txt", b"hello")
    assert storage.exists("a/b/c.txt")
    assert storage.read_bytes("a/b/c.txt") == b"hello"
    assert storage.list_keys("a") == ["a/b/c.txt"]
    assert storage.list_keys("missing") == []


def test_atomic_write_leaves_no_temp_files(storage: LocalStorage) -> None:
    storage.write_bytes("x/y.bin", b"1")
    storage.write_bytes("x/y.bin", b"2")
    files = [p.name for p in (storage.root / "x").iterdir()]
    assert files == ["y.bin"]
    assert storage.read_bytes("x/y.bin") == b"2"


def test_upload_file_preserves_bytes(storage: LocalStorage, tmp_path: Path) -> None:
    src = tmp_path / "src.csv"
    src.write_bytes(b"a,b\n1,2\n")
    storage.upload_file(src, "bronze/t/src.csv")
    target = storage.local_path("bronze/t/src.csv")
    assert target is not None
    assert sha256_file(target) == sha256_file(src)


@pytest.mark.parametrize("key", ["../escape", "/abs", "a/../../b", "a//b", "a\\b", "", "./a"])
def test_path_traversal_rejected(storage: LocalStorage, key: str) -> None:
    with pytest.raises(ValueError):
        storage.write_bytes(key, b"x")


def test_sha256_known_vector() -> None:
    assert sha256_bytes(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
