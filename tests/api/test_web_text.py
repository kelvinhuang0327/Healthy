"""The web app shows Traditional Chinese, including what the API words in English.

The API's sentences reach the web app with a code. These tests hand the real sentences
and every code to the web app's own translation, so a new rule or a reworded sentence
without Chinese fails here. ``npm run web:lint`` reports text outside the strings file;
the last tests prove that rule works and passes on the whole app.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import uuid
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args, get_type_hints

import pytest
from conftest import ROOT, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.application import history, risk_alert_inputs
from healthy.domain import (
    action_recommendations,
    apple_health,
    assistant,
    health_score,
    insights,
    report_intake_errors,
)
from healthy.domain.actions import HealthActionStatus
from healthy.domain.identity import PersonRelationship
from healthy.presentation.error_codes import ERROR_CODE_HEADER, ERROR_CODES

WEB = ROOT / "apps/web"
API = ROOT / "apps/api/healthy"
NOW = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
HAN = re.compile(r"[一-鿿]")
ENGLISH_SENTENCE = re.compile(r"[A-Za-z]{2,}[,;:.]? +[a-z]{2,}")

TRANSLATE = """
import { readFileSync } from "node:fs";
const text = await import(process.argv[1] + "/lib/api-text.ts");
const { strings } = await import(process.argv[1] + "/lib/strings.ts");
const at = (path) => path.split(".").reduce((value, key) => value[key], strings);
const calls = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(calls.map(([name, ...args]) =>
  name === "codeLabel" ? text.codeLabel(at(args[0]), args[1]) : text[name](...args))));
"""

LINT = """
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const web = process.argv[1];
const { ESLint } = createRequire(web + "/")("eslint");
const eslint = new ESLint({ cwd: web });
const { samples, files } = JSON.parse(readFileSync(0, "utf8"));
const found = (results) => results.flatMap((result) =>
  result.messages.filter((message) => message.ruleId === "healthy/ui-text" || message.fatal)
    .map((message) => `${result.filePath}:${message.line} ${message.message}`));
const output = {};
for (const [name, filePath, code] of samples) {
  output[name] = found(await eslint.lintText(code, { filePath: `${web}/${filePath}` }));
}
if (files.length) output.files = found(await eslint.lintFiles(files));
console.log(JSON.stringify(output));
"""


def _node(script: str, payload: object) -> Any:
    node = shutil.which("node")
    assert node is not None, "These tests need Node, like the web checks"
    result = subprocess.run(  # noqa: S603
        [node, "--input-type=module", "-e", script, str(WEB)],
        input=json.dumps(payload, default=str),
        capture_output=True,
        text=True,
        cwd=WEB,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _translate(calls: list[list[Any]]) -> list[Any]:
    return _node(TRANSLATE, calls)


def _assert_chinese(original: str | None, shown: str) -> None:
    assert HAN.search(shown), (original, shown)
    assert not ENGLISH_SENTENCE.search(shown), (original, shown)
    assert "undefined" not in shown and "NaN" not in shown, (original, shown)


def _string_arguments(path: Path, function: str, argument: int | str) -> list[str]:
    """The literal texts a module passes to one function; f-string values become 3."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assigned = {
        node.targets[0].id: node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }

    def text(node: ast.expr) -> list[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.JoinedStr):
            texts = [""]
            for part in node.values:
                pieces = ["3"] if isinstance(part, ast.FormattedValue) else text(part)
                if (
                    isinstance(part, ast.FormattedValue)
                    and isinstance(part.value, ast.Name)
                    and isinstance(assigned.get(part.value.id), ast.IfExp)
                ):
                    choice = assigned[part.value.id]
                    assert isinstance(choice, ast.IfExp)
                    pieces = text(choice.body) + text(choice.orelse)
                texts = [start + piece for start in texts for piece in pieces]
            return texts
        if isinstance(node, ast.Name) and node.id in assigned:
            return text(assigned[node.id])
        return []

    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        name = node.func.id if isinstance(node.func, ast.Name) else name
        if name != function:
            continue
        if isinstance(argument, int):
            found += [t for value in node.args[argument : argument + 1] for t in text(value)]
        else:
            found += [t for key in node.keywords if key.arg == argument for t in text(key.value)]
    return found


# --- Codes sent with an error -------------------------------------------------


