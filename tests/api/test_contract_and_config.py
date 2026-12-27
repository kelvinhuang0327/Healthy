from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from conftest import DATABASE_URL, ROOT
from healthy.infrastructure.config import Settings
from healthy.infrastructure.database import Database
from healthy.main import create_app
from sqlalchemy import inspect


def test_openapi_has_only_approved_product_endpoints_and_cookie_auth() -> None:
    document = create_app().openapi()
    assert set(document["paths"]) == {
        "/v1/accounts",
        "/v1/accounts/current/password",
        "/v1/sessions",
        "/v1/sessions/current",
        "/v1/session",
        "/v1/persons",
        "/v1/notification-capabilities",
        "/v1/persons/{person_id}",
        "/v1/persons/{person_id}/profile",
        "/v1/persons/{person_id}/metrics",
        "/v1/persons/{person_id}/metrics/{metric_id}",
        "/v1/persons/{person_id}/metrics/imports/csv",
        "/v1/persons/{person_id}/metrics/imports/apple-health",
        "/v1/persons/{person_id}/metrics/imports/apple-health/preview",
        "/v1/persons/{person_id}/health-score",
        "/v1/persons/{person_id}/risk-alerts",
        "/v1/persons/{person_id}/action-recommendations",
        "/v1/persons/{person_id}/action-recommendations/{recommendation_code}/accept",
        "/v1/persons/{person_id}/symptoms",
        "/v1/persons/{person_id}/symptoms/{symptom_id}",
        "/v1/persons/{person_id}/actions",
        "/v1/persons/{person_id}/actions/{action_id}",
        "/v1/persons/{person_id}/actions/{action_id}/complete",
        "/v1/persons/{person_id}/actions/{action_id}/reminder",
        "/v1/persons/{person_id}/actions/{action_id}/reminder/channels/email",
        "/v1/persons/{person_id}/actions/{action_id}/reminder/acknowledge",
        "/v1/persons/{person_id}/actions/{action_id}/reminder/snooze",
        "/v1/persons/{person_id}/actions/{action_id}/outcomes",
        "/v1/persons/{person_id}/actions/{action_id}/outcomes/{outcome_id}",
        "/v1/persons/{person_id}/reports",
        "/v1/persons/{person_id}/reports/{report_id}",
        "/v1/persons/{person_id}/reports/{report_id}/confirm",
        "/v1/persons/{person_id}/{collection}/{record_id}/void",
        "/v1/persons/{person_id}/{collection}/{record_id}/restore",
        "/v1/persons/{person_id}/voided-records",
        "/v1/persons/{person_id}/report-intakes",
        "/v1/persons/{person_id}/report-intakes/{intake_id}",
        "/v1/persons/{person_id}/report-intakes/{intake_id}/confirm",
        "/v1/persons/{person_id}/report-intakes/{intake_id}/retry",
        "/v1/persons/{person_id}/report-intakes/{intake_id}/re-review",
        "/v1/persons/{person_id}/report-intakes/{intake_id}/abandon",
        "/v1/persons/{person_id}/summary-export",
        "/v1/persons/{person_id}/assistant/today",
        "/v1/persons/{person_id}/reminders/due",
        "/v1/persons/{person_id}/history",
        "/v1/persons/{person_id}/analytics",
    }
    operations = {
        (method.upper(), path)
        for path, methods in document["paths"].items()
        for method in methods
        if method in {"get", "post", "put", "patch", "delete"}
    }
    assert operations == {
        ("POST", "/v1/accounts"),
        ("POST", "/v1/accounts/current/password"),
        ("POST", "/v1/sessions"),
        ("DELETE", "/v1/sessions/current"),
        ("GET", "/v1/session"),
        ("GET", "/v1/persons"),
        ("GET", "/v1/notification-capabilities"),
        ("POST", "/v1/persons"),
        ("GET", "/v1/persons/{person_id}"),
        ("PATCH", "/v1/persons/{person_id}/profile"),
        ("POST", "/v1/persons/{person_id}/metrics"),
        ("POST", "/v1/persons/{person_id}/metrics/imports/csv"),
        ("POST", "/v1/persons/{person_id}/metrics/imports/apple-health"),
        ("POST", "/v1/persons/{person_id}/metrics/imports/apple-health/preview"),
        ("GET", "/v1/persons/{person_id}/metrics"),
        ("GET", "/v1/persons/{person_id}/metrics/{metric_id}"),
        ("PUT", "/v1/persons/{person_id}/metrics/{metric_id}"),
        ("POST", "/v1/persons/{person_id}/{collection}/{record_id}/void"),
        ("POST", "/v1/persons/{person_id}/{collection}/{record_id}/restore"),
        ("GET", "/v1/persons/{person_id}/voided-records"),
        ("GET", "/v1/persons/{person_id}/health-score"),
        ("GET", "/v1/persons/{person_id}/risk-alerts"),
        ("GET", "/v1/persons/{person_id}/action-recommendations"),
        (
            "POST",
            "/v1/persons/{person_id}/action-recommendations/{recommendation_code}/accept",
        ),
        ("POST", "/v1/persons/{person_id}/symptoms"),
        ("GET", "/v1/persons/{person_id}/symptoms"),
        ("GET", "/v1/persons/{person_id}/symptoms/{symptom_id}"),
        ("PUT", "/v1/persons/{person_id}/symptoms/{symptom_id}"),
        ("POST", "/v1/persons/{person_id}/actions"),
        ("GET", "/v1/persons/{person_id}/actions"),
        ("GET", "/v1/persons/{person_id}/actions/{action_id}"),
        ("POST", "/v1/persons/{person_id}/actions/{action_id}/complete"),
        ("PUT", "/v1/persons/{person_id}/actions/{action_id}/reminder"),
        ("GET", "/v1/persons/{person_id}/actions/{action_id}/reminder"),
        ("DELETE", "/v1/persons/{person_id}/actions/{action_id}/reminder"),
        (
            "PUT",
            "/v1/persons/{person_id}/actions/{action_id}/reminder/channels/email",
        ),
        ("POST", "/v1/persons/{person_id}/actions/{action_id}/reminder/acknowledge"),
        ("POST", "/v1/persons/{person_id}/actions/{action_id}/reminder/snooze"),
        ("POST", "/v1/persons/{person_id}/actions/{action_id}/outcomes"),
        ("GET", "/v1/persons/{person_id}/actions/{action_id}/outcomes"),
        (
            "GET",
            "/v1/persons/{person_id}/actions/{action_id}/outcomes/{outcome_id}",
        ),
        ("POST", "/v1/persons/{person_id}/reports"),
        ("GET", "/v1/persons/{person_id}/reports"),
        ("GET", "/v1/persons/{person_id}/reports/{report_id}"),
        ("POST", "/v1/persons/{person_id}/reports/{report_id}/confirm"),
        ("POST", "/v1/persons/{person_id}/report-intakes"),
        ("GET", "/v1/persons/{person_id}/report-intakes"),
        ("GET", "/v1/persons/{person_id}/report-intakes/{intake_id}"),
        ("PATCH", "/v1/persons/{person_id}/report-intakes/{intake_id}"),
        ("POST", "/v1/persons/{person_id}/report-intakes/{intake_id}/confirm"),
        ("POST", "/v1/persons/{person_id}/report-intakes/{intake_id}/retry"),
        ("POST", "/v1/persons/{person_id}/report-intakes/{intake_id}/re-review"),
        ("POST", "/v1/persons/{person_id}/report-intakes/{intake_id}/abandon"),
        ("GET", "/v1/persons/{person_id}/summary-export"),
        ("GET", "/v1/persons/{person_id}/assistant/today"),
        ("GET", "/v1/persons/{person_id}/reminders/due"),
        ("GET", "/v1/persons/{person_id}/history"),
        ("GET", "/v1/persons/{person_id}/analytics"),
    }

    security_schemes = document["components"]["securitySchemes"]
    assert security_schemes == {
        "CookieSession": {
            "type": "apiKey",
            "description": "Opaque server-managed session cookie.",
            "in": "cookie",
            "name": "healthy_session",
        }
    }
    assert "bearer" not in str(document).casefold()


