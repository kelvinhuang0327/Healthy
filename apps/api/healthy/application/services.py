from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import IO, Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from healthy.application import external_imports, health_score_inputs, risk_alert_inputs
from healthy.application.analytics import HealthAnalytics, build_health_analytics
from healthy.application.history import HistoryItem, build_history
from healthy.domain import action_recommendations as action_recommendations_domain
from healthy.domain import actions as actions_domain
from healthy.domain import assistant as assistant_domain
from healthy.domain import external_imports as external_imports_domain
from healthy.domain import health_score as health_score_domain
from healthy.domain import insights as insights_domain
from healthy.domain import outcomes as outcomes_domain
from healthy.domain import reminders as reminders_domain
from healthy.domain import report_intakes as report_intakes_domain
from healthy.domain import reports as reports_domain
from healthy.domain.external_imports import ExternalMetricCsvImportSummary
from healthy.domain.identity import AccountStatus, PersonRelationship, normalize_email
from healthy.domain.records import RecordCollection
from healthy.infrastructure.active_records import VoidableRecord
from healthy.infrastructure.config import Settings
from healthy.infrastructure.models import (
    Account,
    HealthAction,
    HealthActionOutcome,
    HealthActionReminder,
    HealthMetric,
    HealthReportModel,
    HealthReportObservationModel,
    Person,
    ReportIntakeModel,
    SessionRecord,
    SymptomLog,
)
from healthy.infrastructure.repositories import (
    HealthActionOutcomeRepository,
    HealthActionReminderRepository,
    HealthActionRepository,
    HealthMetricRepository,
    HealthReportRepository,
    PersonRepository,
    RecordVoidRepository,
    ReportIntakeRepository,
    SymptomLogRepository,
)
from healthy.infrastructure.security import (
    hash_password,
    hash_session_token,
    new_session_credential,
    verify_password,
)


class DuplicateEmailError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class UnchangedPasswordError(Exception):
    pass


class HealthMetricIntegrityError(Exception):
    pass


HealthMetricImportError = external_imports.HealthMetricImportError
HealthMetricImportIntegrityError = external_imports.HealthMetricImportIntegrityError


class SymptomLogIntegrityError(Exception):
    pass


class HealthActionIntegrityError(Exception):
    pass


class ActionRecommendationNotCurrentError(Exception):
    pass


class HealthActionOutcomeIntegrityError(Exception):
    pass


class HealthActionOutcomeInvalidStateError(Exception):
    pass


class HealthActionReminderIntegrityError(Exception):
    pass


class HealthActionReminderInvalidStateError(Exception):
    pass


class HealthActionReminderValidationError(Exception):
    pass


class HealthActionReminderSnoozeError(Exception):
    pass


class NotificationDeliveryCapabilityUnavailableError(Exception):
    pass


class NotificationPreferenceInvalidStateError(Exception):
    pass


class HealthReportIntegrityError(Exception):
    pass


class HealthReportRestoreConflictError(Exception):
    pass


class ReportIntakeIntegrityError(Exception):
    pass


class ReportIntakeInvalidStateError(Exception):
    pass


class ReportIntakeNoObservationsError(Exception):
    pass


class ReportIntakeValidationError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    account: Account
    session: SessionRecord


@dataclass(frozen=True, slots=True)
class IssuedSession:
    account: Account
    session: SessionRecord
    raw_token: str
    default_person: Person | None = None


@dataclass(frozen=True, slots=True)
class AssistantToday:
    generated_at: datetime
    lookback_days: int
    latest_metric: HealthMetric | None
    recent_symptoms: list[SymptomLog]
    actions: list[HealthAction]
    recent_outcomes: list[HealthActionOutcome]
    daily_attention: tuple[assistant_domain.DailyAttentionItem, ...]
    recent_confirmed_observations: list[HealthReportObservationModel] = field(default_factory=list)
    insights: tuple[insights_domain.Insight, ...] = ()


@dataclass(frozen=True, slots=True)
class ActionRecommendationAcceptanceResult:
    action: HealthAction
    created: bool


@dataclass(frozen=True, slots=True)
class DueHealthActionReminder:
    reminder: HealthActionReminder
    action: HealthAction
    local_date: date


def _session_record(account_id: uuid.UUID, max_age_seconds: int) -> tuple[SessionRecord, str]:
    raw_token, token_hash = new_session_credential()
    record = SessionRecord(
        account_id=account_id,
        token_hash=token_hash,
        expires_at=datetime.now(UTC) + timedelta(seconds=max_age_seconds),
    )
    return record, raw_token


def register_account(
    database_session: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    session_max_age_seconds: int,
) -> IssuedSession:
    account = Account(
        normalized_email=normalize_email(email),
        password_hash=hash_password(password),
        status=AccountStatus.ACTIVE,
    )
    try:
        database_session.add(account)
        database_session.flush()
        default_person = Person(
            owner_account_id=account.id,
            display_name=display_name.strip(),
            relationship=PersonRelationship.SELF,
            is_default=True,
        )
        session_record, raw_token = _session_record(
            account.id,
            session_max_age_seconds,
        )
        database_session.add_all([default_person, session_record])
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise DuplicateEmailError from error
    except Exception:
        database_session.rollback()
        raise
    return IssuedSession(
        account=account,
        session=session_record,
        raw_token=raw_token,
        default_person=default_person,
    )


def login(
    database_session: Session,
    *,
    email: str,
    password: str,
    session_max_age_seconds: int,
) -> IssuedSession:
    statement = select(Account).where(
        Account.normalized_email == normalize_email(email),
        Account.status == AccountStatus.ACTIVE,
    )
    account = database_session.scalar(statement)
    valid_password = verify_password(password, account.password_hash if account else None)
    if account is None or not valid_password:
        raise InvalidCredentialsError
    try:
        # Serialize credential checking and session issuance with password changes.
        # A login that verified an older hash must not issue a surviving session.
        matched = database_session.scalar(
            update(Account)
            .where(
                Account.id == account.id,
                Account.status == AccountStatus.ACTIVE,
                Account.password_hash == account.password_hash,
            )
            .values(password_hash=account.password_hash, updated_at=Account.updated_at)
            .returning(Account.id)
            .execution_options(synchronize_session=False)
        )
        if matched is None:
            raise InvalidCredentialsError
        session_record, raw_token = _session_record(account.id, session_max_age_seconds)
        database_session.add(session_record)
        database_session.commit()
    except Exception:
        database_session.rollback()
        raise
    return IssuedSession(account=account, session=session_record, raw_token=raw_token)


