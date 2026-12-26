from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, joinedload, selectinload

from healthy.domain import external_imports as external_imports_domain
from healthy.domain.actions import HealthActionOriginType, HealthActionStatus
from healthy.domain.external_imports import (
    SOURCE_TYPE_EXTERNAL_CSV,
    SOURCE_TYPE_MANUAL,
    ParsedHealthMetricRow,
)
from healthy.domain.identity import AccountStatus
from healthy.domain.notifications import NotificationChannel, NotificationDeliveryStatus
from healthy.domain.records import RecordCollection
from healthy.infrastructure.active_records import (
    RECORD_MODELS,
    VoidableRecord,
    active_records,
    active_report_observations,
    records_including_voided,
    voided_records,
)
from healthy.infrastructure.models import (
    Account,
    HealthAction,
    HealthActionOutcome,
    HealthActionReminder,
    HealthMetric,
    HealthReportModel,
    HealthReportObservationModel,
    NotificationDelivery,
    Person,
    ReportIntakeModel,
    ReportIntakeObservationModel,
    SymptomLog,
)


class PersonRepository:
    @staticmethod
    def list_for_owner(database_session: Session, owner_account_id: uuid.UUID) -> list[Person]:
        statement = (
            select(Person)
            .where(Person.owner_account_id == owner_account_id)
            .order_by(Person.is_default.desc(), Person.created_at.asc())
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_owner(
        database_session: Session,
        owner_account_id: uuid.UUID,
        person_id: uuid.UUID,
    ) -> Person | None:
        statement = select(Person).where(
            Person.id == person_id,
            Person.owner_account_id == owner_account_id,
        )
        return database_session.scalar(statement)

    @staticmethod
    def create_non_default(
        database_session: Session,
        owner_account_id: uuid.UUID,
        display_name: str,
        relationship: str,
    ) -> Person:
        person = Person(
            owner_account_id=owner_account_id,
            display_name=display_name,
            relationship=relationship,
            is_default=False,
        )
        database_session.add(person)
        return person

    @staticmethod
    def update_height_for_owner(
        database_session: Session,
        owner_account_id: uuid.UUID,
        person_id: uuid.UUID,
        height_cm: Decimal | None,
    ) -> Person | None:
        statement = select(Person).where(
            Person.id == person_id,
            Person.owner_account_id == owner_account_id,
        )
        person = database_session.scalar(statement)
        if person is None:
            return None
        person.height_cm = height_cm
        return person


class RecordVoidRepository:
    @staticmethod
    def set_voided_at(
        database_session: Session,
        person_id: uuid.UUID,
        collection: RecordCollection,
        record_id: uuid.UUID,
        voided_at: datetime | None,
    ) -> VoidableRecord | None:
        model = RECORD_MODELS[collection]
        record = database_session.scalar(
            records_including_voided(model).where(
                model.id == record_id,
                model.person_id == person_id,
            )
        )
        if record is None:
            return None
        # Repeating a void keeps the first time, so the response does not change.
        if voided_at is None or record.voided_at is None:
            record.voided_at = voided_at
        return record

    @staticmethod
    def list_voided_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        collection: RecordCollection,
    ) -> list[VoidableRecord]:
        model = RECORD_MODELS[collection]
        statement = (
            voided_records(model)
            .where(model.person_id == person_id)
            .order_by(model.voided_at.desc(), model.id.desc())
        )
        return list(database_session.scalars(statement))


