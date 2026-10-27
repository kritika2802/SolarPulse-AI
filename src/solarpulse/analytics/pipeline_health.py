"""Pipeline health from recorded run metadata (no live probing)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from solarpulse.domain.models import PipelineHealth, PipelineHealthRequest, PipelineRunSummary
from solarpulse.ingestion.landing import list_ingestion_runs
from solarpulse.processing.pipeline import PipelineStatus, list_pipeline_runs
from solarpulse.storage.interfaces import Storage

STALE_PROCESSING_HOURS = 24


def _summary(r: object) -> PipelineRunSummary:
    return PipelineRunSummary.model_validate(r, from_attributes=True)


def pipeline_health(
    storage: Storage,
    dataset_ids: list[str],
    req: PipelineHealthRequest,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    data_last_date: dict[str, object] | None = None,
) -> PipelineHealth:
    t = now()
    since = t - timedelta(hours=req.lookback_hours)
    all_runs = [r for ds in dataset_ids for r in list_pipeline_runs(storage, ds)]
    if req.pipeline_name:
        all_runs = [r for r in all_runs if r.pipeline_name == req.pipeline_name]
    window = sorted(
        (r for r in all_runs if r.start_time_utc >= since),
        key=lambda r: r.start_time_utc,
        reverse=True,
    )
    ok = [r for r in window if r.status is PipelineStatus.SUCCEEDED]
    warn = [r for r in window if r.status is PipelineStatus.SUCCEEDED_WITH_WARNINGS]
    failed = [r for r in window if r.status is PipelineStatus.FAILED]

    last_success = max(
        (r for r in all_runs if r.status is not PipelineStatus.FAILED and r.end_time_utc),
        key=lambda r: r.end_time_utc or t,
        default=None,
    )
    ingests = [i for ds in dataset_ids for i in list_ingestion_runs(storage, ds)]
    last_ingest = max((i.completed_at_utc for i in ingests if i.completed_at_utc), default=None)
    hours_since = (
        round((t - last_success.end_time_utc).total_seconds() / 3600, 2)
        if last_success and last_success.end_time_utc
        else None
    )
    freshness: dict[str, object] = {
        "last_successful_run_end_utc": last_success.end_time_utc if last_success else None,
        "hours_since_last_successful_run": hours_since,
        "last_ingestion_completed_utc": last_ingest,
        "latest_data_date_local": data_last_date or {},
        "note": "Datasets are historical (2020); data recency is not expected to be current.",
    }
    issues: list[str] = []
    if not window:
        issues.append(f"no pipeline runs in the last {req.lookback_hours} h")
    if failed:
        cats = sorted({r.error_category or "unknown" for r in failed})
        issues.append(f"{len(failed)} failed run(s) in window; error categories: {', '.join(cats)}")
    if window and window[0].status is PipelineStatus.FAILED:
        issues.append("the most recent run failed; downstream gold data may be stale")
    if hours_since is None:
        issues.append("no successful run recorded")
    elif hours_since > STALE_PROCESSING_HOURS:
        issues.append(f"no successful run in the last {STALE_PROCESSING_HOURS} h (heuristic)")
    if any(r.records_quarantined for r in window):
        issues.append("some runs quarantined records; see the data quality report")
    if warn:
        issues.append(f"{len(warn)} run(s) passed with data quality warnings")
    return PipelineHealth(
        pipeline_name=req.pipeline_name,
        lookback_hours=req.lookback_hours,
        evaluated_at_utc=t,
        runs=[_summary(r) for r in window[:50]],
        success_count=len(ok),
        warning_count=len(warn),
        failure_count=len(failed),
        recent_failures=[_summary(r) for r in failed[:5]],
        freshness=freshness,
        possible_issues=issues,
    )
