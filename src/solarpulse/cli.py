"""SolarPulse command-line interface.

Exit codes: 0 ok · 1 unexpected error · 2 usage error · 3 unknown dataset ·
4 missing credentials · 5 download failed · 6 integrity error · 7 data not available ·
8 inference not possible · 9 quality gate failed.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated, Any

import typer

from solarpulse.catalog.models import DatasetEntry, load_catalog
from solarpulse.config.secrets import kaggle_env_from_key_vault
from solarpulse.config.settings import get_settings
from solarpulse.domain.exceptions import SolarPulseError
from solarpulse.ingestion.landing import (
    download_dataset,
    ingest_to_bronze,
    latest_bronze_local_files,
    list_ingestion_runs,
)
from solarpulse.ingestion.manifests import utc_now
from solarpulse.ingestion.sources.base import AcquisitionSource
from solarpulse.ingestion.sources.kaggle_source import KaggleDatasetSource, LocalDirectorySource
from solarpulse.logging_config import configure_logging
from solarpulse.storage.interfaces import Storage

app = typer.Typer(help="SolarPulse AI data platform CLI.", no_args_is_help=True)
datasets_app = typer.Typer(help="Discover, download and profile datasets.", no_args_is_help=True)
analyze_app = typer.Typer(help="Analytical inferences over ingested data.", no_args_is_help=True)
app.add_typer(datasets_app, name="datasets")
agent_app = typer.Typer(
    help="AI client integration over MCP (separate process).", no_args_is_help=True
)
stream_app = typer.Typer(help="Streaming replay/landing (Event Hubs).", no_args_is_help=True)
app.add_typer(stream_app, name="stream")
storage_app = typer.Typer(help="Move data between storage backends.", no_args_is_help=True)
app.add_typer(storage_app, name="storage")
app.add_typer(analyze_app, name="analyze")
app.add_typer(agent_app, name="agent")

logger = logging.getLogger("solarpulse.cli")


def _storage() -> Storage:
    from solarpulse.storage.factory import create_storage

    return create_storage()


def _entry(dataset_id: str) -> DatasetEntry:
    return load_catalog().get(dataset_id)


def _echo_json(obj: Any) -> None:
    typer.echo(json.dumps(obj, indent=2, default=str))


def _fail(exc: SolarPulseError) -> None:
    typer.secho(f"error: {exc}", err=True, fg=typer.colors.RED)
    raise typer.Exit(code=exc.exit_code)


@app.callback()
def _main() -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_format)


@datasets_app.command("list")
def datasets_list() -> None:
    """List catalogued datasets with verification and access status."""
    for d in load_catalog().datasets:
        typer.echo(
            f"{d.dataset_id:<30} {d.source_type.value:<20} "
            f"verification={d.verification.status.value:<20}"
            f" cli_download={'yes' if d.downloadable_via_cli else 'no'}"
        )


@datasets_app.command("inspect")
def datasets_inspect(dataset_id: str) -> None:
    """Show catalog metadata plus local download/ingestion status."""
    try:
        entry = _entry(dataset_id)
        runs = list_ingestion_runs(_storage(), dataset_id)
        _echo_json(
            {
                "catalog": entry.model_dump(mode="json"),
                "local_ingestion_runs": [
                    r.model_dump(
                        mode="json",
                        include={
                            "ingestion_run_id",
                            "status",
                            "started_at_utc",
                            "dataset_fingerprint",
                            "error_message",
                        },
                    )
                    for r in runs
                ],
            }
        )
    except SolarPulseError as exc:
        _fail(exc)


@datasets_app.command("download")
def datasets_download(
    dataset_id: str,
    from_dir: Annotated[
        Path | None,
        typer.Option(help="Import manually downloaded files from this folder instead of Kaggle."),
    ] = None,
) -> None:
    """Explicitly download a dataset into raw/ (never runs implicitly)."""
    s = get_settings()
    try:
        entry = _entry(dataset_id)
        source: AcquisitionSource = (
            LocalDirectorySource(from_dir, s.max_download_bytes)
            if from_dir
            else KaggleDatasetSource(
                s.download_timeout_seconds,
                s.max_download_bytes,
                extra_env=lambda: kaggle_env_from_key_vault(s),
            )
        )
        manifest = download_dataset(entry, source, _storage())
        _echo_json(manifest.model_dump(mode="json"))
    except SolarPulseError as exc:
        _fail(exc)


@app.command("ingest")
def ingest(source: Annotated[str, typer.Option("--source", help="Dataset id")]) -> None:
    """Copy the latest complete download into bronze with checksums and lineage."""
    try:
        run = ingest_to_bronze(_entry(source), _storage())
        _echo_json(run.model_dump(mode="json"))
    except SolarPulseError as exc:
        _fail(exc)


@datasets_app.command("profile")
def datasets_profile(dataset_id: str) -> None:
    """Profile the latest bronze files; writes JSON + Markdown under _metadata/profiles."""
    from solarpulse.processing.profiling import write_dataset_profile

    try:
        prefix, profile = write_dataset_profile(_entry(dataset_id), _storage())
        typer.echo(f"profile written to {s_root()}/{prefix}/profile.(json|md)")
        for f in profile["files"]:
            typer.echo(f"- {f['file_name']}: {f['row_count']} rows; findings: {len(f['findings'])}")
            for finding in f["findings"]:
                typer.echo(f"    * {finding}")
    except SolarPulseError as exc:
        _fail(exc)


def s_root() -> Path:
    return get_settings().data_root


@datasets_app.command("generate-synthetic")
def generate_synthetic(
    out: Annotated[Path, typer.Option(help="Output folder")] = Path(
        "data/fixtures/synthetic_solar_fixture"
    ),
    seed: int = 42,
    days: Annotated[int, typer.Option(min=3, max=60)] = 8,
) -> None:
    """Generate the labelled SYNTHETIC Kaggle-layout fixture."""
    from solarpulse.ingestion.synthetic_generator import FixtureSpec, generate_kaggle_like

    written = generate_kaggle_like(out, FixtureSpec(seed=seed, days=days))
    typer.echo(f"SYNTHETIC fixture written ({len(written)} files) to {out}")


def _quality_config(path: Path | None) -> Any:
    from solarpulse.processing.quality_config import load_quality_config

    return load_quality_config(path)


def _print_run(run: Any) -> None:
    typer.echo(
        f"pipeline_run={run.pipeline_run_id} status={run.status.value} "
        f"read={run.records_read} silver={run.records_written} "
        f"quarantined={run.records_quarantined} checks={run.quality_summary}"
    )
    for o in run.outputs:
        typer.echo(f"  {o.layer:<6} {o.table:<32} rows={o.rows}")


QualityOpt = Annotated[
    Path | None, typer.Option("--quality-config", help="YAML overriding quality thresholds")
]


@app.command("validate")
def validate(
    dataset: Annotated[str, typer.Option("--dataset")], quality_config: QualityOpt = None
) -> None:
    """Bronze -> silver with quality checks (exit 9 if the quality gate fails)."""
    from solarpulse.processing.pipeline import run_pipeline

    try:
        run = run_pipeline(
            _entry(dataset), _storage(), _quality_config(quality_config), stages=("silver",)
        )
        _print_run(run)
    except SolarPulseError as exc:
        _fail(exc)


@app.command("process")
def process(
    dataset: Annotated[str, typer.Option("--dataset")], quality_config: QualityOpt = None
) -> None:
    """Bronze -> silver -> gold (gold is only published if the quality gate passes)."""
    from solarpulse.processing.pipeline import run_pipeline

    try:
        run = run_pipeline(_entry(dataset), _storage(), _quality_config(quality_config))
        _print_run(run)
    except SolarPulseError as exc:
        _fail(exc)


@app.command("report")
def report(dataset: Annotated[str, typer.Option("--dataset")]) -> None:
    """Render the latest quality/pipeline report (Markdown) and store it with the metadata."""
    from solarpulse.processing.report import build_report

    try:
        storage = _storage()
        _entry(dataset)
        md, summary = build_report(storage, dataset)
        ir = summary["pipeline_run"]["ingestion_run_id"]
        storage.write_bytes(f"_metadata/reports/{dataset}/{ir}/report.md", md.encode())
        typer.echo(md)
    except SolarPulseError as exc:
        _fail(exc)


@analyze_app.command("infer-longitude")
def analyze_infer_longitude(
    dataset_id: str,
    utc_offset_hours: Annotated[float, typer.Option(min=-12, max=14)] = 5.5,
) -> None:
    """Infer each plant's longitude from solar-noon timing (labelled 'inferred')."""
    from solarpulse.analytics.location_inference import infer_plant_longitudes

    try:
        storage = _storage()
        entry = _entry(dataset_id)
        run, paths = latest_bronze_local_files(storage, dataset_id)
        results = infer_plant_longitudes(entry, paths, utc_offset_hours)
        payload = {
            "dataset_id": dataset_id,
            "ingestion_run_id": run.ingestion_run_id,
            "computed_at_utc": utc_now().isoformat(),
            "plants": results,
        }
        key = f"_metadata/location_inference/{dataset_id}/{run.ingestion_run_id}.json"
        storage.write_bytes(key, json.dumps(payload, indent=2, default=str).encode())
        for r in results:
            typer.echo(
                f"{r['plant_label']}: longitude ≈ {r['longitude_deg']}°E (inferred) "
                f"± {r['statistical_uncertainty_deg']}° stat, ± {r['systematic_uncertainty_deg']}° "
                f"systematic; conservative ± {r['conservative_bound_deg']}°; "
                f"days used {r['n_days_used']}/{r['n_days_total']}; "
                f"cross-check {r['cross_check_longitude_deg']}°"
            )
        typer.echo(f"details: {s_root()}/{key}")
    except SolarPulseError as exc:
        _fail(exc)


