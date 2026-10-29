"""Kaggle dataset acquisition via the official Kaggle CLI.

Design choices
--------------
* We invoke the documented CLI (``kaggle datasets download``) as a subprocess with an
  argument list (never ``shell=True``) instead of importing internal client classes; the CLI
  is Kaggle's supported, stable interface and keeps credential handling inside Kaggle's code.
* We only check whether credentials *exist* in Kaggle's documented locations. Their contents
  are never read, logged or stored by SolarPulse.
* Downloads land in a private temporary directory and are only promoted by the landing step
  after extraction and validation succeed.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess  # nosec B404 - fixed argv list, no shell, timeout (see run())
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from solarpulse.catalog.models import DatasetEntry, SourceType
from solarpulse.domain.exceptions import CredentialsMissingError, DownloadError, IntegrityError
from solarpulse.ingestion.sources.archive import safe_extract_zip

logger = logging.getLogger(__name__)

Runner = Callable[..., subprocess.CompletedProcess[str]]

_AUTH_HINT = (
    "Kaggle credentials not found. Authenticate with ONE of: `kaggle auth login`; "
    "export KAGGLE_API_TOKEN=<token>; save the token to ~/.kaggle/access_token; or the legacy "
    "~/.kaggle/kaggle.json. See https://github.com/Kaggle/kaggle-cli/blob/main/docs/README.md"
)


def kaggle_credentials_present(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> str | None:
    """Return the *kind* of credential found (never its value), or None."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if env.get("KAGGLE_API_TOKEN"):
        return "env:KAGGLE_API_TOKEN"
    if env.get("KAGGLE_USERNAME") and env.get("KAGGLE_KEY"):
        return "env:KAGGLE_USERNAME/KAGGLE_KEY"
    config_dir = (
        Path(env["KAGGLE_CONFIG_DIR"]) if env.get("KAGGLE_CONFIG_DIR") else home / ".kaggle"
    )
    for name in ("access_token", "access_token.txt", "credentials.json", "kaggle.json"):
        if (config_dir / name).is_file():
            return f"file:{name}"
    return None


def _kaggle_executable() -> str:
    found = shutil.which("kaggle")
    if found:
        return found
    candidate = Path(sys.executable).parent / "kaggle"
    if candidate.exists():
        return str(candidate)
    raise DownloadError(
        "Kaggle CLI is not installed. Install the optional extra: `uv sync --extra kaggle`."
    )


def _classify_failure(output: str) -> type[DownloadError] | type[CredentialsMissingError]:
    lowered = output.lower()
    if any(s in lowered for s in ("401", "unauthorized", "unauthenticated", "credentials")):
        return CredentialsMissingError
    return DownloadError


class KaggleDatasetSource:
    name = "kaggle"

    def __init__(
        self,
        timeout_seconds: int = 600,
        max_bytes: int = 500 * 1024 * 1024,
        runner: Runner = subprocess.run,
        credential_check: Callable[[], str | None] = kaggle_credentials_present,
        executable: Callable[[], str] = _kaggle_executable,
        extra_env: Callable[[], dict[str, str] | None] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_bytes = max_bytes
        self._run = runner
        self._credential_check = credential_check
        self._executable = executable
        self._extra_env = extra_env

    def fetch(self, entry: DatasetEntry, staging_dir: Path) -> list[Path]:
        if entry.source_type is not SourceType.KAGGLE_DATASET or not entry.kaggle_ref:
            raise DownloadError(f"'{entry.dataset_id}' is not a Kaggle dataset")
        if not entry.downloadable_via_cli:
            raise DownloadError(f"'{entry.dataset_id}' is not enabled for CLI download")

        extra = self._extra_env() if self._extra_env else None
        kind = "key_vault" if extra else self._credential_check()
        if kind is None:
            raise CredentialsMissingError(_AUTH_HINT)
        logger.info("kaggle credentials detected", extra={"credential_kind": kind})

        download_dir = staging_dir / "download"
        download_dir.mkdir(parents=True, exist_ok=True)
        args = [
            self._executable(),
            "datasets",
            "download",
            entry.kaggle_ref,
            "-p",
            str(download_dir),
            "-q",
        ]
        logger.info("starting kaggle download", extra={"kaggle_ref": entry.kaggle_ref})
        try:
            # The token (if any) goes only into the child process environment.
            env = {**os.environ, **extra} if extra else None
            result = self._run(
                args,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise DownloadError(f"Kaggle download timed out after {self.timeout_seconds}s") from exc
        except OSError as exc:
            raise DownloadError(f"Could not start Kaggle CLI: {exc.strerror}") from exc

        if result.returncode != 0:
            output = f"{result.stdout}\n{result.stderr}"
            error_cls = _classify_failure(output)
            # Keep only the last line: enough to diagnose, avoids echoing large/sensitive output.
            last = next((ln for ln in reversed(output.strip().splitlines()) if ln.strip()), "")
            message = (
                _AUTH_HINT
                if error_cls is CredentialsMissingError
                else (f"Kaggle CLI failed (exit {result.returncode}): {last[:300]}")
            )
            raise error_cls(message)

        return self._materialise(download_dir, staging_dir / "files")

    def _materialise(self, download_dir: Path, files_dir: Path) -> list[Path]:
        produced = [p for p in download_dir.iterdir() if p.is_file()]
        if not produced:
            raise DownloadError("Kaggle CLI reported success but produced no files")
        total = sum(p.stat().st_size for p in produced)
        if total > self.max_bytes:
            raise IntegrityError(f"download is {total} bytes, above the configured limit")
        files: list[Path] = []
        files_dir.mkdir(parents=True, exist_ok=True)
        for item in produced:
            if item.suffix.lower() == ".zip":
                files.extend(safe_extract_zip(item, files_dir, self.max_bytes))
            else:
                target = files_dir / item.name
                shutil.move(str(item), target)
                files.append(target)
        return sorted(files)


class LocalDirectorySource:
    """Import files the user downloaded manually (e.g. via the Kaggle website)."""

    name = "local_directory"

    def __init__(self, source_dir: Path, max_bytes: int = 500 * 1024 * 1024) -> None:
        self.source_dir = source_dir
        self.max_bytes = max_bytes

    def fetch(self, entry: DatasetEntry, staging_dir: Path) -> list[Path]:
        if not self.source_dir.is_dir():
            raise DownloadError(f"Not a directory: {self.source_dir}")
        files_dir = staging_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        wanted = {f.name for f in entry.files}
        out: list[Path] = []
        for item in sorted(self.source_dir.iterdir()):
            if item.is_file() and item.suffix.lower() == ".zip":
                out.extend(safe_extract_zip(item, files_dir, self.max_bytes))
            elif item.is_file() and not item.is_symlink() and (not wanted or item.name in wanted):
                target = files_dir / item.name
                shutil.copy2(item, target)
                out.append(target)
        if not out:
            raise DownloadError(f"No dataset files found in {self.source_dir}")
        return sorted(out)
