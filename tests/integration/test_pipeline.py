from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from solarpulse.catalog.models import DatasetEntry
from solarpulse.cli import app
from solarpulse.domain.exceptions import QualityGateError
from solarpulse.ingestion.landing import download_dataset, ingest_to_bronze
from solarpulse.ingestion.sources.kaggle_source import LocalDirectorySource
from solarpulse.processing.pipeline import (
    PipelineStatus,
    list_pipeline_runs,
    read_table,
    run_pipeline,
)
from solarpulse.processing.quality_config import QualityConfig, Threshold
from solarpulse.storage.local_storage import LocalStorage

pytestmark = pytest.mark.integration


@pytest.fixture
def bronze(
    storage: LocalStorage, synthetic_entry: DatasetEntry, synthetic_dir: Path
) -> LocalStorage:
    download_dataset(synthetic_entry, LocalDirectorySource(synthetic_dir), storage)
    ingest_to_bronze(synthetic_entry, storage)
    return storage


def test_full_pipeline_on_synthetic(bronze: LocalStorage, synthetic_entry: DatasetEntry) -> None:
    run = run_pipeline(synthetic_entry, bronze)
    assert run.status is PipelineStatus.SUCCEEDED_WITH_WARNINGS
    tables = {(o.layer, o.table) for o in run.outputs}
    assert ("gold", "forecasting_features") in tables and ("silver", "telemetry_joined") in tables
    # 2 exact duplicates per generation file were injected -> quarantined, not silently dropped.
    assert run.records_quarantined == 4
    assert run.records_written + run.records_quarantined == run.records_read
    gen = read_table(
        bronze, "silver", synthetic_entry.dataset_id, "generation", run.ingestion_run_id or ""
    )
    p1 = gen.filter(gen["plant_label"] == "plant_1")
    assert p1["dq_dc_scale_corrected"].all()
    ratio = (p1["dc_power_kw"] / p1["ac_power_kw"]).drop_nans().drop_nulls().median()
    assert ratio == pytest.approx(1.03, rel=0.01)


def test_rerun_is_idempotent(bronze: LocalStorage, synthetic_entry: DatasetEntry) -> None:
    first = {o.key: o.sha256 for o in run_pipeline(synthetic_entry, bronze).outputs}
    second = {o.key: o.sha256 for o in run_pipeline(synthetic_entry, bronze).outputs}
    assert first == second
    assert len(list_pipeline_runs(bronze, synthetic_entry.dataset_id)) == 2


def test_quality_gate_blocks_gold(bronze: LocalStorage, synthetic_entry: DatasetEntry) -> None:
    strict = QualityConfig(
        thresholds={"quarantined_rows": Threshold(warn_fraction=0, error_fraction=0)}
    )
    with pytest.raises(QualityGateError):
        run_pipeline(synthetic_entry, bronze, strict)
    assert not bronze.list_keys("gold")
    (run,) = list_pipeline_runs(bronze, synthetic_entry.dataset_id)
    assert run.status is PipelineStatus.FAILED and run.error_category == "QualityGateError"


def test_cli_validate_process_report(tmp_path: Path) -> None:
    runner = CliRunner()
    fx = tmp_path / "fx"
    for args in (
        ["datasets", "generate-synthetic", "--out", str(fx)],
        ["datasets", "download", "synthetic_solar_fixture", "--from-dir", str(fx)],
        ["ingest", "--source", "synthetic_solar_fixture"],
    ):
        assert runner.invoke(app, args).exit_code == 0
    assert runner.invoke(app, ["report", "--dataset", "synthetic_solar_fixture"]).exit_code == 7
    v = runner.invoke(app, ["validate", "--dataset", "synthetic_solar_fixture"])
    assert v.exit_code == 0 and "gold" not in v.stdout
    p = runner.invoke(app, ["process", "--dataset", "synthetic_solar_fixture"])
    assert p.exit_code == 0 and "forecasting_features" in p.stdout
    r = runner.invoke(app, ["report", "--dataset", "synthetic_solar_fixture"])
    assert r.exit_code == 0 and "## Quality checks" in r.stdout and "DC scale decisions" in r.stdout
    strict = tmp_path / "strict.yaml"
    strict.write_text(
        "thresholds:\n  quarantined_rows:\n    warn_fraction: 0\n    error_fraction: 0\n"
    )
    g = runner.invoke(
        app, ["process", "--dataset", "synthetic_solar_fixture", "--quality-config", str(strict)]
    )
    assert g.exit_code == 9


