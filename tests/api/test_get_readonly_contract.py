from __future__ import annotations

from conftest import DMLStatementObserver, register
from fastapi.testclient import TestClient
from healthy.presentation.api import router

GET_ROUTE_TEST_MATRIX: dict[str, tuple[str, str]] = {
    "/v1/session": (
        "database-backed",
        "test_person_ownership::test_repeated_gets_do_not_write_or_refresh",
    ),
    "/v1/persons": (
        "database-backed",
        "test_person_ownership::test_repeated_gets_do_not_write_or_refresh",
    ),
    "/v1/notification-capabilities": (
        "settings-only",
        "test_get_readonly_contract::test_settings_only_get_emits_no_dml",
    ),
    "/v1/persons/{person_id}": (
        "database-backed",
        "test_person_ownership::test_repeated_gets_do_not_write_or_refresh",
    ),
    "/v1/persons/{person_id}/metrics": (
        "database-backed",
        "test_health_metrics::test_repeated_gets_do_not_write_health_metrics",
    ),
    "/v1/persons/{person_id}/metrics/{metric_id}": (
        "database-backed",
        "test_health_metrics::test_repeated_gets_do_not_write_health_metrics",
    ),
    "/v1/persons/{person_id}/health-score": (
        "database-backed",
        "test_get_readonly_contract::test_derived_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/risk-alerts": (
        "database-backed",
        "test_get_readonly_contract::test_derived_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/action-recommendations": (
        "database-backed",
        "test_get_readonly_contract::test_derived_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/symptoms": (
        "database-backed",
        "test_symptom_logs::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/symptoms/{symptom_id}": (
        "database-backed",
        "test_symptom_logs::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/actions": (
        "database-backed",
        "test_health_actions::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/actions/{action_id}": (
        "database-backed",
        "test_health_actions::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/actions/{action_id}/reminder": (
        "database-backed",
        "test_health_action_reminders::test_reminder_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/reminders/due": (
        "database-backed",
        "test_health_action_reminders::test_reminder_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/actions/{action_id}/outcomes": (
        "database-backed",
        "test_health_action_outcomes::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/actions/{action_id}/outcomes/{outcome_id}": (
        "database-backed",
        "test_health_action_outcomes::test_repeated_gets_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/assistant/today": (
        "database-backed",
        "test_health_assistant_today::"
        "test_repeated_gets_are_stable_and_produce_zero_database_writes",
    ),
    "/v1/persons/{person_id}/history": (
        "database-backed",
        "test_health_history::test_history_get_is_zero_write_and_does_not_change_today_semantics",
    ),
    "/v1/persons/{person_id}/summary-export": (
        "database-backed",
        "test_summary_export::test_summary_export_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/analytics": (
        "database-backed",
        "test_health_analytics::test_analytics_get_is_zero_write",
    ),
    "/v1/persons/{person_id}/report-intakes": (
        "database-backed",
        "test_health_report_intakes::test_report_intake_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/report-intakes/{intake_id}": (
        "database-backed",
        "test_health_report_intakes::test_report_intake_gets_emit_no_dml_for_success_and_not_found",
    ),
    "/v1/persons/{person_id}/voided-records": (
        "database-backed",
        "test_void_records::test_voided_records_get_is_zero_write",
    ),
    "/v1/persons/{person_id}/reports": (
        "database-backed",
        "test_health_reports::test_repeated_gets_do_not_write_reports",
    ),
    "/v1/persons/{person_id}/reports/{report_id}": (
        "database-backed",
        "test_health_reports::test_repeated_gets_do_not_write_reports",
    ),
}


def test_get_route_matrix_matches_registered_routes() -> None:
    observed_get_routes = {
        route.path for route in router.routes if "GET" in (getattr(route, "methods", None) or set())
    }
    expected_get_routes = set(GET_ROUTE_TEST_MATRIX)
    database_backed_routes = {
        path
        for path, (category, _case) in GET_ROUTE_TEST_MATRIX.items()
        if category == "database-backed"
    }
    settings_only_routes = {
        path
        for path, (category, _case) in GET_ROUTE_TEST_MATRIX.items()
        if category == "settings-only"
    }

    assert len(expected_get_routes) == 26
    assert len(database_backed_routes) == 25
    assert settings_only_routes == {"/v1/notification-capabilities"}
    assert all(case for _category, case in GET_ROUTE_TEST_MATRIX.values())
    assert observed_get_routes == expected_get_routes


def test_dml_observer_detects_synthetic_insert_update_and_delete(
    dml_observer: DMLStatementObserver,
) -> None:
    with dml_observer.engine.begin() as connection:
        connection.exec_driver_sql("CREATE TEMP TABLE get_readonly_probe (value INTEGER)")
        try:
            with dml_observer.capture() as observed:
                connection.exec_driver_sql("INSERT INTO get_readonly_probe (value) VALUES (1)")
                connection.exec_driver_sql("UPDATE get_readonly_probe SET value = 2")
                connection.exec_driver_sql("DELETE FROM get_readonly_probe")
            assert observed == ["INSERT", "UPDATE", "DELETE"]
        finally:
            connection.exec_driver_sql("DROP TABLE get_readonly_probe")


def test_settings_only_get_emits_no_dml(
    client: TestClient,
    dml_observer: DMLStatementObserver,
) -> None:
    assert register(client).status_code == 201
    anonymous = TestClient(client.app, base_url="http://127.0.0.1:3000")

    with dml_observer.capture() as observed:
        first = client.get("/v1/notification-capabilities")
        repeated = client.get("/v1/notification-capabilities")
        unauthenticated = anonymous.get("/v1/notification-capabilities")

    assert first.status_code == repeated.status_code == 200
    assert first.json() == repeated.json()
    assert unauthenticated.status_code == 401
    assert observed == []


def test_derived_gets_emit_no_dml_for_success_and_not_found(
    client: TestClient,
    dml_observer: DMLStatementObserver,
) -> None:
    assert register(client).status_code == 201
    person_id = client.get("/v1/persons").json()[0]["id"]
    other = TestClient(client.app, base_url="http://127.0.0.1:3000")
    assert register(other, email="derived-readonly-other@example.com").status_code == 201
    anonymous = TestClient(client.app, base_url="http://127.0.0.1:3000")
    person_paths = [
        f"/v1/persons/{person_id}/health-score",
        f"/v1/persons/{person_id}/risk-alerts",
        f"/v1/persons/{person_id}/action-recommendations",
    ]
    missing_person_paths = [
        f"/v1/persons/00000000-0000-0000-0000-000000000000/{suffix}"
        for suffix in ("health-score", "risk-alerts", "action-recommendations")
    ]

    with dml_observer.capture() as observed:
        successful_reads = [
            response for path in person_paths for response in (client.get(path), client.get(path))
        ]
        missing_reads = [client.get(path) for path in missing_person_paths]
        foreign_reads = [other.get(path) for path in person_paths]
        unauthenticated_reads = [anonymous.get(path) for path in person_paths]

    assert all(response.status_code == 200 for response in successful_reads)
    assert all(response.status_code == 404 for response in missing_reads + foreign_reads)
    assert all(response.status_code == 401 for response in unauthenticated_reads)
    assert observed == []