# ---------------------------------------------------------------- analytics services
def _service(fn: Any, model: Any, **kwargs: Any) -> None:
    """Validate inputs with the same Pydantic models the MCP tools will use, then call."""
    from pydantic import ValidationError

    from solarpulse.services.context import ServiceContext

    try:
        req = model.model_validate({k: v for k, v in kwargs.items() if v is not None})
    except ValidationError as exc:
        msgs = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'request'}: {e['msg']}" for e in exc.errors()
        )
        typer.secho(f"error: invalid arguments: {msgs}", err=True, fg=typer.colors.RED)
        raise typer.Exit(code=2) from None
    try:
        typer.echo(fn(ServiceContext.from_settings(), req).model_dump_json(indent=2))
    except SolarPulseError as exc:
        _fail(exc)


@analyze_app.command("summary")
def analyze_summary(start: str, end: str, asset: str | None = None) -> None:
    """Energy summary (get_energy_summary)."""
    from solarpulse.domain.models import EnergySummaryRequest
    from solarpulse.services.energy_service import get_energy_summary

    _service(
        get_energy_summary, EnergySummaryRequest, start_date=start, end_date=end, asset_id=asset
    )


@analyze_app.command("telemetry")
def analyze_telemetry(asset: str, start_utc: str, end_utc: str, limit: int = 20) -> None:
    """Asset telemetry (get_asset_telemetry). Datetimes must include a zone, e.g. ...Z."""
    from solarpulse.domain.models import TelemetryRequest
    from solarpulse.services.energy_service import get_asset_telemetry

    _service(
        get_asset_telemetry,
        TelemetryRequest,
        asset_id=asset,
        start_datetime_utc=start_utc,
        end_datetime_utc=end_utc,
        limit=limit,
    )