def test_every_fixed_error_message_has_a_code() -> None:
    messages = {
        *_string_arguments(API / "presentation/api.py", "HTTPException", "detail"),
        *_string_arguments(API / "presentation/dependencies.py", "HTTPException", "detail"),
        "Invalid request",
    }
    # api.py passes these on with str(error).
    for path, error in [
        ("application/services.py", "ReportIntakeInvalidStateError"),
        ("application/services.py", "ReportIntakeValidationError"),
        ("application/services.py", "ReportIntakeNoObservationsError"),
        ("domain/report_intakes.py", "ReportIntakeTooLargeError"),
        ("domain/report_intakes.py", "ReportIntakeUnsupportedTypeError"),
        ("domain/apple_health.py", "AppleHealthImportError"),
        ("domain/apple_health.py", "AppleHealthTooLargeError"),
        ("presentation/api.py", "AppleHealthTooLargeError"),
    ]:
        raised = _string_arguments(API / path, error, 0)
        assert raised
        messages.update(raised)
    assert messages == set(ERROR_CODES)
    assert len(set(ERROR_CODES.values())) == len(ERROR_CODES)


def test_every_failed_intake_message_has_a_code() -> None:
    messages = [
        message
        for path in ("domain/report_intakes.py", "domain/report_pdf_worker.py")
        for error in ("ReportIntakeParserError", "NoCandidateObservationsError")
        for message in _string_arguments(API / path, error, 0)
    ]
    described = {message: report_intake_errors.describe(message) for message in messages}
    assert [message for message, (code, _) in described.items() if code is None] == []
    assert {code for code, _ in described.values()} == set(report_intake_errors.CODES)
    for message, (_, page) in described.items():
        assert page == (3 if "page 3" in message else None), message
    assert report_intake_errors.describe("Something new went wrong.") == (None, None)
    assert report_intake_errors.describe(None) == (None, None)


def test_error_code_travels_in_a_header_and_the_body_is_unchanged(client: TestClient) -> None:
    unauthenticated = client.get("/v1/session")
    assert unauthenticated.json() == {"detail": "Authentication required"}
    assert unauthenticated.headers[ERROR_CODE_HEADER] == "authentication_required"
    invalid = client.post(
        "/v1/accounts", headers={"Origin": "http://127.0.0.1:3000"}, json={"email": "x"}
    )
    assert invalid.json() == {"detail": "Invalid request"}
    assert invalid.headers[ERROR_CODE_HEADER] == "invalid_request"
    assert register(client).status_code == 201
    missing = client.get(f"/v1/persons/{uuid.uuid4()}/history")
    assert missing.json() == {"detail": "Person not found"}
    assert missing.headers[ERROR_CODE_HEADER] == "person_not_found"
    assert ERROR_CODE_HEADER not in client.get("/v1/persons").headers


# --- Every sentence and code in Chinese ---------------------------------------


def _score_calls() -> list[tuple[str, list[Any]]]:
    metric = health_score.MetricSnapshot(
        id=uuid.uuid4(),
        recorded_at=NOW,
        systolic_bp_mm_hg=150,
        diastolic_bp_mm_hg=95,
        heart_rate_bpm=72,
        weight_kg=Decimal("90"),
        blood_glucose_mg_dl=Decimal("130.5"),
        steps=3000,
        sleep_hours=Decimal("5.25"),
    )
    alert = health_score.RiskAlertSnapshot(evidence_ids=(metric.id,), observed_at=NOW)
    symptom = health_score.SymptomDurationSnapshot(uuid.uuid4(), NOW, 200)
    empty = health_score.build_health_score(metrics=[], now=NOW)
    full = health_score.build_health_score(
        metrics=[metric],
        now=NOW,
        risk_alerts=[alert],
        symptom_durations=[symptom],
        height_cm=Decimal("170"),
    )
    kinds = set(get_args(health_score.ComponentKind))
    calls = []
    for score in (empty, full):
        assert {component.kind for component in score.components} == kinds
        for component in score.components:
            calls.append(
                (component.rationale, ["scoreComponentText", asdict(component), score.rule_version])
            )
        calls.append((score.limitations, ["scoreLimitations", asdict(score)]))
        for codes in asdict(score.coverage).values():
            calls += [(code, ["codeLabel", "score.inputs", code]) for code in codes]
    for status in get_args(health_score.HealthScoreStatus):
        calls.append((status, ["codeLabel", "score.statuses", status]))
    return calls


