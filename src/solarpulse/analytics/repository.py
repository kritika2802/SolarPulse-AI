"""Read-only access to silver/gold tables through DuckDB parameterized queries.

* Only tables produced by the latest *successful* pipeline run (with gold outputs) are visible.
* SQL text is fixed in this module; caller-supplied values are always bound as ``?``
  parameters — never interpolated — so no tool input can alter a query.
* Every query has an explicit row cap.

DuckDB reads Parquet directly from local paths. For ADLS (Milestone 6) the same queries run
against ``abfss://`` URLs via DuckDB's Azure extension, or files are cached locally first.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from solarpulse.config.settings import get_settings
from solarpulse.domain.exceptions import DataNotAvailableError, IntegrityError, StorageReadError
from solarpulse.domain.models import DataCoverage
from solarpulse.processing.pipeline import PipelineRun, PipelineStatus, list_pipeline_runs
from solarpulse.storage.cache import local_copy
from solarpulse.storage.interfaces import Storage

HARD_ROW_CAP = 200_000
logger = logging.getLogger(__name__)


class GoldRepository:
    def __init__(self, storage: Storage, dataset_id: str, cache_dir: Path | None = None) -> None:
        self.storage = storage
        self.dataset_id = dataset_id
        self.cache_dir = cache_dir or get_settings().cache_dir
        self._verified: dict[str, str] = {}
        self._con = duckdb.connect(database=":memory:")

    # ------------------------------------------------------------ run + paths
    @cached_property
    def run(self) -> PipelineRun:
        ok = [
            r
            for r in list_pipeline_runs(self.storage, self.dataset_id)
            if r.status is not PipelineStatus.FAILED and any(o.layer == "gold" for o in r.outputs)
        ]
        if not ok:
            raise DataNotAvailableError(
                f"No successful pipeline run with gold data for '{self.dataset_id}'. "
                f"Run: solarpulse process --dataset {self.dataset_id}"
            )
        return ok[-1]

    def _path(self, layer: str, table: str) -> str:
        for o in self.run.outputs:
            if o.layer == layer and o.table == table:
                if not self.storage.exists(o.key):
                    raise DataNotAvailableError(f"{layer}.{table} output missing on storage")
                if o.key not in self._verified:
                    # Local: real file. Remote: copy in the cache directory. Either way the
                    # bytes must match the SHA-256 recorded when the pipeline wrote them.
                    try:
                        path = local_copy(self.storage, o.key, self.cache_dir, o.sha256)
                    except IntegrityError as exc:
                        raise StorageReadError(
                            f"{layer}.{table} failed its integrity check; re-run the pipeline"
                        ) from exc
                    self._verified[o.key] = str(path)
                return self._verified[o.key]
        raise DataNotAvailableError(
            f"{layer}.{table} not produced by run {self.run.pipeline_run_id}"
        )

    def _q(self, layer: str, table: str, sql: str, params: list[Any]) -> pl.DataFrame:
        """``sql`` must use ``{src}`` for the table and ``?`` for every value."""
        # Only module-level constant SQL fragments are formatted in; values are bound as `?`.
        text = f"SELECT * FROM ({sql.format(src='read_parquet(?)')}) AS q LIMIT {HARD_ROW_CAP}"  # noqa: S608 # nosec B608
        try:
            return self._con.execute(text, [self._path(layer, table), *params]).pl()
        except duckdb.Error as exc:
            # No path or driver message in the user-facing error; details go to the log.
            logger.warning(
                "storage read failed",
                extra={"table": f"{layer}.{table}", "error_type": type(exc).__name__},
            )
            raise StorageReadError(
                f"{layer}.{table} could not be read; re-run the pipeline to regenerate it"
            ) from exc

    def date_range(self) -> tuple[date, date]:
        """First and last local date in gold; explicit error (not an assert) if gold is empty."""
        cov = self.coverage
        if cov.first_date is None or cov.last_date is None:
            raise DataNotAvailableError("gold tables contain no dates for this dataset")
        return cov.first_date, cov.last_date

    @cached_property
    def coverage(self) -> DataCoverage:
        df = self._q(
            "gold",
            "daily_plant_generation",
            "SELECT min(date_local) AS a, max(date_local) AS b FROM {src}",
            [],
        )
        return DataCoverage(
            dataset_id=self.dataset_id,
            pipeline_run_id=self.run.pipeline_run_id,
            ingestion_run_id=self.run.ingestion_run_id or "",
            first_date=df["a"][0],
            last_date=df["b"][0],
        )

    # ------------------------------------------------------------ tables
    def inverter_index(self) -> pl.DataFrame:
        return self._q(
            "gold",
            "daily_inverter_generation",
            "SELECT DISTINCT plant_id, plant_label, inverter_id FROM {src} "
            "ORDER BY plant_id, inverter_id",
            [],
        )

    def daily_plant(self, start: date, end: date, plant_id: int | None = None) -> pl.DataFrame:
        return self._q(
            "gold",
            "daily_plant_generation",
            "SELECT * FROM {src} WHERE date_local BETWEEN ? AND ? "
            "AND (? IS NULL OR plant_id = ?) ORDER BY plant_id, date_local",
            [start, end, plant_id, plant_id],
        )

    def daily_inverter(
        self, start: date, end: date, plant_id: int | None = None, inverter_id: str | None = None
    ) -> pl.DataFrame:
        return self._q(
            "gold",
            "daily_inverter_generation",
            "SELECT * FROM {src} WHERE date_local BETWEEN ? AND ? "
            "AND (? IS NULL OR plant_id = ?) AND (? IS NULL OR inverter_id = ?) "
            "ORDER BY plant_id, inverter_id, date_local",
            [start, end, plant_id, plant_id, inverter_id, inverter_id],
        )

    def plant_intervals(self, start: date, end: date, plant_id: int | None = None) -> pl.DataFrame:
        return self._q(
            "gold",
            "plant_interval_features",
            "SELECT * FROM {src} WHERE date_local BETWEEN ? AND ? "
            "AND (? IS NULL OR plant_id = ?) ORDER BY plant_id, ts_local",
            [start, end, plant_id, plant_id],
        )

    def inverter_intervals(
        self, start: date, end: date, plant_id: int | None = None, inverter_id: str | None = None
    ) -> pl.DataFrame:
        return self._q(
            "gold",
            "inverter_anomaly_features",
            "SELECT * FROM {src} WHERE date_local BETWEEN ? AND ? "
            "AND (? IS NULL OR plant_id = ?) AND (? IS NULL OR inverter_id = ?) "
            "ORDER BY plant_id, inverter_id, ts_local",
            [start, end, plant_id, plant_id, inverter_id, inverter_id],
        )

    def telemetry(
        self,
        start_utc: datetime,
        end_utc: datetime,
        limit: int,
        plant_id: int | None = None,
        inverter_id: str | None = None,
    ) -> tuple[pl.DataFrame, int]:
        where = (
            "WHERE ts_utc >= ? AND ts_utc < ? AND (? IS NULL OR plant_id = ?) "
            "AND (? IS NULL OR inverter_id = ?)"
        )
        params = [start_utc, end_utc, plant_id, plant_id, inverter_id, inverter_id]
        total = int(
            self._q(
                "silver",
                "telemetry_joined",
                "SELECT count(*) AS n FROM {src} " + where,  # noqa: S608 # nosec B608
                params,
            )["n"][0]
        )
        rows = self._q(
            "silver",
            "telemetry_joined",
            # constant fragments only; values are bound parameters
            "SELECT * FROM {src} " + where + " ORDER BY ts_utc, inverter_id LIMIT ?",  # noqa: S608 # nosec B608
            [*params, int(limit)],
        )
        return rows, total

    def generation_flags(
        self, start: date, end: date, plant_id: int | None = None, inverter_id: str | None = None
    ) -> pl.DataFrame:
        return self._q(
            "silver",
            "generation",
            "SELECT plant_id, inverter_id, date_local, ts_local, dq_negative_power, "
            "dq_ac_exceeds_dc, dq_daily_yield_carryover, dq_daily_yield_decrease, "
            "dq_total_yield_unreliable, dq_dc_scale_corrected FROM {src} "
            "WHERE date_local BETWEEN ? AND ? AND (? IS NULL OR plant_id = ?) "
            "AND (? IS NULL OR inverter_id = ?)",
            [start, end, plant_id, plant_id, inverter_id, inverter_id],
        )

    def weather_flags(self, start: date, end: date, plant_id: int | None = None) -> pl.DataFrame:
        return self._q(
            "silver",
            "weather",
            "SELECT plant_id, date_local, ts_local, dq_irradiance_negative, "
            "dq_irradiance_above_bound, dq_temperature_out_of_bounds FROM {src} "
            "WHERE date_local BETWEEN ? AND ? AND (? IS NULL OR plant_id = ?)",
            [start, end, plant_id, plant_id],
        )

    def quarantine_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in ("quarantine_generation", "quarantine_weather"):
            df = self._q(
                "silver",
                t,
                "SELECT quarantine_reason AS r, count(*) AS n FROM {src} GROUP BY 1",
                [],
            )
            for r, n in df.iter_rows():
                out[f"{t}:{r}"] = int(n)
        return out

    def forecasting_features(self, plant_id: int) -> pl.DataFrame:
        return self._q(
            "gold",
            "forecasting_features",
            "SELECT * FROM {src} WHERE plant_id = ? ORDER BY target_date",
            [plant_id],
        )
