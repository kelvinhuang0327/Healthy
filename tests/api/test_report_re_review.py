"""A voided report's file can be reviewed again, and only one of its reports counts."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from conftest import ORIGIN, ROOT, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.domain import report_intakes as parser
from healthy.infrastructure.database import Database
from healthy.infrastructure.repositories import HealthReportRepository, ReportIntakeRepository
from sqlalchemy import inspect, text
from test_health_report_intakes import _person_id, _upload_pdf

REPORT_DATE = (datetime.now(UTC) - timedelta(days=20)).date().isoformat()
# The report says 25. The first review confirms a misread 250.
LINES = ["Source: Synthetic Lab", f"Report Date: {REPORT_DATE}", "ALT: 25 U/L (0-40)"]
ONLY_VOIDED = "Only voided reports can be reviewed again."
OTHER_ACTIVE = "Another report from the same file is active. Void it first."
RESTORE_REFUSED = "A newer report from the same file is active. Void it before restoring this one."
NOT_KEPT = "The original file is not kept. Upload the same file to review it again."
NOT_ABANDONABLE = "Only a re-review in progress can be abandoned."


class Reports:
    """The report requests of one person, and what counts for them."""

    def __init__(self, client: TestClient, person_id: str) -> None:
        self.client = client
        self.base = f"/v1/persons/{person_id}"
        self.person_id = person_id

    def post(self, path: str, status: int = 200) -> Any:
        response = self.client.post(f"{self.base}/{path}", headers=csrf_headers(self.client))
        assert response.status_code == status, response.text
        return response.json()

    def refused(self, path: str, message: str) -> None:
        assert self.post(path, 409) == {"detail": message}

    def upload(self, status: int, lines: list[str] = LINES) -> dict[str, Any]:
        response = _upload_pdf(self.client, self.person_id, lines)
        assert response.status_code == status, response.text
        return response.json()

    def edit(self, intake: dict[str, Any], value: float) -> None:
        kept = ("id", "code", "display_name", "unit", "reference_range", "observed_at")
        row = {name: intake["observations"][0][name] for name in kept}
        response = self.client.patch(
            f"{self.base}/report-intakes/{intake['id']}",
            headers=csrf_headers(self.client),
            json={"observations": [{**row, "value_numeric": value}]},
        )
        assert response.status_code == 200, response.text

    def confirm(self, intake: dict[str, Any], value: float | None = None) -> dict[str, Any]:
        if value is not None:
            self.edit(intake, value)
        return self.post(f"report-intakes/{intake['id']}/confirm")

    def void(self, intake: dict[str, Any]) -> None:
        self.post(f"reports/{intake['report_id']}/void")

    def voided_misread(self) -> dict[str, Any]:
        """Confirm 250 by mistake, then void that report."""
        first = self.confirm(self.upload(201), 250)
        self.void(first)
        return first

    def intake(self, intake_id: str) -> dict[str, Any]:
        response = self.client.get(f"{self.base}/report-intakes/{intake_id}")
        assert response.status_code == 200
        return response.json()

    def intakes(self) -> list[dict[str, Any]]:
        return self.client.get(f"{self.base}/report-intakes").json()

    def counted(self) -> dict[str, Any]:
        """The ALT value in every place that shows or calculates with reports."""

        def read(path: str) -> Any:
            response = self.client.get(f"{self.base}/{path}")
            assert response.status_code == 200
            return response.json()

        labs = read("analytics?days=365")["lab_trends"]
        score = read("health-score")
        return {
            "trend": [point["value"] for lab in labs for point in lab["series"]],
            "history": [item["primary_value"] for item in read("history")],
            "alerts": [alert["rule_code"] for alert in read("risk-alerts")["alerts"]],
            "score": (score["score"], score["data_points"]),
            "active reports": len(read("reports")),
        }


@pytest.fixture
def reports(client: TestClient) -> Reports:
    assert register(client).status_code == 201
    return Reports(client, _person_id(client))


NOTHING = {
    "trend": [],
    "history": [],
    "alerts": [],
    "score": (100, 0),
    "active reports": 0,
}


def test_a_confirmed_re_review_replaces_the_voided_report(reports: Reports) -> None:
    first = reports.confirm(reports.upload(201), 250)
    assert reports.counted() == {
        "trend": [250],
        "history": ["250"],
        "alerts": ["LIVER_ALT_HIGH"],
        "score": (93, 1),
        "active reports": 1,
    }
    reports.void(first)
    assert reports.counted() == NOTHING

    again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
    # The new review starts from what was reviewed last, and does not count yet.
    assert again["status"] == "pending_review"
    assert again["id"] != first["id"]
    assert again["report_id"] is None
    same = ("source_filename", "source_name", "file_sha256", "reported_at", "parser_metadata")
    assert {name: again[name] for name in same} == {name: first[name] for name in same}
    copied = ("code", "display_name", "value_numeric", "unit", "reference_range", "observed_at")
    copied += ("parser_provenance", "parser_confidence", "ordinal", "value_text")
    assert [{name: row[name] for name in copied} for row in again["observations"]] == [
        {name: row[name] for name in copied} for row in first["observations"]
    ]
    assert again["observations"][0]["value_numeric"] == 250
    assert reports.counted() == NOTHING

    second = reports.confirm(again, 25)
    assert reports.counted() == {
        "trend": [25],
        "history": ["25"],
        "alerts": [],
        "score": (100, 1),
        "active reports": 1,
    }

    # Each one leads to the other, and the voided one keeps its values.
    older = reports.intake(first["id"])
    assert (older["next_intake_id"], second["previous_intake_id"]) == (second["id"], first["id"])
    assert (older["previous_intake_id"], second["next_intake_id"]) == (None, None)
    assert older["report_id"] == first["report_id"] != second["report_id"]
    assert older["report_voided_at"] is not None
    assert older["observations"] == first["observations"]
    assert [
        (row["id"], row["previous_intake_id"], row["next_intake_id"]) for row in reports.intakes()
    ] == [(second["id"], first["id"], None), (first["id"], None, second["id"])]


@pytest.mark.parametrize("start", ["button", "upload"])
def test_the_same_values_can_be_confirmed_again(reports: Reports, start: str) -> None:
    first = reports.confirm(reports.upload(201))
    before = reports.counted()
    reports.void(first)
    if start == "button":
        again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
    else:
        again = reports.upload(201)
    second = reports.confirm(again)
    assert second["report_id"] != first["report_id"]
    assert second["report_voided_at"] is None
    assert reports.counted() == before
    # Both rows hold the same results, so the stored copy that counts is the match.
    assert reports.confirm(second) == second
    reports.refused(f"reports/{first['report_id']}/restore", RESTORE_REFUSED)
    assert reports.counted() == before


def test_an_abandoned_re_review_leaves_everything_as_it_was(reports: Reports) -> None:
    first = reports.voided_misread()
    before = reports.intakes()
    for value in (None, 25):
        again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
        if value is not None:
            reports.edit(again, value)
        returned = reports.post(f"report-intakes/{again['id']}/abandon")
        assert returned == reports.intake(first["id"])
        assert reports.intakes() == before
        assert reports.post(f"report-intakes/{again['id']}/abandon", 404)
        assert reports.post(f"report-intakes/{again['id']}/confirm", 404)
    with next(reports.client.app.state.database.sessions()) as db:
        assert db.scalar(text("SELECT count(*) FROM report_intake_observations")) == 1
    # Nothing is in the way of the old report any more.
    reports.post(f"reports/{first['report_id']}/restore")
    assert reports.counted()["trend"] == [250]


def test_a_second_round_starts_from_the_newest_voided_review(reports: Reports) -> None:
    first = reports.voided_misread()
    path = f"report-intakes/{first['id']}/re-review"
    second = reports.confirm(reports.post(path, 201), 30)
    reports.void(second)
    # Asking from the oldest review still continues after the newest one.
    third = reports.post(path, 201)
    assert third["previous_intake_id"] == second["id"]
    assert third["observations"][0]["value_numeric"] == 30
    reports.confirm(third, 25)
    assert reports.counted()["trend"] == [25]
    for older in (first, second):
        reports.refused(f"reports/{older['report_id']}/restore", RESTORE_REFUSED)
    assert reports.counted()["trend"] == [25]


def test_only_one_re_review_is_in_progress(reports: Reports) -> None:
    first = reports.voided_misread()
    path = f"report-intakes/{first['id']}/re-review"
    again = reports.post(path, 201)
    reports.edit(again, 28)
    current = reports.intake(again["id"])
    assert reports.post(path, 200) == current
    assert reports.upload(200) == current
    assert len(reports.intakes()) == 2


def _run_together(reports: Reports, requests: list[Callable[[Reports], Any]]) -> list[Any]:
    def run(request: Callable[[Reports], Any]) -> Any:
        with closing(TestClient(reports.client.app, base_url=ORIGIN)) as peer:
            peer.cookies.update(reports.client.cookies)
            return request(Reports(peer, reports.person_id))

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return [
            future.result(timeout=20)
            for future in [pool.submit(run, request) for request in requests]
        ]


@pytest.mark.parametrize("second", ["button", "upload"])
def test_two_requests_at_the_same_time_open_one_re_review(
    reports: Reports, monkeypatch: pytest.MonkeyPatch, second: str
) -> None:
    first = reports.voided_misread()
    barrier = threading.Barrier(2)
    create = ReportIntakeRepository.create_intake

    def create_together(*args: Any, **values: Any) -> Any:
        # Both requests have already seen that no re-review is in progress.
        barrier.wait(timeout=10)
        return create(*args, **values)

    monkeypatch.setattr(ReportIntakeRepository, "create_intake", create_together)

    def button(peer: Reports) -> Any:
        return peer.client.post(
            f"{peer.base}/report-intakes/{first['id']}/re-review",
            headers=csrf_headers(peer.client),
        )

    def upload(peer: Reports) -> Any:
        return _upload_pdf(peer.client, peer.person_id, LINES)

    responses = _run_together(reports, [button, button if second == "button" else upload])
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert len({response.json()["id"] for response in responses}) == 1
    assert len(reports.intakes()) == 2


@pytest.mark.parametrize("other", ["confirm", "restore", "abandon"])
def test_a_confirmation_cannot_race_past_another_change(
    reports: Reports, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    """The other request finishes after this confirmation checked the review's state."""
    first = reports.voided_misread()
    again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
    reports.edit(again, 25)
    find = HealthReportRepository.find_active_by_sha256
    fired = False
    with closing(TestClient(reports.client.app, base_url=ORIGIN)) as peer_client:
        peer_client.cookies.update(reports.client.cookies)
        peer = Reports(peer_client, reports.person_id)

        def find_then_change(*args: Any) -> Any:
            nonlocal fired
            found = find(*args)
            if not fired:
                fired = True
                path = (
                    f"reports/{first['report_id']}/restore"
                    if other == "restore"
                    else f"report-intakes/{again['id']}/{other}"
                )
                peer.post(path)
            return found

        monkeypatch.setattr(HealthReportRepository, "find_active_by_sha256", find_then_change)
        path = f"report-intakes/{again['id']}/confirm"
        if other == "confirm":
            assert reports.post(path)["status"] == "confirmed"
        elif other == "restore":
            reports.refused(path, OTHER_ACTIVE)
        else:
            reports.post(path, 404)
    counted = reports.counted()
    assert counted["trend"] == {"confirm": [25], "restore": [250], "abandon": []}[other]
    assert counted["active reports"] == len(counted["trend"])