def _attention_items() -> list[assistant.DailyAttentionItem]:
    def evaluate(**overrides: Any) -> Iterable[assistant.DailyAttentionItem]:
        values: dict[str, Any] = {
            "now": NOW,
            "lookback": timedelta(days=14),
            "all_time_metric_count": 1,
            "all_time_symptom_count": 0,
            "all_time_action_count": 0,
            "all_time_outcome_count": 0,
            "recent_metrics": [],
            "recent_symptoms": [],
            "open_actions": [],
            "recent_outcomes": [],
            **overrides,
        }
        return assistant.evaluate_daily_attention(**values)

    def action(due_at: datetime | None, rule: str | None = None) -> assistant.ActionSnapshot:
        return assistant.ActionSnapshot(
            uuid.uuid4(), "散步", HealthActionStatus.TODO, due_at, None, rule
        )

    return [
        *evaluate(all_time_metric_count=0),
        *evaluate(
            recent_symptoms=[assistant.SymptomSnapshot(uuid.uuid4(), "頭痛", NOW)],
            recent_outcomes=[assistant.OutcomeSnapshot(uuid.uuid4(), uuid.uuid4(), NOW)],
            recent_confirmed_observations=[
                assistant.ReportObservationSnapshot(
                    uuid.uuid4(), uuid.uuid4(), "GLUCOSE", "血糖", NOW
                )
            ],
            open_actions=[action(None)],
        ),
        *evaluate(open_actions=[action(NOW + timedelta(days=1), "BP_HIGH"), action(None)]),
        *evaluate(open_actions=[action(NOW - timedelta(days=1)), action(None)]),
    ]


def _insights() -> tuple[insights.Insight, ...]:
    def metric(days: int, value: int) -> insights.MetricSnapshot:
        return insights.MetricSnapshot(
            uuid.uuid4(), NOW - timedelta(days=days), value, value, value, Decimal(value), None
        )

    def glucose(days: int, value: str) -> insights.MetricSnapshot:
        return insights.MetricSnapshot(
            uuid.uuid4(), NOW - timedelta(days=days), None, None, None, None, Decimal(value)
        )

    return (
        *insights.build_insights(
            metrics=[metric(2, 80), metric(1, 81)], symptoms=[], confirmed_report_observations=[]
        ),
        *insights.build_insights(
            metrics=[glucose(2, "95.5"), glucose(1, "99")],
            symptoms=[
                insights.SymptomSnapshot(uuid.uuid4(), "頭痛", NOW - timedelta(days=day))
                for day in (1, 2)
            ],
            confirmed_report_observations=[
                insights.ReportObservationSnapshot(
                    uuid.uuid4(),
                    uuid.uuid4(),
                    "合成檢驗所",
                    "GLUCOSE",
                    "血糖",
                    Decimal("92"),
                    None,
                    "mg/dL",
                    NOW,
                    NOW,
                )
            ],
        ),
    )


def _rule_codes() -> set[str]:
    return {
        *_string_arguments(API / "application/risk_alert_inputs.py", "_metric_alert", 0),
        *(rule.rule_code for rule in risk_alert_inputs._LAB_RULES),
    }


def _recommendations() -> tuple[action_recommendations.ActionRecommendation, ...]:
    kinds = get_args(action_recommendations.ActionRecommendationSourceKind)
    alerts = [
        risk_alert_inputs.RiskAlertInput(
            rule_code=code,
            risk_type=code.lower(),
            severity="high",
            evidence=risk_alert_inputs.RiskAlertEvidence(
                source_kind=kinds[index % len(kinds)],
                source_id=uuid.uuid4(),
                person_id=uuid.uuid4(),
                observed_at=NOW,
            ),
        )
        for index, code in enumerate(sorted(_rule_codes()))
    ]
    return action_recommendations.build_action_recommendations(alerts).recommendations


def _literals(annotation: Any) -> tuple[str, ...]:
    return tuple(str(value) for value in get_args(annotation))