def test_cli_analyze_commands(tmp_path: Path) -> None:
    runner = CliRunner()
    fx = tmp_path / "fx"
    for args in (
        ["datasets", "generate-synthetic", "--out", str(fx), "--days", "10"],
        ["datasets", "download", "synthetic_solar_fixture", "--from-dir", str(fx)],
        ["ingest", "--source", "synthetic_solar_fixture"],
        ["process", "--dataset", "synthetic_solar_fixture"],
    ):
        assert runner.invoke(app, args).exit_code == 0, args
    # analyze commands default to the real dataset id; use the service directly via env-free call
    bad = runner.invoke(app, ["analyze", "summary", "2020-06-02", "2020-06-01"])
    assert bad.exit_code == 2 and "end_date" in bad.output
    inj = runner.invoke(
        app, ["analyze", "telemetry", "x' OR 1=1", "2020-05-20T00:00:00Z", "2020-05-21T00:00:00Z"]
    )
    assert inj.exit_code == 2
    missing = runner.invoke(app, ["analyze", "summary", "2020-05-15", "2020-05-20"])
    assert missing.exit_code == 7  # real dataset not processed in this isolated data root


def test_cli_agent_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = runner.invoke(app, ["agent", "ask", "How much energy?"])
    assert r.exit_code == 4 and "ANTHROPIC_API_KEY" in r.output
    r = runner.invoke(app, ["agent", "demo", "--scenario", "nope"])
    assert r.exit_code == 2
    r = runner.invoke(app, ["agent", "ask", "x" * 2001])
    assert r.exit_code == 2


def test_cli_stream_replay_and_land(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from solarpulse.config.settings import get_settings

    runner = CliRunner()
    fx = tmp_path / "fx"
    for args in (
        ["datasets", "generate-synthetic", "--out", str(fx), "--days", "4"],
        ["datasets", "download", "synthetic_solar_fixture", "--from-dir", str(fx)],
        ["ingest", "--source", "synthetic_solar_fixture"],
        ["process", "--dataset", "synthetic_solar_fixture"],
    ):
        assert runner.invoke(app, args).exit_code == 0, args
    out = tmp_path / "events.jsonl"
    monkeypatch.setenv("SOLARPULSE_DATASET_ID", "synthetic_solar_fixture")
    get_settings.cache_clear()
    r = runner.invoke(
        app,
        [
            "stream",
            "replay",
            "2020-05-15T00:00:00+00:00",
            "2020-05-16T00:00:00+00:00",
            "--max-events",
            "100",
            "--to-file",
            str(out),
        ],
    )
    assert r.exit_code == 0, r.output
    assert out.read_text().count("\n") == 100 and "truncated" in r.stdout
    landed = runner.invoke(app, ["stream", "land", "--from-file", str(out), "--batch-size", "40"])
    assert landed.exit_code == 0
    assert json.loads(landed.stdout) == {
        "received": 100,
        "accepted": 100,
        "duplicates": 0,
        "rejected": 0,
    }
    again = runner.invoke(app, ["stream", "land", "--from-file", str(out)])
    assert json.loads(again.stdout)["duplicates"] == 100
    both = runner.invoke(
        app, ["stream", "replay", "2020-05-15T00:00:00+00:00", "2020-05-16T00:00:00+00:00"]
    )
    assert both.exit_code == 2
