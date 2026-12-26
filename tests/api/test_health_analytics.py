from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from conftest import ORIGIN, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.application.analytics import (
    MAX_PAIRWISE_POINTS,
    MAX_PERIOD_DAYS,
    AnalyticsPoint,
    SeriesSummary,
    summarize_series,
)
from healthy.infrastructure.database import Database
from healthy.infrastructure.models import HealthMetric, Person
from httpx2 import Response
from sqlalchemy import select


def _person_id(client: TestClient) -> str:
    return client.get("/v1/persons").json()[0]["id"]


def _create_metric(client: TestClient, person_id: str, **overrides: object):
    payload = {
        "recorded_at": datetime.now(UTC).isoformat(),
        "systolic_bp_mm_hg": None,
        "diastolic_bp_mm_hg": None,
        "heart_rate_bpm": None,
        "steps": None,
        "weight_kg": None,
        "blood_glucose_mg_dl": None,
        "sleep_hours": None,
        "note": None,
    }
    payload.update(overrides)
    return client.post(
        f"/v1/persons/{person_id}/metrics",
        headers=csrf_headers(client),
        json=payload,
    )


def _summary(response: Response, metric: str) -> dict[str, object]:
    return next(item for item in response.json()["summaries"] if item["metric"] == metric)


def _confirm_report(
    client: TestClient,
    person_id: str,
    *,
    observed_at: datetime,
    observations: list[dict[str, object]],
    source_name: str = "Synthetic Lab",
    confirm: bool = True,
) -> None:
    report = client.post(
        f"/v1/persons/{person_id}/reports",
        headers=csrf_headers(client),
        json={
            "schema_version": "healthy.health-report.v1",
            "source_name": source_name,
            "reported_at": observed_at.isoformat(),
            "observations": observations,
        },
    )
    assert report.status_code == 201, report.text
    if confirm:
        confirmed = client.post(
            f"/v1/persons/{person_id}/reports/{report.json()['id']}/confirm",
            headers=csrf_headers(client),
        )
        assert confirmed.status_code == 200, confirmed.text


_START = datetime(2026, 1, 1, 8, tzinfo=UTC)


def _summarize(readings: list[tuple[float, float]]) -> SeriesSummary:
    return summarize_series(
        AnalyticsPoint(
            observed_at=_START + timedelta(days=day),
            value=value,
            source_type="manual",
            source_id=uuid.UUID(int=index),
        )
        for index, (day, value) in enumerate(readings)
    )


def _daily(*values: float) -> list[tuple[float, float]]:
    return list(enumerate(values))


# (readings as (day, value), direction, slope per day, change percent)
_TREND_CASES = {
    "empty": ([], "no_data", None, None),
    "one reading": (_daily(70), "insufficient_data", None, None),
    "two readings": (_daily(70, 90), "insufficient_data", None, None),
    "three readings within one day": (
        [(0, 120), (0.003, 125), (0.006, 130)],
        "insufficient_data",
        None,
        None,
    ),
    "stable": (_daily(70, 70.1, 69.9, 70, 70.1), "stable", 0.0125, 0.071),
    "identical": (_daily(70, 70, 70), "stable", 0.0, 0.0),
    "up": (_daily(70, 71, 72, 73, 74), "up", 1.0, 5.556),
    "down": (_daily(74, 73, 72, 71, 70), "down", -1.0, -5.556),
    "unevenly spaced up": ([(0, 100), (1, 101), (10, 110)], "up", 1.0, 9.901),
    "outlier last": (_daily(70, 70.2, 69.9, 70.1, 90), "stable", 0.2, 1.141),
    "outlier first": (_daily(90, 70.1, 69.9, 70.2, 70), "stable", -0.2, -1.141),
    "outlier in the middle": (_daily(70, 70.1, 90, 70.2, 70), "stable", 0.025, 0.143),
    "outlier last of three": (_daily(70, 70, 90), "unclear", None, None),
    "outlier first of three": (_daily(90, 70, 70), "unclear", None, None),
    "outlier last of four": (_daily(70, 70.2, 69.9, 90), "unclear", None, None),
    "outlier first of four": (_daily(90, 69.9, 70.2, 70), "unclear", None, None),
    "outlier does not hide a rise": (
        _daily(70, 71, 72, 73, 74, 75, 40),
        "up",
        1.0,
        8.333,
    ),
    "same time, stable": ([(0, 70), (0, 74), (0, 72), (2, 72)], "stable", 0.0, 0.0),
    "same time, up": ([(0, 70), (0, 70), (2, 80), (2, 80)], "up", 5.0, 13.333),
    "all at the same time": ([(0, 70), (0, 80), (0, 90)], "insufficient_data", None, None),
    "first value zero": (_daily(0, 1000, 2000, 3000), "up", 1000.0, 200.0),
    "median zero": (_daily(0, 0, 0, 0, 5000), "stable", 0.0, None),
    "all zero": (_daily(0, 0, 0), "stable", 0.0, None),
}