@analyze_app.command("anomalies")
def analyze_anomalies(
    start: str,
    end: str,
    asset: str | None = None,
    sensitivity: str = "medium",
    max_results: int = 25,
) -> None:
    """Anomaly detection (detect_energy_anomalies)."""
    from solarpulse.domain.models import AnomalyRequest
    from solarpulse.services.energy_service import detect_energy_anomalies

    _service(
        detect_energy_anomalies,
        AnomalyRequest,
        start_date=start,
        end_date=end,
        asset_id=asset,
        sensitivity=sensitivity,
        max_results=max_results,
    )


@analyze_app.command("compare")
def analyze_compare(asset: str, start: str, end: str) -> None:
    """Actual vs expected performance (compare_asset_performance)."""
    from solarpulse.domain.models import ComparePerformanceRequest
    from solarpulse.services.energy_service import compare_asset_performance

    _service(
        compare_asset_performance,
        ComparePerformanceRequest,
        asset_id=asset,
        start_date=start,
        end_date=end,
    )


@analyze_app.command("forecast")
def analyze_forecast(asset: str, horizon: int = 1) -> None:
    """Baseline forecast with backtest metrics (forecast_energy_generation)."""
    from solarpulse.domain.models import ForecastRequest
    from solarpulse.services.forecast_service import forecast_energy_generation

    _service(
        forecast_energy_generation, ForecastRequest, asset_id=asset, forecast_horizon_days=horizon
    )


