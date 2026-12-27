from __future__ import annotations

import mimetypes
import uuid
from datetime import UTC, datetime
from tempfile import TemporaryFile
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from healthy.application import services, summary_exports, zh_text
from healthy.application.analytics import MAX_PERIOD_DAYS, TREND_METHOD, SeriesSummary
from healthy.application.services import AuthenticatedSession
from healthy.domain import apple_health as apple_health_domain
from healthy.domain import report_intakes as report_intakes_domain
from healthy.domain import reports as reports_domain
from healthy.domain.external_imports import HealthMetricCsvImportValidationError
from healthy.domain.records import RecordCollection
from healthy.infrastructure.config import Settings
from healthy.infrastructure.models import Person
from healthy.presentation.dependencies import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    get_authenticated_session,
    get_command_session,
    get_database_session,
    get_settings,
    require_origin,
)
from healthy.presentation.schemas import (
    AccountCreate,
    AccountSummary,
    ActionRecommendationAcceptanceCreate,
    ActionRecommendationAcceptanceSummary,
    ActionRecommendationsSummary,
    ActionRecommendationSummary,
    AppleHealthImportSummary,
    AssistantTodaySummary,
    DailyAttentionItemSummary,
    DueHealthActionReminderSummary,
    ExternalMetricCsvImportSummary,
    HealthActionCreate,
    HealthActionOutcomeCreate,
    HealthActionOutcomeSummary,
    HealthActionReminderEmailChannelUpdate,
    HealthActionReminderSnooze,
    HealthActionReminderSummary,
    HealthActionReminderUpsert,
    HealthActionSummary,
    HealthAnalyticsLabTrend,
    HealthAnalyticsMetricSummary,
    HealthAnalyticsPoint,
    HealthAnalyticsSummary,
    HealthHistoryItemSummary,
    HealthMetricCreate,
    HealthMetricSummary,
    HealthReportDetail,
    HealthReportSummary,
    HealthScoreComponentSummary,
    HealthScoreCoverageSummary,
    HealthScoreSummary,
    HistorySourceSummary,
    InsightEvidenceSummary,
    InsightSummary,
    NotificationCapabilitiesSummary,
    PasswordChange,
    PersonCreate,
    PersonHeightUpdate,
    PersonSummary,
    RecordVoidStateSummary,
    RegistrationResponse,
    ReportIntakeDetail,
    ReportIntakeSummary,
    ReportIntakeUpdate,
    RiskAlertEvidenceSummary,
    RiskAlertsSummary,
    RiskAlertSummary,
    SessionCreate,
    SessionSummary,
    SymptomLogCreate,
    SymptomLogSummary,
    VoidedHealthMetricSummary,
    VoidedRecordsSummary,
    VoidedSymptomLogSummary,
)

router = APIRouter(prefix="/v1")


def _report_intake_detail(intake: Any) -> ReportIntakeDetail:
    return ReportIntakeDetail.model_validate(intake)


def _session_summary(issued: services.IssuedSession) -> SessionSummary:
    return SessionSummary(
        id=issued.session.id,
        account=AccountSummary.model_validate(issued.account),
        expires_at=issued.session.expires_at,
    )


def _set_csrf_cookie(response: Response, session_id: uuid.UUID, settings: Settings) -> None:
    from healthy.infrastructure.security import create_csrf_token

    csrf_token = create_csrf_token(session_id, settings.csrf_secret)
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        max_age=settings.session_max_age_seconds,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,
        samesite="lax",
    )


def _set_authentication_cookies(
    response: Response,
    issued: services.IssuedSession,
    settings: Settings,
) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=issued.raw_token,
        max_age=settings.session_max_age_seconds,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    _set_csrf_cookie(response, issued.session.id, settings)


def _clear_authentication_cookies(response: Response, settings: Settings) -> None:
    for name, http_only in ((SESSION_COOKIE, True), (CSRF_COOKIE, False)):
        response.delete_cookie(
            name, path="/", secure=settings.cookie_secure, httponly=http_only, samesite="lax"
        )


