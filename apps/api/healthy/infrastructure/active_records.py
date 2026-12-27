"""The only place that builds reads of measurements, symptoms and health reports.

A voided record stays stored but must not reach history, trends, scores, alerts,
recommendations, Today or exports. Every read therefore starts from one of these
statements. ``tests/api/test_active_record_reads.py`` fails when application code
queries one of the tables in any other way.
"""

from __future__ import annotations

from sqlalchemy import Select, select

from healthy.domain.records import RecordCollection
from healthy.infrastructure.models import (
    HealthMetric,
    HealthReportModel,
    HealthReportObservationModel,
    SymptomLog,
)

type VoidableRecord = HealthMetric | SymptomLog | HealthReportModel


RECORD_MODELS: dict[RecordCollection, type[VoidableRecord]] = {
    RecordCollection.METRICS: HealthMetric,
    RecordCollection.SYMPTOMS: SymptomLog,
    RecordCollection.REPORTS: HealthReportModel,
}


def active_records[RecordT: VoidableRecord](model: type[RecordT]) -> Select[RecordT]:
    return select(model).where(model.voided_at.is_(None))


def active_report_observations() -> Select[HealthReportObservationModel]:
    """Observations have no void state of their own; they follow their report."""
    return (
        select(HealthReportObservationModel)
        .join(HealthReportModel, HealthReportModel.id == HealthReportObservationModel.report_id)
        .where(HealthReportModel.voided_at.is_(None))
    )


def voided_records[RecordT: VoidableRecord](model: type[RecordT]) -> Select[RecordT]:
    return select(model).where(model.voided_at.is_not(None))


def records_including_voided[RecordT: VoidableRecord](
    model: type[RecordT],
) -> Select[RecordT]:
    """For duplicate checks and void/restore only. Never use this to show or compute data."""
    return select(model)
