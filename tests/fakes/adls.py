"""In-memory fake of the subset of azure-storage-file-datalake used by AdlsStorage.

It mimics observable SDK behaviour relevant to us: ResourceNotFoundError for missing paths,
rename to '<file_system>/<path>', implicit directories, and get_paths(recursive=True).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from azure.core.exceptions import ResourceNotFoundError


@dataclass
class _PathProps:
    name: str
    is_directory: bool = False


@dataclass
class _Download:
    data: bytes

    def readall(self) -> bytes:
        return self.data


class FakeFileClient:
    def __init__(self, fs: FakeFileSystem, path: str) -> None:
        self.fs, self.path = fs, path

    def upload_data(self, data: bytes, overwrite: bool = False, **_: Any) -> dict[str, Any]:
        if not overwrite and self.path in self.fs.files:
            raise FileExistsError(self.path)
        self.fs.files[self.path] = bytes(data)
        self.fs.ops.append(("upload", self.path))
        return {}

    def download_file(self, **_: Any) -> _Download:
        if self.path not in self.fs.files:
            raise ResourceNotFoundError("The specified path does not exist.")
        return _Download(self.fs.files[self.path])

    def exists(self, **_: Any) -> bool:
        return self.path in self.fs.files

    def rename_file(self, new_name: str, **_: Any) -> FakeFileClient:
        fs_name, _, target = new_name.partition("/")
        assert fs_name == self.fs.name, "rename target must be '<file_system>/<path>'"
        self.fs.files[target] = self.fs.files.pop(self.path)
        self.fs.ops.append(("rename", f"{self.path}->{target}"))
        return FakeFileClient(self.fs, target)

    def delete_file(self, **_: Any) -> None:
        self.fs.files.pop(self.path, None)


@dataclass
class FakeFileSystem:
    name: str
    files: dict[str, bytes] = field(default_factory=dict)
    ops: list[tuple[str, str]] = field(default_factory=list)

    def get_file_client(self, path: str) -> FakeFileClient:
        return FakeFileClient(self, path)

    def get_paths(
        self, path: str | None = None, recursive: bool = True, **_: Any
    ) -> list[_PathProps]:
        prefix = (path.rstrip("/") + "/") if path else ""
        names = [n for n in self.files if n.startswith(prefix)]
        if path and not names:
            raise ResourceNotFoundError("The specified path does not exist.")
        dirs = {"/".join(n.split("/")[:i]) for n in names for i in range(1, n.count("/") + 1)}
        return [_PathProps(d, True) for d in sorted(dirs) if d.startswith(prefix)] + [
            _PathProps(n) for n in sorted(names)
        ]


@dataclass
class FakeDataLakeService:
    file_systems: dict[str, FakeFileSystem] = field(default_factory=dict)

    def get_file_system_client(self, name: str) -> FakeFileSystem:
        return self.file_systems.setdefault(name, FakeFileSystem(name))
