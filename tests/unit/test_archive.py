from __future__ import annotations

import stat
import zipfile
from pathlib import Path

import pytest

from solarpulse.domain.exceptions import IntegrityError
from solarpulse.ingestion.sources.archive import safe_extract_zip


def _zip(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


def test_extracts_normal_archive(tmp_path: Path) -> None:
    z = _zip(tmp_path / "ok.zip", {"a.csv": b"1", "sub/b.csv": b"2"})
    out = safe_extract_zip(z, tmp_path / "out", 1000)
    assert sorted(p.name for p in out) == ["a.csv", "b.csv"]


@pytest.mark.parametrize("name", ["../evil.csv", "/abs/evil.csv", "a/../../evil.csv"])
def test_zip_slip_rejected(tmp_path: Path, name: str) -> None:
    z = _zip(tmp_path / "bad.zip", {name: b"x"})
    with pytest.raises(IntegrityError):
        safe_extract_zip(z, tmp_path / "out", 1000)
    assert not (tmp_path / "evil.csv").exists()


def test_symlink_rejected(tmp_path: Path) -> None:
    z = tmp_path / "link.zip"
    with zipfile.ZipFile(z, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(IntegrityError):
        safe_extract_zip(z, tmp_path / "out", 1000)


def test_size_cap_rejects_zip_bomb(tmp_path: Path) -> None:
    z = _zip(tmp_path / "big.zip", {"a.csv": b"0" * 10_000})
    with pytest.raises(IntegrityError):
        safe_extract_zip(z, tmp_path / "out", 1_000)
