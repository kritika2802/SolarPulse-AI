"""Domain exceptions.

Each exception carries a stable ``exit_code`` so the CLI (and later the MCP layer) can map
failures to predictable outcomes without leaking stack traces or secrets.
"""

from __future__ import annotations


class SolarPulseError(Exception):
    """Base class for expected, user-presentable failures."""

    exit_code: int = 1


class DatasetNotFoundError(SolarPulseError):
    exit_code = 3


class CredentialsMissingError(SolarPulseError):
    exit_code = 4


class DownloadError(SolarPulseError):
    exit_code = 5


class IntegrityError(SolarPulseError):
    """Checksums, expected files, archive safety or schema expectations violated."""

    exit_code = 6


class DataNotAvailableError(SolarPulseError):
    """Requested data has not been downloaded/ingested yet."""

    exit_code = 7


class InferenceError(SolarPulseError):
    """An analytical inference could not be made with the available evidence."""

    exit_code = 8


class QualityGateError(SolarPulseError):
    """One or more non-heuristic data quality checks exceeded their error threshold."""

    exit_code = 9


class AssetNotFoundError(SolarPulseError):
    exit_code = 3


class RequestValidationError(SolarPulseError):
    """Arguments are well-typed but violate a business rule (e.g. range too large)."""

    exit_code = 2


class StorageReadError(SolarPulseError):
    """Stored data exists but could not be read (corrupt or inaccessible)."""

    exit_code = 10