@analyze_app.command("pipeline-health")
def analyze_pipeline_health(pipeline_name: str | None = None, lookback_hours: int = 168) -> None:
    """Pipeline run history and freshness (get_pipeline_health)."""
    from solarpulse.domain.models import PipelineHealthRequest
    from solarpulse.services.pipeline_service import get_pipeline_health

    _service(
        get_pipeline_health,
        PipelineHealthRequest,
        pipeline_name=pipeline_name,
        lookback_hours=lookback_hours,
    )


@analyze_app.command("quality")
def analyze_quality(start: str, end: str, asset: str | None = None) -> None:
    """Data quality report (get_data_quality_report)."""
    from solarpulse.domain.models import DataQualityRequest
    from solarpulse.services.quality_service import get_data_quality_report

    _service(
        get_data_quality_report, DataQualityRequest, start_date=start, end_date=end, asset_id=asset
    )


# ---------------------------------------------------------------- storage
@storage_app.command("push")
def storage_push(
    execute: Annotated[
        bool, typer.Option("--execute", help="Actually copy (default: dry run)")
    ] = False,
    include_raw: Annotated[bool, typer.Option(help="Also copy raw/ landing files")] = False,
) -> None:
    """Copy the local data root to the configured remote backend (ADLS). Dry run by default."""
    from solarpulse.storage.factory import create_storage
    from solarpulse.storage.local_storage import LocalStorage
    from solarpulse.storage.sync import DEFAULT_PREFIXES, sync

    s = get_settings()
    if s.storage_backend == "local":
        typer.secho(
            "error: set SOLARPULSE_STORAGE_BACKEND=adls (and ADLS settings) to push",
            err=True,
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)
    prefixes = (*DEFAULT_PREFIXES, "raw") if include_raw else DEFAULT_PREFIXES
    try:
        report = sync(LocalStorage(s.data_root), create_storage(s), prefixes, dry_run=not execute)
    except SolarPulseError as exc:
        _fail(exc)
    mode = "copied" if execute else "would copy"
    n = len(report.copied) if execute else len(report.planned)
    typer.echo(
        f"{mode} {n} object(s); {len(report.skipped_identical)} already identical; "
        f"{report.bytes_copied} bytes transferred"
    )
    if not execute:
        typer.echo("dry run only - re-run with --execute to copy")


# ---------------------------------------------------------------- streaming
def _eventhub_settings() -> tuple[str, str]:
    s = get_settings()
    if not (s.eventhub_namespace and s.eventhub_name):
        typer.secho(
            "error: set SOLARPULSE_EVENTHUB_NAMESPACE and SOLARPULSE_EVENTHUB_NAME",
            err=True,
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)
    return s.eventhub_namespace, s.eventhub_name