def resolve_session(
    database_session: Session,
    *,
    raw_token: str,
) -> AuthenticatedSession | None:
    statement = (
        select(SessionRecord, Account)
        .join(Account, Account.id == SessionRecord.account_id)
        .where(
            SessionRecord.token_hash == hash_session_token(raw_token),
            SessionRecord.revoked_at.is_(None),
            SessionRecord.expires_at > datetime.now(UTC),
            Account.status == AccountStatus.ACTIVE,
        )
    )
    row = database_session.execute(statement).one_or_none()
    if row is None:
        return None
    session_record, account = row
    return AuthenticatedSession(account=account, session=session_record)


def revoke_session(database_session: Session, authenticated: AuthenticatedSession) -> None:
    authenticated.session.revoked_at = datetime.now(UTC)
    database_session.commit()


def change_password(
    database_session: Session,
    authenticated: AuthenticatedSession,
    *,
    current_password: str,
    new_password: str,
) -> None:
    expected_hash = authenticated.account.password_hash
    if not verify_password(current_password, expected_hash):
        raise InvalidCredentialsError
    if current_password == new_password:
        raise UnchangedPasswordError
    replacement_hash = hash_password(new_password)
    try:
        changed = database_session.scalar(
            update(Account)
            .where(
                Account.id == authenticated.account.id,
                Account.status == AccountStatus.ACTIVE,
                Account.password_hash == expected_hash,
            )
            .values(password_hash=replacement_hash)
            .returning(Account.id)
            .execution_options(synchronize_session=False)
        )
        if changed is None:
            raise InvalidCredentialsError
        database_session.execute(
            update(SessionRecord)
            .where(
                SessionRecord.account_id == authenticated.account.id,
                SessionRecord.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        database_session.commit()
    except Exception:
        database_session.rollback()
        raise


def list_persons(database_session: Session, owner_account_id: uuid.UUID) -> list[Person]:
    return PersonRepository.list_for_owner(database_session, owner_account_id)


def get_person(
    database_session: Session,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> Person | None:
    return PersonRepository.get_for_owner(database_session, owner_account_id, person_id)


def create_person(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    display_name: str,
    relationship: str,
) -> Person:
    person = PersonRepository.create_non_default(
        database_session,
        owner_account_id,
        display_name.strip(),
        relationship,
    )
    database_session.commit()
    return person


def update_person_height(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    height_cm: Decimal | None,
) -> Person | None:
    person = PersonRepository.update_height_for_owner(
        database_session,
        owner_account_id,
        person_id,
        height_cm,
    )
    if person is None:
        return None
    database_session.commit()
    return person


def set_record_voided(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    collection: RecordCollection,
    record_id: uuid.UUID,
    voided_at: datetime | None,
) -> VoidableRecord | None:
    """Void a record at ``voided_at``, or restore it when that is None."""
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    record = RecordVoidRepository.set_voided_at(
        database_session,
        person.id,
        collection,
        record_id,
        voided_at,
    )
    if record is None:
        return None
    if voided_at is None and collection is RecordCollection.REPORTS:
        _require_only_active_report(database_session, person.id, record.id)
    database_session.commit()
    return record


def _require_only_active_report(
    database_session: Session, person_id: uuid.UUID, report_id: uuid.UUID
) -> None:
    """Refuse a restore that would count one file, or the same results, twice."""
    try:
        # Writing first takes the database lock, so a re-review confirmed meanwhile is seen.
        database_session.flush()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthReportRestoreConflictError from error
    if HealthReportRepository.has_other_active_from_same_file(
        database_session, person_id, report_id
    ):
        database_session.rollback()
        raise HealthReportRestoreConflictError


def list_voided_records(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> dict[RecordCollection, list[VoidableRecord]] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return {
        collection: RecordVoidRepository.list_voided_for_person(
            database_session, person.id, collection
        )
        for collection in RecordCollection
    }


def create_health_metric(
    database_session: Session,
    *,
    person_id: uuid.UUID,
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
    metric = HealthMetricRepository.create_for_person(
        database_session,
        person_id,
        recorded_at=recorded_at,
        systolic_bp_mm_hg=systolic_bp_mm_hg,
        diastolic_bp_mm_hg=diastolic_bp_mm_hg,
        heart_rate_bpm=heart_rate_bpm,
        steps=steps,
        weight_kg=weight_kg,
        blood_glucose_mg_dl=blood_glucose_mg_dl,
        sleep_hours=sleep_hours,
        note=note,
    )
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthMetricIntegrityError from error
    return metric


def update_health_metric(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    metric_id: uuid.UUID,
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
    metric = HealthMetricRepository.update_for_person(
        database_session,
        person_id,
        metric_id,
        recorded_at=recorded_at,
        systolic_bp_mm_hg=systolic_bp_mm_hg,
        diastolic_bp_mm_hg=diastolic_bp_mm_hg,
        heart_rate_bpm=heart_rate_bpm,
        steps=steps,
        weight_kg=weight_kg,
        blood_glucose_mg_dl=blood_glucose_mg_dl,
        sleep_hours=sleep_hours,
        note=note,
    )
    if metric is None:
        return None
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthMetricIntegrityError from error
    return metric


def import_external_health_metrics_csv(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    payload: bytes,
) -> external_imports_domain.ExternalMetricCsvImportSummary:
    return import_external_metrics_csv(
        database_session,
        person_id=person_id,
        csv_payload=payload,
    )


def import_external_metrics_csv(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    csv_payload: bytes,
) -> ExternalMetricCsvImportSummary:
    return external_imports.import_external_metrics_csv(
        database_session,
        person_id=person_id,
        csv_payload=csv_payload,
    )


def import_apple_health(
    database_session: Session,
    *,
    person_id: uuid.UUID,
    file: IO[bytes],
    now: datetime,
    confirmed: bool,
) -> external_imports.AppleHealthImportSummary:
    return external_imports.import_apple_health(
        database_session,
        person_id=person_id,
        file=file,
        now=now,
        confirmed=confirmed,
    )


def list_health_metrics(database_session: Session, person_id: uuid.UUID) -> list[HealthMetric]:
    return HealthMetricRepository.list_for_person(database_session, person_id)


def get_health_metric(
    database_session: Session,
    person_id: uuid.UUID,
    metric_id: uuid.UUID,
) -> HealthMetric | None:
    return HealthMetricRepository.get_for_person(database_session, person_id, metric_id)


def get_health_score(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> health_score_domain.HealthScore | None:
    now = datetime.now(UTC)
    inputs = get_health_score_inputs(
        database_session,
        owner_account_id=owner_account_id,
        person_id=person_id,
        now=now,
    )
    if inputs is None:
        return None
    return health_score_domain.build_health_score(
        metrics=[
            health_score_domain.MetricSnapshot(
                id=metric.id,
                recorded_at=metric.recorded_at,
                systolic_bp_mm_hg=metric.systolic_bp_mm_hg,
                diastolic_bp_mm_hg=metric.diastolic_bp_mm_hg,
                heart_rate_bpm=metric.heart_rate_bpm,
                weight_kg=metric.weight_kg,
                blood_glucose_mg_dl=metric.blood_glucose_mg_dl,
                created_at=metric.created_at,
                steps=metric.steps,
                sleep_hours=metric.sleep_hours,
            )
            for metric in inputs.metrics
        ],
        named_labs={
            key: (
                None
                if value is None
                else health_score_domain.NamedLabSnapshot(
                    value=value.value,
                    evidence_ids=(value.evidence.source_id, value.evidence.report_id),
                    observed_at=value.evidence.observed_at,
                )
            )
            for key, value in inputs.named_labs.values.items()
        },
        risk_alerts=[
            health_score_domain.RiskAlertSnapshot(
                evidence_ids=tuple(
                    evidence_id
                    for evidence_id in (
                        alert.evidence.source_id,
                        alert.evidence.observation_id,
                        alert.evidence.report_id,
                    )
                    if evidence_id is not None
                ),
                observed_at=alert.evidence.observed_at,
            )
            for alert in inputs.risk_alerts.alerts
        ],
        symptom_durations=[
            health_score_domain.SymptomDurationSnapshot(
                id=observation.id,
                occurred_at=observation.occurred_at,
                estimated_duration_days=observation.estimated_duration_days,
            )
            for observation in inputs.symptom_duration.observations
        ],
        height_cm=inputs.height_cm,
        now=now,
        lookback_days=health_score_inputs.LEGACY_LAB_LOOKBACK_DAYS,
    )


def create_symptom_log(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    symptom: str,
    occurred_at: datetime,
    severity: int,
    duration_minutes: int | None,
    note: str | None,
    estimated_start_date: date | None = None,
    estimated_duration_days: int | None = None,
) -> SymptomLog | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    symptom_log = SymptomLogRepository.create_for_person(
        database_session,
        person.id,
        symptom=symptom,
        occurred_at=occurred_at,
        severity=severity,
        duration_minutes=duration_minutes,
        estimated_start_date=estimated_start_date,
        estimated_duration_days=estimated_duration_days,
        note=note,
    )
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise SymptomLogIntegrityError from error
    return symptom_log


def update_symptom_log(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    symptom_id: uuid.UUID,
    symptom: str,
    occurred_at: datetime,
    severity: int,
    duration_minutes: int | None,
    note: str | None,
    estimated_start_date: date | None = None,
    estimated_duration_days: int | None = None,
) -> SymptomLog | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    symptom_log = SymptomLogRepository.update_for_person(
        database_session,
        person.id,
        symptom_id,
        symptom=symptom,
        occurred_at=occurred_at,
        severity=severity,
        duration_minutes=duration_minutes,
        estimated_start_date=estimated_start_date,
        estimated_duration_days=estimated_duration_days,
        note=note,
    )
    if symptom_log is None:
        return None
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise SymptomLogIntegrityError from error
    return symptom_log


def list_symptom_logs(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> list[SymptomLog] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return SymptomLogRepository.list_for_person(database_session, person.id)


def get_symptom_log(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    symptom_id: uuid.UUID,
) -> SymptomLog | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return SymptomLogRepository.get_for_person(database_session, person.id, symptom_id)


def create_health_action(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    title: str,
    description: str | None,
    due_at: datetime | None,
) -> HealthAction | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.create_for_person(
        database_session,
        person.id,
        title=actions_domain.normalize_title(title),
        description=actions_domain.normalize_description(description),
        due_at=due_at,
    )
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionIntegrityError from error
    return action


def accept_action_recommendation(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    recommendation_code: str,
    rule_version: str,
    source_kind: action_recommendations_domain.ActionRecommendationSourceKind,
    source_id: uuid.UUID,
    observation_id: uuid.UUID | None,
    report_id: uuid.UUID | None,
    observed_at: datetime,
) -> ActionRecommendationAcceptanceResult | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None

    recommendation_fingerprint = action_recommendations_domain.recommendation_identity_fingerprint(
        person_id=person.id,
        recommendation_code=recommendation_code,
        rule_version=rule_version,
        source_kind=source_kind,
        source_id=source_id,
        observation_id=observation_id,
        report_id=report_id,
    )
    existing = HealthActionRepository.get_by_recommendation_fingerprint(
        database_session,
        person.id,
        recommendation_fingerprint,
    )
    if existing is not None:
        return ActionRecommendationAcceptanceResult(action=existing, created=False)

    current_recommendations = get_action_recommendations(
        database_session,
        owner_account_id=owner_account_id,
        person_id=person.id,
    )
    if current_recommendations is None:
        return None
    recommendation = next(
        (
            item
            for item in current_recommendations.recommendations
            if _recommendation_matches_acceptance_request(
                item,
                person_id=person.id,
                recommendation_code=recommendation_code,
                rule_version=rule_version,
                source_kind=source_kind,
                source_id=source_id,
                observation_id=observation_id,
                report_id=report_id,
                observed_at=observed_at,
            )
        ),
        None,
    )
    if recommendation is None:
        raise ActionRecommendationNotCurrentError

    action = HealthActionRepository.create_from_recommendation(
        database_session,
        person.id,
        title=actions_domain.normalize_title(f"Review: {recommendation.title}"),
        description=actions_domain.normalize_description(recommendation.suggested_action),
        recommendation_fingerprint=recommendation_fingerprint,
        recommendation_code=recommendation.recommendation_code,
        recommendation_rule_version=recommendation.rule_version,
        source_rule_code=recommendation.source_rule_code,
        source_evidence_kind=recommendation.evidence.source_kind,
        source_evidence_id=recommendation.evidence.source_id,
        source_observation_id=recommendation.evidence.observation_id,
        source_report_id=recommendation.evidence.report_id,
        source_evidence_observed_at=recommendation.evidence.observed_at,
    )
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        existing = HealthActionRepository.get_by_recommendation_fingerprint(
            database_session,
            person.id,
            recommendation_fingerprint,
        )
        if existing is not None:
            return ActionRecommendationAcceptanceResult(action=existing, created=False)
        raise HealthActionIntegrityError from error
    return ActionRecommendationAcceptanceResult(action=action, created=True)


def _recommendation_matches_acceptance_request(
    recommendation: action_recommendations_domain.ActionRecommendation,
    *,
    person_id: uuid.UUID,
    recommendation_code: str,
    rule_version: str,
    source_kind: action_recommendations_domain.ActionRecommendationSourceKind,
    source_id: uuid.UUID,
    observation_id: uuid.UUID | None,
    report_id: uuid.UUID | None,
    observed_at: datetime,
) -> bool:
    evidence = recommendation.evidence
    return (
        recommendation.recommendation_code == recommendation_code
        and recommendation.rule_version == rule_version
        and evidence.person_id == person_id
        and evidence.source_kind == source_kind
        and evidence.source_id == source_id
        and evidence.observation_id == observation_id
        and evidence.report_id == report_id
        and _as_utc(evidence.observed_at) == _as_utc(observed_at)
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def list_health_actions(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> list[HealthAction] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return HealthActionRepository.list_for_person(database_session, person.id)


def get_health_action(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
) -> HealthAction | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return HealthActionRepository.get_for_person(database_session, person.id, action_id)


def get_health_action_reminder(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
) -> HealthActionReminder | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    return HealthActionReminderRepository.get_for_action(database_session, action.id)


def set_health_action_email_notification(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    enabled: bool,
    email_capability_available: bool,
    now: datetime | None = None,
) -> HealthActionReminder | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    reminder = HealthActionReminderRepository.get_for_action(database_session, action.id)
    if reminder is None:
        return None
    if enabled:
        if action.status != actions_domain.HealthActionStatus.TODO:
            raise NotificationPreferenceInvalidStateError
        if not email_capability_available:
            raise NotificationDeliveryCapabilityUnavailableError
    if reminder.email_enabled == enabled:
        return reminder
    updated_at = reminders_domain.normalize_instant(now or datetime.now(UTC))
    updated = HealthActionReminderRepository.set_email_enabled(
        database_session,
        action.id,
        email_enabled=enabled,
        updated_at=updated_at,
    )
    database_session.commit()
    return updated


def notification_capability(settings: Settings) -> bool:
    return settings.email_delivery_available


def upsert_health_action_reminder(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    timezone_name: str,
    local_time: time,
    now: datetime | None = None,
) -> HealthActionReminder | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    if action.status != actions_domain.HealthActionStatus.TODO:
        raise HealthActionReminderInvalidStateError
    try:
        normalized_timezone = reminders_domain.validate_timezone(timezone_name)
        normalized_local_time = reminders_domain.normalize_local_time(local_time)
    except ValueError as error:
        raise HealthActionReminderValidationError from error
    updated_at = reminders_domain.normalize_instant(now or datetime.now(UTC))
    try:
        reminder = HealthActionReminderRepository.upsert_for_action(
            database_session,
            action.id,
            timezone_name=normalized_timezone,
            local_time=normalized_local_time,
            updated_at=updated_at,
        )
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionReminderIntegrityError from error
    return reminder


def delete_health_action_reminder(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
) -> bool | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    deleted = HealthActionReminderRepository.delete_for_action(database_session, action.id)
    database_session.commit()
    return deleted


def list_due_health_action_reminders(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    now: datetime,
) -> list[DueHealthActionReminder] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    due_reminders: list[DueHealthActionReminder] = []
    for reminder, action in HealthActionReminderRepository.list_for_person(
        database_session,
        person.id,
    ):
        due_state = reminders_domain.evaluate_due(
            action_status=action.status,
            timezone_name=reminder.timezone_name,
            local_time=reminder.local_time,
            now=now,
            snoozed_until=reminder.snoozed_until,
            last_acknowledged_local_date=reminder.last_acknowledged_local_date,
        )
        if due_state.is_due:
            due_reminders.append(
                DueHealthActionReminder(
                    reminder=reminder,
                    action=action,
                    local_date=due_state.local_date,
                )
            )
    return due_reminders


def acknowledge_health_action_reminder(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    now: datetime | None = None,
) -> HealthActionReminder | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    reminder = HealthActionReminderRepository.get_for_action(database_session, action.id)
    if reminder is None:
        return None
    acknowledged_at = reminders_domain.normalize_instant(now or datetime.now(UTC))
    local_date = reminders_domain.local_date_for(acknowledged_at, reminder.timezone_name)
    try:
        acknowledged = HealthActionReminderRepository.acknowledge_for_action(
            database_session,
            action.id,
            local_date=local_date,
            updated_at=acknowledged_at,
        )
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionReminderIntegrityError from error
    return acknowledged


def snooze_health_action_reminder(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    until: datetime,
    now: datetime | None = None,
) -> HealthActionReminder | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    if HealthActionReminderRepository.get_for_action(database_session, action.id) is None:
        return None
    snoozed_at = reminders_domain.normalize_instant(now or datetime.now(UTC))
    normalized_until = reminders_domain.normalize_instant(until)
    if normalized_until <= snoozed_at:
        raise HealthActionReminderSnoozeError
    try:
        reminder = HealthActionReminderRepository.set_snoozed_until(
            database_session,
            action.id,
            snoozed_until=normalized_until,
            updated_at=snoozed_at,
        )
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionReminderIntegrityError from error
    return reminder


def complete_health_action(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
) -> HealthAction | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    try:
        action = HealthActionRepository.complete_for_person(
            database_session,
            person.id,
            action_id,
            datetime.now(UTC),
        )
        if action is not None and action.status == actions_domain.HealthActionStatus.DONE:
            database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionIntegrityError from error
    return action


def create_health_action_outcome(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    note: str,
    observed_at: datetime,
) -> HealthActionOutcome | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    if action.status != actions_domain.HealthActionStatus.DONE:
        raise HealthActionOutcomeInvalidStateError
    outcome = HealthActionOutcomeRepository.create_for_action(
        database_session,
        action.id,
        note=outcomes_domain.normalize_note(note),
        observed_at=observed_at,
    )
    try:
        database_session.commit()
    except IntegrityError as error:
        database_session.rollback()
        raise HealthActionOutcomeIntegrityError from error
    return outcome


def list_health_action_outcomes(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
) -> list[HealthActionOutcome] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    return HealthActionOutcomeRepository.list_for_action(database_session, action.id)


def get_health_action_outcome(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    outcome_id: uuid.UUID,
) -> HealthActionOutcome | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    action = HealthActionRepository.get_for_person(database_session, person.id, action_id)
    if action is None:
        return None
    return HealthActionOutcomeRepository.get_for_action(
        database_session,
        action.id,
        outcome_id,
    )


def get_assistant_today(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    now: datetime,
    lookback: timedelta = assistant_domain.DEFAULT_LOOKBACK,
) -> AssistantToday | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    since = now - lookback

    latest_metric = HealthMetricRepository.get_latest_for_person(database_session, person.id)
    recent_symptoms = SymptomLogRepository.list_since_for_person(database_session, person.id, since)
    actions = HealthActionRepository.list_open_or_recently_completed_for_person(
        database_session,
        person.id,
        since,
    )
    recent_outcomes = HealthActionOutcomeRepository.list_since_for_person(
        database_session,
        person.id,
        since,
    )
    recent_confirmed_obs = HealthReportRepository.list_confirmed_observations_since_for_person(
        database_session,
        person.id,
        since,
    )
    all_metrics = HealthMetricRepository.list_for_person(database_session, person.id)
    all_symptoms = SymptomLogRepository.list_for_person(database_session, person.id)
    all_confirmed_obs = HealthReportRepository.list_confirmed_observations_for_person(
        database_session,
        person.id,
    )
    open_actions = [
        action for action in actions if action.status == actions_domain.HealthActionStatus.TODO
    ]
    metric_is_recent = latest_metric is not None and latest_metric.recorded_at >= since

    daily_attention = assistant_domain.evaluate_daily_attention(
        now=now,
        lookback=lookback,
        all_time_metric_count=HealthMetricRepository.count_for_person(database_session, person.id),
        all_time_symptom_count=SymptomLogRepository.count_for_person(database_session, person.id),
        all_time_action_count=HealthActionRepository.count_for_person(database_session, person.id),
        all_time_outcome_count=HealthActionOutcomeRepository.count_for_person(
            database_session,
            person.id,
        ),
        all_time_report_count=HealthReportRepository.count_for_person(database_session, person.id),
        recent_metrics=(
            [
                assistant_domain.MetricSnapshot(
                    id=latest_metric.id, recorded_at=latest_metric.recorded_at
                )
            ]
            if metric_is_recent and latest_metric is not None
            else []
        ),
        recent_symptoms=[
            assistant_domain.SymptomSnapshot(
                id=symptom.id,
                symptom=symptom.symptom,
                occurred_at=symptom.occurred_at,
            )
            for symptom in recent_symptoms
        ],
        open_actions=[
            assistant_domain.ActionSnapshot(
                id=action.id,
                title=action.title,
                status=actions_domain.HealthActionStatus(action.status),
                due_at=action.due_at,
                completed_at=action.completed_at,
                source_rule_code=action.source_rule_code,
            )
            for action in open_actions
        ],
        recent_outcomes=[
            assistant_domain.OutcomeSnapshot(
                id=outcome.id,
                action_id=outcome.action_id,
                observed_at=outcome.observed_at,
            )
            for outcome in recent_outcomes
        ],
        recent_confirmed_observations=[
            assistant_domain.ReportObservationSnapshot(
                id=obs.id,
                report_id=obs.report_id,
                code=obs.code,
                display_name=obs.display_name,
                observed_at=obs.observed_at,
            )
            for obs in recent_confirmed_obs
        ],
    )
    insights = insights_domain.build_insights(
        metrics=[
            insights_domain.MetricSnapshot(
                id=metric.id,
                recorded_at=metric.recorded_at,
                systolic_bp_mm_hg=metric.systolic_bp_mm_hg,
                diastolic_bp_mm_hg=metric.diastolic_bp_mm_hg,
                heart_rate_bpm=metric.heart_rate_bpm,
                weight_kg=metric.weight_kg,
                blood_glucose_mg_dl=metric.blood_glucose_mg_dl,
            )
            for metric in all_metrics
        ],
        symptoms=[
            insights_domain.SymptomSnapshot(
                id=symptom.id,
                symptom=symptom.symptom,
                occurred_at=symptom.occurred_at,
            )
            for symptom in all_symptoms
        ],
        confirmed_report_observations=[
            insights_domain.ReportObservationSnapshot(
                id=observation.id,
                report_id=observation.report_id,
                report_source_name=observation.report.source_name,
                code=observation.code,
                display_name=observation.display_name,
                value_numeric=observation.value_numeric,
                value_text=observation.value_text,
                unit=observation.unit,
                observed_at=observation.observed_at,
                created_at=observation.created_at,
            )
            for observation in all_confirmed_obs
        ],
    )

    return AssistantToday(
        generated_at=now,
        lookback_days=lookback.days,
        latest_metric=latest_metric,
        recent_symptoms=recent_symptoms,
        actions=actions,
        recent_outcomes=recent_outcomes,
        daily_attention=daily_attention,
        recent_confirmed_observations=recent_confirmed_obs,
        insights=insights,
    )


def get_health_history(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> list[HistoryItem] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return build_history(
        HealthMetricRepository.list_for_person(database_session, person.id),
        SymptomLogRepository.list_for_person(database_session, person.id),
        HealthReportRepository.list_confirmed_observations_for_person(
            database_session,
            person.id,
        ),
        HealthActionOutcomeRepository.list_since_for_person(
            database_session,
            person.id,
            datetime.min.replace(tzinfo=UTC),
        ),
    )


def get_health_analytics(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    now: datetime,
    period_days: int = 90,
) -> HealthAnalytics | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    since = now - timedelta(days=period_days)
    metrics = [
        metric
        for metric in HealthMetricRepository.list_for_person(database_session, person.id)
        if metric.recorded_at >= since
    ]
    observations = [
        observation
        for observation in HealthReportRepository.list_confirmed_observations_for_person(
            database_session,
            person.id,
        )
        if observation.observed_at >= since
    ]
    return build_health_analytics(metrics, observations, period_days=period_days)


def get_health_score_inputs(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    now: datetime,
    lookback_days: int = health_score_inputs.LEGACY_LAB_LOOKBACK_DAYS,
) -> health_score_inputs.HealthScoreInputs | None:
    """Read the current person's reusable score inputs without writing state."""
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    metrics = HealthMetricRepository.list_for_person(database_session, person.id)
    symptoms = SymptomLogRepository.list_for_person(database_session, person.id)
    observations = HealthReportRepository.list_confirmed_observations_for_person(
        database_session,
        person.id,
    )
    return health_score_inputs.build_health_score_inputs(
        observations,
        person_id=person.id,
        now=now,
        lookback_days=lookback_days,
        metrics=metrics,
        symptoms=symptoms,
        height_cm=person.height_cm,
    )


def get_risk_alerts(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> risk_alert_inputs.RiskAlertsInput | None:
    """Build the current person's deterministic risk-alert read model."""
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    metrics = HealthMetricRepository.list_for_person(database_session, person.id)
    observations = HealthReportRepository.list_confirmed_observations_for_person(
        database_session,
        person.id,
    )
    return risk_alert_inputs.build_risk_alerts_input(
        metrics,
        observations,
        person_id=person.id,
        height_cm=person.height_cm,
    )


def get_action_recommendations(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> action_recommendations_domain.ActionRecommendations | None:
    """Build the current person's deterministic action recommendations."""
    risk_alerts = get_risk_alerts(
        database_session,
        owner_account_id=owner_account_id,
        person_id=person_id,
    )
    if risk_alerts is None:
        return None
    return action_recommendations_domain.build_action_recommendations(
        risk_alerts.alerts,
    )


def import_health_report(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    raw_data: Any,
) -> tuple[HealthReportModel, bool] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None

    try:
        report, is_duplicate = _add_health_report(database_session, person.id, raw_data)
        if not is_duplicate:
            database_session.commit()
        return report, is_duplicate
    except IntegrityError as exc:
        database_session.rollback()
        raise HealthReportIntegrityError(
            "Failed to store health report due to database integrity constraints."
        ) from exc


def _add_health_report(
    database_session: Session,
    person_id: uuid.UUID,
    raw_data: Any,
    *,
    match_voided: bool = True,
) -> tuple[HealthReportModel, bool]:
    """Add a report without committing, or return the stored one with the same results.

    A re-review ignores voided reports, because its owner asked for a new active one.
    """
    canonical_dict, sha256_hash = reports_domain.canonicalize_and_validate_report_json(raw_data)
    find = (
        HealthReportRepository.find_by_sha256
        if match_voided
        else HealthReportRepository.find_active_by_sha256
    )
    existing = find(database_session, person_id, sha256_hash)
    if existing is not None:
        return existing, True

    obs_data_list = []
    for obs in canonical_dict["observations"]:
        obs_data_list.append(
            {
                "code": obs["code"],
                "display_name": obs["display_name"],
                "value_numeric": obs.get("value_numeric"),
                "value_text": obs.get("value_text"),
                "unit": obs.get("unit"),
                "reference_range": obs.get("reference_range"),
                "observed_at": datetime.fromisoformat(obs["observed_at"]),
            }
        )
    report = HealthReportRepository.create_report(
        database_session,
        person_id,
        schema_version=canonical_dict["schema_version"],
        source_name=canonical_dict["source_name"],
        reported_at=datetime.fromisoformat(canonical_dict["reported_at"]),
        canonical_sha256=sha256_hash,
        observations=obs_data_list,
    )
    return report, False


def list_health_reports(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> list[HealthReportModel] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return HealthReportRepository.list_for_person(database_session, person.id)


def get_health_report(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    report_id: uuid.UUID,
) -> HealthReportModel | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return HealthReportRepository.get_for_person(database_session, person.id, report_id)


def confirm_health_report(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    report_id: uuid.UUID,
    now: datetime,
) -> HealthReportModel | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    report = HealthReportRepository.get_for_person(database_session, person.id, report_id)
    if report is None:
        return None
    confirmed_report = HealthReportRepository.confirm_report(database_session, report, now)
    database_session.commit()
    return confirmed_report


_INTAKE_CANDIDATE_FIELDS = (
    "code",
    "display_name",
    "value_numeric",
    "value_text",
    "unit",
    "reference_range",
    "observed_at",
    "parser_provenance",
    "parser_confidence",
)


def _candidate_values(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """Copy candidates from a parsed file or from an earlier review."""
    return [{name: getattr(row, name) for name in _INTAKE_CANDIDATE_FIELDS} for row in rows]


@dataclass(frozen=True, slots=True)
class _FileReviews:
    """Where the reviews of one file stand: in progress, counting, and the newest one."""

    pending: ReportIntakeModel | None
    active: ReportIntakeModel | None
    latest: ReportIntakeModel | None

    @property
    def to_review_again(self) -> ReportIntakeModel | None:
        """The voided review a new one starts from, when nothing else is in its way."""
        if self.pending is not None or self.active is not None or self.latest is None:
            return None
        return self.latest if self.latest.report_voided_at is not None else None


def _file_reviews(
    database_session: Session, person_id: uuid.UUID, file_sha256: str
) -> _FileReviews:
    intakes = ReportIntakeRepository.list_for_file(database_session, person_id, file_sha256)
    return _FileReviews(
        pending=next((row for row in intakes if row.status == "pending_review"), None),
        active=next(
            (row for row in intakes if row.status == "confirmed" and row.report_voided_at is None),
            None,
        ),
        latest=next((row for row in intakes if row.next_intake_id is None), None),
    )


def create_report_intake(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    filename: str | None,
    media_type: str | None,
    file_bytes: bytes,
    now: datetime,
) -> tuple[ReportIntakeModel, bool] | None:
    """Review a new file, or review a file again when its report was voided.

    Any other file that is already here returns the review it has.
    """
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None

    normalized_media_type, extraction_method = report_intakes_domain.validate_upload(
        filename=filename,
        media_type=media_type,
        file_bytes=file_bytes,
    )
    clean_filename = report_intakes_domain.sanitize_filename(filename)
    file_sha256 = report_intakes_domain.sha256_for_bytes(file_bytes)
    reviews = _file_reviews(database_session, person.id, file_sha256)
    previous = reviews.to_review_again
    existing = reviews.pending or reviews.active or reviews.latest
    if existing is not None and previous is None:
        return existing, True

    values: dict[str, Any] = {
        "source_filename": clean_filename,
        "source_name": report_intakes_domain.source_name_from_filename(clean_filename)
        if previous is None
        else previous.source_name,
        "media_type": normalized_media_type,
        "extraction_method": extraction_method,
        "page_count": None,
        "extracted_character_count": None,
        "reported_at": None if previous is None else previous.reported_at,
        "error_message": None,
    }
    try:
        parsed = report_intakes_domain.extract_and_parse(
            filename=clean_filename,
            media_type=normalized_media_type,
            file_bytes=file_bytes,
        )
    except report_intakes_domain.ReportIntakeParserError as error:
        # A file that cannot be read this time still opens the last reviewed values.
        values["error_message"] = str(error)
        observations = [] if previous is None else _candidate_values(previous.observations)
    else:
        values["source_name"] = (
            report_intakes_domain.sanitize_source_name(parsed.source_name) or values["source_name"]
        )
        values["extraction_method"] = parsed.extraction_method
        values["page_count"] = parsed.page_count
        values["extracted_character_count"] = parsed.extracted_character_count
        values["reported_at"] = parsed.reported_at or values["reported_at"]
        observations = _candidate_values(parsed.observations)

    failed = previous is None and values["error_message"] is not None
    try:
        intake = ReportIntakeRepository.create_intake(
            database_session,
            person.id,
            **values,
            file_sha256=file_sha256,
            parser_version=report_intakes_domain.PARSER_VERSION,
            status="failed" if failed else "pending_review",
            pending_review=not failed,
            created_at=now.astimezone(UTC),
            observations=observations,
            previous_intake_id=None if previous is None else previous.id,
        )
        database_session.commit()
    except IntegrityError as error:
        return _review_stored_meanwhile(database_session, person_id, file_sha256, error), True
    return intake, False


def _review_stored_meanwhile(
    database_session: Session,
    person_id: uuid.UUID,
    file_sha256: str,
    error: IntegrityError,
) -> ReportIntakeModel:
    """Return the review that another request stored first for the same file."""
    database_session.rollback()
    database_session.expire_all()
    reviews = _file_reviews(database_session, person_id, file_sha256)
    existing = reviews.pending or reviews.active or reviews.latest
    if existing is None:
        raise ReportIntakeIntegrityError("Failed to store the report intake.") from error
    return existing


def review_report_again(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    now: datetime,
) -> tuple[ReportIntakeModel, bool] | None:
    """Open a new review of a voided report's file from the last reviewed values.

    The file itself is never kept, so reading it again needs a new upload. Returns the
    review in progress, and True, when there already is one.
    """
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    intake = ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)
    if intake is None:
        return None
    if intake.report_voided_at is None:
        raise ReportIntakeInvalidStateError("Only voided reports can be reviewed again.")
    file_sha256 = intake.file_sha256
    reviews = _file_reviews(database_session, person.id, file_sha256)
    if reviews.pending is not None:
        return reviews.pending, True
    previous = reviews.to_review_again
    if previous is None:
        raise ReportIntakeInvalidStateError(
            "Another report from the same file is active. Void it first."
        )
    if not previous.observations:
        raise ReportIntakeInvalidStateError(
            "The original file is not kept. Upload the same file to review it again."
        )
    try:
        created = ReportIntakeRepository.create_intake(
            database_session,
            person.id,
            source_filename=previous.source_filename,
            source_name=previous.source_name,
            file_sha256=previous.file_sha256,
            media_type=previous.media_type,
            extraction_method=previous.extraction_method,
            parser_version=previous.parser_version,
            page_count=previous.page_count,
            extracted_character_count=previous.extracted_character_count,
            status="pending_review",
            pending_review=True,
            reported_at=previous.reported_at,
            error_message=None,
            created_at=now.astimezone(UTC),
            observations=_candidate_values(previous.observations),
            previous_intake_id=previous.id,
        )
        database_session.commit()
    except IntegrityError as error:
        return (
            _review_stored_meanwhile(database_session, person_id, file_sha256, error),
            True,
        )
    return created, False


def abandon_report_re_review(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
) -> ReportIntakeModel | None:
    """Drop an unconfirmed re-review and return the voided review it came from."""
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    intake = ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)
    if intake is None:
        return None
    previous_intake_id = intake.previous_intake_id
    if previous_intake_id is None or not ReportIntakeRepository.delete_pending_re_review(
        database_session, intake
    ):
        database_session.rollback()
        raise ReportIntakeInvalidStateError("Only a re-review in progress can be abandoned.")
    database_session.commit()
    database_session.expunge_all()
    return ReportIntakeRepository.get_for_person(database_session, person_id, previous_intake_id)


def retry_report_intake(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    filename: str | None,
    media_type: str | None,
    file_bytes: bytes,
    now: datetime,
) -> ReportIntakeModel | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    intake = ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)
    if intake is None:
        return None
    if intake.status != "failed":
        raise ReportIntakeInvalidStateError("Only failed report intakes can be retried.")
    normalized_media_type, extraction_method = report_intakes_domain.validate_upload(
        filename=filename, media_type=media_type, file_bytes=file_bytes
    )
    if report_intakes_domain.sha256_for_bytes(file_bytes) != intake.file_sha256:
        raise ReportIntakeValidationError("Choose the original file for this failed report.")
    expected_updated_at = intake.updated_at
    updated_at = max(now.astimezone(UTC), expected_updated_at + timedelta(microseconds=1))
    observations: list[dict[str, Any]] = []
    try:
        parsed = report_intakes_domain.extract_and_parse(
            filename=intake.source_filename,
            media_type=normalized_media_type,
            file_bytes=file_bytes,
        )
        values = {
            "source_name": report_intakes_domain.sanitize_source_name(parsed.source_name)
            or report_intakes_domain.source_name_from_filename(intake.source_filename),
            "media_type": normalized_media_type,
            "extraction_method": parsed.extraction_method,
            "parser_version": report_intakes_domain.PARSER_VERSION,
            "page_count": parsed.page_count,
            "extracted_character_count": parsed.extracted_character_count,
            "reported_at": parsed.reported_at,
            "status": "pending_review",
            "pending_review": True,
            "error_message": None,
        }
        observations = _candidate_values(parsed.observations)
    except report_intakes_domain.ReportIntakeParserError as error:
        values = {
            "media_type": normalized_media_type,
            "extraction_method": extraction_method,
            "parser_version": report_intakes_domain.PARSER_VERSION,
            "page_count": None,
            "extracted_character_count": None,
            "reported_at": None,
            "status": "failed",
            "pending_review": False,
            "error_message": str(error),
        }
    try:
        matched = ReportIntakeRepository.replace_failed_extraction(
            database_session,
            intake,
            expected_updated_at=expected_updated_at,
            updated_at=updated_at,
            values=values,
            observations=observations,
        )
        if matched:
            database_session.commit()
        else:
            # A competing request won. Return its persisted state, including any
            # subsequent review, without replacing its values or its candidates.
            database_session.rollback()
    except IntegrityError as error:
        database_session.rollback()
        raise ReportIntakeIntegrityError("Failed to store the report retry.") from error
    except Exception:
        database_session.rollback()
        raise
    database_session.expire_all()
    return ReportIntakeRepository.get_for_person(database_session, person_id, intake_id)


def list_report_intakes(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
) -> list[ReportIntakeModel] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return ReportIntakeRepository.list_for_person(database_session, person.id)


def get_report_intake(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
) -> ReportIntakeModel | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    return ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)


def update_report_intake(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    source_name: str | None,
    reported_at: datetime | None,
    observations: list[dict[str, Any]] | None,
    now: datetime,
) -> ReportIntakeModel | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    intake = ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)
    if intake is None:
        return None
    if intake.status != "pending_review":
        raise ReportIntakeInvalidStateError("Only pending report intakes can be edited.")
    clean_source_name = (
        None if source_name is None else report_intakes_domain.sanitize_source_name(source_name)
    )
    if source_name is not None and not clean_source_name:
        raise ReportIntakeValidationError("A report source must contain visible characters.")
    try:
        updated = ReportIntakeRepository.update_pending(
            database_session,
            intake,
            source_name=clean_source_name,
            reported_at=reported_at,
            observations=observations,
            updated_at=now.astimezone(UTC),
        )
        database_session.commit()
    except (IntegrityError, ValueError) as error:
        database_session.rollback()
        if isinstance(error, ValueError):
            raise ReportIntakeValidationError("The intake review data is invalid.") from error
        raise ReportIntakeIntegrityError("Failed to update the report intake.") from error
    except StaleDataError:
        # The re-review was abandoned while this edit was on its way.
        database_session.rollback()
        return None
    return updated


def _canonical_payload_for_intake(intake: ReportIntakeModel) -> dict[str, Any]:
    if intake.reported_at is None:
        raise ReportIntakeValidationError("A report date is required before confirmation.")
    if not intake.source_name.strip():
        raise ReportIntakeValidationError("A report source is required before confirmation.")
    if not intake.observations:
        raise ReportIntakeNoObservationsError(
            "At least one observation is required before confirmation."
        )

    observations: list[dict[str, Any]] = []
    for observation in intake.observations:
        if observation.value_numeric is None and not (observation.value_text or "").strip():
            raise ReportIntakeValidationError("Every observation must have a value.")
        observed_at = observation.observed_at or intake.reported_at
        observation_payload: dict[str, Any] = {
            "code": observation.code,
            "display_name": observation.display_name,
            "observed_at": observed_at.isoformat(),
        }
        if observation.value_numeric is not None:
            observation_payload["value_numeric"] = float(observation.value_numeric)
        if observation.value_text is not None:
            observation_payload["value_text"] = observation.value_text
        if observation.unit is not None:
            observation_payload["unit"] = observation.unit
        if observation.reference_range is not None:
            observation_payload["reference_range"] = observation.reference_range
        observations.append(observation_payload)

    return {
        "schema_version": reports_domain.SCHEMA_VERSION_V1,
        "source_name": intake.source_name,
        "reported_at": intake.reported_at.isoformat(),
        "observations": observations,
    }


def confirm_report_intake(
    database_session: Session,
    *,
    owner_account_id: uuid.UUID,
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    now: datetime,
) -> tuple[ReportIntakeModel, HealthReportModel] | None:
    person = PersonRepository.get_for_owner(database_session, owner_account_id, person_id)
    if person is None:
        return None
    intake = ReportIntakeRepository.get_for_person(database_session, person.id, intake_id)
    if intake is None:
        return None

    if intake.status == "confirmed":
        # The linked report may be voided. Confirming again reports that state as it is.
        if intake.report is None:
            raise ReportIntakeIntegrityError("Confirmed intake is missing its report.")
        return intake, intake.report
    if intake.status != "pending_review":
        raise ReportIntakeInvalidStateError("Only pending report intakes can be confirmed.")

    is_re_review = intake.previous_intake_id is not None
    payload = _canonical_payload_for_intake(intake)
    try:
        report, _is_duplicate = _add_health_report(
            database_session,
            person.id,
            payload,
            match_voided=not is_re_review,
        )
        confirmed_at = now.astimezone(UTC)
        HealthReportRepository.confirm_report(database_session, report, confirmed_at)
        if not ReportIntakeRepository.mark_confirmed(
            database_session,
            intake,
            report=report,
            confirmed_at=confirmed_at,
        ):
            return _confirmed_meanwhile(database_session, person_id, intake_id)
        # The writes above hold the database lock, so a restore finished meanwhile is seen.
        if is_re_review and HealthReportRepository.has_active_from_other_review(
            database_session, intake
        ):
            database_session.rollback()
            raise ReportIntakeInvalidStateError(
                "Another report from the same file is active. Void it first."
            )
        database_session.commit()
    except reports_domain.InvalidReportSchemaError as error:
        database_session.rollback()
        raise ReportIntakeValidationError(
            "The reviewed observations failed report validation."
        ) from error
    except IntegrityError as error:
        confirmed = _confirmed_meanwhile(database_session, person_id, intake_id)
        if confirmed is None:
            raise ReportIntakeIntegrityError("The canonical report could not be stored.") from error
        return confirmed
    database_session.expire(intake)
    return intake, report


def _confirmed_meanwhile(
    database_session: Session, person_id: uuid.UUID, intake_id: uuid.UUID
) -> tuple[ReportIntakeModel, HealthReportModel] | None:
    """Return what a competing confirmation of the same review stored, if anything."""
    database_session.rollback()
    database_session.expunge_all()
    intake = ReportIntakeRepository.get_for_person(database_session, person_id, intake_id)
    if intake is None or intake.report is None:
        return None
    return intake, intake.report
