"""Pluggable backends for raw telemetry queries (``get_asset_telemetry``).

* :class:`LocalTelemetryBackend` - silver Parquet via DuckDB (default).
* :class:`KustoTelemetryBackend` - Azure Data Explorer table fed by Event Hubs.

Both receive only validated, bounded arguments and bind them as query parameters.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import polars as pl

from solarpulse.analytics.repository import GoldRepository
from solarpulse.domain.exceptions import StorageReadError

TELEMETRY_COLUMNS = [
    "ts_utc",
    "ts_local",
    "plant_id",
    "inverter_id",
    "ac_power_kw",
    "dc_power_kw",
    "daily_yield_kwh",
    "irradiance_kw_m2",
    "module_temperature_c",
    "ambient_temperature_c",
    "weather_available",
    "dq_negative_power",
    "dq_ac_exceeds_dc",
    "dq_daily_yield_carryover",
    "dq_daily_yield_decrease",
    "dq_total_yield_unreliable",
    "dq_dc_scale_corrected",
]
_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{0,32}$")


class TelemetryBackend(Protocol):
    name: str
    limitations: tuple[str, ...]

    def fetch(
        self,
        start_utc: datetime,
        end_utc: datetime,
        limit: int,
        plant_id: int,
        inverter_id: str | None,
    ) -> tuple[pl.DataFrame, int]: ...


class LocalTelemetryBackend:
    name = "local_silver"
    limitations: tuple[str, ...] = ()

    def __init__(self, repo: GoldRepository) -> None:
        self._repo = repo

    def fetch(
        self,
        start_utc: datetime,
        end_utc: datetime,
        limit: int,
        plant_id: int,
        inverter_id: str | None,
    ) -> tuple[pl.DataFrame, int]:
        return self._repo.telemetry(
            start_utc, end_utc, limit, plant_id=plant_id, inverter_id=inverter_id
        )


_DECLARE = (
    "declare query_parameters(start_utc:datetime, end_utc:datetime, plant:long, "
    "inverter:string, max_rows:long);\n"
)
_FILTER = (
    "Telemetry\n| where ts_utc >= start_utc and ts_utc < end_utc\n| where plant_id == plant\n"
    "| where isempty(inverter) or inverter_id == inverter\n"
)
ROWS_QUERY = _DECLARE + _FILTER + "| order by ts_utc asc, inverter_id asc\n| take max_rows"
COUNT_QUERY = _DECLARE + _FILTER + "| count"


def _kql_datetime(value: datetime) -> str:
    return f"datetime({value.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')})"


class KustoTelemetryBackend:
    """Queries an ADX ``Telemetry`` table (schema: infrastructure/adx/01_tables.kql).

    Authentication: ``DefaultAzureCredential`` with the *Viewer* database role (read-only).
    Not yet validated against a live cluster — see docs/azure-streaming-analytics.md.
    """

    name = "azure_data_explorer"
    limitations: tuple[str, ...] = (
        "Telemetry served from Azure Data Explorer (streamed events): only the negative-power "
        "flag is computed; silver data-quality flags and ambient temperature are not available.",
    )

    def __init__(
        self,
        client: Any,
        database: str,
        utc_offset: timedelta,
        properties_factory: Any | None = None,
    ) -> None:
        self._client = client
        self._db = database
        self._offset = utc_offset
        if properties_factory is None:
            from azure.kusto.data import ClientRequestProperties

            properties_factory = ClientRequestProperties
        self._props = properties_factory

    @classmethod
    def from_default_credential(
        cls, cluster_url: str, database: str, utc_offset: timedelta
    ) -> KustoTelemetryBackend:
        from azure.identity import DefaultAzureCredential
        from azure.kusto.data import KustoClient, KustoConnectionStringBuilder

        kcsb = KustoConnectionStringBuilder.with_azure_token_credential(
            cluster_url, credential=DefaultAzureCredential()
        )
        return cls(KustoClient(kcsb), database, utc_offset)

    def _properties(
        self, start: datetime, end: datetime, limit: int, plant_id: int, inverter_id: str | None
    ) -> Any:
        inv = inverter_id or ""
        if not _SAFE_ID.match(inv):  # defence in depth; already validated upstream
            raise ValueError("invalid inverter id")
        props = self._props()
        props.set_parameter("start_utc", _kql_datetime(start))
        props.set_parameter("end_utc", _kql_datetime(end))
        props.set_parameter("plant", str(int(plant_id)))
        props.set_parameter("inverter", f"'{inv}'")
        props.set_parameter("max_rows", str(int(limit)))
        return props

    def _rows(self, query: str, props: Any) -> list[dict[str, Any]]:
        try:
            response = self._client.execute_query(self._db, query, props)
            return list(response.primary_results[0].to_dict()["data"])
        except ValueError:
            raise
        except Exception as exc:
            raise StorageReadError("Azure Data Explorer query failed") from exc

    def fetch(
        self,
        start_utc: datetime,
        end_utc: datetime,
        limit: int,
        plant_id: int,
        inverter_id: str | None,
    ) -> tuple[pl.DataFrame, int]:
        props = self._properties(start_utc, end_utc, limit, plant_id, inverter_id)
        count_rows = self._rows(COUNT_QUERY, props)
        total = int(count_rows[0]["Count"]) if count_rows else 0
        records = []
        for r in self._rows(ROWS_QUERY, props):
            ts = r["ts_utc"]
            ts = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
            ac, dc = r.get("ac_power_kw"), r.get("dc_power_kw")
            records.append(
                {
                    "ts_utc": ts,
                    "ts_local": (ts + self._offset).replace(tzinfo=None),
                    "plant_id": int(r["plant_id"]),
                    "inverter_id": r["inverter_id"],
                    "ac_power_kw": ac,
                    "dc_power_kw": dc,
                    "daily_yield_kwh": r.get("daily_yield_kwh"),
                    "irradiance_kw_m2": r.get("irradiance_kw_m2"),
                    "module_temperature_c": r.get("module_temperature_c"),
                    "ambient_temperature_c": None,
                    "weather_available": r.get("irradiance_kw_m2") is not None,
                    "dq_negative_power": bool(
                        (ac is not None and ac < 0) or (dc is not None and dc < 0)
                    ),
                    "dq_ac_exceeds_dc": False,
                    "dq_daily_yield_carryover": False,
                    "dq_daily_yield_decrease": False,
                    "dq_total_yield_unreliable": False,
                    "dq_dc_scale_corrected": False,
                }
            )
        df = (
            pl.DataFrame(records, schema_overrides={"ambient_temperature_c": pl.Float64})
            if records
            else pl.DataFrame(schema={c: pl.Null for c in TELEMETRY_COLUMNS})
        )
        return df, total