def test_restoring_the_old_report_is_refused_while_the_new_one_counts(reports: Reports) -> None:
    first = reports.voided_misread()
    again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
    second = reports.confirm(again, 25)
    restore_first = f"reports/{first['report_id']}/restore"
    reports.refused(restore_first, RESTORE_REFUSED)
    assert reports.counted()["trend"] == [25]
    assert reports.intake(first["id"])["report_voided_at"] is not None

    # Voiding the new report first makes room, and then the new one is refused.
    reports.void(second)
    reports.post(restore_first)
    assert reports.counted()["trend"] == [250]
    reports.refused(f"reports/{second['report_id']}/restore", RESTORE_REFUSED)
    reports.refused(f"report-intakes/{second['id']}/re-review", OTHER_ACTIVE)
    assert reports.upload(200)["id"] == first["id"]


def test_a_re_review_is_refused_when_the_old_report_was_restored(reports: Reports) -> None:
    first = reports.voided_misread()
    again = reports.post(f"report-intakes/{first['id']}/re-review", 201)
    reports.post(f"reports/{first['report_id']}/restore")
    reports.refused(f"report-intakes/{again['id']}/confirm", OTHER_ACTIVE)
    assert reports.counted()["trend"] == [250]
    assert reports.intake(again["id"])["status"] == "pending_review"
    # Either way out works. This one voids the restored report again.
    reports.void(first)
    reports.confirm(again, 25)
    assert reports.counted()["trend"] == [25]