class HealthMetricRepository:
    @staticmethod
    def create_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        recorded_at: datetime,
        systolic_bp_mm_hg: int | None,
        diastolic_bp_mm_hg: int | None,
        heart_rate_bpm: int | None,
        steps: int | None,
        weight_kg: Decimal | None,
        blood_glucose_mg_dl: Decimal | None,
        sleep_hours: Decimal | None,
        note: str | None,
    ) -> HealthMetric:
        metric = HealthMetric(
            person_id=person_id,
            recorded_at=recorded_at,
            systolic_bp_mm_hg=systolic_bp_mm_hg,
            diastolic_bp_mm_hg=diastolic_bp_mm_hg,
            heart_rate_bpm=heart_rate_bpm,
            steps=steps,
            weight_kg=weight_kg,
            blood_glucose_mg_dl=blood_glucose_mg_dl,
            sleep_hours=sleep_hours,
            note=note,
            source_type=SOURCE_TYPE_MANUAL,
            source_record_fingerprint=None,
        )
        database_session.add(metric)
        return metric

    @staticmethod
    def import_external_metrics(
        database_session: Session,
        person_id: uuid.UUID,
        rows: list[ParsedHealthMetricRow],
    ) -> int:
        if not rows:
            return 0

        seen_fingerprints: set[str] = set()
        unique_rows: list[ParsedHealthMetricRow] = []
        for row in rows:
            if row.source_record_fingerprint not in seen_fingerprints:
                seen_fingerprints.add(row.source_record_fingerprint)
                unique_rows.append(row)

        inserted_count = 0

        for row in unique_rows:
            statement = (
                sqlite_insert(HealthMetric)
                .values(
                    id=uuid.uuid4(),
                    person_id=person_id,
                    recorded_at=row.recorded_at,
                    systolic_bp_mm_hg=row.systolic_bp_mm_hg,
                    diastolic_bp_mm_hg=row.diastolic_bp_mm_hg,
                    heart_rate_bpm=row.heart_rate_bpm,
                    steps=row.steps,
                    weight_kg=row.weight_kg,
                    blood_glucose_mg_dl=row.blood_glucose_mg_dl,
                    sleep_hours=row.sleep_hours,
                    note=row.note,
                    source_type=SOURCE_TYPE_EXTERNAL_CSV,
                    source_record_fingerprint=row.source_record_fingerprint,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        HealthMetric.person_id,
                        HealthMetric.source_type,
                        HealthMetric.source_record_fingerprint,
                    ],
                )
                .returning(HealthMetric.id)
            )
            result = database_session.execute(statement).scalar_one_or_none()
            if result is not None:
                inserted_count += 1

        database_session.flush()
        return inserted_count

    @staticmethod
    def voided_source_fingerprints(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> set[str]:
        """Identify imported rows that a repeated import must keep voided."""
        statement = (
            voided_records(HealthMetric)
            .where(
                HealthMetric.person_id == person_id,
                HealthMetric.source_type == SOURCE_TYPE_EXTERNAL_CSV,
            )
            .with_only_columns(HealthMetric.source_record_fingerprint)
        )
        return {value for value in database_session.scalars(statement) if value is not None}

    @staticmethod
    def import_external_rows(
        database_session: Session,
        person_id: uuid.UUID,
        rows: list[external_imports_domain.ParsedHealthMetricRow],
    ) -> int:
        return HealthMetricRepository.import_external_metrics(
            database_session,
            person_id,
            rows,
        )

    @staticmethod
    def list_for_person(database_session: Session, person_id: uuid.UUID) -> list[HealthMetric]:
        statement = (
            active_records(HealthMetric)
            .where(HealthMetric.person_id == person_id)
            .order_by(
                HealthMetric.recorded_at.desc(),
                HealthMetric.created_at.desc(),
                HealthMetric.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        metric_id: uuid.UUID,
    ) -> HealthMetric | None:
        statement = active_records(HealthMetric).where(
            HealthMetric.id == metric_id,
            HealthMetric.person_id == person_id,
        )
        return database_session.scalar(statement)

    @staticmethod
    def update_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        metric_id: uuid.UUID,
        *,
        recorded_at: datetime,
        systolic_bp_mm_hg: int | None,
        diastolic_bp_mm_hg: int | None,
        heart_rate_bpm: int | None,
        steps: int | None,
        weight_kg: Decimal | None,
        blood_glucose_mg_dl: Decimal | None,
        sleep_hours: Decimal | None,
        note: str | None,
    ) -> HealthMetric | None:
        metric = HealthMetricRepository.get_for_person(
            database_session,
            person_id,
            metric_id,
        )
        if metric is None:
            return None
        metric.recorded_at = recorded_at
        metric.systolic_bp_mm_hg = systolic_bp_mm_hg
        metric.diastolic_bp_mm_hg = diastolic_bp_mm_hg
        metric.heart_rate_bpm = heart_rate_bpm
        metric.steps = steps
        metric.weight_kg = weight_kg
        metric.blood_glucose_mg_dl = blood_glucose_mg_dl
        metric.sleep_hours = sleep_hours
        metric.note = note
        return metric

    @staticmethod
    def get_latest_for_person(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> HealthMetric | None:
        statement = (
            active_records(HealthMetric)
            .where(HealthMetric.person_id == person_id)
            .order_by(
                HealthMetric.recorded_at.desc(),
                HealthMetric.created_at.desc(),
                HealthMetric.id.desc(),
            )
            .limit(1)
        )
        return database_session.scalar(statement)

    @staticmethod
    def count_for_person(database_session: Session, person_id: uuid.UUID) -> int:
        statement = (
            active_records(HealthMetric)
            .where(HealthMetric.person_id == person_id)
            .with_only_columns(func.count())
        )
        return database_session.scalar(statement) or 0


class SymptomLogRepository:
    @staticmethod
    def create_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        symptom: str,
        occurred_at: datetime,
        severity: int,
        duration_minutes: int | None,
        estimated_start_date: date | None,
        estimated_duration_days: int | None,
        note: str | None,
    ) -> SymptomLog:
        symptom_log = SymptomLog(
            person_id=person_id,
            symptom=symptom,
            occurred_at=occurred_at,
            severity=severity,
            duration_minutes=duration_minutes,
            estimated_start_date=estimated_start_date,
            estimated_duration_days=estimated_duration_days,
            note=note,
        )
        database_session.add(symptom_log)
        return symptom_log

    @staticmethod
    def list_for_person(database_session: Session, person_id: uuid.UUID) -> list[SymptomLog]:
        statement = (
            active_records(SymptomLog)
            .where(SymptomLog.person_id == person_id)
            .order_by(
                SymptomLog.occurred_at.desc(),
                SymptomLog.created_at.desc(),
                SymptomLog.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        symptom_id: uuid.UUID,
    ) -> SymptomLog | None:
        statement = active_records(SymptomLog).where(
            SymptomLog.id == symptom_id,
            SymptomLog.person_id == person_id,
        )
        return database_session.scalar(statement)

    @staticmethod
    def update_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        symptom_id: uuid.UUID,
        *,
        symptom: str,
        occurred_at: datetime,
        severity: int,
        duration_minutes: int | None,
        estimated_start_date: date | None,
        estimated_duration_days: int | None,
        note: str | None,
    ) -> SymptomLog | None:
        symptom_log = SymptomLogRepository.get_for_person(
            database_session,
            person_id,
            symptom_id,
        )
        if symptom_log is None:
            return None
        symptom_log.symptom = symptom
        symptom_log.occurred_at = occurred_at
        symptom_log.severity = severity
        symptom_log.duration_minutes = duration_minutes
        symptom_log.estimated_start_date = estimated_start_date
        symptom_log.estimated_duration_days = estimated_duration_days
        symptom_log.note = note
        return symptom_log

    @staticmethod
    def list_since_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        since: datetime,
    ) -> list[SymptomLog]:
        statement = (
            active_records(SymptomLog)
            .where(
                SymptomLog.person_id == person_id,
                SymptomLog.occurred_at >= since,
            )
            .order_by(
                SymptomLog.occurred_at.desc(),
                SymptomLog.created_at.desc(),
                SymptomLog.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def count_for_person(database_session: Session, person_id: uuid.UUID) -> int:
        statement = (
            active_records(SymptomLog)
            .where(SymptomLog.person_id == person_id)
            .with_only_columns(func.count())
        )
        return database_session.scalar(statement) or 0


class HealthActionRepository:
    @staticmethod
    def create_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        title: str,
        description: str | None,
        due_at: datetime | None,
    ) -> HealthAction:
        action = HealthAction(
            person_id=person_id,
            title=title,
            description=description,
            due_at=due_at,
            origin_type=HealthActionOriginType.MANUAL,
        )
        database_session.add(action)
        return action

    @staticmethod
    def create_from_recommendation(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        title: str,
        description: str | None,
        recommendation_fingerprint: str,
        recommendation_code: str,
        recommendation_rule_version: str,
        source_rule_code: str,
        source_evidence_kind: str,
        source_evidence_id: uuid.UUID,
        source_observation_id: uuid.UUID | None,
        source_report_id: uuid.UUID | None,
        source_evidence_observed_at: datetime,
    ) -> HealthAction:
        action = HealthAction(
            person_id=person_id,
            title=title,
            description=description,
            due_at=None,
            origin_type=HealthActionOriginType.ACTION_RECOMMENDATION,
            recommendation_fingerprint=recommendation_fingerprint,
            recommendation_code=recommendation_code,
            recommendation_rule_version=recommendation_rule_version,
            source_rule_code=source_rule_code,
            source_evidence_kind=source_evidence_kind,
            source_evidence_id=source_evidence_id,
            source_observation_id=source_observation_id,
            source_report_id=source_report_id,
            source_evidence_observed_at=source_evidence_observed_at,
        )
        database_session.add(action)
        return action

    @staticmethod
    def get_by_recommendation_fingerprint(
        database_session: Session,
        person_id: uuid.UUID,
        recommendation_fingerprint: str,
    ) -> HealthAction | None:
        statement = select(HealthAction).where(
            HealthAction.person_id == person_id,
            HealthAction.recommendation_fingerprint == recommendation_fingerprint,
        )
        return database_session.scalar(statement)

    @staticmethod
    def list_for_person(database_session: Session, person_id: uuid.UUID) -> list[HealthAction]:
        statement = (
            select(HealthAction)
            .where(HealthAction.person_id == person_id)
            .order_by(
                HealthAction.created_at.desc(),
                HealthAction.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        action_id: uuid.UUID,
    ) -> HealthAction | None:
        statement = select(HealthAction).where(
            HealthAction.id == action_id,
            HealthAction.person_id == person_id,
        )
        return database_session.scalar(statement)

    @classmethod
    def complete_for_person(
        cls,
        database_session: Session,
        person_id: uuid.UUID,
        action_id: uuid.UUID,
        completion_instant: datetime,
    ) -> HealthAction | None:
        statement = (
            update(HealthAction)
            .where(
                HealthAction.id == action_id,
                HealthAction.person_id == person_id,
                HealthAction.status == HealthActionStatus.TODO,
            )
            .values(
                status=HealthActionStatus.DONE,
                completed_at=completion_instant,
                updated_at=completion_instant,
            )
            .returning(HealthAction)
            .execution_options(synchronize_session=False)
        )
        transitioned = database_session.scalars(statement).one_or_none()
        if transitioned is not None:
            return transitioned
        return cls.get_for_person(database_session, person_id, action_id)

    @staticmethod
    def list_open_or_recently_completed_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        since: datetime,
    ) -> list[HealthAction]:
        statement = (
            select(HealthAction)
            .where(
                HealthAction.person_id == person_id,
                (HealthAction.status == HealthActionStatus.TODO)
                | (
                    (HealthAction.status == HealthActionStatus.DONE)
                    & (HealthAction.completed_at.is_not(None))
                    & (HealthAction.completed_at >= since)
                ),
            )
            .order_by(
                HealthAction.created_at.desc(),
                HealthAction.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def count_for_person(database_session: Session, person_id: uuid.UUID) -> int:
        statement = (
            select(func.count())
            .select_from(HealthAction)
            .where(HealthAction.person_id == person_id)
        )
        return database_session.scalar(statement) or 0


class HealthActionReminderRepository:
    @staticmethod
    def get_for_action(
        database_session: Session,
        action_id: uuid.UUID,
    ) -> HealthActionReminder | None:
        statement = select(HealthActionReminder).where(
            HealthActionReminder.action_id == action_id,
        )
        with database_session.no_autoflush:
            return database_session.scalar(statement)

    @staticmethod
    def upsert_for_action(
        database_session: Session,
        action_id: uuid.UUID,
        *,
        timezone_name: str,
        local_time: time,
        updated_at: datetime,
    ) -> HealthActionReminder:
        statement = (
            sqlite_insert(HealthActionReminder)
            .values(
                action_id=action_id,
                timezone_name=timezone_name,
                local_time=local_time,
            )
            .on_conflict_do_update(
                index_elements=[HealthActionReminder.action_id],
                set_={
                    "timezone_name": timezone_name,
                    "local_time": local_time,
                    "updated_at": updated_at,
                },
            )
            .returning(HealthActionReminder)
            .execution_options(populate_existing=True)
        )
        return database_session.scalars(statement).one()

    @staticmethod
    def delete_for_action(database_session: Session, action_id: uuid.UUID) -> bool:
        statement = (
            delete(HealthActionReminder)
            .where(HealthActionReminder.action_id == action_id)
            .returning(HealthActionReminder.id)
        )
        return database_session.scalar(statement) is not None

    @staticmethod
    def list_for_person(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> list[tuple[HealthActionReminder, HealthAction]]:
        statement = (
            select(HealthActionReminder, HealthAction)
            .join(HealthAction, HealthAction.id == HealthActionReminder.action_id)
            .where(HealthAction.person_id == person_id)
            .order_by(HealthAction.created_at.desc(), HealthAction.id.desc())
        )
        with database_session.no_autoflush:
            rows = database_session.execute(statement).all()
        return [(row[0], row[1]) for row in rows]

    @staticmethod
    def acknowledge_for_action(
        database_session: Session,
        action_id: uuid.UUID,
        *,
        local_date: date,
        updated_at: datetime,
    ) -> HealthActionReminder | None:
        statement = (
            update(HealthActionReminder)
            .where(HealthActionReminder.action_id == action_id)
            .values(
                last_acknowledged_local_date=local_date,
                updated_at=updated_at,
            )
            .returning(HealthActionReminder)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        return database_session.scalars(statement).one_or_none()

    @staticmethod
    def set_snoozed_until(
        database_session: Session,
        action_id: uuid.UUID,
        *,
        snoozed_until: datetime,
        updated_at: datetime,
    ) -> HealthActionReminder | None:
        statement = (
            update(HealthActionReminder)
            .where(HealthActionReminder.action_id == action_id)
            .values(
                snoozed_until=snoozed_until,
                updated_at=updated_at,
            )
            .returning(HealthActionReminder)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        return database_session.scalars(statement).one_or_none()

    @staticmethod
    def set_email_enabled(
        database_session: Session,
        action_id: uuid.UUID,
        *,
        email_enabled: bool,
        updated_at: datetime,
    ) -> HealthActionReminder | None:
        statement = (
            update(HealthActionReminder)
            .where(HealthActionReminder.action_id == action_id)
            .values(
                email_enabled=email_enabled,
                updated_at=updated_at,
            )
            .returning(HealthActionReminder)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        return database_session.scalars(statement).one_or_none()


class NotificationDeliveryRepository:
    @staticmethod
    def list_due_email_candidates(
        database_session: Session,
    ) -> list[tuple[Account, HealthActionReminder, HealthAction]]:
        statement = (
            select(Account, HealthActionReminder, HealthAction)
            .join(Person, Person.owner_account_id == Account.id)
            .join(HealthAction, HealthAction.person_id == Person.id)
            .join(HealthActionReminder, HealthActionReminder.action_id == HealthAction.id)
            .where(
                Account.status == AccountStatus.ACTIVE,
                HealthAction.status == HealthActionStatus.TODO,
                HealthActionReminder.email_enabled.is_(True),
            )
            .order_by(HealthActionReminder.id)
        )
        return list(database_session.execute(statement))

    @staticmethod
    def create_pending_if_absent(
        database_session: Session,
        *,
        reminder_id: uuid.UUID,
        reminder_local_date: date,
        created_at: datetime,
    ) -> NotificationDelivery | None:
        statement = (
            sqlite_insert(NotificationDelivery)
            .values(
                reminder_id=reminder_id,
                channel=NotificationChannel.EMAIL,
                reminder_local_date=reminder_local_date,
                status=NotificationDeliveryStatus.PENDING,
                attempt_count=0,
                created_at=created_at,
                updated_at=created_at,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    NotificationDelivery.reminder_id,
                    NotificationDelivery.channel,
                    NotificationDelivery.reminder_local_date,
                ]
            )
            .returning(NotificationDelivery)
            .execution_options(populate_existing=True)
        )
        return database_session.scalars(statement).one_or_none()

    @staticmethod
    def list_for_reminder(
        database_session: Session,
        reminder_id: uuid.UUID,
    ) -> list[NotificationDelivery]:
        statement = (
            select(NotificationDelivery)
            .where(NotificationDelivery.reminder_id == reminder_id)
            .order_by(
                NotificationDelivery.reminder_local_date,
                NotificationDelivery.created_at,
                NotificationDelivery.id,
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_by_id(
        database_session: Session,
        delivery_id: uuid.UUID,
    ) -> NotificationDelivery | None:
        return database_session.get(NotificationDelivery, delivery_id)

    @staticmethod
    def get_context(
        database_session: Session,
        delivery_id: uuid.UUID,
    ) -> tuple[NotificationDelivery, Account, HealthActionReminder, HealthAction] | None:
        statement = (
            select(NotificationDelivery, Account, HealthActionReminder, HealthAction)
            .join(
                HealthActionReminder,
                HealthActionReminder.id == NotificationDelivery.reminder_id,
            )
            .join(HealthAction, HealthAction.id == HealthActionReminder.action_id)
            .join(Person, Person.id == HealthAction.person_id)
            .join(Account, Account.id == Person.owner_account_id)
            .where(NotificationDelivery.id == delivery_id)
        )
        row = database_session.execute(statement).one_or_none()
        return row if row is not None else None

    @staticmethod
    def claim_next_pending(
        database_session: Session,
        *,
        claimed_at: datetime,
    ) -> NotificationDelivery | None:
        candidate_id = (
            select(NotificationDelivery.id)
            .where(
                NotificationDelivery.channel == NotificationChannel.EMAIL,
                NotificationDelivery.status == NotificationDeliveryStatus.PENDING,
            )
            .order_by(NotificationDelivery.created_at, NotificationDelivery.id)
            .limit(1)
            .scalar_subquery()
        )
        statement = (
            update(NotificationDelivery)
            .where(
                NotificationDelivery.id == candidate_id,
                NotificationDelivery.channel == NotificationChannel.EMAIL,
                NotificationDelivery.status == NotificationDeliveryStatus.PENDING,
            )
            .values(
                status=NotificationDeliveryStatus.SENDING,
                claimed_at=claimed_at,
                attempt_count=NotificationDelivery.attempt_count + 1,
                updated_at=claimed_at,
            )
            .returning(NotificationDelivery)
            .execution_options(populate_existing=True)
        )
        return database_session.scalars(statement).one_or_none()

    @staticmethod
    def list_stale_sending(
        database_session: Session,
        *,
        before: datetime,
    ) -> list[NotificationDelivery]:
        statement = (
            select(NotificationDelivery)
            .where(
                NotificationDelivery.channel == NotificationChannel.EMAIL,
                NotificationDelivery.status == NotificationDeliveryStatus.SENDING,
                NotificationDelivery.claimed_at.is_not(None),
                NotificationDelivery.claimed_at < before,
            )
            .order_by(NotificationDelivery.claimed_at, NotificationDelivery.id)
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def mark_cancelled(
        database_session: Session,
        delivery: NotificationDelivery,
        *,
        updated_at: datetime,
    ) -> None:
        delivery.status = NotificationDeliveryStatus.CANCELLED
        delivery.updated_at = updated_at

    @staticmethod
    def mark_sent(
        database_session: Session,
        delivery: NotificationDelivery,
        *,
        sent_at: datetime,
    ) -> None:
        delivery.status = NotificationDeliveryStatus.SENT
        delivery.sent_at = sent_at
        delivery.updated_at = sent_at

    @staticmethod
    def mark_failed(
        database_session: Session,
        delivery: NotificationDelivery,
        *,
        failed_at: datetime,
        failure_code: str,
    ) -> None:
        delivery.status = NotificationDeliveryStatus.FAILED
        delivery.failed_at = failed_at
        delivery.failure_code = failure_code
        delivery.updated_at = failed_at

    @staticmethod
    def mark_unknown(
        database_session: Session,
        delivery: NotificationDelivery,
        *,
        updated_at: datetime,
        failure_code: str,
    ) -> None:
        delivery.status = NotificationDeliveryStatus.UNKNOWN
        delivery.failure_code = failure_code
        delivery.updated_at = updated_at


class HealthActionOutcomeRepository:
    @staticmethod
    def create_for_action(
        database_session: Session,
        action_id: uuid.UUID,
        *,
        note: str,
        observed_at: datetime,
    ) -> HealthActionOutcome:
        outcome = HealthActionOutcome(
            action_id=action_id,
            note=note,
            observed_at=observed_at,
        )
        database_session.add(outcome)
        return outcome

    @staticmethod
    def list_for_action(
        database_session: Session,
        action_id: uuid.UUID,
    ) -> list[HealthActionOutcome]:
        statement = (
            select(HealthActionOutcome)
            .where(HealthActionOutcome.action_id == action_id)
            .order_by(
                HealthActionOutcome.observed_at.desc(),
                HealthActionOutcome.created_at.desc(),
                HealthActionOutcome.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_action(
        database_session: Session,
        action_id: uuid.UUID,
        outcome_id: uuid.UUID,
    ) -> HealthActionOutcome | None:
        statement = select(HealthActionOutcome).where(
            HealthActionOutcome.id == outcome_id,
            HealthActionOutcome.action_id == action_id,
        )
        return database_session.scalar(statement)

    @staticmethod
    def list_since_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        since: datetime,
    ) -> list[HealthActionOutcome]:
        statement = (
            select(HealthActionOutcome)
            .join(HealthAction, HealthAction.id == HealthActionOutcome.action_id)
            .options(selectinload(HealthActionOutcome.action))
            .where(
                HealthAction.person_id == person_id,
                HealthActionOutcome.observed_at >= since,
            )
            .order_by(
                HealthActionOutcome.observed_at.desc(),
                HealthActionOutcome.created_at.desc(),
                HealthActionOutcome.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def count_for_person(database_session: Session, person_id: uuid.UUID) -> int:
        statement = (
            select(func.count())
            .select_from(HealthActionOutcome)
            .join(HealthAction, HealthAction.id == HealthActionOutcome.action_id)
            .where(HealthAction.person_id == person_id)
        )
        return database_session.scalar(statement) or 0


class HealthReportRepository:
    @staticmethod
    def find_by_sha256(
        database_session: Session,
        person_id: uuid.UUID,
        canonical_sha256: str,
    ) -> HealthReportModel | None:
        """Match voided reports too, so importing one again cannot bring it back.

        After a re-review the same results can be stored twice. The active report wins.
        """
        statement = (
            records_including_voided(HealthReportModel)
            .where(
                HealthReportModel.person_id == person_id,
                HealthReportModel.canonical_sha256 == canonical_sha256,
            )
            .order_by(
                HealthReportModel.voided_at.is_not(None),
                HealthReportModel.created_at.desc(),
                HealthReportModel.id.desc(),
            )
            .limit(1)
        )
        return database_session.scalar(statement)

    @staticmethod
    def find_active_by_sha256(
        database_session: Session,
        person_id: uuid.UUID,
        canonical_sha256: str,
    ) -> HealthReportModel | None:
        return database_session.scalar(
            active_records(HealthReportModel).where(
                HealthReportModel.person_id == person_id,
                HealthReportModel.canonical_sha256 == canonical_sha256,
            )
        )

    @staticmethod
    def has_other_active_from_same_file(
        database_session: Session,
        person_id: uuid.UUID,
        report_id: uuid.UUID,
    ) -> bool:
        """Whether a file behind this report also stands behind another active report."""
        files = select(ReportIntakeModel.file_sha256).where(
            ReportIntakeModel.person_id == person_id,
            ReportIntakeModel.report_id == report_id,
        )
        others = select(ReportIntakeModel.report_id).where(
            ReportIntakeModel.person_id == person_id,
            ReportIntakeModel.file_sha256.in_(files),
            ReportIntakeModel.report_id != report_id,
        )
        statement = (
            active_records(HealthReportModel)
            .where(HealthReportModel.person_id == person_id, HealthReportModel.id.in_(others))
            .with_only_columns(HealthReportModel.id)
            .limit(1)
        )
        return database_session.scalar(statement) is not None

    @staticmethod
    def has_active_from_other_review(
        database_session: Session,
        intake: ReportIntakeModel,
    ) -> bool:
        """Whether another review of this intake's file already has an active report."""
        others = select(ReportIntakeModel.report_id).where(
            ReportIntakeModel.person_id == intake.person_id,
            ReportIntakeModel.file_sha256 == intake.file_sha256,
            ReportIntakeModel.id != intake.id,
            ReportIntakeModel.report_id.is_not(None),
        )
        statement = (
            active_records(HealthReportModel)
            .where(HealthReportModel.id.in_(others))
            .with_only_columns(HealthReportModel.id)
            .limit(1)
        )
        return database_session.scalar(statement) is not None

    @staticmethod
    def create_report(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        schema_version: str,
        source_name: str,
        reported_at: datetime,
        canonical_sha256: str,
        observations: list[dict[str, Any]],
    ) -> HealthReportModel:
        report = HealthReportModel(
            person_id=person_id,
            schema_version=schema_version,
            source_name=source_name,
            reported_at=reported_at,
            canonical_sha256=canonical_sha256,
            status="pending",
        )
        database_session.add(report)
        database_session.flush()

        for obs_data in observations:
            obs = HealthReportObservationModel(
                report_id=report.id,
                person_id=person_id,
                code=obs_data["code"],
                display_name=obs_data["display_name"],
                value_numeric=obs_data.get("value_numeric"),
                value_text=obs_data.get("value_text"),
                unit=obs_data.get("unit"),
                reference_range=obs_data.get("reference_range"),
                observed_at=obs_data["observed_at"],
            )
            database_session.add(obs)

        return report

    @staticmethod
    def list_for_person(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> list[HealthReportModel]:
        statement = (
            active_records(HealthReportModel)
            .where(HealthReportModel.person_id == person_id)
            .order_by(
                HealthReportModel.reported_at.desc(),
                HealthReportModel.created_at.desc(),
                HealthReportModel.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        report_id: uuid.UUID,
    ) -> HealthReportModel | None:
        statement = active_records(HealthReportModel).where(
            HealthReportModel.id == report_id,
            HealthReportModel.person_id == person_id,
        )
        return database_session.scalar(statement)

    @staticmethod
    def confirm_report(
        database_session: Session,
        report: HealthReportModel,
        confirmed_at: datetime,
    ) -> HealthReportModel:
        if report.status != "confirmed":
            report.status = "confirmed"
            report.confirmed_at = confirmed_at
            database_session.add(report)
        return report

    @staticmethod
    def list_confirmed_observations_since_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        since: datetime,
    ) -> list[HealthReportObservationModel]:
        statement = (
            active_report_observations()
            .where(
                HealthReportModel.person_id == person_id,
                HealthReportModel.status == "confirmed",
                HealthReportObservationModel.observed_at >= since,
            )
            .order_by(
                HealthReportObservationModel.observed_at.desc(),
                HealthReportObservationModel.created_at.desc(),
                HealthReportObservationModel.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def list_confirmed_observations_for_person(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> list[HealthReportObservationModel]:
        statement = (
            active_report_observations()
            .where(
                HealthReportModel.person_id == person_id,
                HealthReportModel.status == "confirmed",
                HealthReportObservationModel.person_id == person_id,
            )
            .options(joinedload(HealthReportObservationModel.report))
            .order_by(
                HealthReportObservationModel.observed_at.desc(),
                HealthReportObservationModel.created_at.desc(),
                HealthReportObservationModel.id.desc(),
            )
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def count_for_person(database_session: Session, person_id: uuid.UUID) -> int:
        statement = (
            active_records(HealthReportModel)
            .where(HealthReportModel.person_id == person_id)
            .with_only_columns(func.count())
        )
        return database_session.scalar(statement) or 0


class ReportIntakeRepository:
    @staticmethod
    def list_for_file(
        database_session: Session,
        person_id: uuid.UUID,
        file_sha256: str,
    ) -> list[ReportIntakeModel]:
        """Every review of one file. Voided ones have at most one re-review each."""
        statement = (
            select(ReportIntakeModel)
            .where(
                ReportIntakeModel.person_id == person_id,
                ReportIntakeModel.file_sha256 == file_sha256,
            )
            .options(
                selectinload(ReportIntakeModel.observations),
                joinedload(ReportIntakeModel.report),
                selectinload(ReportIntakeModel.next_intake),
            )
            .order_by(ReportIntakeModel.created_at, ReportIntakeModel.id)
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def create_intake(
        database_session: Session,
        person_id: uuid.UUID,
        *,
        source_filename: str,
        source_name: str,
        file_sha256: str,
        media_type: str,
        extraction_method: str,
        parser_version: str,
        page_count: int | None,
        extracted_character_count: int | None,
        status: str,
        pending_review: bool,
        reported_at: datetime | None,
        error_message: str | None,
        created_at: datetime,
        observations: list[dict[str, Any]],
        previous_intake_id: uuid.UUID | None = None,
    ) -> ReportIntakeModel:
        intake = ReportIntakeModel(
            person_id=person_id,
            source_filename=source_filename,
            source_name=source_name,
            file_sha256=file_sha256,
            media_type=media_type,
            extraction_method=extraction_method,
            parser_version=parser_version,
            page_count=page_count,
            extracted_character_count=extracted_character_count,
            status=status,
            pending_review=pending_review,
            reported_at=reported_at,
            error_message=error_message,
            created_at=created_at,
            updated_at=created_at,
            previous_intake_id=previous_intake_id,
        )
        database_session.add(intake)
        database_session.flush()
        ReportIntakeRepository._add_observations(
            database_session, intake.id, observations=observations, created_at=created_at
        )
        return intake

    @staticmethod
    def _add_observations(
        database_session: Session,
        intake_id: uuid.UUID,
        *,
        observations: list[dict[str, Any]],
        created_at: datetime,
    ) -> None:
        for ordinal, observation_data in enumerate(observations):
            database_session.add(
                ReportIntakeObservationModel(
                    intake_id=intake_id,
                    ordinal=ordinal,
                    code=observation_data["code"],
                    display_name=observation_data["display_name"],
                    value_numeric=observation_data.get("value_numeric"),
                    value_text=observation_data.get("value_text"),
                    unit=observation_data.get("unit"),
                    reference_range=observation_data.get("reference_range"),
                    observed_at=observation_data.get("observed_at"),
                    parser_provenance=observation_data["parser_provenance"],
                    parser_confidence=observation_data.get("parser_confidence"),
                    created_at=created_at,
                    updated_at=created_at,
                )
            )
        database_session.flush()

    @staticmethod
    def replace_failed_extraction(
        database_session: Session,
        intake: ReportIntakeModel,
        *,
        expected_updated_at: datetime,
        updated_at: datetime,
        values: dict[str, Any],
        observations: list[dict[str, Any]],
    ) -> bool:
        # Compare-and-swap after extraction: never hold a DB write lock during OCR,
        # and never let a stale retry overwrite another retry or a human review.
        matched = database_session.scalar(
            update(ReportIntakeModel)
            .where(
                ReportIntakeModel.id == intake.id,
                ReportIntakeModel.person_id == intake.person_id,
                ReportIntakeModel.file_sha256 == intake.file_sha256,
                ReportIntakeModel.status == "failed",
                ReportIntakeModel.updated_at == expected_updated_at,
                ReportIntakeModel.report_id.is_(None),
            )
            .values(**values, updated_at=updated_at)
            .returning(ReportIntakeModel.id)
            .execution_options(synchronize_session=False)
        )
        if matched is None:
            return False
        database_session.execute(
            delete(ReportIntakeObservationModel).where(
                ReportIntakeObservationModel.intake_id == intake.id
            )
        )
        ReportIntakeRepository._add_observations(
            database_session, intake.id, observations=observations, created_at=updated_at
        )
        return True

    @staticmethod
    def list_for_person(
        database_session: Session,
        person_id: uuid.UUID,
    ) -> list[ReportIntakeModel]:
        statement = (
            select(ReportIntakeModel)
            .where(ReportIntakeModel.person_id == person_id)
            .options(
                selectinload(ReportIntakeModel.observations),
                joinedload(ReportIntakeModel.report),
                selectinload(ReportIntakeModel.next_intake),
            )
            .order_by(ReportIntakeModel.created_at.desc(), ReportIntakeModel.id.desc())
        )
        return list(database_session.scalars(statement))

    @staticmethod
    def get_for_person(
        database_session: Session,
        person_id: uuid.UUID,
        intake_id: uuid.UUID,
    ) -> ReportIntakeModel | None:
        statement = (
            select(ReportIntakeModel)
            .where(
                ReportIntakeModel.id == intake_id,
                ReportIntakeModel.person_id == person_id,
            )
            .options(selectinload(ReportIntakeModel.observations))
        )
        return database_session.scalar(statement)

    @staticmethod
    def update_pending(
        database_session: Session,
        intake: ReportIntakeModel,
        *,
        source_name: str | None,
        reported_at: datetime | None,
        observations: list[dict[str, Any]] | None,
        updated_at: datetime,
    ) -> ReportIntakeModel:
        if intake.status != "pending_review":
            raise ValueError("Only pending report intakes can be edited.")
        if source_name is not None:
            intake.source_name = source_name
        if reported_at is not None:
            intake.reported_at = reported_at
        if observations is not None:
            existing = {observation.id: observation for observation in intake.observations}
            incoming_ids = {
                observation_data["id"]
                for observation_data in observations
                if observation_data.get("id") is not None
            }
            if not incoming_ids.issubset(existing):
                raise ValueError("An intake observation does not belong to this intake.")
            for observation in list(intake.observations):
                if observation.id not in incoming_ids:
                    database_session.delete(observation)
            database_session.flush()

            ordered_observations: list[ReportIntakeObservationModel] = []
            for ordinal, observation_data in enumerate(observations):
                observation_id = observation_data.get("id")
                observation = (
                    existing[observation_id]
                    if observation_id is not None
                    else ReportIntakeObservationModel(
                        intake_id=intake.id,
                        ordinal=-(ordinal + 1),
                        parser_provenance="human_added",
                        parser_confidence=None,
                        created_at=updated_at,
                        updated_at=updated_at,
                    )
                )
                observation.ordinal = -(ordinal + 1)
                observation.code = observation_data["code"]
                observation.display_name = observation_data["display_name"]
                observation.value_numeric = observation_data.get("value_numeric")
                observation.value_text = observation_data.get("value_text")
                observation.unit = observation_data.get("unit")
                observation.reference_range = observation_data.get("reference_range")
                observation.observed_at = observation_data.get("observed_at")
                observation.updated_at = updated_at
                if observation_id is None:
                    intake.observations.append(observation)
                ordered_observations.append(observation)

            database_session.flush()
            for ordinal, observation in enumerate(ordered_observations):
                observation.ordinal = ordinal

        intake.updated_at = updated_at
        database_session.flush()
        database_session.expire(intake, ["observations"])
        return intake

    @staticmethod
    def mark_confirmed(
        database_session: Session,
        intake: ReportIntakeModel,
        *,
        report: HealthReportModel,
        confirmed_at: datetime,
    ) -> bool:
        """Confirm the intake unless another request confirmed or abandoned it first."""
        matched = database_session.scalar(
            update(ReportIntakeModel)
            .where(
                ReportIntakeModel.id == intake.id,
                ReportIntakeModel.person_id == intake.person_id,
                ReportIntakeModel.status == "pending_review",
            )
            .values(
                status="confirmed",
                pending_review=False,
                report_id=report.id,
                confirmed_at=confirmed_at,
                updated_at=confirmed_at,
            )
            .returning(ReportIntakeModel.id)
            .execution_options(synchronize_session=False)
        )
        return matched is not None

    @staticmethod
    def delete_pending_re_review(
        database_session: Session,
        intake: ReportIntakeModel,
    ) -> bool:
        """Delete an unconfirmed re-review with its candidates. Nothing else can match."""
        matched = database_session.scalar(
            delete(ReportIntakeModel)
            .where(
                ReportIntakeModel.id == intake.id,
                ReportIntakeModel.person_id == intake.person_id,
                ReportIntakeModel.status == "pending_review",
                ReportIntakeModel.previous_intake_id.is_not(None),
            )
            .returning(ReportIntakeModel.id)
            .execution_options(synchronize_session=False)
        )
        return matched is not None