def test_every_sentence_and_code_is_shown_in_chinese() -> None:
    calls = _score_calls()
    attention = _attention_items()
    source = (API / "domain/assistant.py").read_text(encoding="utf-8")
    assert {item.kind for item in attention} == set(re.findall(r'kind="(\w+)"', source))
    codes = {item.rationale_code for item in attention}
    assert len(codes) == 8
    calls += [(item.rationale, ["attentionText", asdict(item)]) for item in attention]
    found = _insights()
    assert {item.headline_params.get("metric") for item in found} >= {
        name for name, _, _ in insights._METRIC_FIELDS
    }
    assert {item.insight_type for item in found} == set(get_args(insights.InsightType))
    calls += [(item.headline, ["insightHeadline", asdict(item)]) for item in found]

    assert _rule_codes() == set(action_recommendations._RULE_LABELS)
    calls += [(item.title, ["recommendationText", asdict(item)]) for item in _recommendations()]
    for code in _rule_codes():
        calls.append((code, ["alertName", code]))
        calls.append((f"Review: {code}", ["actionTitle", f"Review: {code}", code]))
    calls.append(
        (
            "Review the source record",
            [
                "actionDescription",
                {
                    "description": "Review the source record",
                    "recommendation_rule_version": action_recommendations.RULE_VERSION,
                },
            ],
        )
    )
    kinds = {
        *get_args(insights.SourceKind),
        *get_args(action_recommendations.ActionRecommendationSourceKind),
    }
    calls += [(kind, ["evidenceKind", kind]) for kind in kinds]
    confidence = get_type_hints(assistant.DailyAttentionItem)["confidence"]
    calls += [(v, ["codeLabel", "today.confidences", v]) for v in _literals(confidence)]
    severity = action_recommendations.ActionRecommendationSeverity
    calls += [(v, ["codeLabel", "today.severities", v]) for v in _literals(severity)]
    calls += [(v, ["codeLabel", "people.relationships", v]) for v in PersonRelationship]
    calls += [(v, ["codeLabel", "actions.statuses", v]) for v in HealthActionStatus]
    calls += [(v, ["codeLabel", "appleHealth.kinds", v]) for v in apple_health.AppleHealthKind]
    calls += [(v, ["codeLabel", "appleHealth.reasons", v]) for v in apple_health.SkipReason]

    for message, code in ERROR_CODES.items():
        calls.append((message, ["requestErrorText", 400, code, message]))
    csv_codes = _string_arguments(API / "domain/external_imports.py", "_validation_error", "code")
    csv_codes.append("INVALID_UTF8")
    assert len(set(csv_codes)) == 20
    for code in csv_codes:
        detail = {"message": "Invalid CSV import payload", "code": code, "row": 3, "field": "steps"}
        calls.append((code, ["requestErrorText", 422, None, detail]))
    for code in report_intake_errors.CODES:
        intake = {"error_message": "Original message.", "error_code": code, "error_page": 2}
        calls.append((code, ["intakeError", intake]))
    provenances = ("human_added", "digital_pdf", "ocr_image", "ocr_pdf:page-2:image-region:line-4")
    calls += [(value, ["provenanceText", value]) for value in provenances]

    for (original, call), shown in zip(calls, _translate([c for _, c in calls]), strict=True):
        for text in shown.values() if isinstance(shown, dict) else [shown]:
            _assert_chinese(original, text)
            assert text != original, call


def test_the_web_app_names_the_source_of_a_measurement() -> None:
    rows = [
        {"source_type": "manual", "note": None},
        {"source_type": "external_csv", "note": None},
        *({"source_type": "external_csv", "note": n} for n in apple_health.NOTES.values()),
    ]
    shown = _node(
        """
        import { readFileSync } from "node:fs";
        const { metricSource } = await import(process.argv[1] + "/lib/format.ts");
        console.log(JSON.stringify(JSON.parse(readFileSync(0, "utf8")).map(metricSource)));
        """,
        rows,
    )
    assert shown == ["手動輸入", "CSV 匯入", *["Apple 健康"] * len(apple_health.NOTES)]


