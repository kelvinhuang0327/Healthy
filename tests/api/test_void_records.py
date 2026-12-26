from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from conftest import ORIGIN, ROOT, DMLStatementObserver, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.infrastructure.database import Database
from sqlalchemy import text
from test_health_report_intakes import _upload_pdf

NOW = datetime.now(UTC).replace(microsecond=0)
MISSING_ID = "00000000-0000-0000-0000-000000000000"
COLLECTIONS = ("metrics", "symptoms", "reports")
TABLES = {"metrics": "health_metrics", "symptoms": "symptom_logs", "reports": "health_reports"}

READERS = {
    "history": "history",
    "trend": "analytics?days=365",
    "score": "health-score",
    "alerts": "risk-alerts",
    "recommendations": "action-recommendations",
    "today": "assistant/today",
    "export": "summary-export",
}
# Trends, alerts and recommendations have never used symptoms.
READERS_USING = {
    "metrics": set(READERS),
    "symptoms": {"history", "score", "today", "export"},
    "reports": set(READERS),
}


def _days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def _person_id(client: TestClient) -> str:
    return client.get("/v1/persons").json()[0]["id"]


def _post(client: TestClient, path: str, body: object = None, *, status: int = 201) -> Any:
    response = client.post(path, headers=csrf_headers(client), json=body)
    assert response.status_code == status, response.text
    return response.json()


def _create_metric(client: TestClient, person_id: str, days: int, **values: object) -> str:
    body = {"recorded_at": _days_ago(days), **values}
    return _post(client, f"/v1/persons/{person_id}/metrics", body)["id"]


def _create_symptom(client: TestClient, person_id: str, days: int, **values: object) -> str:
    body = {"occurred_at": _days_ago(days), "severity": 2, **values}
    return _post(client, f"/v1/persons/{person_id}/symptoms", body)["id"]


def _report_body(days: int, source_name: str, alt: float) -> dict[str, object]:
    observation = {"code": "ALT", "display_name": "ALT", "value_numeric": alt, "unit": "U/L"}
    return {
        "schema_version": "healthy.health-report.v1",
        "source_name": source_name,
        "reported_at": _days_ago(days),
        "observations": [{**observation, "observed_at": _days_ago(days)}],
    }


def _create_report(client: TestClient, person_id: str, body: dict[str, object]) -> str:
    report_id = _post(client, f"/v1/persons/{person_id}/reports", body)["id"]
    _post(client, f"/v1/persons/{person_id}/reports/{report_id}/confirm", status=200)
    return report_id


def _create_wrong_record(client: TestClient, person_id: str, collection: str) -> str:
    """Create the newest record of its type, wrong enough to change every reader."""
    if collection == "metrics":
        return _create_metric(
            client,
            person_id,
            1,
            weight_kg=190,
            systolic_bp_mm_hg=195,
            diastolic_bp_mm_hg=125,
            note="WRONG-RECORD",
        )
    if collection == "symptoms":
        return _create_symptom(
            client, person_id, 1, symptom="WRONG-RECORD", severity=5, estimated_duration_days=60
        )
    return _create_report(client, person_id, _report_body(1, "WRONG-RECORD", 400))


def _create_correct_records(client: TestClient, person_id: str) -> None:
    for days, weight in ((12, 70), (9, 70.2), (6, 69.9), (3, 70.1)):
        _create_metric(
            client,
            person_id,
            days,
            weight_kg=weight,
            systolic_bp_mm_hg=118,
            diastolic_bp_mm_hg=76,
        )
    _create_symptom(client, person_id, 4, symptom="Fatigue")
    for days in (300, 200, 100):
        _create_report(client, person_id, _report_body(days, "Correct Lab", 20))


def _read(client: TestClient, person_id: str, reader: str) -> str:
    response = client.get(f"/v1/persons/{person_id}/{READERS[reader]}")
    assert response.status_code == 200
    if reader == "export":
        return re.sub(r"產生時間：</strong>[^<]*", "", response.text)
    body = response.json()
    if reader == "today":
        del body["generated_at"]
    return json.dumps(body, sort_keys=True)