@stream_app.command("replay")
def stream_replay(
    start_utc: str,
    end_utc: str,
    asset: Annotated[str | None, typer.Option(help="Plant id (default: all plants)")] = None,
    max_events: Annotated[int, typer.Option(min=1, max=50_000)] = 5_000,
    to_file: Annotated[Path | None, typer.Option(help="Dry run: write JSON Lines here")] = None,
    to_eventhub: Annotated[bool, typer.Option(help="Send to the configured Event Hub")] = False,
) -> None:
    """Replay historical silver telemetry as events (labelled replayed_historical=true)."""
    from datetime import datetime

    from solarpulse.services.context import ServiceContext
    from solarpulse.streaming.producer import EventHubSink, EventSink, JsonlSink, build_events

    if bool(to_file) == bool(to_eventhub):
        typer.secho(
            "error: choose exactly one of --to-file or --to-eventhub", err=True, fg=typer.colors.RED
        )
        raise typer.Exit(code=2)
    try:
        start, end = datetime.fromisoformat(start_utc), datetime.fromisoformat(end_utc)
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise ValueError
    except ValueError:
        typer.secho(
            "error: timezone-aware ISO datetimes required, start < end",
            err=True,
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2) from None
    try:
        ctx = ServiceContext.from_settings()
        plant = int(asset) if asset else None
        rows, total = ctx.repo.telemetry(start, end, max_events, plant_id=plant)
        events = build_events(rows.iter_rows(named=True), f"replay:{ctx.dataset_id}")
        sink: EventSink
        if to_file:
            sink = JsonlSink(to_file)
        else:
            ns, hub = _eventhub_settings()
            sink = EventHubSink.from_default_credential(ns, hub)
        sent = sink.send(events)
        if isinstance(sink, EventHubSink):
            sink.close()
    except SolarPulseError as exc:
        _fail(exc)
    typer.echo(
        f"replayed {sent} of {total} matching rows ({'truncated' if total > sent else 'complete'})"
    )


