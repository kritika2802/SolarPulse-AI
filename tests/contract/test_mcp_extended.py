"""Contract tests for Milestone 4 tools, prompts, edge cases and storage failures."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from solarpulse.catalog.models import Catalog
from solarpulse.mcp_server.server import create_server
from solarpulse.processing.profiling import write_dataset_profile
from solarpulse.services.context import ServiceContext
from solarpulse.storage.local_storage import LocalStorage
from tests.analytics.conftest import DERATED_IDX
from tests.contract.test_mcp_contract import run

DS = "synthetic_solar_fixture"


def call(server: MCPServer, tool: str, args: dict[str, Any]) -> Any:
    return run(server, lambda c: c.call_tool(tool, args))


def test_anomalies_tool_with_limits(server: MCPServer, inverter_ids: dict[str, list[str]]) -> None:
    inv = inverter_ids["plant_1"][DERATED_IDX]
    r = call(
        server,
        "detect_energy_anomalies",
        {"start_date": "2020-05-15", "end_date": "2020-06-04", "asset_id": inv},
    )
    assert not r.is_error
    types = {a["anomaly_type"] for a in r.structured_content["anomalies"]}
    assert "inverter_daily_underperformance" in types
    r1 = call(
        server,
        "detect_energy_anomalies",
        {
            "start_date": "2020-05-15",
            "end_date": "2020-06-04",
            "sensitivity": "high",
            "max_results": 1,
        },
    )
    sc = r1.structured_content
    assert len(sc["anomalies"]) == 1 and sc["truncated"] is (sc["anomalies_detected"] > 1)


def test_forecast_tool(server: MCPServer) -> None:
    r = call(
        server, "forecast_energy_generation", {"asset_id": "9000002", "forecast_horizon_days": 2}
    )
    sc = r.structured_content
    assert not r.is_error and len(sc["forecasts"]) == 2
    assert "persistence" in sc["evaluation"]["test_metrics"]
    assert sc["limitations"]


def test_quality_and_compare_tools(server: MCPServer) -> None:
    q = call(
        server, "get_data_quality_report", {"start_date": "2020-05-15", "end_date": "2020-06-04"}
    )
    assert not q.is_error and 0 < q.structured_content["quality_score"] <= 100
    c = call(
        server,
        "compare_asset_performance",
        {"asset_id": "9000002", "start_date": "2020-05-15", "end_date": "2020-06-04"},
    )
    assert not c.is_error and c.structured_content["metric_definitions"]["performance_index"]


def test_dataset_observability_tools(
    server: MCPServer, ctx: ServiceContext, catalog: Catalog
) -> None:
    lst = call(server, "list_available_datasets", {}).structured_content
    by_id = {d["dataset_id"]: d for d in lst["datasets"]}
    assert by_id[DS]["local_status"]["processed_to_gold"] is True
    assert by_id["solar_power_generation"]["local_status"]["downloaded"] is False
    assert by_id["solar_power_generation"]["redistribution_permitted"] is False

    missing = call(server, "get_dataset_profile", {"dataset_id": DS})
    assert missing.is_error and "DataNotAvailableError" in missing.content[0].text
    write_dataset_profile(catalog.get(DS), ctx.storage)
    prof = call(server, "get_dataset_profile", {"dataset_id": DS}).structured_content
    assert {f["file_name"] for f in prof["files"]} >= {"Plant_1_Generation_Data.csv"}
    assert all("sample_values" not in str(f) for f in prof["files"])

    ing = call(server, "get_ingestion_status", {"dataset_id": DS, "limit": 1}).structured_content
    assert ing["returned_runs"] == 1 and ing["latest_successful_run_id"]
    assert ing["runs"][0]["files"][0]["sha256"]

    dq = call(server, "get_data_quality_summary", {"dataset_id": DS}).structured_content
    assert dq["status_counts"].get("warn", 0) >= 1 and dq["dc_scale_decisions"]

    dr = call(server, "get_available_date_ranges", {"dataset_id": DS}).structured_content
    assert dr["overall_first_date"] == "2020-05-15" and dr["overall_last_date"] == "2020-06-04"
    assert {p["days_with_data"] for p in dr["plants"]} == {21}


@pytest.mark.parametrize(
    ("tool", "args", "fragment"),
    [
        (
            "detect_energy_anomalies",
            {"start_date": "2020-05-15", "end_date": "2020-05-16", "max_results": 101},
            "less than or equal to 100",
        ),
        (
            "detect_energy_anomalies",
            {"start_date": "2020-05-15", "end_date": "2020-05-16", "sensitivity": "extreme"},
            "sensitivity",
        ),
        (
            "forecast_energy_generation",
            {"asset_id": "9000001", "forecast_horizon_days": 8},
            "less than or equal to 7",
        ),
        ("forecast_energy_generation", {"asset_id": "1BY6WEcLGh8j5v7"}, "pattern"),
        ("forecast_energy_generation", {"asset_id": "123"}, "AssetNotFoundError"),
        (
            "compare_asset_performance",
            {"asset_id": "nope", "start_date": "2020-05-15", "end_date": "2020-05-16"},
            "AssetNotFoundError",
        ),
        (
            "compare_asset_performance",
            {"start_date": "2020-05-15", "end_date": "2020-05-16"},
            "asset_id",
        ),
        (
            "get_data_quality_report",
            {"start_date": "2020-05-16", "end_date": "2020-05-15"},
            "end_date must be on or after start_date",
        ),
        ("get_dataset_profile", {"dataset_id": "../../etc/passwd"}, "pattern"),
        ("get_dataset_profile", {"dataset_id": "unknown_dataset"}, "DatasetNotFoundError"),
        ("get_ingestion_status", {"dataset_id": DS, "limit": 51}, "less than or equal to 50"),
        (
            "get_available_date_ranges",
            {"dataset_id": "solar_power_generation"},
            "DataNotAvailableError",
        ),
    ],
)
def test_extended_invalid_calls(
    server: MCPServer, tool: str, args: dict[str, Any], fragment: str
) -> None:
    r = call(server, tool, args)
    assert r.is_error, r.content[0].text
    assert fragment.lower() in r.content[0].text.lower()
    assert "Traceback" not in r.content[0].text


def test_empty_ranges_are_not_errors(server: MCPServer) -> None:
    for tool, args in [
        ("detect_energy_anomalies", {"start_date": "2021-01-01", "end_date": "2021-01-31"}),
        (
            "compare_asset_performance",
            {"asset_id": "9000001", "start_date": "2021-01-01", "end_date": "2021-01-31"},
        ),
        ("get_data_quality_report", {"start_date": "2021-01-01", "end_date": "2021-01-31"}),
    ]:
        r = call(server, tool, args)
        assert not r.is_error, (tool, r.content[0].text)


def _copy(ctx: ServiceContext, tmp_path: Path) -> LocalStorage:
    root = ctx.storage.local_path("bronze")
    assert root is not None
    shutil.copytree(root.parent, tmp_path / "data")
    return LocalStorage(tmp_path / "data")


def test_corrupt_gold_file_is_reported_safely(ctx: ServiceContext, tmp_path: Path) -> None:
    storage = _copy(ctx, tmp_path)
    target = next(
        k
        for k in storage.list_keys("gold")
        if "/daily_plant_generation/" in k and k.endswith("data.parquet")
    )
    path = storage.local_path(target)
    assert path is not None
    path.write_bytes(b"not a parquet file")
    server = create_server(ServiceContext(storage, DS))
    r = call(server, "get_energy_summary", {"start_date": "2020-05-15", "end_date": "2020-05-16"})
    text = r.content[0].text
    assert r.is_error and "StorageReadError" in text
    assert str(tmp_path) not in text and "parquet" not in text.lower().replace("pipeline", "")


def test_missing_gold_file_is_reported_safely(ctx: ServiceContext, tmp_path: Path) -> None:
    storage = _copy(ctx, tmp_path)
    target = next(
        k
        for k in storage.list_keys("gold")
        if "/daily_inverter_generation/" in k and k.endswith("data.parquet")
    )
    path = storage.local_path(target)
    assert path is not None
    path.unlink()
    server = create_server(ServiceContext(storage, DS))
    r = call(
        server,
        "get_energy_summary",
        {"start_date": "2020-05-15", "end_date": "2020-05-16", "asset_id": "9000001"},
    )
    assert r.is_error and "DataNotAvailableError" in r.content[0].text
    assert str(tmp_path) not in r.content[0].text


def test_new_prompts_render(server: MCPServer) -> None:
    async def f(c: Any) -> Any:
        a = await c.get_prompt(
            "investigate_production_drop", {"asset_id": "9000001", "day": "2020-06-02"}
        )
        b = await c.get_prompt("evaluate_forecast_quality", {"plant_id": "9000001"})
        return a.messages[0].content.text, b.messages[0].content.text

    a, b = run(server, f)
    assert "detect_energy_anomalies" in a and "Never state a cause as proven" in a
    assert "forecast_energy_generation" in b and "persistence" in b


def test_unknown_arguments_rejected(server: MCPServer) -> None:
    r = call(
        server,
        "get_energy_summary",
        {"start_date": "2020-05-15", "end_date": "2020-05-15", "assetid": "9000001"},
    )
    assert r.is_error and "unknown argument(s) ['assetid']" in r.content[0].text
    r2 = call(server, "list_available_datasets", {"sql": "SELECT 1"})
    assert r2.is_error and "sql" in r2.content[0].text


def test_audit_log_excludes_argument_values(
    server: MCPServer, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "9000001"
    with caplog.at_level("INFO", logger="solarpulse.mcp.audit"):
        call(
            server,
            "get_energy_summary",
            {"start_date": "2020-05-15", "end_date": "2020-05-15", "asset_id": secret},
        )
    records = [r for r in caplog.records if r.name == "solarpulse.mcp.audit"]
    assert any(getattr(r, "target", None) == "get_energy_summary" for r in records)
    assert all(secret not in str(r.__dict__) for r in records)