@router.post(
    "/accounts",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_origin)],
)
def register_account(
    payload: AccountCreate,
    response: Response,
    database_session: Annotated[Session, Depends(get_database_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RegistrationResponse:
    try:
        issued = services.register_account(
            database_session,
            email=str(payload.email),
            password=payload.password,
            display_name=payload.display_name,
            session_max_age_seconds=settings.session_max_age_seconds,
        )
    except services.DuplicateEmailError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to create account",
        ) from error
    _set_authentication_cookies(response, issued, settings)
    if issued.default_person is None:
        raise RuntimeError("Registration invariant violated")
    return RegistrationResponse(
        account=AccountSummary.model_validate(issued.account),
        default_person=PersonSummary.model_validate(issued.default_person),
        session=_session_summary(issued),
    )


@router.post(
    "/sessions",
    response_model=SessionSummary,
    dependencies=[Depends(require_origin)],
)
def create_session(
    payload: SessionCreate,
    response: Response,
    database_session: Annotated[Session, Depends(get_database_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionSummary:
    try:
        issued = services.login(
            database_session,
            email=str(payload.email),
            password=payload.password,
            session_max_age_seconds=settings.session_max_age_seconds,
        )
    except services.InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        ) from error
    _set_authentication_cookies(response, issued, settings)
    return _session_summary(issued)


@router.delete(
    "/sessions/current",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_current_session(
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    services.revoke_session(database_session, authenticated)
    _clear_authentication_cookies(response, settings)


@router.post("/accounts/current/password", status_code=status.HTTP_204_NO_CONTENT)
def change_current_password(
    payload: PasswordChange,
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Change the password and revoke all sessions, including the current session."""
    try:
        services.change_password(
            database_session,
            authenticated,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except services.InvalidCredentialsError as error:
        raise HTTPException(
            status_code=400, detail="Current password is incorrect or changed"
        ) from error
    except services.UnchangedPasswordError as error:
        raise HTTPException(
            status_code=422, detail="New password must differ from current password"
        ) from error
    _clear_authentication_cookies(response, settings)


@router.get("/session", response_model=SessionSummary)
def get_current_session(
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionSummary:
    _set_csrf_cookie(response, authenticated.session.id, settings)
    return SessionSummary(
        id=authenticated.session.id,
        account=AccountSummary.model_validate(authenticated.account),
        expires_at=authenticated.session.expires_at,
    )


@router.get("/persons", response_model=list[PersonSummary])
def get_persons(
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[PersonSummary]:
    persons = services.list_persons(database_session, authenticated.account.id)
    return [PersonSummary.model_validate(person) for person in persons]


@router.get(
    "/notification-capabilities",
    response_model=NotificationCapabilitiesSummary,
)
def get_notification_capabilities(
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> NotificationCapabilitiesSummary:
    del authenticated
    return NotificationCapabilitiesSummary(
        email_available=services.notification_capability(settings),
    )


@router.post("/persons", response_model=PersonSummary, status_code=status.HTTP_201_CREATED)
def post_person(
    payload: PersonCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> PersonSummary:
    person = services.create_person(
        database_session,
        owner_account_id=authenticated.account.id,
        display_name=payload.display_name,
        relationship=payload.relationship,
    )
    return PersonSummary.model_validate(person)


@router.get("/persons/{person_id}", response_model=PersonSummary)
def get_person(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> PersonSummary:
    person = services.get_person(
        database_session,
        authenticated.account.id,
        person_id,
    )
    if person is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return PersonSummary.model_validate(person)


@router.patch("/persons/{person_id}/profile", response_model=PersonSummary)
def patch_person_profile(
    person_id: uuid.UUID,
    payload: PersonHeightUpdate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> PersonSummary:
    person = services.update_person_height(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        height_cm=payload.height_cm,
    )
    if person is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return PersonSummary.model_validate(person)


def _get_owned_person(
    person_id: uuid.UUID,
    authenticated: AuthenticatedSession,
    database_session: Session,
) -> Person:
    person = services.get_person(database_session, authenticated.account.id, person_id)
    if person is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return person


def _set_record_voided(
    person_id: uuid.UUID,
    collection: RecordCollection,
    record_id: uuid.UUID,
    voided_at: datetime | None,
    authenticated: AuthenticatedSession,
    database_session: Session,
) -> RecordVoidStateSummary:
    try:
        record = services.set_record_voided(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            collection=collection,
            record_id=record_id,
            voided_at=voided_at,
        )
    except services.HealthReportRestoreConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A newer report from the same file is active. Void it before restoring this one."
            ),
        ) from error
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Record not found",
        )
    return RecordVoidStateSummary(collection=collection, id=record.id, voided_at=record.voided_at)


@router.post(
    "/persons/{person_id}/{collection}/{record_id}/void",
    response_model=RecordVoidStateSummary,
)
def void_record(
    person_id: uuid.UUID,
    collection: RecordCollection,
    record_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> RecordVoidStateSummary:
    """Stop a record from counting anywhere without deleting it. Safe to repeat."""
    return _set_record_voided(
        person_id, collection, record_id, datetime.now(UTC), authenticated, database_session
    )


@router.post(
    "/persons/{person_id}/{collection}/{record_id}/restore",
    response_model=RecordVoidStateSummary,
)
def restore_record(
    person_id: uuid.UUID,
    collection: RecordCollection,
    record_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> RecordVoidStateSummary:
    """Make a voided record count again with its original values. Safe to repeat."""
    return _set_record_voided(
        person_id, collection, record_id, None, authenticated, database_session
    )


@router.get(
    "/persons/{person_id}/voided-records",
    response_model=VoidedRecordsSummary,
)
def get_voided_records(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> VoidedRecordsSummary:
    records = services.list_voided_records(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if records is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return VoidedRecordsSummary(
        metrics=[
            VoidedHealthMetricSummary.model_validate(record)
            for record in records[RecordCollection.METRICS]
        ],
        symptoms=[
            VoidedSymptomLogSummary.model_validate(record)
            for record in records[RecordCollection.SYMPTOMS]
        ],
        reports=[
            HealthReportSummary.model_validate(record)
            for record in records[RecordCollection.REPORTS]
        ],
    )


@router.post(
    "/persons/{person_id}/metrics",
    response_model=HealthMetricSummary,
    status_code=status.HTTP_201_CREATED,
)
def post_health_metric(
    person_id: uuid.UUID,
    payload: HealthMetricCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthMetricSummary:
    person = _get_owned_person(person_id, authenticated, database_session)
    try:
        metric = services.create_health_metric(
            database_session,
            person_id=person.id,
            recorded_at=payload.recorded_at,
            systolic_bp_mm_hg=payload.systolic_bp_mm_hg,
            diastolic_bp_mm_hg=payload.diastolic_bp_mm_hg,
            heart_rate_bpm=payload.heart_rate_bpm,
            steps=payload.steps,
            weight_kg=payload.weight_kg,
            blood_glucose_mg_dl=payload.blood_glucose_mg_dl,
            sleep_hours=payload.sleep_hours,
            note=payload.note,
        )
    except services.HealthMetricIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    return HealthMetricSummary.model_validate(metric)


@router.get("/persons/{person_id}/metrics", response_model=list[HealthMetricSummary])
def get_health_metrics(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[HealthMetricSummary]:
    _get_owned_person(person_id, authenticated, database_session)
    metrics = services.list_health_metrics(database_session, person_id)
    return [HealthMetricSummary.model_validate(metric) for metric in metrics]


@router.get(
    "/persons/{person_id}/metrics/{metric_id}",
    response_model=HealthMetricSummary,
)
def get_health_metric(
    person_id: uuid.UUID,
    metric_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthMetricSummary:
    _get_owned_person(person_id, authenticated, database_session)
    metric = services.get_health_metric(database_session, person_id, metric_id)
    if metric is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metric not found",
        )
    return HealthMetricSummary.model_validate(metric)


@router.put(
    "/persons/{person_id}/metrics/{metric_id}",
    response_model=HealthMetricSummary,
)
def put_health_metric(
    person_id: uuid.UUID,
    metric_id: uuid.UUID,
    payload: HealthMetricCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthMetricSummary:
    _get_owned_person(person_id, authenticated, database_session)
    try:
        metric = services.update_health_metric(
            database_session,
            person_id=person_id,
            metric_id=metric_id,
            recorded_at=payload.recorded_at,
            systolic_bp_mm_hg=payload.systolic_bp_mm_hg,
            diastolic_bp_mm_hg=payload.diastolic_bp_mm_hg,
            heart_rate_bpm=payload.heart_rate_bpm,
            steps=payload.steps,
            weight_kg=payload.weight_kg,
            blood_glucose_mg_dl=payload.blood_glucose_mg_dl,
            sleep_hours=payload.sleep_hours,
            note=payload.note,
        )
    except services.HealthMetricIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if metric is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metric not found",
        )
    return HealthMetricSummary.model_validate(metric)


@router.post(
    "/persons/{person_id}/metrics/imports/csv",
    response_model=ExternalMetricCsvImportSummary,
    status_code=status.HTTP_200_OK,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "text/csv": {
                    "schema": {
                        "type": "string",
                    },
                },
            },
        },
    },
)
async def post_external_metric_csv_import(
    person_id: uuid.UUID,
    request: Request,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ExternalMetricCsvImportSummary:
    person = _get_owned_person(person_id, authenticated, database_session)
    payload = await request.body()
    try:
        summary = services.import_external_metrics_csv(
            database_session,
            person_id=person.id,
            csv_payload=payload,
        )
    except HealthMetricCsvImportValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Invalid CSV import payload",
                "code": error.code,
                "row": error.row_number,
                "field": error.field,
            },
        ) from error
    except (
        services.HealthMetricIntegrityError,
        services.HealthMetricImportIntegrityError,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    return ExternalMetricCsvImportSummary.model_validate(summary)


async def _import_apple_health(
    person: Person,
    request: Request,
    database_session: Session,
    *,
    confirmed: bool,
) -> AppleHealthImportSummary:
    """Read the uploaded export from a temporary file that is gone when this returns."""
    try:
        with TemporaryFile() as upload:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > apple_health_domain.MAX_UPLOAD_BYTES:
                    raise apple_health_domain.AppleHealthTooLargeError(
                        "The Apple Health file is larger than the 500 MB limit."
                    )
                upload.write(chunk)
            # A large export takes a while; other requests go on in the meantime.
            summary = await run_in_threadpool(
                services.import_apple_health,
                database_session,
                person_id=person.id,
                file=upload,
                now=datetime.now(UTC),
                confirmed=confirmed,
            )
    except apple_health_domain.AppleHealthTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(error),
        ) from error
    except apple_health_domain.AppleHealthImportError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except services.HealthMetricImportIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    return AppleHealthImportSummary.model_validate(summary)


APPLE_HEALTH_REQUEST: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": "The zip that the iPhone Health app exports, or the XML file inside it.",
        "content": {
            "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
        },
    },
}


@router.post(
    "/persons/{person_id}/metrics/imports/apple-health/preview",
    response_model=AppleHealthImportSummary,
    openapi_extra=APPLE_HEALTH_REQUEST,
)
async def post_apple_health_preview(
    person_id: uuid.UUID,
    request: Request,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> AppleHealthImportSummary:
    person = _get_owned_person(person_id, authenticated, database_session)
    return await _import_apple_health(person, request, database_session, confirmed=False)


@router.post(
    "/persons/{person_id}/metrics/imports/apple-health",
    response_model=AppleHealthImportSummary,
    openapi_extra=APPLE_HEALTH_REQUEST,
)
async def post_apple_health_import(
    person_id: uuid.UUID,
    request: Request,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> AppleHealthImportSummary:
    person = _get_owned_person(person_id, authenticated, database_session)
    return await _import_apple_health(person, request, database_session, confirmed=True)


@router.get(
    "/persons/{person_id}/health-score",
    response_model=HealthScoreSummary,
)
def get_health_score(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthScoreSummary:
    result = services.get_health_score(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return HealthScoreSummary(
        score=result.score,
        status=result.status,
        rule_version=result.rule_version,
        anchor_at=result.anchor_at,
        data_points=result.data_points,
        components=[
            HealthScoreComponentSummary(
                kind=component.kind,
                label=component.label,
                points=component.points,
                penalty=component.penalty,
                evidence_ids=list(component.evidence_ids),
                rationale=component.rationale,
                rationale_params=dict(component.rationale_params),
            )
            for component in result.components
        ],
        coverage=HealthScoreCoverageSummary(
            evaluated_inputs=list(result.coverage.evaluated_inputs),
            missing_inputs=list(result.coverage.missing_inputs),
            unsupported_sources=list(result.coverage.unsupported_sources),
        ),
        limitations=result.limitations,
    )


@router.get(
    "/persons/{person_id}/risk-alerts",
    response_model=RiskAlertsSummary,
)
def get_risk_alerts(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> RiskAlertsSummary:
    result = services.get_risk_alerts(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return RiskAlertsSummary(
        active_count=result.active_count,
        alerts=[
            RiskAlertSummary(
                rule_code=alert.rule_code,
                risk_type=alert.risk_type,
                severity=alert.severity,
                status=alert.status,
                evidence=RiskAlertEvidenceSummary(
                    source_kind=alert.evidence.source_kind,
                    source_id=alert.evidence.source_id,
                    person_id=alert.evidence.person_id,
                    observed_at=alert.evidence.observed_at,
                    observation_id=alert.evidence.observation_id,
                    report_id=alert.evidence.report_id,
                    report_source_name=alert.evidence.report_source_name,
                ),
            )
            for alert in result.alerts
        ],
    )


@router.get(
    "/persons/{person_id}/action-recommendations",
    response_model=ActionRecommendationsSummary,
)
def get_action_recommendations(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ActionRecommendationsSummary:
    result = services.get_action_recommendations(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return ActionRecommendationsSummary(
        recommendations=[
            ActionRecommendationSummary(
                recommendation_code=recommendation.recommendation_code,
                source_rule_code=recommendation.source_rule_code,
                source_risk_type=recommendation.source_risk_type,
                source_severity=recommendation.source_severity,
                title=recommendation.title,
                rationale=recommendation.rationale,
                suggested_action=recommendation.suggested_action,
                matching_alert_count=recommendation.matching_alert_count,
                rule_version=recommendation.rule_version,
                limitations=recommendation.limitations,
                evidence=RiskAlertEvidenceSummary(
                    source_kind=recommendation.evidence.source_kind,
                    source_id=recommendation.evidence.source_id,
                    person_id=recommendation.evidence.person_id,
                    observed_at=recommendation.evidence.observed_at,
                    observation_id=recommendation.evidence.observation_id,
                    report_id=recommendation.evidence.report_id,
                    report_source_name=recommendation.evidence.report_source_name,
                ),
            )
            for recommendation in result.recommendations
        ],
    )


@router.post(
    "/persons/{person_id}/action-recommendations/{recommendation_code}/accept",
    response_model=ActionRecommendationAcceptanceSummary,
)
def post_action_recommendation_acceptance(
    person_id: uuid.UUID,
    recommendation_code: str,
    payload: ActionRecommendationAcceptanceCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ActionRecommendationAcceptanceSummary:
    try:
        result = services.accept_action_recommendation(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            recommendation_code=recommendation_code,
            rule_version=payload.rule_version,
            source_kind=payload.source_kind,
            source_id=payload.source_id,
            observation_id=payload.observation_id,
            report_id=payload.report_id,
            observed_at=payload.observed_at,
        )
    except services.ActionRecommendationNotCurrentError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Recommendation is no longer current",
        ) from error
    except services.HealthActionIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return ActionRecommendationAcceptanceSummary(
        action=HealthActionSummary.model_validate(result.action),
        created=result.created,
    )


@router.post(
    "/persons/{person_id}/symptoms",
    response_model=SymptomLogSummary,
    status_code=status.HTTP_201_CREATED,
)
def post_symptom_log(
    person_id: uuid.UUID,
    payload: SymptomLogCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> SymptomLogSummary:
    try:
        symptom_log = services.create_symptom_log(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            symptom=payload.symptom,
            occurred_at=payload.occurred_at,
            severity=payload.severity,
            duration_minutes=payload.duration_minutes,
            estimated_start_date=payload.estimated_start_date,
            estimated_duration_days=payload.estimated_duration_days,
            note=payload.note,
        )
    except services.SymptomLogIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if symptom_log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return SymptomLogSummary.model_validate(symptom_log)


@router.get("/persons/{person_id}/symptoms", response_model=list[SymptomLogSummary])
def get_symptom_logs(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[SymptomLogSummary]:
    symptom_logs = services.list_symptom_logs(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if symptom_logs is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [SymptomLogSummary.model_validate(symptom_log) for symptom_log in symptom_logs]


@router.get(
    "/persons/{person_id}/symptoms/{symptom_id}",
    response_model=SymptomLogSummary,
)
def get_symptom_log(
    person_id: uuid.UUID,
    symptom_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> SymptomLogSummary:
    symptom_log = services.get_symptom_log(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        symptom_id=symptom_id,
    )
    if symptom_log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Symptom record not found",
        )
    return SymptomLogSummary.model_validate(symptom_log)


@router.put(
    "/persons/{person_id}/symptoms/{symptom_id}",
    response_model=SymptomLogSummary,
)
def put_symptom_log(
    person_id: uuid.UUID,
    symptom_id: uuid.UUID,
    payload: SymptomLogCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> SymptomLogSummary:
    symptom_log = services.update_symptom_log(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        symptom_id=symptom_id,
        symptom=payload.symptom,
        occurred_at=payload.occurred_at,
        severity=payload.severity,
        duration_minutes=payload.duration_minutes,
        estimated_start_date=payload.estimated_start_date,
        estimated_duration_days=payload.estimated_duration_days,
        note=payload.note,
    )
    if symptom_log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Symptom record not found",
        )
    return SymptomLogSummary.model_validate(symptom_log)


@router.post(
    "/persons/{person_id}/actions",
    response_model=HealthActionSummary,
    status_code=status.HTTP_201_CREATED,
)
def post_health_action(
    person_id: uuid.UUID,
    payload: HealthActionCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionSummary:
    try:
        action = services.create_health_action(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            title=payload.title,
            description=payload.description,
            due_at=payload.due_at,
        )
    except services.HealthActionIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return HealthActionSummary.model_validate(action)


@router.get("/persons/{person_id}/actions", response_model=list[HealthActionSummary])
def get_health_actions(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[HealthActionSummary]:
    actions = services.list_health_actions(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if actions is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [HealthActionSummary.model_validate(action) for action in actions]


@router.get(
    "/persons/{person_id}/actions/{action_id}",
    response_model=HealthActionSummary,
)
def get_health_action(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionSummary:
    _get_owned_person(person_id, authenticated, database_session)
    action = services.get_health_action(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
    )
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    return HealthActionSummary.model_validate(action)


@router.post(
    "/persons/{person_id}/actions/{action_id}/complete",
    response_model=HealthActionSummary,
)
def complete_health_action(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionSummary:
    _get_owned_person(person_id, authenticated, database_session)
    try:
        action = services.complete_health_action(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            action_id=action_id,
        )
    except services.HealthActionIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    return HealthActionSummary.model_validate(action)


@router.put(
    "/persons/{person_id}/actions/{action_id}/reminder",
    response_model=HealthActionReminderSummary,
)
def put_health_action_reminder(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    payload: HealthActionReminderUpsert,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionReminderSummary:
    _get_owned_person(person_id, authenticated, database_session)
    try:
        reminder = services.upsert_health_action_reminder(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            action_id=action_id,
            timezone_name=payload.timezone_name,
            local_time=payload.local_time,
        )
    except services.HealthActionReminderInvalidStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Reminder schedules require an open action",
        ) from error
    except (
        services.HealthActionReminderIntegrityError,
        services.HealthActionReminderValidationError,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid reminder request",
        ) from error
    if reminder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    return HealthActionReminderSummary.model_validate(reminder)


@router.get(
    "/persons/{person_id}/actions/{action_id}/reminder",
    response_model=HealthActionReminderSummary,
)
def get_health_action_reminder(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionReminderSummary:
    _get_owned_person(person_id, authenticated, database_session)
    action = services.get_health_action(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
    )
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    reminder = services.get_health_action_reminder(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action.id,
    )
    if reminder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found",
        )
    return HealthActionReminderSummary.model_validate(reminder)


@router.put(
    "/persons/{person_id}/actions/{action_id}/reminder/channels/email",
    response_model=HealthActionReminderSummary,
)
def put_health_action_email_notification(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    payload: HealthActionReminderEmailChannelUpdate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthActionReminderSummary:
    try:
        reminder = services.set_health_action_email_notification(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            action_id=action_id,
            enabled=payload.enabled,
            email_capability_available=services.notification_capability(settings),
        )
    except services.NotificationPreferenceInvalidStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email reminders require an open action",
        ) from error
    except services.NotificationDeliveryCapabilityUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email reminders are unavailable",
        ) from error
    if reminder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found",
        )
    return HealthActionReminderSummary.model_validate(reminder)


@router.delete(
    "/persons/{person_id}/actions/{action_id}/reminder",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_health_action_reminder(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> None:
    _get_owned_person(person_id, authenticated, database_session)
    deleted = services.delete_health_action_reminder(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
    )
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )


@router.post(
    "/persons/{person_id}/actions/{action_id}/reminder/acknowledge",
    response_model=HealthActionReminderSummary,
)
def acknowledge_health_action_reminder(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionReminderSummary:
    _get_owned_person(person_id, authenticated, database_session)
    reminder = services.acknowledge_health_action_reminder(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
        now=datetime.now(UTC),
    )
    if reminder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found",
        )
    return HealthActionReminderSummary.model_validate(reminder)


@router.post(
    "/persons/{person_id}/actions/{action_id}/reminder/snooze",
    response_model=HealthActionReminderSummary,
)
def snooze_health_action_reminder(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    payload: HealthActionReminderSnooze,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionReminderSummary:
    _get_owned_person(person_id, authenticated, database_session)
    try:
        reminder = services.snooze_health_action_reminder(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            action_id=action_id,
            until=payload.until,
            now=datetime.now(UTC),
        )
    except services.HealthActionReminderSnoozeError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Snooze time must be in the future",
        ) from error
    if reminder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reminder not found",
        )
    return HealthActionReminderSummary.model_validate(reminder)


@router.get(
    "/persons/{person_id}/reminders/due",
    response_model=list[DueHealthActionReminderSummary],
)
def get_due_health_action_reminders(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[DueHealthActionReminderSummary]:
    due_reminders = services.list_due_health_action_reminders(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        now=datetime.now(UTC),
    )
    if due_reminders is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [
        DueHealthActionReminderSummary(
            reminder_id=item.reminder.id,
            action_id=item.action.id,
            action_title=item.action.title,
            action_origin_type=item.action.origin_type,
            timezone_name=item.reminder.timezone_name,
            local_time=item.reminder.local_time,
            local_date=item.local_date,
            snoozed_until=item.reminder.snoozed_until,
            last_acknowledged_local_date=item.reminder.last_acknowledged_local_date,
        )
        for item in due_reminders
    ]


@router.post(
    "/persons/{person_id}/actions/{action_id}/outcomes",
    response_model=HealthActionOutcomeSummary,
    status_code=status.HTTP_201_CREATED,
)
def post_health_action_outcome(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    payload: HealthActionOutcomeCreate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionOutcomeSummary:
    _get_owned_person(person_id, authenticated, database_session)
    try:
        outcome = services.create_health_action_outcome(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            action_id=action_id,
            note=payload.note,
            observed_at=payload.observed_at,
        )
    except (
        services.HealthActionOutcomeIntegrityError,
        services.HealthActionOutcomeInvalidStateError,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid request",
        ) from error
    if outcome is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    return HealthActionOutcomeSummary.model_validate(outcome)


@router.get(
    "/persons/{person_id}/actions/{action_id}/outcomes",
    response_model=list[HealthActionOutcomeSummary],
)
def get_health_action_outcomes(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[HealthActionOutcomeSummary]:
    _get_owned_person(person_id, authenticated, database_session)
    outcomes = services.list_health_action_outcomes(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
    )
    if outcomes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    return [HealthActionOutcomeSummary.model_validate(outcome) for outcome in outcomes]


@router.get(
    "/persons/{person_id}/actions/{action_id}/outcomes/{outcome_id}",
    response_model=HealthActionOutcomeSummary,
)
def get_health_action_outcome(
    person_id: uuid.UUID,
    action_id: uuid.UUID,
    outcome_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthActionOutcomeSummary:
    _get_owned_person(person_id, authenticated, database_session)
    action = services.get_health_action(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action_id,
    )
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found",
        )
    outcome = services.get_health_action_outcome(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        action_id=action.id,
        outcome_id=outcome_id,
    )
    if outcome is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Outcome not found",
        )
    return HealthActionOutcomeSummary.model_validate(outcome)


@router.get(
    "/persons/{person_id}/assistant/today",
    response_model=AssistantTodaySummary,
)
def get_assistant_today(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> AssistantTodaySummary:
    result = services.get_assistant_today(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        now=datetime.now(UTC),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return AssistantTodaySummary(
        generated_at=result.generated_at,
        lookback_days=result.lookback_days,
        latest_metric=(
            HealthMetricSummary.model_validate(result.latest_metric)
            if result.latest_metric is not None
            else None
        ),
        recent_symptoms=[
            SymptomLogSummary.model_validate(symptom) for symptom in result.recent_symptoms
        ],
        open_or_recent_actions=[
            HealthActionSummary.model_validate(action) for action in result.actions
        ],
        recent_outcomes=[
            HealthActionOutcomeSummary.model_validate(outcome) for outcome in result.recent_outcomes
        ],
        daily_attention=[
            DailyAttentionItemSummary(
                kind=item.kind,
                title=item.title,
                rationale=item.rationale,
                evidence_ids=list(item.evidence_ids),
                confidence=item.confidence,
                limitations=item.limitations,
                rule_version=item.rule_version,
                rationale_code=item.rationale_code,
                rationale_params=dict(item.rationale_params),
            )
            for item in result.daily_attention
        ],
        insights=[
            InsightSummary(
                id=insight.id,
                insight_type=insight.insight_type,
                headline=insight.headline,
                observed_at=insight.observed_at,
                evidence=[
                    InsightEvidenceSummary(
                        source_kind=evidence.source_kind,
                        source_record_id=evidence.source_record_id,
                        occurred_at=evidence.occurred_at,
                        role=evidence.role,
                        report_id=evidence.report_id,
                        report_source_name=evidence.report_source_name,
                    )
                    for evidence in insight.evidence
                ],
                headline_params=dict(insight.headline_params),
            )
            for insight in result.insights
        ],
    )


@router.get(
    "/persons/{person_id}/history",
    response_model=list[HealthHistoryItemSummary],
)
def get_health_history(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[HealthHistoryItemSummary]:
    history = services.get_health_history(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [
        HealthHistoryItemSummary(
            id=item.id,
            kind=item.kind,
            occurred_at=item.occurred_at,
            title=item.title,
            primary_value=item.primary_value,
            unit=item.unit,
            detail=item.detail,
            source=HistorySourceSummary(
                type=item.source.type,
                id=item.source.id,
                report_id=item.source.report_id,
                report_source_name=item.source.report_source_name,
            ),
            text_params=dict(item.text_params),
        )
        for item in history
    ]


@router.get(
    "/persons/{person_id}/summary-export",
    response_class=Response,
    responses={
        200: {"content": {"text/html": {}}, "description": "UTF-8 local health summary attachment"}
    },
)
def export_person_summary(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> Response:
    now = datetime.now(UTC)
    # A read savepoint keeps all sections in the same SQLite snapshot.
    with database_session.begin_nested():
        person = _get_owned_person(person_id, authenticated, database_session)
        content = summary_exports.render_person_summary(database_session, person, now)
    return Response(
        content,
        media_type="text/html",
        headers={
            "Content-Disposition": (
                f'attachment; filename="healthy-summary-{person_id}-'
                f'{now.astimezone(zh_text.TAIWAN).date().isoformat()}.html"'
            ),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
            ),
            "Referrer-Policy": "no-referrer",
        },
    )


def _series_summary_fields(trend: SeriesSummary) -> dict[str, Any]:
    return {
        "points": trend.points,
        "first_value": trend.first_value,
        "last_value": trend.last_value,
        "median_value": trend.median_value,
        "min_value": trend.min_value,
        "max_value": trend.max_value,
        "change_percent": trend.change_percent,
        "slope_per_day": trend.slope_per_day,
        "direction": trend.direction,
        "series": [HealthAnalyticsPoint.model_validate(point) for point in trend.series],
    }


@router.get(
    "/persons/{person_id}/analytics",
    response_model=HealthAnalyticsSummary,
)
def get_health_analytics(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
    days: Annotated[int, Query(ge=7, le=MAX_PERIOD_DAYS)] = 90,
) -> HealthAnalyticsSummary:
    result = services.get_health_analytics(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        now=datetime.now(UTC),
        period_days=days,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return HealthAnalyticsSummary(
        period_days=result.period_days,
        trend_method=TREND_METHOD,
        summaries=[
            HealthAnalyticsMetricSummary(
                metric=summary.metric,
                label=summary.label,
                unit=summary.unit,
                chart=summary.chart,
                **_series_summary_fields(summary.trend),
            )
            for summary in result.summaries
        ],
        lab_trends=[
            HealthAnalyticsLabTrend(
                code=lab.code,
                label=lab.label,
                unit=lab.unit,
                other_units=list(lab.other_units),
                **_series_summary_fields(lab.trend),
            )
            for lab in result.lab_trends
        ],
    )


@router.post(
    "/persons/{person_id}/report-intakes",
    response_model=ReportIntakeDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_origin)],
)
async def upload_report_intake(
    person_id: uuid.UUID,
    file: Annotated[UploadFile, File(...)],
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    filename = file.filename
    media_type = file.content_type or mimetypes.guess_type(filename or "")[0]
    try:
        file_bytes = await file.read(report_intakes_domain.MAX_UPLOAD_BYTES + 1)
        try:
            result = services.create_report_intake(
                database_session,
                owner_account_id=authenticated.account.id,
                person_id=person_id,
                filename=filename,
                media_type=media_type,
                file_bytes=file_bytes,
                now=datetime.now(UTC),
            )
        except report_intakes_domain.ReportIntakeTooLargeError as error:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=str(error),
            ) from error
        except report_intakes_domain.ReportIntakeUnsupportedTypeError as error:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=str(error),
            ) from error
        except services.ReportIntakeIntegrityError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The report intake could not be stored.",
            ) from error
    finally:
        await file.close()

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    intake, is_duplicate = result
    if is_duplicate:
        response.status_code = status.HTTP_200_OK
    return _report_intake_detail(intake)


@router.post(
    "/persons/{person_id}/report-intakes/{intake_id}/retry",
    response_model=ReportIntakeDetail,
    dependencies=[Depends(require_origin)],
)
async def retry_failed_report_intake(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    file: Annotated[UploadFile, File(...)],
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    try:
        file_bytes = await file.read(report_intakes_domain.MAX_UPLOAD_BYTES + 1)
        intake = services.retry_report_intake(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            intake_id=intake_id,
            filename=file.filename,
            media_type=file.content_type or mimetypes.guess_type(file.filename or "")[0],
            file_bytes=file_bytes,
            now=datetime.now(UTC),
        )
    except report_intakes_domain.ReportIntakeTooLargeError as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except report_intakes_domain.ReportIntakeUnsupportedTypeError as error:
        raise HTTPException(status_code=415, detail=str(error)) from error
    except services.ReportIntakeInvalidStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except services.ReportIntakeValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except services.ReportIntakeIntegrityError as error:
        raise HTTPException(
            status_code=422, detail="The report retry could not be stored."
        ) from error
    finally:
        await file.close()
    if intake is None:
        raise HTTPException(status_code=404, detail="Report intake not found")
    return _report_intake_detail(intake)


@router.get(
    "/persons/{person_id}/report-intakes",
    response_model=list[ReportIntakeSummary],
)
def list_report_intakes(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[ReportIntakeSummary]:
    intakes = services.list_report_intakes(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if intakes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [ReportIntakeSummary.model_validate(intake) for intake in intakes]


@router.get(
    "/persons/{person_id}/report-intakes/{intake_id}",
    response_model=ReportIntakeDetail,
)
def get_report_intake(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    intake = services.get_report_intake(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        intake_id=intake_id,
    )
    if intake is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report intake not found",
        )
    return _report_intake_detail(intake)


@router.patch(
    "/persons/{person_id}/report-intakes/{intake_id}",
    response_model=ReportIntakeDetail,
    dependencies=[Depends(require_origin)],
)
def patch_report_intake(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    payload: ReportIntakeUpdate,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    observations = (
        None
        if payload.observations is None
        else [observation.model_dump() for observation in payload.observations]
    )
    try:
        intake = services.update_report_intake(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            intake_id=intake_id,
            source_name=payload.source_name,
            reported_at=payload.reported_at,
            observations=observations,
            now=datetime.now(UTC),
        )
    except services.ReportIntakeInvalidStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending report intakes can be edited.",
        ) from error
    except services.ReportIntakeValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except services.ReportIntakeIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The report intake could not be updated.",
        ) from error
    if intake is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report intake not found",
        )
    return _report_intake_detail(intake)


@router.post(
    "/persons/{person_id}/report-intakes/{intake_id}/confirm",
    response_model=ReportIntakeDetail,
    dependencies=[Depends(require_origin)],
)
def confirm_report_intake(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    try:
        result = services.confirm_report_intake(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            intake_id=intake_id,
            now=datetime.now(UTC),
        )
    except services.ReportIntakeInvalidStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except services.ReportIntakeNoObservationsError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except services.ReportIntakeValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except services.ReportIntakeIntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The canonical report could not be confirmed.",
        ) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report intake not found",
        )
    intake, _report = result
    return _report_intake_detail(intake)


@router.post(
    "/persons/{person_id}/report-intakes/{intake_id}/re-review",
    response_model=ReportIntakeDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_origin)],
)
def review_report_again(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    """Review a voided report's file again, starting from the last reviewed values.

    The file itself is not kept. Uploading it again reads it again and opens the same
    kind of re-review. Returns 200 with the re-review that is already in progress.
    """
    try:
        result = services.review_report_again(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            intake_id=intake_id,
            now=datetime.now(UTC),
        )
    except services.ReportIntakeInvalidStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except services.ReportIntakeIntegrityError as error:
        raise HTTPException(
            status_code=422, detail="The report intake could not be stored."
        ) from error
    if result is None:
        raise HTTPException(status_code=404, detail="Report intake not found")
    intake, is_existing = result
    if is_existing:
        response.status_code = status.HTTP_200_OK
    return _report_intake_detail(intake)


@router.post(
    "/persons/{person_id}/report-intakes/{intake_id}/abandon",
    response_model=ReportIntakeDetail,
    dependencies=[Depends(require_origin)],
)
def abandon_report_re_review(
    person_id: uuid.UUID,
    intake_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> ReportIntakeDetail:
    """Drop a re-review that was not confirmed. Returns the voided review it came from."""
    try:
        previous = services.abandon_report_re_review(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            intake_id=intake_id,
        )
    except services.ReportIntakeInvalidStateError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if previous is None:
        raise HTTPException(status_code=404, detail="Report intake not found")
    return _report_intake_detail(previous)


@router.post(
    "/persons/{person_id}/reports",
    response_model=HealthReportDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_origin)],
)
def import_health_report(
    person_id: uuid.UUID,
    payload: Annotated[dict[str, Any], Body(...)],
    response: Response,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthReportDetail:
    try:
        result = services.import_health_report(
            database_session,
            owner_account_id=authenticated.account.id,
            person_id=person_id,
            raw_data=payload,
        )
    except reports_domain.InvalidReportSchemaError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except services.HealthReportIntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Health report data violated system integrity rules.",
        ) from exc

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )

    report, is_duplicate = result
    if is_duplicate:
        response.status_code = status.HTTP_200_OK

    return HealthReportDetail.model_validate(report)


@router.get(
    "/persons/{person_id}/reports",
    response_model=list[HealthReportSummary],
)
def list_health_reports(
    person_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> list[HealthReportSummary]:
    reports = services.list_health_reports(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
    )
    if reports is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Person not found",
        )
    return [HealthReportSummary.model_validate(report) for report in reports]


@router.get(
    "/persons/{person_id}/reports/{report_id}",
    response_model=HealthReportDetail,
)
def get_health_report(
    person_id: uuid.UUID,
    report_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_authenticated_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthReportDetail:
    report = services.get_health_report(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        report_id=report_id,
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found",
        )
    return HealthReportDetail.model_validate(report)


@router.post(
    "/persons/{person_id}/reports/{report_id}/confirm",
    response_model=HealthReportDetail,
    dependencies=[Depends(require_origin)],
)
def confirm_health_report(
    person_id: uuid.UUID,
    report_id: uuid.UUID,
    authenticated: Annotated[AuthenticatedSession, Depends(get_command_session)],
    database_session: Annotated[Session, Depends(get_database_session)],
) -> HealthReportDetail:
    report = services.confirm_health_report(
        database_session,
        owner_account_id=authenticated.account.id,
        person_id=person_id,
        report_id=report_id,
        now=datetime.now(UTC),
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found",
        )
    return HealthReportDetail.model_validate(report)
