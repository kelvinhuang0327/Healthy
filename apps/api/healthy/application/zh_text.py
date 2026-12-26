"""The Traditional Chinese the server writes itself: the summary export and its codes.

The web app words the same codes in ``apps/web/lib/strings.ts``.
``tests/api/test_summary_export.py`` fails when a sentence here differs from it. A code
without an entry is shown as it is, so nothing is hidden.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, time, timedelta, timezone

from healthy.domain import action_recommendations, health_score

# Taiwan has had no daylight saving time since 1980.
TAIWAN = timezone(timedelta(hours=8))

NONE = "無"
RELATIONSHIPS: dict[str, str] = {
    "self": "本人",
    "family": "家人",
    "child": "子女",
    "parent": "父母",
    "spouse": "配偶",
    "caregiver": "照顧者",
}
METRIC_SOURCES: dict[str, str] = {
    "manual": "手動輸入",
    "external_csv": "CSV 匯入",
}
SCORE_STATUSES: dict[str, str] = {
    "stable": "穩定",
    "monitor": "留意",
    "attention": "需要注意",
    "insufficient_data": "資料不足",
}
SCORE_INPUTS: dict[str, str] = {
    "blood_pressure": "血壓",
    "blood_glucose": "血糖",
    "steps": "步數",
    "sleep_hours": "睡眠時間",
    "weight_kg": "體重",
    "height_cm": "身高",
    "named_labs": "檢驗項目",
    "symptom_duration_days": "症狀持續天數",
    "safe_route_b_risk_alerts": "固定規則警示",
    "ai_summary": "AI 摘要",
    "ai_generated_alerts": "AI 產生的警示",
    "external_metric_alerts": "外部量測警示",
    "unsupported_chronic_risk_alerts": "未支援的慢性病風險警示",
}
SCORE_LIMITS = (
    "這個分數只用 Healthy 目前的固定規則和資料計算。缺少的一般資料不扣分。"
    "AI 摘要、AI 產生的警示、外部量測警示和未支援的慢性病風險警示無法取得，沒有計入。"
    "這是產品提供的參考訊號，不是診斷，也不是醫療建議。"
)
RECOMMENDATION_TITLES: dict[str, str] = {
    "BMI_UNDER": "BMI 訊號",
    "BMI_OVER": "BMI 訊號",
    "BMI_OBESE": "BMI 訊號",
    "BP_HIGH": "血壓訊號",
    "GLUCOSE_HIGH": "血糖訊號",
    "LIVER_ALT_HIGH": "ALT 檢驗訊號",
    "LIVER_AST_HIGH": "AST 檢驗訊號",
    "UA_HIGH": "尿酸檢驗訊號",
    "LIPID_CHOLESTEROL_HIGH": "總膽固醇訊號",
    "LIPID_LDL_HIGH": "LDL 膽固醇訊號",
    "LIPID_HDL_LOW": "HDL 膽固醇訊號",
    "LIPID_TG_HIGH": "三酸甘油酯訊號",
}
RECOMMENDATION_ACTION = (
    "請查看原始紀錄和當時的情況。如果想了解這個訊號對你的意義，可以和合格的醫療人員討論。"
)


def label(table: Mapping[str, str], code: str) -> str:
    return table.get(code, code)


def labels(table: Mapping[str, str], codes: Iterable[str]) -> str:
    return "、".join(label(table, code) for code in codes) or NONE


def format_report_time(value: datetime) -> str:
    """Write only the date when a report gave no time.

    Such a date is stored as midnight UTC. Shifting it would show a time nobody recorded.
    """
    if value.astimezone(UTC).time() == time():
        return _date(value.astimezone(UTC))
    return format_instant(value)


def format_instant(value: datetime) -> str:
    """Write an instant in Taiwan time, the way the web app does."""
    local = value.astimezone(TAIWAN)
    half = "上午" if local.hour < 12 else "下午"
    return f"{_date(local)} {half}{local.hour % 12 or 12}:{local.minute:02d}"


def _date(value: datetime) -> str:
    return f"{value.year}/{value.month}/{value.day}"


def score_limitations(rule_version: str, limitations: str) -> str:
    return SCORE_LIMITS if rule_version == health_score.RULE_VERSION else limitations


def action_title(title: str, source_rule_code: str | None) -> str:
    """An action made from a recommendation was saved with an English title."""
    signal = RECOMMENDATION_TITLES.get(source_rule_code or "")
    return title if signal is None else f"查看：{signal}"


def action_description(
    description: str | None, recommendation_rule_version: str | None
) -> str | None:
    if (
        description is not None
        and recommendation_rule_version == action_recommendations.RULE_VERSION
    ):
        return RECOMMENDATION_ACTION
    return description
