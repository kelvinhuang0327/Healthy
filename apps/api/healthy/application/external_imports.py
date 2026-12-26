from __future__ import annotations

import uuid
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import IO

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from healthy.domain.apple_health import (
    AppleHealthExport,
    AppleHealthKind,
    AppleHealthRow,
    SkipReason,
    read_export,
)
from healthy.domain.external_imports import (
    ExternalMetricCsvImportSummary,
    build_import_summary,
    parse_health_metric_rows,
)
from healthy.infrastructure.repositories import HealthMetricRepository


class HealthMetricImportError(Exception):
    """Base application exception for health metric import errors."""


class HealthMetricImportIntegrityError(HealthMetricImportError):
    """Raised when an import violates database integrity constraints."""


def import_external_metrics_csv(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    csv_payload: bytes,
) -> ExternalMetricCsvImportSummary:
    rows = parse_health_metric_rows(csv_payload)
    try:
        voided_fingerprints = HealthMetricRepository.voided_source_fingerprints(
            database_session,
            person_id,
        )
        inserted_count = HealthMetricRepository.import_external_metrics(
            database_session,
            person_id=person_id,
            rows=rows,
        )
        database_session.commit()
    except IntegrityError as exc:
        database_session.rollback()
        raise HealthMetricImportIntegrityError("Import violates integrity constraints") from exc

    return build_import_summary(
        rows=rows,
        inserted_count=inserted_count,
        voided_skipped_count=sum(
            row.source_record_fingerprint in voided_fingerprints for row in rows
        ),
    )


@dataclass(frozen=True, slots=True)
class AppleHealthSkip:
    reason: SkipReason
    count: int


@dataclass(frozen=True, slots=True)
class AppleHealthKindSummary:
    kind: AppleHealthKind
    day_count: int
    first_date: date | None
    last_date: date | None
    new_count: int
    duplicate_count: int
    skipped: list[AppleHealthSkip]


@dataclass(frozen=True, slots=True)
class AppleHealthImportSummary:
    imported: bool
    new_count: int
    duplicate_count: int
    skipped_count: int
    ignored_record_count: int
    kinds: list[AppleHealthKindSummary]


def import_apple_health(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    file: IO[bytes],
    now: datetime,
    confirmed: bool,
) -> AppleHealthImportSummary:
    """Compare an export with the person's records, and add what is new once confirmed."""
    export = read_export(file, now=now)
    new_rows, duplicates, skipped = _compare_with_records(database_session, person_id, export)
    new_counts = Counter(row.kind for row in new_rows)
    if confirmed:
        try:
            for kind in AppleHealthKind:
                planned = [row.values for row in new_rows if row.kind is kind]
                inserted = HealthMetricRepository.import_external_metrics(
                    database_session, person_id=person_id, rows=planned
                )
                # Another import of the same file may have finished in the meantime.
                new_counts[kind] = inserted
                duplicates[kind] += len(planned) - inserted
            database_session.commit()
        except IntegrityError as exc:
            database_session.rollback()
            raise HealthMetricImportIntegrityError("Import violates integrity constraints") from exc

    dates: dict[AppleHealthKind, set[date]] = {}
    for row in export.rows:
        dates.setdefault(row.kind, set()).add(row.local_date)
    return AppleHealthImportSummary(
        imported=confirmed,
        new_count=new_counts.total(),
        duplicate_count=duplicates.total(),
        skipped_count=skipped.total(),
        ignored_record_count=export.ignored_record_count,
        kinds=[
            AppleHealthKindSummary(
                kind=kind,
                day_count=len(days := dates.get(kind, set())),
                first_date=min(days, default=None),
                last_date=max(days, default=None),
                new_count=new_counts[kind],
                duplicate_count=duplicates[kind],
                skipped=[
                    AppleHealthSkip(reason, skipped[kind, reason])
                    for reason in SkipReason
                    if skipped[kind, reason]
                ],
            )
            for kind in AppleHealthKind
        ],
    )


def _compare_with_records(
    database_session: Session,
    person_id: uuid.UUID,
    export: AppleHealthExport,
) -> tuple[
    list[AppleHealthRow],
    Counter[AppleHealthKind],
    Counter[tuple[AppleHealthKind, SkipReason]],
]:
    """Decide for each row of the export whether it is new. A record wins over the file."""
    in_export = {row.values.source_record_fingerprint for row in export.rows}
    imported: set[str] = set()
    other_records: dict[AppleHealthKind, list[datetime]] = {kind: [] for kind in AppleHealthKind}
    for metric in HealthMetricRepository.list_for_person(database_session, person_id):
        if metric.source_record_fingerprint in in_export:
            imported.add(metric.source_record_fingerprint)
            continue
        for kind, value in (
            (AppleHealthKind.WEIGHT, metric.weight_kg),
            (AppleHealthKind.BLOOD_PRESSURE, metric.systolic_bp_mm_hg),
            (AppleHealthKind.HEART_RATE, metric.heart_rate_bpm),
            (AppleHealthKind.STEPS, metric.steps),
            (AppleHealthKind.BLOOD_GLUCOSE, metric.blood_glucose_mg_dl),
            (AppleHealthKind.SLEEP, metric.sleep_hours),
        ):
            if value is not None:
                other_records[kind].append(metric.recorded_at)
    for times in other_records.values():
        times.sort()
    voided = HealthMetricRepository.voided_source_fingerprints(database_session, person_id)

    new_rows: list[AppleHealthRow] = []
    duplicates: Counter[AppleHealthKind] = Counter()
    skipped = export.skipped.copy()
    for row in export.rows:
        times = other_records[row.kind]
        position = bisect_left(times, row.covers_from)
        if row.values.source_record_fingerprint in imported:
            duplicates[row.kind] += 1
        elif row.values.source_record_fingerprint in voided:
            skipped[row.kind, SkipReason.VOIDED] += 1
        elif position < len(times) and times[position] < row.covers_until:
            skipped[row.kind, SkipReason.EXISTING_RECORD] += 1
        else:
            new_rows.append(row)
    return new_rows, duplicates, skipped
