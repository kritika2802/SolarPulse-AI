"""MCP tool definitions.

Each tool is a thin adapter: flat, documented, bounded arguments -> validated request model ->
service call -> typed response (returned as MCP structured content with an output schema).
All tools are read-only; nothing here can modify data, run SQL, touch arbitrary files or reach
the network.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from solarpulse.domain.models import (
    MAX_LOOKBACK_HOURS,
    MAX_SUMMARY_DAYS,
    MAX_TELEMETRY_DAYS,
    MAX_TELEMETRY_LIMIT,
    EnergySummary,
    EnergySummaryRequest,
    PipelineHealth,
    PipelineHealthRequest,
    TelemetryRequest,
    TelemetryResponse,
)
from solarpulse.mcp_server.errors import run_service
from solarpulse.services.context import ServiceContext
from solarpulse.services.energy_service import get_asset_telemetry as _telemetry
from solarpulse.services.energy_service import get_energy_summary as _summary
from solarpulse.services.pipeline_service import get_pipeline_health as _health

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

AssetIdArg = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9_\-]{1,32}$",
        description="Plant id (e.g. '4135001') or inverter source key (15 chars). "
        "List valid ids via the solar://assets resource.",
    ),
]


def register_tools(server: MCPServer, ctx: ServiceContext) -> None:
    @server.tool(
        title="Energy summary",
        description=(
            "Total and average daily AC energy (kWh) for a date range, for all plants or one "
            "asset, with expected energy (model estimate), variance and data-quality warnings. "
            f"Dates are local plant dates (YYYY-MM-DD); range <= {MAX_SUMMARY_DAYS} days."
        ),
        annotations=READ_ONLY,
    )
    def get_energy_summary(
        start_date: Annotated[date, Field(description="First local date, inclusive (YYYY-MM-DD).")],
        end_date: Annotated[date, Field(description="Last local date, inclusive (YYYY-MM-DD).")],
        asset_id: AssetIdArg | None = None,
    ) -> EnergySummary:
        return run_service(
            ctx,
            _summary,
            EnergySummaryRequest,
            start_date=start_date,
            end_date=end_date,
            asset_id=asset_id,
        )

    @server.tool(
        title="Asset telemetry",
        description=(
            "15-minute telemetry (power, daily yield, irradiance, temperatures, quality flags) for "
            f"one plant or inverter. Window <= {MAX_TELEMETRY_DAYS} days, timezone-aware datetimes "
            f"(e.g. 2020-06-01T06:00:00Z), at most {MAX_TELEMETRY_LIMIT} records; reports missing "
            "intervals and truncation. Prefer get_energy_summary for totals."
        ),
        annotations=READ_ONLY,
    )
    def get_asset_telemetry(
        asset_id: AssetIdArg,
        start_datetime_utc: Annotated[
            datetime, Field(description="Window start, inclusive, with timezone (ISO 8601).")
        ],
        end_datetime_utc: Annotated[
            datetime, Field(description="Window end, exclusive, with timezone (ISO 8601).")
        ],
        limit: Annotated[
            int, Field(ge=1, le=MAX_TELEMETRY_LIMIT, description="Maximum records to return.")
        ] = 200,
    ) -> TelemetryResponse:
        return run_service(
            ctx,
            _telemetry,
            TelemetryRequest,
            asset_id=asset_id,
            start_datetime_utc=start_datetime_utc,
            end_datetime_utc=end_datetime_utc,
            limit=limit,
        )

    @server.tool(
        title="Pipeline health",
        description=(
            "Recent data-pipeline runs with success/warning/failure counts, recent failures, "
            "processing freshness and possible operational issues. Read-only: it never starts "
            "or retries a pipeline."
        ),
        annotations=READ_ONLY,
    )
    def get_pipeline_health(
        pipeline_name: Annotated[
            str | None,
            Field(
                pattern=r"^[a-z0-9_]{1,64}$",
                description="Optional exact pipeline name (see solar://pipeline-catalog).",
            ),
        ] = None,
        lookback_hours: Annotated[
            int, Field(ge=1, le=MAX_LOOKBACK_HOURS, description="Hours of run history to include.")
        ] = 168,
    ) -> PipelineHealth:
        return run_service(
            ctx,
            _health,
            PipelineHealthRequest,
            pipeline_name=pipeline_name,
            lookback_hours=lookback_hours,
        )