@pytest.mark.parametrize(
    ("readings", "direction", "slope_per_day", "change_percent"),
    _TREND_CASES.values(),
    ids=_TREND_CASES.keys(),
)
def test_trend_direction_is_not_decided_by_one_reading(
    readings: list[tuple[float, float]],
    direction: str,
    slope_per_day: float | None,
    change_percent: float | None,
) -> None:
    summary = _summarize(list(reversed(readings)))

    assert summary.direction == direction
    assert summary.slope_per_day == slope_per_day
    assert summary.change_percent == change_percent
    assert summary.points == len(summary.series) == len(readings)


def test_series_summary_reports_median_range_and_every_point() -> None:
    summary = _summarize(_daily(70, 70.2, 69.9, 70.1, 90))

    assert (summary.first_value, summary.last_value) == (70, 90)
    assert (summary.median_value, summary.min_value, summary.max_value) == (70.1, 69.9, 90)
    assert [point.value for point in summary.series] == [70, 70.2, 69.9, 70.1, 90]


def test_any_single_outlier_position_in_a_flat_series_is_never_a_direction() -> None:
    for size in range(3, 13):
        for position in range(size):
            for outlier in (40.0, 120.0):
                values = [70.0] * size
                values[position] = outlier
                assert _summarize(_daily(*values)).direction in {"stable", "unclear"}


def test_long_series_keep_every_point_and_stay_fast() -> None:
    count = MAX_PAIRWISE_POINTS * 25
    readings = [(index / 24, 60 + index / 1000) for index in range(count)]
    readings[-1] = (readings[-1][0], 500)

    started = time.perf_counter()
    summary = _summarize(readings)

    assert time.perf_counter() - started < 5
    assert summary.points == len(summary.series) == count
    assert summary.direction == "up"
    assert summary.slope_per_day == 0.024


def test_empty_analytics_returns_fixed_no_data_summaries(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)

    response = client.get(f"/v1/persons/{person_id}/analytics")

    assert response.status_code == 200
    assert response.json()["period_days"] == 90
    assert [item["metric"] for item in response.json()["summaries"]] == [
        "systolic_bp_mm_hg",
        "diastolic_bp_mm_hg",
        "heart_rate_bpm",
        "steps",
        "weight_kg",
        "blood_glucose_mg_dl",
        "sleep_hours",
    ]
    assert all(
        item["points"] == 0 and item["direction"] == "no_data" and item["series"] == []
        for item in response.json()["summaries"]
    )
    assert response.json()["trend_method"] == "theil_sen"
    assert response.json()["lab_trends"] == []


