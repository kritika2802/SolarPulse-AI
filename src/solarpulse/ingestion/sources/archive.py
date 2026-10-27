"""Safe archive extraction (guards against zip-slip, symlinks and zip bombs)."""

from __future__ import annotations

import stat
import zipfile
from pathlib import Path, PurePosixPath

from solarpulse.domain.exceptions import IntegrityError


def safe_extract_zip(archive: Path, dest: Path, max_total_bytes: int) -> list[Path]:
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        total = sum(m.file_size for m in members)
        if total > max_total_bytes:
            raise IntegrityError(
                f"archive expands to {total} bytes, above the {max_total_bytes}-byte limit"
            )
        for member in members:
            if member.is_dir():
                continue
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise IntegrityError(f"archive contains a symlink: {member.filename!r}")
            name = PurePosixPath(member.filename)
            if name.is_absolute() or ".." in name.parts:
                raise IntegrityError(f"unsafe path in archive: {member.filename!r}")
            target = (dest / Path(*name.parts)).resolve()
            if dest not in target.parents:
                raise IntegrityError(f"unsafe path in archive: {member.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, target.open("wb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
            extracted.append(target)
    return extracted