def test_production_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HEALTHY_ENV", "production")
    monkeypatch.setenv("HEALTHY_DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("HEALTHY_ALLOWED_ORIGINS", "https://healthy.example")
    monkeypatch.setenv("HEALTHY_CSRF_SECRET", os.urandom(32).hex())
    monkeypatch.setenv("HEALTHY_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="secure session cookies"):
        Settings.from_env()


@pytest.mark.parametrize(
    "database_url",
    ["sqlite:///:memory:", "sqlite+pysqlite:///:memory:"],
)
def test_settings_accepts_supported_sqlite_database_urls(
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
) -> None:
    monkeypatch.setenv("HEALTHY_DATABASE_URL", database_url)

    settings = Settings.from_env()

    assert settings.database_url == database_url


def test_settings_rejects_postgresql_application_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "HEALTHY_DATABASE_URL",
        "postgresql+psycopg://127.0.0.1:1/healthy",
    )

    with pytest.raises(RuntimeError, match="must use SQLite"):
        Settings.from_env()


def test_alembic_rejects_postgresql_application_url_before_engine_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "HEALTHY_DATABASE_URL",
        "postgresql+psycopg://127.0.0.1:1/healthy",
    )
    monkeypatch.setattr(
        "sqlalchemy.engine_from_config",
        lambda *_args, **_kwargs: pytest.fail("Alembic attempted to create a PostgreSQL engine"),
    )
    alembic_config = Config(str(ROOT / "migrations" / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(ROOT / "migrations"))

    with pytest.raises(RuntimeError, match="must use SQLite"):
        command.upgrade(alembic_config, "head")


def test_migration_created_required_database_constraints_and_indexes(database: Database) -> None:
    inspector = inspect(database.engine)
    assert set(inspector.get_table_names()) >= {
        "alembic_version",
        "accounts",
        "sessions",
        "persons",
        "health_metrics",
        "symptom_logs",
        "health_actions",
        "health_action_outcomes",
        "health_action_reminders",
        "report_intakes",
        "report_intake_observations",
    }
    assert {index["name"] for index in inspector.get_indexes("persons")} >= {
        "ix_persons_owner_account_id",
        "uq_persons_one_default_per_account",
    }
    assert {
        foreign_key["referred_table"] for foreign_key in inspector.get_foreign_keys("persons")
    } == {"accounts"}
    assert {constraint["name"] for constraint in inspector.get_check_constraints("persons")} >= {
        "ck_persons_default_relationship_self"
    }
    assert {index["name"] for index in inspector.get_indexes("health_metrics")} >= {
        "ix_health_metrics_person_id",
        "uq_health_metrics_person_source_fingerprint",
    }
    assert {
        constraint["name"] for constraint in inspector.get_unique_constraints("health_metrics")
    } >= {"uq_health_metrics_person_source_record_fingerprint"}
    sleep_column = next(
        column
        for column in inspector.get_columns("health_metrics")
        if column["name"] == "sleep_hours"
    )
    assert sleep_column["nullable"] is True
    assert sleep_column["type"].precision == 4
    assert sleep_column["type"].scale == 2
    health_metric_foreign_keys = inspector.get_foreign_keys("health_metrics")
    assert {foreign_key["referred_table"] for foreign_key in health_metric_foreign_keys} == {
        "persons"
    }
    assert {
        foreign_key["options"].get("ondelete") for foreign_key in health_metric_foreign_keys
    } == {"CASCADE"}
    assert {
        constraint["name"] for constraint in inspector.get_check_constraints("health_metrics")
    } == {
        "ck_health_metrics_bp_pairing",
        "ck_health_metrics_at_least_one_value",
        "ck_health_metrics_systolic_bp_mm_hg_bounds",
        "ck_health_metrics_diastolic_bp_mm_hg_bounds",
        "ck_health_metrics_heart_rate_bpm_bounds",
        "ck_health_metrics_steps_bounds",
        "ck_health_metrics_weight_kg_bounds",
        "ck_health_metrics_blood_glucose_mg_dl_bounds",
        "ck_health_metrics_source_type_allowed",
        "ck_health_metrics_source_record_consistent",
        "ck_health_metrics_source_record_fingerprint_length",
    }
    assert {index["name"] for index in inspector.get_indexes("symptom_logs")} >= {
        "ix_symptom_logs_person_id",
        "ix_symptom_logs_person_timeline",
    }
    symptom_foreign_keys = inspector.get_foreign_keys("symptom_logs")
    assert {foreign_key["referred_table"] for foreign_key in symptom_foreign_keys} == {"persons"}
    assert {foreign_key["options"].get("ondelete") for foreign_key in symptom_foreign_keys} == {
        "CASCADE"
    }
    assert {
        constraint["name"] for constraint in inspector.get_check_constraints("symptom_logs")
    } == {
        "ck_symptom_logs_symptom_length",
        "ck_symptom_logs_symptom_trimmed",
        "ck_symptom_logs_severity_bounds",
        "ck_symptom_logs_duration_minutes_minimum",
        "ck_symptom_logs_estimated_duration_days_bounds",
        "ck_symptom_logs_note_length",
    }
    assert {index["name"] for index in inspector.get_indexes("health_actions")} >= {
        "ix_health_actions_person_id",
        "ix_health_actions_person_timeline",
    }
    health_action_foreign_keys = inspector.get_foreign_keys("health_actions")
    assert {foreign_key["referred_table"] for foreign_key in health_action_foreign_keys} == {
        "persons"
    }
    assert {
        foreign_key["options"].get("ondelete") for foreign_key in health_action_foreign_keys
    } == {"CASCADE"}
    assert {
        constraint["name"] for constraint in inspector.get_check_constraints("health_actions")
    } == {
        "ck_health_actions_title_length",
        "ck_health_actions_title_trimmed",
        "ck_health_actions_status_allowed",
        "ck_health_actions_status_completion_consistent",
        "ck_health_actions_description_length",
        "ck_health_actions_origin_type_allowed",
        "ck_health_actions_recommendation_fingerprint_length",
        "ck_health_actions_recommendation_provenance_consistent",
    }
    assert {index["name"] for index in inspector.get_indexes("health_actions")} >= {
        "uq_health_actions_person_recommendation_fingerprint"
    }
    assert {column["name"] for column in inspector.get_columns("health_action_outcomes")} == {
        "id",
        "action_id",
        "note",
        "observed_at",
        "created_at",
    }
    assert {index["name"] for index in inspector.get_indexes("health_action_outcomes")} >= {
        "ix_health_action_outcomes_action_id",
        "ix_health_action_outcomes_action_timeline",
    }
    health_action_outcome_foreign_keys = inspector.get_foreign_keys("health_action_outcomes")
    assert {
        foreign_key["referred_table"] for foreign_key in health_action_outcome_foreign_keys
    } == {"health_actions"}
    assert {
        foreign_key["options"].get("ondelete") for foreign_key in health_action_outcome_foreign_keys
    } == {"CASCADE"}
    assert {
        constraint["name"]
        for constraint in inspector.get_check_constraints("health_action_outcomes")
    } == {
        "ck_health_action_outcomes_note_length",
        "ck_health_action_outcomes_note_trimmed",
    }
    assert {column["name"] for column in inspector.get_columns("health_action_reminders")} == {
        "id",
        "action_id",
        "timezone_name",
        "local_time",
        "email_enabled",
        "snoozed_until",
        "last_acknowledged_local_date",
        "created_at",
        "updated_at",
    }
    assert {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("health_action_reminders")
    } >= {"uq_health_action_reminders_action_id"}
    health_action_reminder_foreign_keys = inspector.get_foreign_keys("health_action_reminders")
    assert {
        foreign_key["referred_table"] for foreign_key in health_action_reminder_foreign_keys
    } == {"health_actions"}
    assert {
        foreign_key["options"].get("ondelete")
        for foreign_key in health_action_reminder_foreign_keys
    } == {"CASCADE"}
    assert set(inspector.get_table_names()) >= {"notification_deliveries"}
    notification_columns = {
        column["name"] for column in inspector.get_columns("notification_deliveries")
    }
    assert notification_columns == {
        "id",
        "reminder_id",
        "channel",
        "reminder_local_date",
        "status",
        "attempt_count",
        "claimed_at",
        "sent_at",
        "failed_at",
        "failure_code",
        "created_at",
        "updated_at",
    }
    assert {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("notification_deliveries")
    } >= {"uq_notification_deliveries_reminder_channel_local_date"}
    assert {
        constraint["name"]
        for constraint in inspector.get_check_constraints("notification_deliveries")
    } >= {
        "ck_notification_deliveries_channel_allowed",
        "ck_notification_deliveries_status_allowed",
        "ck_notification_deliveries_attempt_count_nonnegative",
        "ck_notification_deliveries_sent_requires_sent_at",
        "ck_notification_deliveries_failed_requires_failed_at",
        "ck_notification_deliveries_sending_requires_claimed_at",
    }

    report_intake_columns = {column["name"] for column in inspector.get_columns("report_intakes")}
    assert report_intake_columns == {
        "id",
        "person_id",
        "source_filename",
        "source_name",
        "file_sha256",
        "media_type",
        "extraction_method",
        "parser_version",
        "page_count",
        "extracted_character_count",
        "status",
        "pending_review",
        "reported_at",
        "error_message",
        "report_id",
        "previous_intake_id",
        "created_at",
        "updated_at",
        "confirmed_at",
    }
    # Uniqueness that leaves room for a re-review: one active report and one open chain.
    unique_indexes = {
        index["name"]: (index["column_names"], str(index["dialect_options"].get("sqlite_where")))
        for table in ("health_reports", "report_intakes")
        for index in inspector.get_indexes(table)
        if index["unique"]
    }
    assert unique_indexes == {
        "uq_health_reports_person_active_sha256": (
            ["person_id", "canonical_sha256"],
            "voided_at IS NULL",
        ),
        "uq_report_intakes_person_file_first_review": (
            ["person_id", "file_sha256"],
            "previous_intake_id IS NULL",
        ),
        "uq_report_intakes_previous_intake_id": (["previous_intake_id"], "None"),
    }
    assert {
        constraint["name"] for constraint in inspector.get_check_constraints("report_intakes")
    } >= {
        "ck_report_intakes_ck_report_intakes_status",
        "ck_report_intakes_ck_report_intakes_pending_review_consistent",
        "ck_report_intakes_ck_report_intakes_confirmed_requires_report",
    }
    report_intake_foreign_keys = inspector.get_foreign_keys("report_intakes")
    assert {foreign_key["referred_table"] for foreign_key in report_intake_foreign_keys} == {
        "health_reports",
        "persons",
        "report_intakes",
    }
    assert {
        foreign_key["options"].get("ondelete") for foreign_key in report_intake_foreign_keys
    } == {
        "CASCADE",
    }
    assert {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("report_intake_observations")
    } >= {"uq_report_intake_observations_intake_ordinal"}
    assert {
        constraint["name"]
        for constraint in inspector.get_check_constraints("report_intake_observations")
    } >= {
        "ck_report_intake_observations_ck_report_intake_observations_at_least_one_value",
        "ck_report_intake_observations_ck_report_intake_observations_confidence_bounds",
    }


def test_runtime_never_auto_creates_schema() -> None:
    api_root = Path(__file__).resolve().parents[2] / "apps" / "api"
    source = "\n".join(path.read_text(encoding="utf-8") for path in api_root.rglob("*.py"))
    forbidden = "create" + "_all"
    assert forbidden not in source


def test_external_csv_import_request_body_contract() -> None:
    document = create_app().openapi()
    operation = document["paths"]["/v1/persons/{person_id}/metrics/imports/csv"]["post"]
    assert "requestBody" in operation
    request_body = operation["requestBody"]
    assert request_body.get("required") is True
    assert "text/csv" in request_body.get("content", {})
    schema = request_body["content"]["text/csv"].get("schema", {})
    assert schema.get("type") == "string"
