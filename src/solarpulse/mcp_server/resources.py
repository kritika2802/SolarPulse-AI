"""MCP resources: stable, read-only context documents addressed by ``solar://`` URIs.

Resources suit reference material the *application* (or user) chooses to load into context —
definitions, catalogs, methodology — rather than parameterised computations, which are tools.
"""

from __future__ import annotations

import json
from importlib import resources as pkg

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError

from solarpulse.analytics.assets import list_assets
from solarpulse.catalog.models import load_catalog
from solarpulse.domain.data_dictionary import data_dictionary
from solarpulse.domain.exceptions import SolarPulseError
from solarpulse.mcp_server.errors import SERVICE_LOCK
from solarpulse.processing.pipeline import list_pipeline_runs
from solarpulse.services.context import ServiceContext

URIS = {
    "data_dictionary": "solar://data-dictionary",
    "business_metrics": "solar://business-metrics",
    "pipeline_catalog": "solar://pipeline-catalog",
    "forecasting_methodology": "solar://forecasting-methodology",
    "assets": "solar://assets",
}


def _content(name: str) -> str:
    return pkg.files("solarpulse.mcp_server").joinpath("content", name).read_text("utf-8")


def register_resources(server: MCPServer, ctx: ServiceContext) -> None:
    @server.resource(
        URIS["data_dictionary"],
        name="data_dictionary",
        title="Data dictionary",
        description="Fields, units and origin (observed / derived / model estimate).",
        mime_type="application/json",
    )
    def data_dictionary_resource() -> str:
        return json.dumps(data_dictionary(), indent=2)

    @server.resource(
        URIS["business_metrics"],
        name="business_metrics",
        title="Business metrics",
        description="Definitions of energy, expected generation, performance, "
        "quality and freshness, plus interpretation rules.",
        mime_type="text/markdown",
    )
    def business_metrics_resource() -> str:
        return _content("business_metrics.md")

    @server.resource(
        URIS["forecasting_methodology"],
        name="forecasting_methodology",
        title="Forecasting methodology",
        mime_type="text/markdown",
        description="Target, features, baselines, evaluation protocol, intervals.",
    )
    def forecasting_methodology_resource() -> str:
        return _content("forecasting_methodology.md")

    @server.resource(
        URIS["pipeline_catalog"],
        name="pipeline_catalog",
        title="Pipeline catalog",
        description="Datasets (with license/verification) and known pipeline names.",
        mime_type="application/json",
    )
    def pipeline_catalog_resource() -> str:
        cat = load_catalog()
        with SERVICE_LOCK:
            runs = [r for d in cat.ids() for r in list_pipeline_runs(ctx.storage, d)]
        pipelines = {r.pipeline_name: (r.dataset_id, r.stages) for r in runs}
        return json.dumps(
            {
                "served_dataset_id": ctx.dataset_id,
                "pipelines": [
                    {"pipeline_name": n, "dataset_id": ds, "stages": st}
                    for n, (ds, st) in sorted(pipelines.items())
                ],
                "datasets": [
                    {
                        "dataset_id": d.dataset_id,
                        "name": d.name,
                        "license": d.license,
                        "redistribution_permitted": d.redistribution_permitted,
                        "verification": d.verification.status.value,
                        "known_limitations": d.known_limitations,
                    }
                    for d in cat.datasets
                ],
            },
            indent=2,
        )

    @server.resource(
        URIS["assets"],
        name="assets",
        title="Assets",
        description="Valid asset_id values (plants and inverters).",
        mime_type="application/json",
    )
    def assets_resource() -> str:
        try:
            with SERVICE_LOCK:
                assets = list_assets(ctx.repo)
        except SolarPulseError as exc:
            raise ResourceError(str(exc)) from None
        return json.dumps(
            [
                {
                    "asset_id": a.asset_id,
                    "asset_type": a.asset_type.value,
                    "plant_id": a.plant_id,
                    "plant_label": a.plant_label,
                }
                for a in assets
            ],
            indent=2,
        )