def test_history_is_worded_in_chinese() -> None:
    person = {"id": uuid.uuid4(), "created_at": NOW}
    reading = dict.fromkeys(history._METRIC_FIELDS)
    items = history.build_history(
        [
            SimpleNamespace(
                **{
                    **person,
                    **reading,
                    "recorded_at": NOW,
                    "note": None,
                    "steps": 8000,
                    "sleep_hours": Decimal("7.50"),
                }
            )
        ],
        [
            SimpleNamespace(
                **person,
                occurred_at=NOW,
                symptom="頭痛",
                severity=3,
                duration_minutes=45,
                note="休息後好轉",
            )
        ],
        [
            SimpleNamespace(
                **person,
                observed_at=NOW,
                display_name="血糖",
                value_numeric=Decimal("92"),
                value_text=None,
                unit="mg/dL",
                reference_range="65-99",
                report_id=uuid.uuid4(),
                report=SimpleNamespace(source_name="合成檢驗所"),
            )
        ],
        [
            SimpleNamespace(
                **person,
                observed_at=NOW,
                note="比較有精神",
                action=SimpleNamespace(
                    title="Review: Blood pressure signal", source_rule_code="BP_HIGH"
                ),
            )
        ],
    )  # type: ignore[list-item]
    shown = {
        item.kind: text
        for item, text in zip(
            items, _translate([["historyText", asdict(item)] for item in items]), strict=True
        )
    }
    assert shown == {
        "metric": {"title": "量測", "primary_value": "8,000 步 · 7.5 小時", "detail": None},
        "symptom": {
            "title": "症狀",
            "primary_value": "頭痛",
            "detail": "嚴重程度 3/5 · 45 分鐘 · 休息後好轉",
        },
        "report_observation": {"title": "血糖", "primary_value": "92", "detail": "參考範圍：65-99"},
        "action_outcome": {
            "title": "行動結果",
            "primary_value": "比較有精神",
            "detail": "行動：查看：血壓訊號",
        },
    }


def test_anything_unknown_is_shown_as_the_api_wrote_it() -> None:
    component = asdict(health_score.build_health_score(metrics=[], now=NOW).components[0])
    item = asdict(_attention_items()[-1])
    insight = asdict(_insights()[0])
    recommendation = asdict(_recommendations()[0])
    new_rule = {"rule_version": "new-rules-v2"}
    calls: list[tuple[list[Any], Any]] = [
        (["alertName", "FUTURE_RULE"], "FUTURE_RULE"),
        (["actionTitle", "Evening walk", None], "Evening walk"),
        (["actionTitle", "Review: Future signal", "FUTURE_RULE"], "Review: Future signal"),
        (["codeLabel", "score.inputs", "toString"], "toString"),
        (["requestErrorText", 409, "future_code", "A new message."], "A new message."),
        (["requestErrorText", 409, None, "A new message."], "A new message."),
        (["requestErrorText", 500, None, None], "伺服器沒有完成這個要求（500）。"),
        (
            ["requestErrorText", 422, None, {"message": "Invalid CSV", "code": "FUTURE", "row": 2}],
            "CSV 沒有匯入。第 2 列：Invalid CSV（FUTURE）",
        ),
        (
            ["intakeError", {"error_message": "New failure.", "error_code": None}],
            "New failure.",
        ),
        (["provenanceText", "future_parser:cell-4"], "future_parser:cell-4"),
        (
            ["scoreComponentText", component, "deterministic-health-score-v2"],
            {"label": "心血管", "rationale": component["rationale"]},
        ),
        (
            [
                "scoreComponentText",
                {**component, "rationale_params": {}},
                health_score.RULE_VERSION,
            ],
            {"label": "心血管", "rationale": component["rationale"]},
        ),
        (
            ["scoreLimitations", {**new_rule, "limitations": "New limits."}],
            "New limits.",
        ),
        (
            ["attentionText", {**item, **new_rule, "kind": "future", "rationale_code": "future"}],
            {name: item[name] for name in ("title", "limitations", "rationale")},
        ),
        (["insightHeadline", {**insight, "headline_params": {}}], insight["headline"]),
        (["insightHeadline", {**insight, "insight_type": "future"}], insight["headline"]),
        (
            ["recommendationText", {**recommendation, **new_rule, "source_rule_code": "FUTURE"}],
            {
                name: recommendation[name]
                for name in ("title", "rationale", "suggested_action", "limitations")
            },
        ),
    ]
    for (call, expected), shown in zip(calls, _translate([c for c, _ in calls]), strict=True):
        assert shown == expected, call