def test_analytics_summarizes_recent_values_excludes_old_values_and_is_deterministic(
    client: TestClient,
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC)
    first_metric = _create_metric(
        client,
        person_id,
        recorded_at=(now - timedelta(days=10)).isoformat(),
        systolic_bp_mm_hg=120,
        diastolic_bp_mm_hg=80,
        weight_kg=80,
        blood_glucose_mg_dl=100,
    )
    assert first_metric.status_code == 201, first_metric.text
    second_metric = _create_metric(
        client,
        person_id,
        recorded_at=(now - timedelta(days=5)).isoformat(),
        systolic_bp_mm_hg=126,
        diastolic_bp_mm_hg=82,
        weight_kg=84,
        blood_glucose_mg_dl=90,
    )
    assert second_metric.status_code == 201, second_metric.text
    third_metric = _create_metric(
        client,
        person_id,
        recorded_at=(now - timedelta(days=4)).isoformat(),
        systolic_bp_mm_hg=128,
        diastolic_bp_mm_hg=83,
        weight_kg=85,
        blood_glucose_mg_dl=88,
    )
    assert third_metric.status_code == 201, third_metric.text
    old_metric = _create_metric(
        client,
        person_id,
        recorded_at=(now - timedelta(days=60)).isoformat(),
        weight_kg=50,
    )
    assert old_metric.status_code == 201, old_metric.text

    response = client.get(f"/v1/persons/{person_id}/analytics?days=30")
    repeat = client.get(f"/v1/persons/{person_id}/analytics?days=30")

    assert response.status_code == repeat.status_code == 200
    assert response.json() == repeat.json()
    assert response.json()["period_days"] == 30
    systolic = _summary(response, "systolic_bp_mm_hg")
    diastolic = _summary(response, "diastolic_bp_mm_hg")
    metric_ids = [item.json()["id"] for item in (first_metric, second_metric, third_metric)]
    assert {key: value for key, value in systolic.items() if key != "series"} == {
        "metric": "systolic_bp_mm_hg",
        "label": "Systolic blood pressure",
        "unit": "mmHg",
        "chart": "blood_pressure",
        "points": 3,
        "first_value": 120.0,
        "last_value": 128.0,
        "median_value": 126.0,
        "min_value": 120.0,
        "max_value": 128.0,
        "change_percent": 6.349,
        "slope_per_day": 1.333333,
        "direction": "up",
    }
    # Blood pressure is one chart: both series come from the same readings.
    assert diastolic["chart"] == "blood_pressure"
    assert [point["value"] for point in systolic["series"]] == [120.0, 126.0, 128.0]
    assert [point["value"] for point in diastolic["series"]] == [80.0, 82.0, 83.0]
    for series in (systolic["series"], diastolic["series"]):
        assert [point["source_id"] for point in series] == metric_ids
        assert {point["source_type"] for point in series} == {"manual"}
    assert _summary(response, "weight_kg")["points"] == 3
    assert _summary(response, "weight_kg")["direction"] == "up"
    assert _summary(response, "blood_glucose_mg_dl")["direction"] == "down"


def test_one_unusual_weight_is_not_an_increase(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC)
    for days_ago, weight in zip((5, 4, 3, 2, 1), (70, 70.2, 69.9, 70.1, 90), strict=True):
        created = _create_metric(
            client,
            person_id,
            recorded_at=(now - timedelta(days=days_ago)).isoformat(),
            weight_kg=weight,
        )
        assert created.status_code == 201, created.text

    weight_summary = _summary(client.get(f"/v1/persons/{person_id}/analytics"), "weight_kg")

    assert weight_summary["direction"] == "stable"
    assert weight_summary["change_percent"] == 1.141
    assert weight_summary["median_value"] == 70.1
    assert (weight_summary["min_value"], weight_summary["max_value"]) == (69.9, 90.0)


