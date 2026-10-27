from __future__ import annotations

from solarpulse.analytics.quality import data_quality_report
from solarpulse.domain.models import DataQualityReport, DataQualityRequest
from solarpulse.services.context import ServiceContext


def get_data_quality_report(ctx: ServiceContext, req: DataQualityRequest) -> DataQualityReport:
    return data_quality_report(ctx.repo, req)
