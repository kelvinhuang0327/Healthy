from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from healthy.application import zh_text
from healthy.application.services import get_health_score
from healthy.infrastructure.active_records import active_records, active_report_observations
from healthy.infrastructure.models import (
    HealthAction,
    HealthMetric,
    HealthReportModel,
    HealthReportObservationModel,
    Person,
    SymptomLog,
)


def _text(value: object) -> str:
    if value is None:
        return "沒有記錄"
    if isinstance(value, datetime):
        return zh_text.format_instant(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _field(label: str, value: object) -> str:
    return f"<p><strong>{escape(label)}：</strong>{escape(_text(value))}</p>"


def render_person_summary(database_session: Session, person: Person, now: datetime) -> str:
    """Render an owned person's bounded, read-only snapshot without saving an export."""
    parts = [
        '<!doctype html><html lang="zh-Hant-TW"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">",
        "<title>Healthy 健康摘要</title>",
        "<style>body{font:16px system-ui,sans-serif;max-width:800px;margin:2rem auto;"
        "padding:0 1rem;line-height:1.6;overflow-wrap:anywhere}p{white-space:pre-wrap}"
        "section{border-top:1px solid #ccc;margin-top:2rem}li{margin-bottom:1rem}"
        "@media print{body{margin:0}h2{break-after:avoid}li{break-inside:avoid}}</style>",
        "</head><body><h1>Healthy 健康摘要</h1>",
        _field("成員", person.display_name),
        _field("成員編號", person.id),
        _field("關係", zh_text.label(zh_text.RELATIONSHIPS, person.relationship)),
        _field("身高（公分）", person.height_cm),
        _field("產生時間", now),
        "<p>這份摘要是下載當時的紀錄，不是診斷。沒有記錄的項目不代表正常。"
        "時間都是台灣時間（UTC+8）。這份摘要不是完整的資料備份。</p>",
    ]
    metric = database_session.scalar(
        active_records(HealthMetric)
        .where(HealthMetric.person_id == person.id)
        .order_by(
            HealthMetric.recorded_at.desc(), HealthMetric.created_at.desc(), HealthMetric.id.desc()
        )
        .limit(1)
    )
    parts.append("<section><h2>最近一次量測</h2>")
    if metric is None:
        parts.append("<p>還沒有量測紀錄。</p>")
    else:
        for label, value in (
            ("量測時間", metric.recorded_at),
            ("紀錄編號", metric.id),
            ("來源", zh_text.label(zh_text.METRIC_SOURCES, metric.source_type)),
            ("收縮壓（mmHg）", metric.systolic_bp_mm_hg),
            ("舒張壓（mmHg）", metric.diastolic_bp_mm_hg),
            ("心率（次/分）", metric.heart_rate_bpm),
            ("步數（步）", metric.steps),
            ("體重（公斤）", metric.weight_kg),
            ("血糖（mg/dL）", metric.blood_glucose_mg_dl),
            ("睡眠時間（小時）", metric.sleep_hours),
            ("備註", metric.note),
        ):
            parts.append(_field(label, value))
    parts.append("</section><section><h2>最近一份已確認的健檢報告（最多 100 項）</h2>")
    report = database_session.scalar(
        active_records(HealthReportModel)
        .where(HealthReportModel.person_id == person.id, HealthReportModel.status == "confirmed")
        .order_by(
            HealthReportModel.reported_at.desc(),
            HealthReportModel.created_at.desc(),
            HealthReportModel.id.desc(),
        )
        .limit(1)
    )
    if report is None:
        parts.append("<p>沒有已確認的健檢報告。還沒核對確認的報告不會列入。</p>")
    else:
        parts.extend(
            [
                _field("報告來源", report.source_name),
                _field("報告日期", zh_text.format_report_time(report.reported_at)),
            ]
        )
        observations = database_session.scalars(
            active_report_observations()
            .where(
                HealthReportObservationModel.report_id == report.id,
                HealthReportObservationModel.person_id == person.id,
            )
            .order_by(
                HealthReportObservationModel.observed_at.desc(), HealthReportObservationModel.id
            )
            .limit(100)
        )
        parts.append("<ul>")
        for observation in observations:
            parts.extend(
                [
                    "<li>",
                    _field("項目", observation.display_name),
                    _field("項目代碼", observation.code),
                    _field(
                        "結果",
                        observation.value_numeric
                        if observation.value_numeric is not None
                        else observation.value_text,
                    ),
                    _field("單位", observation.unit),
                    _field("文件上的參考範圍", observation.reference_range),
                    _field("檢驗日期", zh_text.format_report_time(observation.observed_at)),
                    "</li>",
                ]
            )
        parts.append("</ul>")
    parts.append("</section><section><h2>最近的症狀（最多 5 筆）</h2><ul>")
    symptoms = list(
        database_session.scalars(
            active_records(SymptomLog)
            .where(SymptomLog.person_id == person.id)
            .order_by(
                SymptomLog.occurred_at.desc(), SymptomLog.created_at.desc(), SymptomLog.id.desc()
            )
            .limit(5)
        )
    )
    if not symptoms:
        parts.append("<li>還沒有症狀紀錄。</li>")
    for symptom in symptoms:
        parts.extend(
            [
                "<li>",
                _field("症狀", symptom.symptom),
                _field("發生時間", symptom.occurred_at),
                _field("嚴重程度（1 到 5）", symptom.severity),
                _field("持續時間（分鐘）", symptom.duration_minutes),
                _field("備註", symptom.note),
                "</li>",
            ]
        )
    parts.append("</ul></section><section><h2>待完成的行動（最多 5 個，由新到舊）</h2><ul>")
    actions = list(
        database_session.scalars(
            select(HealthAction)
            .where(HealthAction.person_id == person.id, HealthAction.status == "todo")
            .order_by(HealthAction.created_at.desc(), HealthAction.id.desc())
            .limit(5)
        )
    )
    if not actions:
        parts.append("<li>沒有待完成的行動。</li>")
    for action in actions:
        parts.extend(
            [
                "<li>",
                _field("行動", zh_text.action_title(action.title, action.source_rule_code)),
                _field(
                    "說明",
                    zh_text.action_description(
                        action.description, action.recommendation_rule_version
                    ),
                ),
                _field("期限", action.due_at),
                "</li>",
            ]
        )
    parts.append("</ul></section><section><h2>健康分數（固定規則計算）</h2>")
    score = get_health_score(
        database_session, owner_account_id=person.owner_account_id, person_id=person.id
    )
    if score is not None:
        parts.extend(
            [
                _field(
                    "分數",
                    "無法計算：資料不足"
                    if score.anchor_at is None or score.status == "insufficient_data"
                    else score.score,
                ),
                _field(
                    "狀態",
                    zh_text.label(
                        zh_text.SCORE_STATUSES,
                        "insufficient_data" if score.anchor_at is None else score.status,
                    ),
                ),
                _field("規則版本", score.rule_version),
                _field(
                    "最新一筆資料的時間",
                    None
                    if score.anchor_at is None
                    else zh_text.format_report_time(score.anchor_at),
                ),
                _field("資料筆數", score.data_points),
                _field(
                    "已計入", zh_text.labels(zh_text.SCORE_INPUTS, score.coverage.evaluated_inputs)
                ),
                _field(
                    "缺少的一般資料",
                    zh_text.labels(zh_text.SCORE_INPUTS, score.coverage.missing_inputs),
                ),
                _field(
                    "無法取得、沒有計入",
                    zh_text.labels(zh_text.SCORE_INPUTS, score.coverage.unsupported_sources),
                ),
                _field(
                    "計算限制",
                    zh_text.score_limitations(score.rule_version, score.limitations),
                ),
            ]
        )
    else:
        parts.append("<p>目前沒有健康分數。</p>")
    parts.append(
        "<p>這些固定規則的訊號不是醫療診斷，也不代表在臨床上正確。</p></section></body></html>"
    )
    return "".join(parts)
