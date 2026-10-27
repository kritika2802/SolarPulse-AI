from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from solarpulse.analytics.pipeline_health import pipeline_health
from solarpulse.domain.exceptions import DataNotAvailableError
from solarpulse.domain.models import PipelineHealth, PipelineHealthRequest
from solarpulse.services.context import ServiceContext


def get_pipeline_health(
    ctx: ServiceContext,
    req: PipelineHealthRequest,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> PipelineHealth:
    latest: dict[str, object] = {}
    try:
        latest[ctx.dataset_id] = ctx.repo.coverage.last_date
    except DataNotAvailableError:
        latest[ctx.dataset_id] = None
    return pipeline_health(ctx.storage, [ctx.dataset_id], req, now=now, data_last_date=latest)