def test_codes_and_values_reach_the_web_app(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = client.get("/v1/persons").json()[0]["id"]
    base = f"/v1/persons/{person_id}"

    def post(path: str, payload: dict[str, object] | None = None) -> dict[str, Any]:
        response = client.post(f"{base}/{path}", headers=csrf_headers(client), json=payload)
        assert response.status_code in (200, 201), response.text
        return response.json()

    now = datetime.now(UTC)
    for days, weight in ((2, 70), (1, 71.5)):
        post(
            "metrics",
            {"recorded_at": (now - timedelta(days=days)).isoformat(), "weight_kg": weight},
        )
    post("symptoms", {"symptom": "頭痛", "occurred_at": now.isoformat(), "severity": 3})
    action = post("actions", {"title": "散步", "due_at": (now - timedelta(days=1)).isoformat()})
    post(f"actions/{action['id']}/complete")
    post(f"actions/{action['id']}/outcomes", {"note": "有精神", "observed_at": now.isoformat()})
    post("actions", {"title": "量血壓", "due_at": (now - timedelta(days=1)).isoformat()})

    score = client.get(f"{base}/health-score").json()
    today = client.get(f"{base}/assistant/today").json()
    timeline = client.get(f"{base}/history").json()
    calls = [
        *(["scoreComponentText", item, score["rule_version"]] for item in score["components"]),
        *(["attentionText", item] for item in today["daily_attention"]),
        *(["insightHeadline", item] for item in today["insights"]),
        *(["historyText", item] for item in timeline),
    ]
    shown = _translate(calls)
    for call, text in zip(calls, shown, strict=True):
        for value in text.values() if isinstance(text, dict) else [text]:
            if value is not None and value != "有精神":
                _assert_chinese(json.dumps(call[1]), value)
    assert "體重從 70 公斤 變成 71.5 公斤。" in shown


# --- No interface text outside the strings file ---------------------------------

OUTSIDE = "app/sample.tsx"
BAD_SAMPLES = {
    "element text": (OUTSIDE, "export const A = () => <p>Save</p>;"),
    "text beside a value": (OUTSIDE, "export const A = (n: number) => <p>{n} days</p>;"),
    "chinese text": (OUTSIDE, "export const A = () => <p>儲存</p>;"),
    "read aloud": (OUTSIDE, 'export const A = () => <a aria-label="open">{1}</a>;'),
    "placeholder": (OUTSIDE, 'export const A = () => <input placeholder="name" />;'),
    "chosen text": (OUTSIDE, 'export const A = (b: boolean) => <p>{b ? "done" : "open"}</p>;'),
    "conditional text": (OUTSIDE, 'export const A = (b: boolean) => <p>{b && "done"}</p>;'),
    "template text": (OUTSIDE, "export const A = (n: number) => <p>{`${n} days`}</p>;"),
    "message": (OUTSIDE, 'export const message = "Could not save";'),
    "one word": (OUTSIDE, 'export const label = "Saved";'),
    "handler message": (
        OUTSIDE,
        'export const A = () => <a onClick={() => alert("Please wait")}>{1}</a>;',
    ),
    "message in lib": ("lib/sample.ts", "export const f = (n: number) => `Row ${n} is wrong`;"),
    "english in the strings file": ("lib/strings.ts", 'export const strings = { save: "Save" };'),
    "english left in chinese": (
        "lib/strings.ts",
        "export const strings = { row: (n: number) => `第 ${n} row 錯誤` };",
    ),
}
GOOD_SAMPLES = {
    "code only": (
        OUTSIDE,
        '"use client";\nimport type { A } from "some package";\n'
        "export const B = ({ kind }: { kind: A }) => (\n"
        '  <p className="card wide" data-testid="one two" hidden={kind === "report_done"}>\n'
        "    {kind} · {1}/5\n  </p>\n);",
    ),
    "terms in the strings file": (
        "lib/strings.ts",
        'export const strings = { file: "選擇 CSV 檔案，單位是 mmHg。" };',
    ),
}


def test_ui_text_stays_in_the_strings_file() -> None:
    samples = {**BAD_SAMPLES, **GOOD_SAMPLES}
    found = _node(
        LINT,
        {
            "samples": [[name, path, code] for name, (path, code) in samples.items()],
            "files": ["app", "lib"],
        },
    )
    assert found.pop("files") == []
    assert [name for name in BAD_SAMPLES if not found[name]] == []
    assert {name: found[name] for name in GOOD_SAMPLES} == dict.fromkeys(GOOD_SAMPLES, [])


@pytest.mark.parametrize("name", ["exceptions", "englishTerms"])
def test_every_exception_has_a_reason_and_is_still_used(name: str) -> None:
    listed = _node(
        "const rule = await import(process.argv[1] + '/eslint-rules/ui-text.mjs');"
        f"console.log(JSON.stringify(rule.{name}));",
        None,
    )
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for folder in ("app", "lib")
        for path in (WEB / folder).rglob("*.ts*")
    )
    assert listed
    for entry in listed:
        assert entry["reason"].strip()
        assert entry["text"].replace("\n", "\\n") in source, entry["text"]