def test_a_report_with_the_same_results_is_not_restored_beside_its_copy(reports: Reports) -> None:
    """Two files that led to one report also count once."""
    first = reports.confirm(reports.upload(201))
    other = reports.confirm(reports.upload(201, [*LINES, "Page 1"]))
    assert other["report_id"] == first["report_id"]
    reports.void(first)
    for intake in (first, other):
        again = reports.post(f"report-intakes/{intake['id']}/re-review", 201)
        reports.confirm(again)
    assert reports.counted()["trend"] == [25]
    assert reports.counted()["active reports"] == 1


def test_equal_results_from_an_unrelated_file_also_stop_a_restore(reports: Reports) -> None:
    first = reports.confirm(reports.upload(201))
    reports.void(first)
    other = reports.confirm(reports.upload(201, [*LINES, "Page 1"]), 250)
    reports.void(other)
    again = reports.post(f"report-intakes/{other['id']}/re-review", 201)
    copy = reports.confirm(again, 25)
    assert copy["report_id"] not in (first["report_id"], other["report_id"])
    reports.refused(f"reports/{first['report_id']}/restore", RESTORE_REFUSED)
    assert reports.counted()["trend"] == [25]
    assert reports.counted()["active reports"] == 1


@pytest.mark.parametrize("state", ["pending", "confirmed", "failed"])
def test_a_report_that_is_not_voided_cannot_be_reviewed_again(
    reports: Reports, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    if state == "failed":
        monkeypatch.setattr(parser, "extract_and_parse", _unreadable)
    intake = reports.upload(201)
    if state == "confirmed":
        intake = reports.confirm(intake)
    before = reports.intakes()
    reports.refused(f"report-intakes/{intake['id']}/re-review", ONLY_VOIDED)
    reports.refused(f"report-intakes/{intake['id']}/abandon", NOT_ABANDONABLE)
    assert reports.upload(200)["id"] == intake["id"]
    assert reports.intakes() == before


def test_a_confirmed_re_review_cannot_be_abandoned(reports: Reports) -> None:
    first = reports.voided_misread()
    again = reports.confirm(reports.post(f"report-intakes/{first['id']}/re-review", 201), 25)
    reports.refused(f"report-intakes/{again['id']}/abandon", NOT_ABANDONABLE)
    assert reports.counted()["trend"] == [25]


@pytest.mark.parametrize("action", ["re-review", "abandon"])
def test_only_the_owner_of_that_person_can_review_again(reports: Reports, action: str) -> None:
    client = reports.client
    intake = reports.voided_misread()
    if action == "abandon":
        intake = reports.post(f"report-intakes/{intake['id']}/re-review", 201)
    before = reports.intakes()
    child = client.post(
        "/v1/persons",
        headers=csrf_headers(client),
        json={"display_name": "Synthetic Child", "relationship": "child"},
    ).json()["id"]
    path = f"report-intakes/{intake['id']}/{action}"
    with (
        closing(TestClient(client.app, base_url=ORIGIN)) as other,
        closing(TestClient(client.app, base_url=ORIGIN)) as anonymous,
    ):
        assert register(other, email="re-review-other@example.com").status_code == 201
        own, foreign = csrf_headers(client), csrf_headers(other)
        attempts: list[tuple[TestClient, str, dict[str, str], int]] = [
            (client, child, own, 404),
            (other, reports.person_id, foreign, 404),
            (other, _person_id(other), foreign, 404),
            (anonymous, reports.person_id, {"Origin": ORIGIN}, 401),
            (client, reports.person_id, {"Origin": ORIGIN}, 403),
            (client, reports.person_id, {**own, "Origin": "https://attacker.example"}, 403),
        ]
        for caller, person_id, headers, expected in attempts:
            response = caller.post(f"/v1/persons/{person_id}/{path}", headers=headers)
            assert response.status_code == expected, (person_id, response.text)
        # The same file is a first review for anyone else.
        for caller, person_id in ((client, child), (other, _person_id(other))):
            uploaded = Reports(caller, person_id).upload(201)
            assert uploaded["previous_intake_id"] is None
            assert uploaded["observations"][0]["value_numeric"] == 25
    assert reports.intakes() == before


def _unreadable(**_values: object) -> parser.ParsedReport:
    raise parser.ReportIntakeParserError("The PDF could not be read safely.")


def _delete_candidates(reports: Reports) -> None:
    with next(reports.client.app.state.database.sessions()) as db:
        db.execute(text("DELETE FROM report_intake_observations"))
        db.commit()


@pytest.mark.parametrize("readable", [True, False])
@pytest.mark.parametrize("candidates", [True, False])
def test_uploading_the_file_again_opens_a_re_review(
    reports: Reports, monkeypatch: pytest.MonkeyPatch, candidates: bool, readable: bool
) -> None:
    """The original file is never kept, so only a new upload can read it again."""
    first = reports.voided_misread()
    if not candidates:
        _delete_candidates(reports)
        reports.refused(f"report-intakes/{first['id']}/re-review", NOT_KEPT)
    if not readable:
        monkeypatch.setattr(parser, "extract_and_parse", _unreadable)

    again = reports.upload(201)
    assert again["status"] == "pending_review"
    assert again["previous_intake_id"] == first["id"]
    assert again["reported_at"] == first["reported_at"]
    assert again["source_name"] == "Synthetic Lab"
    values = [row["value_numeric"] for row in again["observations"]]
    if readable:
        assert (values, again["error_code"]) == ([25], None)
    else:
        # The last reviewed values are still there, together with what went wrong.
        assert (values, again["error_code"]) == ([250] if candidates else [], "pdf_unreadable")
    assert reports.counted() == NOTHING


def test_importing_the_same_results_as_json_finds_the_report_that_counts(
    reports: Reports,
) -> None:
    first = reports.confirm(reports.upload(201))
    observation = first["observations"][0]
    names = ("code", "display_name", "value_numeric", "unit", "reference_range")
    payload = {
        "schema_version": "healthy.health-report.v1",
        "source_name": first["source_name"],
        "reported_at": first["reported_at"],
        "observations": [
            {**{name: observation[name] for name in names}, "observed_at": first["reported_at"]}
        ],
    }

    def import_json() -> dict[str, Any]:
        response = reports.client.post(
            f"{reports.base}/reports", headers=csrf_headers(reports.client), json=payload
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert import_json()["id"] == first["report_id"]
    reports.void(first)
    # Adding the results again some other way still does not bring them back.
    assert import_json()["voided_at"] is not None
    second = reports.confirm(reports.post(f"report-intakes/{first['id']}/re-review", 201))
    assert (import_json()["id"], import_json()["voided_at"]) == (second["report_id"], None)


def test_migration_keeps_rows_and_refuses_to_drop_a_re_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 're-review.db'}"
    monkeypatch.setenv("HEALTHY_DATABASE_URL", database_url)
    config = Config(str(ROOT / "migrations" / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "20261226_0018")
    tables = (
        "health_reports",
        "health_report_observations",
        "report_intakes",
        "report_intake_observations",
    )
    with Database(database_url) as database:

        def execute(*statements: str) -> None:
            with database.engine.begin() as connection:
                for statement in statements:
                    connection.execute(text(statement))

        def rows() -> dict[str, list[dict[str, Any]]]:
            with database.engine.connect() as connection:
                assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
                return {
                    table: [
                        dict(row._mapping)
                        for row in connection.execute(text(f"SELECT * FROM {table}"))  # noqa: S608
                    ]
                    for table in tables
                }

        def constraints() -> dict[str, set[str | None]]:
            found = inspect(database.engine)
            return {
                table: {row["name"] for row in found.get_check_constraints(table)}
                | {row["name"] for row in found.get_foreign_keys(table)}
                | {row["name"] for row in found.get_unique_constraints(table)}
                | {row["name"] for row in found.get_indexes(table)}
                for table in tables
            }

        execute(
            "INSERT INTO accounts (id, normalized_email, password_hash, status)"
            " VALUES ('a', 're-review@example.com', 'x', 'active')",
            "INSERT INTO persons (id, owner_account_id, display_name, relationship, is_default)"
            " VALUES ('p', 'a', 'P', 'self', 1)",
            "INSERT INTO health_reports (id, person_id, schema_version, source_name, reported_at,"
            " canonical_sha256, status, voided_at)"
            " VALUES ('r', 'p', 'v1', 'Lab', '2026-08-01', 'same', 'confirmed', '2026-08-02')",
            "INSERT INTO health_report_observations (id, report_id, person_id, code,"
            " display_name, value_numeric, observed_at)"
            " VALUES ('o', 'r', 'p', 'GLU', 'Glucose', 92.5, '2026-08-01')",
            "INSERT INTO report_intakes (id, person_id, source_filename, source_name,"
            " file_sha256, media_type, extraction_method, parser_version, status, pending_review,"
            " report_id) VALUES ('i', 'p', 'a.pdf', 'Lab', 'file', 'application/pdf',"
            " 'digital_pdf', 'v1', 'confirmed', 0, 'r')",
            "INSERT INTO report_intake_observations (id, intake_id, ordinal, code, display_name,"
            " value_numeric, parser_provenance)"
            " VALUES ('c', 'i', 0, 'GLU', 'Glucose', 92.5, 'digital_pdf')",
        )
        original, original_constraints = rows(), constraints()

        command.upgrade(config, "20261226_0019")
        upgraded = rows()
        assert upgraded == {
            **original,
            "report_intakes": [{**original["report_intakes"][0], "previous_intake_id": None}],
        }
        replaced = {"uq_health_reports_person_sha256", "uq_report_intakes_person_file_sha256"}
        for table, names in original_constraints.items():
            assert names - replaced <= constraints()[table]

        copy = (
            "INSERT INTO report_intakes (id, person_id, source_filename, source_name,"
            " file_sha256, media_type, extraction_method, parser_version, previous_intake_id)"
            " VALUES ('{}', 'p', 'a.pdf', 'Lab', 'file', 'application/pdf', 'digital_pdf', 'v1',"
            " {})"
        )
        execute(copy.format("again", "'i'"))
        for duplicate in (copy.format("x", "'i'"), copy.format("y", "NULL")):
            with pytest.raises(Exception, match="UNIQUE constraint failed"):
                execute(duplicate)
        blocked = rows()
        with pytest.raises(RuntimeError, match="REPORT_RE_REVIEW_DOWNGRADE_BLOCKED"):
            command.downgrade(config, "20261226_0018")
        assert rows() == blocked

        execute("DELETE FROM report_intakes WHERE id = 'again'")
        command.downgrade(config, "20261226_0018")
        assert rows() == original
        assert constraints() == original_constraints
        command.upgrade(config, "head")
        assert rows() == upgraded