def test_lab_trends_group_by_code_and_never_mix_units(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    now = datetime.now(UTC)
    # (days ago, code, display name, value, unit)
    results: list[tuple[int, str, str, object, str | None]] = [
        (400, "GLUCOSE", "Glucose", 300, "mg/dL"),
        (50, "GLUCOSE", "Glucose", 90, "mg/dL"),
        (40, "glucose", "Glucose", 95, "MG/DL"),
        (30, "GLUCOSE", "Fasting glucose", 100, "mg / dL"),
        (20, "GLUCOSE", "Fasting glucose", 5.5, "mmol/L"),
        (10, "GLUCOSE", "Fasting glucose", 99, None),
        (30, "ALT", "ALT", 30, "IU/L"),
        (20, "ALT", "ALT", 31, "U/L"),
        (20, "URINE_PROTEIN", "Urine protein", None, None),
    ]
    for days_ago, code, name, value, unit in results:
        _confirm_report(
            client,
            person_id,
            observed_at=now - timedelta(days=days_ago),
            source_name=f"Lab {days_ago}",
            observations=[
                {
                    "code": code,
                    "display_name": name,
                    "value_numeric": value,
                    "value_text": "negative" if value is None else None,
                    "unit": unit,
                }
            ],
        )
    _confirm_report(
        client,
        person_id,
        observed_at=now - timedelta(days=5),
        observations=[
            {"code": "LDL", "display_name": "LDL", "value_numeric": 100, "unit": "mg/dL"}
        ],
        confirm=False,
    )

    response = client.get(f"/v1/persons/{person_id}/analytics?days=90")

    assert response.status_code == 200, response.text
    trends = response.json()["lab_trends"]
    assert [
        (
            item["code"],
            item["label"],
            item["unit"],
            item["other_units"],
            item["direction"],
            [point["value"] for point in item["series"]],
        )
        for item in trends
    ] == [
        ("ALT", "ALT", "U/L", [], "insufficient_data", [30.0, 31.0]),
        ("GLUCOSE", "Fasting glucose", "mg / dL", ["mmol/L", None], "up", [90.0, 95.0, 100.0]),
        ("GLUCOSE", "Fasting glucose", "mmol/L", ["mg / dL", None], "insufficient_data", [5.5]),
        ("GLUCOSE", "Fasting glucose", None, ["mg / dL", "mmol/L"], "insufficient_data", [99.0]),
    ]
    assert trends[1]["slope_per_day"] == 0.5
    assert [(point["source_type"], point["source_name"]) for point in trends[1]["series"]] == [
        ("report", "Lab 50"),
        ("report", "Lab 40"),
        ("report", "Lab 30"),
    ]

    longest = client.get(f"/v1/persons/{person_id}/analytics?days={MAX_PERIOD_DAYS}")
    assert longest.json()["lab_trends"][1]["points"] == 4
    too_long = client.get(f"/v1/persons/{person_id}/analytics?days={MAX_PERIOD_DAYS + 1}")
    assert too_long.status_code == 422


def test_analytics_preserves_person_isolation(client: TestClient) -> None:
    assert register(client, email="analytics-owner-a@example.com").status_code == 201
    person_a = _person_id(client)
    assert _create_metric(client, person_a, heart_rate_bpm=72).status_code == 201
    _confirm_report(
        client,
        person_a,
        observed_at=datetime.now(UTC) - timedelta(days=1),
        observations=[
            {"code": "LDL", "display_name": "LDL", "value_numeric": 100, "unit": "mg/dL"}
        ],
    )
    assert len(client.get(f"/v1/persons/{person_a}/analytics").json()["lab_trends"]) == 1

    # A second Person in the same account does not see them either.
    sibling = client.post(
        "/v1/persons",
        headers=csrf_headers(client),
        json={"display_name": "Sibling", "relationship": "child"},
    )
    assert sibling.status_code == 201, sibling.text
    sibling_analytics = client.get(f"/v1/persons/{sibling.json()['id']}/analytics").json()
    assert sibling_analytics["lab_trends"] == []
    assert all(item["series"] == [] for item in sibling_analytics["summaries"])

    other = TestClient(client.app, base_url=ORIGIN)
    assert register(other, email="analytics-owner-b@example.com").status_code == 201
    person_b = _person_id(other)

    assert other.get(f"/v1/persons/{person_a}/analytics").status_code == 404
    other_analytics = other.get(f"/v1/persons/{person_b}/analytics").json()
    assert all(item["points"] == 0 for item in other_analytics["summaries"])
    assert other_analytics["lab_trends"] == []

    with TestClient(client.app, base_url=ORIGIN) as anonymous:
        assert anonymous.get(f"/v1/persons/{person_a}/analytics").status_code == 401


def test_analytics_get_is_zero_write(client: TestClient, database: Database) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    assert _create_metric(client, person_id, heart_rate_bpm=72).status_code == 201

    def snapshot() -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
        with next(database.sessions()) as database_session:
            return (
                list(
                    database_session.execute(
                        select(Person.id, Person.updated_at).order_by(Person.id)
                    )
                ),
                list(
                    database_session.execute(
                        select(HealthMetric.id, HealthMetric.created_at).order_by(HealthMetric.id)
                    )
                ),
            )

    before = snapshot()
    assert client.get(f"/v1/persons/{person_id}/analytics").status_code == 200
    after = snapshot()

    assert after == before