@stream_app.command("land")
def stream_land(
    from_file: Annotated[Path, typer.Option(help="JSON Lines produced by 'stream replay'")],
    batch_size: Annotated[int, typer.Option(min=1, max=5_000)] = 500,
) -> None:
    """Simulate the consumer locally: land events from a file as bronze micro-batches."""
    from solarpulse.streaming.consumer import land_micro_batch

    lines = [ln for ln in from_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    storage = _storage()
    totals = {"received": 0, "accepted": 0, "duplicates": 0, "rejected": 0}
    for i in range(0, len(lines), batch_size):
        r = land_micro_batch(storage, list(lines[i : i + batch_size]))
        for k in totals:
            totals[k] += getattr(r, k)
    typer.echo(json.dumps(totals))


@stream_app.command("consume")
def stream_consume(max_batches: Annotated[int, typer.Option(min=1, max=1_000)] = 10) -> None:
    """Receive from Event Hubs and land validated micro-batches in bronze."""
    from azure.eventhub import EventHubConsumerClient
    from azure.identity import DefaultAzureCredential

    from solarpulse.streaming.consumer import consume_event_hub

    ns, hub = _eventhub_settings()
    consumer = EventHubConsumerClient(
        fully_qualified_namespace=ns,
        eventhub_name=hub,
        consumer_group=get_settings().eventhub_consumer_group,
        credential=DefaultAzureCredential(),
    )
    results = consume_event_hub(consumer, _storage(), max_batches)
    typer.echo(json.dumps([r.__dict__ for r in results], indent=2))


# ---------------------------------------------------------------- agent (MCP client)
def _run_agent_cli(
    question: str,
    llm: Any,
    max_tool_calls: int,
    as_json: bool,
    url: str | None = None,
    audience: str | None = None,
) -> None:
    import anyio

    from solarpulse.agent.loop import AgentLimits, render, run_agent
    from solarpulse.agent.mcp_session import (
        connect_http,
        connect_stdio,
        entra_access_token,
        validate_remote_url,
    )

    s = get_settings()
    limits = AgentLimits(max_tool_calls=max_tool_calls)
    token = ""  # nosec B105 - placeholder, filled from Entra only when --url is given

    if url is not None:
        try:
            validate_remote_url(url)
        except ValueError as exc:
            typer.secho(f"error: {exc}", err=True, fg=typer.colors.RED)
            raise typer.Exit(code=2) from None
        aud = audience or s.entra_audience
        if not aud:
            typer.secho(
                "error: --audience (or SOLARPULSE_ENTRA_AUDIENCE) is required with --url",
                err=True,
                fg=typer.colors.RED,
            )
            raise typer.Exit(code=2)
        try:
            token = entra_access_token(aud)
        except Exception as exc:  # credential chain failures vary by environment
            typer.secho(
                f"error: could not obtain an Entra access token ({type(exc).__name__}); "
                "run 'az login' or set SOLARPULSE_MCP_ACCESS_TOKEN",
                err=True,
                fg=typer.colors.RED,
            )
            raise typer.Exit(code=4) from None

    async def main() -> Any:
        if url is not None:
            async with connect_http(url, token) as client:
                return await run_agent(question, llm, client, limits)
        async with connect_stdio(s.data_root, s.dataset_id) as client:
            return await run_agent(question, llm, client, limits)

    result = anyio.run(main)
    typer.echo(json.dumps(result.to_dict(), indent=2, default=str) if as_json else render(result))


_URL_HELP = "Remote MCP endpoint (https://.../mcp). Default: spawn the local STDIO server."
_AUD_HELP = "Entra API audience, e.g. api://solarpulse (default: SOLARPULSE_ENTRA_AUDIENCE)"


@agent_app.command("demo")
def agent_demo(
    scenario: Annotated[str, typer.Option(help="Scenario name or 'all'")] = "all",
    as_json: Annotated[bool, typer.Option("--json")] = False,
    url: Annotated[str | None, typer.Option(help=_URL_HELP)] = None,
    audience: Annotated[str | None, typer.Option(help=_AUD_HELP)] = None,
) -> None:
    """Deterministic, credential-free demo: fixed tool plans over the real MCP protocol."""
    from solarpulse.agent.demo import SCENARIOS

    names = list(SCENARIOS) if scenario == "all" else [scenario]
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        typer.secho(
            f"error: unknown scenario {unknown}; choose from {list(SCENARIOS)}",
            err=True,
            fg=typer.colors.RED,
        )
        raise typer.Exit(code=2)
    for n in names:
        sc = SCENARIOS[n]
        _run_agent_cli(sc.question, sc.build(get_settings().dataset_id), 8, as_json, url, audience)


@agent_app.command("ask")
def agent_ask(
    question: Annotated[str, typer.Argument(help="Natural-language question")],
    max_tool_calls: Annotated[int, typer.Option(min=1, max=20)] = 8,
    model: Annotated[str | None, typer.Option(help="Overrides SOLARPULSE_AGENT_MODEL")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    url: Annotated[str | None, typer.Option(help=_URL_HELP)] = None,
    audience: Annotated[str | None, typer.Option(help=_AUD_HELP)] = None,
) -> None:
    """Ask Claude a question; it may use the SolarPulse MCP tools (needs ANTHROPIC_API_KEY)."""
    from solarpulse.agent.llm import AnthropicLLM, LLMConfigurationError

    if len(question) > 2000:
        typer.secho("error: question too long (max 2000 characters)", err=True, fg=typer.colors.RED)
        raise typer.Exit(code=2)
    try:
        llm = AnthropicLLM(model=model)
    except LLMConfigurationError as exc:
        typer.secho(f"error: {exc}", err=True, fg=typer.colors.RED)
        raise typer.Exit(code=4) from None
    _run_agent_cli(question, llm, max_tool_calls, as_json, url, audience)


if __name__ == "__main__":
    app()