def _stored_row(database: Database, collection: str, record_id: str) -> dict[str, Any]:
    with database.engine.connect() as connection:
        row = connection.execute(
            text(f"SELECT * FROM {TABLES[collection]} WHERE id = :id"),  # noqa: S608
            {"id": record_id.replace("-", "")},
        ).one()
    return dict(row._mapping)


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("collection", COLLECTIONS)
def test_void_removes_a_record_from_every_reader_and_restore_brings_it_back(
    client: TestClient, database: Database, collection: str, reader: str
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    _create_correct_records(client, person_id)
    before = _read(client, person_id, reader)

    record_id = _create_wrong_record(client, person_id, collection)
    stored = _stored_row(database, collection, record_id)
    with_record = _read(client, person_id, reader)
    # Prove the reader reacts to this record, so an equal result later means something.
    assert (with_record != before) is (reader in READERS_USING[collection])

    record = f"/v1/persons/{person_id}/{collection}/{record_id}"
    _post(client, f"{record}/void", status=200)
    voided = _read(client, person_id, reader)
    assert voided == before
    assert record_id not in voided
    assert "WRONG-RECORD" not in voided

    _post(client, f"{record}/restore", status=200)
    assert _read(client, person_id, reader) == with_record
    assert _stored_row(database, collection, record_id) == stored


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_voided_record_is_listed_only_as_voided_and_cannot_be_opened_or_changed(
    client: TestClient, collection: str
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    record_id = _create_wrong_record(client, person_id, collection)
    base = f"/v1/persons/{person_id}"
    record = f"{base}/{collection}/{record_id}"
    original = client.get(record).json()

    _post(client, f"{record}/void", status=200)

    assert client.get(f"{base}/{collection}").json() == []
    assert client.get(record).status_code == 404
    if collection == "reports":
        changed = client.post(f"{record}/confirm", headers=csrf_headers(client))
    else:
        changed = client.put(record, headers=csrf_headers(client), json=original)
    assert changed.status_code == 404
    listed = client.get(f"{base}/voided-records").json()
    assert {name: [row["id"] for row in rows] for name, rows in listed.items()} == {
        name: [record_id] if name == collection else [] for name in COLLECTIONS
    }
    assert listed[collection][0]["voided_at"] is not None

    _post(client, f"{record}/restore", status=200)
    assert client.get(record).json() == original
    assert client.get(f"{base}/voided-records").json() == {name: [] for name in COLLECTIONS}


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_repeating_void_or_restore_changes_nothing(client: TestClient, collection: str) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    record_id = _create_wrong_record(client, person_id, collection)
    record = f"/v1/persons/{person_id}/{collection}/{record_id}"

    first = _post(client, f"{record}/void", status=200)
    assert first == {"collection": collection, "id": record_id, "voided_at": first["voided_at"]}
    assert first["voided_at"] is not None
    assert _post(client, f"{record}/void", status=200) == first

    restored = _post(client, f"{record}/restore", status=200)
    assert restored == {"collection": collection, "id": record_id, "voided_at": None}
    assert _post(client, f"{record}/restore", status=200) == restored


@pytest.mark.parametrize("action", ["void", "restore"])
@pytest.mark.parametrize("collection", COLLECTIONS)
def test_void_and_restore_require_the_owner_a_session_and_csrf(
    client: TestClient, database: Database, collection: str, action: str
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    record_id = _create_wrong_record(client, person_id, collection)
    record = f"/v1/persons/{person_id}/{collection}/{record_id}"
    if action == "restore":
        _post(client, f"{record}/void", status=200)
    stored = _stored_row(database, collection, record_id)

    other = TestClient(client.app, base_url=ORIGIN)
    assert register(other, email="void-other@example.com").status_code == 201
    other_person_id = _person_id(other)
    anonymous = TestClient(client.app, base_url=ORIGIN)
    own = csrf_headers(client)
    foreign = csrf_headers(other)
    attempts: list[tuple[TestClient, str, dict[str, str], int]] = [
        (other, f"{record}/{action}", foreign, 404),
        # Someone else's record id under the caller's own Person.
        (
            other,
            f"/v1/persons/{other_person_id}/{collection}/{record_id}/{action}",
            foreign,
            404,
        ),
        (anonymous, f"{record}/{action}", {"Origin": ORIGIN}, 401),
        (client, f"{record}/{action}", {"Origin": ORIGIN}, 403),
        (client, f"{record}/{action}", {**own, "Origin": "https://attacker.example"}, 403),
        (client, f"/v1/persons/{person_id}/{collection}/{MISSING_ID}/{action}", own, 404),
        (client, f"/v1/persons/{person_id}/actions/{record_id}/{action}", own, 422),
    ]
    for caller, path, headers, expected in attempts:
        assert caller.post(path, headers=headers).status_code == expected, path
    assert _stored_row(database, collection, record_id) == stored


def test_voided_records_get_is_zero_write(
    client: TestClient, dml_observer: DMLStatementObserver
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    record_id = _create_wrong_record(client, person_id, "metrics")
    _post(client, f"/v1/persons/{person_id}/metrics/{record_id}/void", status=200)
    other = TestClient(client.app, base_url=ORIGIN)
    assert register(other, email="voided-list-other@example.com").status_code == 201
    anonymous = TestClient(client.app, base_url=ORIGIN)
    path = f"/v1/persons/{person_id}/voided-records"

    with dml_observer.capture() as statements:
        first = client.get(path)
        repeated = client.get(path)
        missing = client.get(f"/v1/persons/{MISSING_ID}/voided-records")
        foreign = other.get(path)
        unauthenticated = anonymous.get(path)

    assert first.status_code == repeated.status_code == 200
    assert first.json() == repeated.json()
    assert missing.status_code == foreign.status_code == 404
    assert unauthenticated.status_code == 401
    assert statements == []


def test_importing_the_same_csv_again_keeps_voided_rows_voided(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    base = f"/v1/persons/{person_id}"
    # The wrong row appears twice, so both copies must be explained as voided.
    csv_payload = (
        "recorded_at,weight_kg\n"
        "2026-08-01T08:00:00Z,70\n"
        "2026-08-02T08:00:00Z,190\n"
        "2026-08-02T08:00:00Z,190\n"
        "2026-08-03T08:00:00Z,70.2\n"
    )

    def import_csv() -> dict[str, object]:
        response = client.post(
            f"{base}/metrics/imports/csv",
            headers={**csrf_headers(client), "Content-Type": "text/csv"},
            content=csv_payload,
        )
        assert response.status_code == 200
        summary = response.json()
        assert (
            summary["imported_count"] + summary["duplicate_count"] + summary["voided_skipped_count"]
            == summary["total_rows"]
        )
        return summary

    def weights() -> list[float]:
        return [row["weight_kg"] for row in client.get(f"{base}/metrics").json()]

    first = import_csv()
    assert (first["imported_count"], first["voided_skipped_count"]) == (3, 0)
    wrong = client.get(f"{base}/metrics").json()[1]
    assert wrong["weight_kg"] == 190
    # An edited row is still the same imported row.
    edited = client.put(
        f"{base}/metrics/{wrong['id']}",
        headers=csrf_headers(client),
        json={"recorded_at": wrong["recorded_at"], "weight_kg": 19},
    )
    assert edited.status_code == 200
    _post(client, f"{base}/metrics/{wrong['id']}/void", status=200)

    again = import_csv()
    assert again["imported_count"] == 0
    assert again["duplicate_count"] == 2
    assert again["voided_skipped_count"] == 2
    assert weights() == [70.2, 70]
    assert [row["id"] for row in client.get(f"{base}/voided-records").json()["metrics"]] == [
        wrong["id"]
    ]

    _post(client, f"{base}/metrics/{wrong['id']}/restore", status=200)
    after_restore = import_csv()
    assert (after_restore["imported_count"], after_restore["voided_skipped_count"]) == (0, 0)
    assert weights() == [70.2, 19, 70]


REPORT_LINES = ["Source: Synthetic Lab", "Report Date: 2026-09-01", "Glucose: 920 mg/dL"]


def _reimport_json(client: TestClient, person_id: str) -> tuple[str, Callable[[], str | None]]:
    body = _report_body(1, "Synthetic Lab", 400)
    report_id = _create_report(client, person_id, body)

    def again() -> str | None:
        response = _post(client, f"/v1/persons/{person_id}/reports", body, status=200)
        assert response["id"] == report_id
        return response["voided_at"]

    return report_id, again


def _reimport_file(client: TestClient, person_id: str) -> tuple[str, Callable[[], str | None]]:
    intake = _upload_pdf(client, person_id, REPORT_LINES).json()
    path = f"/v1/persons/{person_id}/report-intakes/{intake['id']}"
    confirmed = _post(client, f"{path}/confirm", status=200)
    assert confirmed["report_voided_at"] is None

    def again() -> str | None:
        stored = client.get(path).json()
        response = _upload_pdf(client, person_id, REPORT_LINES, filename="renamed.pdf")
        if stored["report_voided_at"] is None:
            assert response.status_code == 200
            assert response.json() == stored
        else:
            # A voided report's file opens a new review. The report itself stays voided.
            assert response.status_code == 201
            assert response.json()["previous_intake_id"] == intake["id"]
            assert response.json()["status"] == "pending_review"
            review = f"/v1/persons/{person_id}/report-intakes/{response.json()['id']}"
            assert _post(client, f"{review}/abandon", status=200) == stored
        # Confirming again reports the same state instead of bringing the report back.
        assert _post(client, f"{path}/confirm", status=200) == stored
        listed = client.get(f"/v1/persons/{person_id}/report-intakes").json()
        assert [row["report_voided_at"] for row in listed] == [stored["report_voided_at"]]
        return stored["report_voided_at"]

    return confirmed["report_id"], again


def _reimport_other_file(
    client: TestClient, person_id: str
) -> tuple[str, Callable[[], str | None]]:
    """A different file with the same results becomes the same report."""
    first = _upload_pdf(client, person_id, REPORT_LINES).json()
    path = f"/v1/persons/{person_id}/report-intakes"
    report_id = _post(client, f"{path}/{first['id']}/confirm", status=200)["report_id"]

    def again() -> str | None:
        other = _upload_pdf(client, person_id, [*REPORT_LINES, "Page 1"])
        confirmed = _post(client, f"{path}/{other.json()['id']}/confirm", status=200)
        assert confirmed["report_id"] == report_id
        return confirmed["report_voided_at"]

    return report_id, again


@pytest.mark.parametrize("prepare", [_reimport_json, _reimport_file, _reimport_other_file])
def test_adding_the_same_report_again_keeps_it_voided(
    client: TestClient,
    prepare: Callable[[TestClient, str], tuple[str, Callable[[], str | None]]],
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    report_id, add_again = prepare(client, person_id)
    base = f"/v1/persons/{person_id}"
    history = client.get(f"{base}/history").json()
    assert len(history) == 1

    voided_at = _post(client, f"{base}/reports/{report_id}/void", status=200)["voided_at"]
    assert client.get(f"{base}/history").json() == []

    assert add_again() == voided_at
    assert client.get(f"{base}/reports").json() == []
    assert client.get(f"{base}/history").json() == []

    _post(client, f"{base}/reports/{report_id}/restore", status=200)
    assert add_again() is None
    assert client.get(f"{base}/history").json() == history


def test_migration_keeps_rows_and_refuses_to_bring_voided_rows_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'void.db'}"
    monkeypatch.setenv("HEALTHY_DATABASE_URL", database_url)
    config = Config(str(ROOT / "migrations" / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "20260910_0017")
    with Database(database_url) as database:

        def execute(statement: str, **values: str) -> None:
            with database.engine.begin() as connection:
                connection.execute(text(statement), values)

        def rows(table: str) -> list[dict[str, Any]]:
            with database.engine.connect() as connection:
                return [
                    dict(row._mapping)
                    for row in connection.execute(
                        text(
                            f"SELECT * FROM {table}"  # noqa: S608
                        )
                    )
                ]

        execute(
            "INSERT INTO accounts (id, normalized_email, password_hash, status)"
            " VALUES ('a', 'void@example.com', 'x', 'active')"
        )
        execute(
            "INSERT INTO persons (id, owner_account_id, display_name, relationship, is_default)"
            " VALUES ('p', 'a', 'P', 'self', 1)"
        )
        execute(
            "INSERT INTO health_metrics (id, person_id, recorded_at, weight_kg, source_type,"
            " source_record_fingerprint)"
            " VALUES ('m', 'p', '2026-08-01', 70.25, 'external_csv', :fingerprint)",
            fingerprint="a" * 64,
        )
        execute(
            "INSERT INTO symptom_logs (id, person_id, symptom, occurred_at, severity)"
            " VALUES ('s', 'p', 'Fatigue', '2026-08-01', 2)"
        )
        execute(
            "INSERT INTO health_reports (id, person_id, schema_version, source_name, reported_at,"
            " canonical_sha256, status) VALUES ('r', 'p', 'v1', 'Lab', '2026-08-01',"
            " :sha256, 'confirmed')",
            sha256="b" * 64,
        )
        original = {table: rows(table) for table in TABLES.values()}

        command.upgrade(config, "head")
        for table in TABLES.values():
            assert rows(table) == [{**original[table][0], "voided_at": None}]

        for table in TABLES.values():
            execute(f"UPDATE {table} SET voided_at = '2026-12-26'")  # noqa: S608
            upgraded = {name: rows(name) for name in TABLES.values()}
            with pytest.raises(RuntimeError, match="VOIDED_RECORDS_DOWNGRADE_BLOCKED"):
                command.downgrade(config, "20260910_0017")
            assert {name: rows(name) for name in TABLES.values()} == upgraded
            execute(f"UPDATE {table} SET voided_at = NULL")  # noqa: S608

        command.downgrade(config, "20260910_0017")
        assert {table: rows(table) for table in TABLES.values()} == original
