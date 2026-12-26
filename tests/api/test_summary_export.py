from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

import pytest
from conftest import DATABASE_URL, DMLStatementObserver, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.application import summary_exports, zh_text
from healthy.domain import action_recommendations, health_score, notifications
from healthy.infrastructure.database import Database
from healthy.infrastructure.models import (
    Account,
    HealthAction,
    HealthMetric,
    HealthReportModel,
    Person,
    SessionRecord,
    SymptomLog,
)
from sqlalchemy import func, select
from test_health_history import _create_metric, _create_symptom, _person_id, _report_payload
from test_web_text import _node


class HtmlShape(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.text: list[str] = []
        self.attrs: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attrs.extend(attrs)

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def export(client: TestClient, person_id: str):
    return client.get(f"/v1/persons/{person_id}/summary-export")


def row_counts() -> list[int | None]:
    with Database(DATABASE_URL) as database, next(database.sessions()) as db:
        return [
            db.scalar(select(func.count()).select_from(model))
            for model in [
                Account,
                Person,
                SessionRecord,
                HealthMetric,
                SymptomLog,
                HealthAction,
                HealthReportModel,
            ]
        ]


def test_empty_export_has_explicit_missing_data_and_download_headers(client: TestClient) -> None:
    assert register(client, display_name="合成測試人物").status_code == 201
    person_id = _person_id(client)
    before = row_counts()
    response = export(client, person_id)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["content-disposition"].startswith(
        f'attachment; filename="healthy-summary-{person_id}-'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "合成測試人物" in response.content.decode("utf-8")
    for message in [
        "還沒有量測紀錄",
        "沒有已確認的健檢報告",
        "還沒有症狀紀錄",
        "沒有待完成的行動",
        "無法計算：資料不足",
        "不是診斷",
        "不是完整的資料備份",
    ]:
        assert message in response.text
    assert "owner@example.com" not in response.text
    assert client.cookies.get("healthy_session") not in response.text
    assert "Synthetic-Password-42" not in response.text
    assert export(client, person_id).status_code == 200
    assert row_counts() == before


def test_summary_keeps_values_provenance_and_only_latest_confirmed_report(
    client: TestClient,
) -> None:
    assert register(client, display_name="中文人物 <script>bad()</script>").status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC)
    assert (
        _create_metric(
            client,
            person_id,
            recorded_at=(now - timedelta(days=2)).isoformat(),
            weight_kg=55,
            note="OLD-METRIC-SENTINEL",
        ).status_code
        == 201
    )
    assert (
        _create_metric(
            client,
            person_id,
            recorded_at=now.isoformat(),
            weight_kg=61.25,
            sleep_hours=7.5,
            note='<img src="https://external.invalid">\n合成備註',
        ).status_code
        == 201
    )
    assert (
        _create_symptom(
            client, person_id, symptom="合成頭痛", duration_minutes=30, severity=3, note="症狀備註"
        ).status_code
        == 201
    )
    created = client.post(
        f"/v1/persons/{person_id}/actions",
        headers=csrf_headers(client),
        json={"title": "未完成行動", "description": "合成行動備註"},
    )
    assert created.status_code == 201
    payload = _report_payload(
        source_name="已確認合成檢驗所",
        reported_at=now.isoformat(),
        code="GLUCOSE",
        display_name="血糖",
        observed_at=now.isoformat(),
        value_numeric=0,
    )
    confirmed = client.post(
        f"/v1/persons/{person_id}/reports", headers=csrf_headers(client), json=payload
    )
    assert confirmed.status_code == 201
    assert (
        client.post(
            f"/v1/persons/{person_id}/reports/{confirmed.json()['id']}/confirm",
            headers=csrf_headers(client),
        ).status_code
        == 200
    )
    payload["source_name"] = "UNREVIEWED-SENTINEL"
    payload["reported_at"] = (now + timedelta(hours=1)).isoformat()
    assert (
        client.post(
            f"/v1/persons/{person_id}/reports", headers=csrf_headers(client), json=payload
        ).status_code
        == 201
    )
    response = export(client, person_id)
    shape = HtmlShape()
    shape.feed(response.text)
    plain = " ".join(shape.text)
    for value in [
        "中文人物 <script>bad()</script>",
        "61.25",
        "7.50",
        "血糖（mg/dL）",
        "公斤",
        "小時",
        "合成備註",
        "合成頭痛",
        "30",
        "3",
        "症狀備註",
        "未完成行動",
        "已確認合成檢驗所",
        "血糖",
        "0.0000",
        "70-99",
        "UTC",
        "計算限制",
    ]:
        assert value in plain
    assert "OLD-METRIC-SENTINEL" not in response.text and "UNREVIEWED-SENTINEL" not in response.text
    assert "script" not in shape.tags and "img" not in shape.tags
    assert not any(key in ["src", "href", "onerror", "onclick"] for key, _value in shape.attrs)
    assert any(
        key == "http-equiv" and value == "Content-Security-Policy" for key, value in shape.attrs
    )


def test_summary_never_exports_another_person_or_owner(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    other_person = client.post(
        "/v1/persons",
        headers=csrf_headers(client),
        json={"display_name": "OTHER-PERSON-SENTINEL", "relationship": "family"},
    ).json()["id"]
    assert (
        _create_metric(
            client, other_person, note="FOREIGN-METRIC-SENTINEL", weight_kg=80
        ).status_code
        == 201
    )
    assert "OTHER-PERSON-SENTINEL" not in export(client, person_id).text
    assert "FOREIGN-METRIC-SENTINEL" not in export(client, person_id).text
    assert "FOREIGN-METRIC-SENTINEL" in export(client, other_person).text
    outsider = TestClient(client.app)
    assert register(outsider, email="outsider@example.com").status_code == 201
    denied = export(outsider, person_id)
    missing = export(outsider, str(uuid.uuid4()))
    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json() == {"detail": "Person not found"}
    assert export(TestClient(client.app), person_id).status_code == 401


def test_summary_declares_and_applies_recent_item_limits(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC)
    for i in range(6):
        assert (
            _create_symptom(
                client,
                person_id,
                symptom=f"SYNTHETIC-SYMPTOM-{i}",
                occurred_at=(now - timedelta(hours=i)).isoformat(),
            ).status_code
            == 201
        )
    response = export(client, person_id)
    assert "最近的症狀（最多 5 筆）" in response.text
    for i in range(5):
        assert f"SYNTHETIC-SYMPTOM-{i}" in response.text
    assert "SYNTHETIC-SYMPTOM-5" not in response.text


def test_summary_export_gets_emit_no_dml_for_success_and_not_found(
    client: TestClient,
    dml_observer: DMLStatementObserver,
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    other = TestClient(client.app, base_url="http://127.0.0.1:3000")
    assert register(other, email="summary-export-readonly-other@example.com").status_code == 201
    anonymous = TestClient(client.app, base_url="http://127.0.0.1:3000")
    missing_person_id = str(uuid.uuid4())

    with dml_observer.capture() as statements:
        first = export(client, person_id)
        repeated = export(client, person_id)
        missing = export(client, missing_person_id)
        foreign = export(other, person_id)
        unauthenticated = export(anonymous, person_id)

    assert first.status_code == repeated.status_code == 200
    assert missing.status_code == foreign.status_code == 404
    assert unauthenticated.status_code == 401
    assert statements == []


# --- No English interface text ---------------------------------------------------

# English that stays: names, units and codes a Taiwanese reader sees in English anyway.
# Each one needs a reason, and one that is no longer used fails the test below.
ALLOWED_ENGLISH = {
    "Healthy": "the product name",
    "UTC": "part of the time zone, UTC+8",
    "mmHg": "unit without a Chinese name in daily use",
    "mg/dL": "unit without a Chinese name in daily use",
    "CSV": "file format",
    "AI": "used as it is in Chinese",
    "ALT": "lab test name",
    "BMI": "used as it is in Chinese",
    health_score.RULE_VERSION: "identifier of the rules, for support",
}
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
ENGLISH = re.compile(r"[A-Za-z]{2,}")


def _english(shown: str) -> tuple[list[str], set[str]]:
    """English words left in a text, and which allowed ones it used."""
    shown = UUID.sub("", shown)
    used = set()
    for allowed in sorted(ALLOWED_ENGLISH, key=len, reverse=True):
        without = re.sub(rf"(?<![A-Za-z]){re.escape(allowed)}(?![A-Za-z])", "", shown)
        if without != shown:
            used.add(allowed)
        shown = without
    return ENGLISH.findall(shown), used


def _visible(html: str) -> str:
    """The text of the page and its title, without the style sheet."""
    shape = HtmlShape()
    shape.feed(re.sub(r"<style>.*?</style>", "", html))
    return "\n".join(shape.text)


def _fill_every_field(client: TestClient, person_id: str) -> None:
    now = datetime.now(UTC)
    created = _create_metric(
        client,
        person_id,
        recorded_at=now.isoformat(),
        systolic_bp_mm_hg=150,
        diastolic_bp_mm_hg=95,
        heart_rate_bpm=72,
        steps=3000,
        weight_kg=90,
        blood_glucose_mg_dl=130,
        sleep_hours=5,
        note="合成備註",
    )
    assert created.status_code == 201
    symptom = _create_symptom(
        client, person_id, symptom="合成頭痛", duration_minutes=30, severity=3, note="症狀備註"
    )
    assert symptom.status_code == 201
    base = f"/v1/persons/{person_id}"
    headers = csrf_headers(client)
    assert (
        client.patch(f"{base}/profile", headers=headers, json={"height_cm": 170}).status_code == 200
    )
    payload = _report_payload(
        source_name="合成檢驗所",
        reported_at="2026-12-01T00:00:00Z",
        code="ALT",
        display_name="肝指數",
        observed_at="2026-12-01T00:00:00Z",
        value_numeric=20,
    )
    report = client.post(f"{base}/reports", headers=headers, json=payload).json()
    assert client.post(f"{base}/reports/{report['id']}/confirm", headers=headers).status_code == 200
    # An action made from a recommendation is saved with an English title and description.
    recommendation = client.get(f"{base}/action-recommendations").json()["recommendations"][0]
    evidence = recommendation["evidence"]
    accepted = client.post(
        f"{base}/action-recommendations/{recommendation['recommendation_code']}/accept",
        headers=headers,
        json={
            "rule_version": recommendation["rule_version"],
            **{
                name: evidence[name]
                for name in (
                    "source_kind",
                    "source_id",
                    "observation_id",
                    "report_id",
                    "observed_at",
                )
            },
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert ENGLISH.search(accepted.json()["action"]["title"])


def _import_csv(client: TestClient, person_id: str) -> None:
    imported = client.post(
        f"/v1/persons/{person_id}/metrics/imports/csv",
        headers={**csrf_headers(client), "Content-Type": "text/csv"},
        content="recorded_at,weight_kg\n2026-08-01T08:00:00Z,70\n",
    )
    assert imported.status_code == 200


def test_the_summary_and_the_reminder_mail_have_no_english_interface_text(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register(client, display_name="合成人物").status_code == 201
    person_id = _person_id(client)
    texts = [_visible(export(client, person_id).text)]
    _import_csv(client, person_id)
    texts.append(_visible(export(client, person_id).text))
    _fill_every_field(client, person_id)
    texts.append(_visible(export(client, person_id).text))
    assert "查看：" in texts[-1] and zh_text.RECOMMENDATION_ACTION in texts[-1]
    # Every score status, and a score that cannot be calculated at all.
    get_health_score: Callable[..., health_score.HealthScore] = summary_exports.get_health_score
    for status in zh_text.SCORE_STATUSES:
        monkeypatch.setattr(
            summary_exports,
            "get_health_score",
            lambda *args, status=status, **values: replace(
                get_health_score(*args, **values), status=status
            ),
        )
        texts.append(_visible(export(client, person_id).text))
        assert zh_text.SCORE_STATUSES[status] in texts[-1]
    monkeypatch.setattr(summary_exports, "get_health_score", lambda *_args, **_values: None)
    texts.append(_visible(export(client, person_id).text))
    texts += [notifications.GENERIC_EMAIL_SUBJECT, notifications.GENERIC_EMAIL_BODY]

    used: set[str] = set()
    for shown in texts:
        left, allowed = _english(shown)
        assert left == [], shown
        used |= allowed
    assert used == set(ALLOWED_ENGLISH)
    assert _english("Weight（公斤）") == (["Weight"], set())


def test_codes_are_worded_as_in_the_web_app() -> None:
    web = _node(
        """
        const { strings } = await import(process.argv[1] + "/lib/strings.ts");
        const { people, score, metrics, common, actions, api } = strings;
        console.log(JSON.stringify([
          people.relationships, score.statuses, score.inputs, api.recommendationTitles,
          api.recommendationAction, api.scoreLimits, common.none,
          { manual: metrics.manual, external_csv: metrics.importedCsv }, actions.review("X"),
        ]));
        """,
        None,
    )
    assert web == [
        zh_text.RELATIONSHIPS,
        zh_text.SCORE_STATUSES,
        zh_text.SCORE_INPUTS,
        zh_text.RECOMMENDATION_TITLES,
        zh_text.RECOMMENDATION_ACTION,
        zh_text.SCORE_LIMITS,
        zh_text.NONE,
        zh_text.METRIC_SOURCES,
        zh_text.action_title("", "BP_HIGH").replace("血壓訊號", "X"),
    ]
    assert set(zh_text.RECOMMENDATION_TITLES) == set(action_recommendations._RULE_LABELS)


@pytest.mark.parametrize(
    ("instant", "shown"),
    [
        ("2026-12-26T12:05:00+00:00", "2026/12/26 下午8:05"),
        ("2026-12-26T16:00:00+00:00", "2026/12/27 上午12:00"),
        ("2026-12-26T04:00:59+00:00", "2026/12/26 下午12:00"),
        ("2026-01-01T07:09:00+09:00", "2026/1/1 上午6:09"),
        ("2026-12-26T00:00:00+00:00", "2026/12/26 上午8:00"),
    ],
)
def test_times_are_written_in_taiwan_time_as_in_the_web_app(instant: str, shown: str) -> None:
    assert zh_text.format_instant(datetime.fromisoformat(instant)) == shown
    script = """
        import { readFileSync } from "node:fs";
        process.env.TZ = "Asia/Taipei";
        const { formatDateTime } = await import(process.argv[1] + "/lib/format.ts");
        console.log(JSON.stringify(formatDateTime(JSON.parse(readFileSync(0, "utf8")))));
    """
    # Node's locale data may use a thin space here.
    assert _node(script, instant).replace("\u2009", " ").replace("\u202f", " ") == shown


def test_a_report_date_without_a_time_keeps_its_day(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    base = f"/v1/persons/{person_id}"
    payload = _report_payload(
        source_name="合成檢驗所",
        reported_at="2026-12-01T00:00:00Z",
        code="GLUCOSE",
        display_name="血糖",
        observed_at="2026-11-30T23:30:00Z",
        value_numeric=92,
    )
    report = client.post(f"{base}/reports", headers=csrf_headers(client), json=payload).json()
    client.post(f"{base}/reports/{report['id']}/confirm", headers=csrf_headers(client))
    shown = export(client, person_id).text
    assert "<strong>報告日期：</strong>2026/12/1</p>" in shown
    assert "<strong>檢驗日期：</strong>2026/12/1 上午7:30</p>" in shown


def test_text_the_owner_typed_is_kept_as_written_and_escaped(client: TestClient) -> None:
    typed = 'Not recorded & <b>"manual"</b>'
    escaped = "Not recorded &amp; &lt;b&gt;&quot;manual&quot;&lt;/b&gt;"
    assert register(client, display_name=typed).status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC).isoformat()
    assert _create_metric(client, person_id, weight_kg=60, note=typed).status_code == 201
    assert _create_symptom(client, person_id, symptom=typed, note=typed).status_code == 201
    base = f"/v1/persons/{person_id}"
    action = {"title": typed, "description": typed}
    assert (
        client.post(f"{base}/actions", headers=csrf_headers(client), json=action).status_code == 201
    )
    payload = _report_payload(
        source_name=typed,
        reported_at=now,
        code="X",
        display_name=typed,
        observed_at=now,
        value_numeric=1,
    )
    report = client.post(f"{base}/reports", headers=csrf_headers(client), json=payload).json()
    client.post(f"{base}/reports/{report['id']}/confirm", headers=csrf_headers(client))
    shown = export(client, person_id).text
    assert typed not in shown
    # Name, metric note, report source, result name, symptom, its note, action, its details.
    assert shown.count(escaped) == 8


def test_an_unknown_code_is_shown_as_it_is() -> None:
    assert zh_text.label(zh_text.METRIC_SOURCES, "future_source") == "future_source"
    assert zh_text.labels(zh_text.SCORE_INPUTS, ("steps", "future")) == "步數、future"
    assert zh_text.labels(zh_text.SCORE_INPUTS, ()) == "無"
    assert zh_text.action_title("Review: Future", "FUTURE") == "Review: Future"
    assert zh_text.action_description("Do this", "future-rules-v2") == "Do this"
    assert zh_text.score_limitations("future-rules-v2", "New limits.") == "New limits."
