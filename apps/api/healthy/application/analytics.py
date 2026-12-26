from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations
from statistics import median
from typing import Final, Literal

from healthy.infrastructure.models import HealthMetric, HealthReportObservationModel

AnalyticsDirection = Literal[
    "up",
    "down",
    "stable",
    # The estimate moves, but only because of one reading.
    "unclear",
    "insufficient_data",
    "no_data",
]
AnalyticsSourceType = Literal["manual", "external_csv", "report"]
AnalyticsTrendMethod = Literal["theil_sen"]

# The slope is the median of the slopes between every pair of readings, so a few
# unusual readings cannot pull it the way a first-to-last comparison can.
TREND_METHOD: Final[AnalyticsTrendMethod] = "theil_sen"
# Fewer readings than this, or readings spread over less time than this, are
# reported as insufficient data instead of being extrapolated to a daily change.
MIN_TREND_POINTS = 3
MIN_TREND_SPAN = timedelta(days=1)
# A display cut-off, not a medical threshold: smaller changes over the observed
# span, relative to the median value, are described as stable.
STABLE_CHANGE_PERCENT = 2.0
# In a short series one reading is part of a large share of the pairs. Up to this
# many readings, a direction must also hold when any single reading is left out.
LEAVE_ONE_OUT_MAX_POINTS = 30
# Pairwise work grows with the square of the series. Longer series are first
# reduced to the median of this many equal time buckets.
MAX_PAIRWISE_POINTS = 400
MAX_PERIOD_DAYS = 1826

_ZERO_TOLERANCE = 1e-9
_SECONDS_PER_DAY = 86400


@dataclass(frozen=True, slots=True)
class AnalyticsPoint:
    observed_at: datetime
    value: float
    source_type: AnalyticsSourceType
    source_id: uuid.UUID
    source_name: str | None = None


@dataclass(frozen=True, slots=True)
class SeriesSummary:
    points: int
    first_value: float | None
    last_value: float | None
    median_value: float | None
    min_value: float | None
    max_value: float | None
    change_percent: float | None
    slope_per_day: float | None
    direction: AnalyticsDirection
    series: tuple[AnalyticsPoint, ...]


@dataclass(frozen=True, slots=True)
class AnalyticsSummary:
    metric: str
    label: str
    unit: str
    chart: str
    trend: SeriesSummary


@dataclass(frozen=True, slots=True)
class LabTrend:
    code: str
    label: str
    unit: str | None
    other_units: tuple[str | None, ...]
    trend: SeriesSummary


@dataclass(frozen=True, slots=True)
class HealthAnalytics:
    period_days: int
    summaries: tuple[AnalyticsSummary, ...]
    lab_trends: tuple[LabTrend, ...]


# metric field, label, unit, chart. Metrics that share a chart are drawn together.
_TREND_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("systolic_bp_mm_hg", "Systolic blood pressure", "mmHg", "blood_pressure"),
    ("diastolic_bp_mm_hg", "Diastolic blood pressure", "mmHg", "blood_pressure"),
    ("heart_rate_bpm", "Heart rate", "bpm", "heart_rate_bpm"),
    ("steps", "Steps", "steps", "steps"),
    ("weight_kg", "Weight", "kg", "weight_kg"),
    ("blood_glucose_mg_dl", "Blood glucose", "mg/dL", "blood_glucose_mg_dl"),
    ("sleep_hours", "Sleep", "hours", "sleep_hours"),
)

# (days since the first reading, value), ordered by time.
_TimedValues = list[tuple[float, float]]


def _theil_sen_slope(values: _TimedValues) -> float | None:
    slopes = [
        (later_value - value) / (later_day - day)
        for (day, value), (later_day, later_value) in combinations(values, 2)
        if later_day > day
    ]
    return median(slopes) if slopes else None


def _reduce_to_buckets(values: _TimedValues) -> _TimedValues:
    if len(values) <= MAX_PAIRWISE_POINTS:
        return values
    start = values[0][0]
    width = (values[-1][0] - start) / MAX_PAIRWISE_POINTS
    buckets: dict[int, _TimedValues] = {}
    for day, value in values:
        index = min(int((day - start) / width), MAX_PAIRWISE_POINTS - 1)
        buckets.setdefault(index, []).append((day, value))
    return [
        (median(day for day, _ in bucket), median(value for _, value in bucket))
        for _, bucket in sorted(buckets.items())
    ]


def _direction_of(
    slope: float | None, *, span_days: float, median_value: float
) -> AnalyticsDirection:
    if slope is None:
        return "stable"
    if abs(median_value) > _ZERO_TOLERANCE:
        change = slope * span_days / abs(median_value) * 100
        cutoff = STABLE_CHANGE_PERCENT
    else:
        # No percentage exists around zero; any typical movement counts.
        change = slope
        cutoff = _ZERO_TOLERANCE
    if change > cutoff:
        return "up"
    if change < -cutoff:
        return "down"
    return "stable"


def _estimate_trend(
    values: _TimedValues, *, median_value: float
) -> tuple[AnalyticsDirection, float | None]:
    span_days = values[-1][0] - values[0][0]
    if len(values) < MIN_TREND_POINTS or span_days < MIN_TREND_SPAN / timedelta(days=1):
        return "insufficient_data", None

    reduced = _reduce_to_buckets(values)
    slope = _theil_sen_slope(reduced)
    direction = _direction_of(slope, span_days=span_days, median_value=median_value)
    if direction != "stable" and len(reduced) <= LEAVE_ONE_OUT_MAX_POINTS:
        for index in range(len(reduced)):
            without_one = _theil_sen_slope(reduced[:index] + reduced[index + 1 :])
            if direction != _direction_of(
                without_one, span_days=span_days, median_value=median_value
            ):
                return "unclear", None
    return direction, slope


def summarize_series(points: Iterable[AnalyticsPoint]) -> SeriesSummary:
    series = tuple(sorted(points, key=lambda point: (point.observed_at, str(point.source_id))))
    if not series:
        return SeriesSummary(
            points=0,
            first_value=None,
            last_value=None,
            median_value=None,
            min_value=None,
            max_value=None,
            change_percent=None,
            slope_per_day=None,
            direction="no_data",
            series=(),
        )

    start = series[0].observed_at
    timed_values = [
        ((point.observed_at - start).total_seconds() / _SECONDS_PER_DAY, point.value)
        for point in series
    ]
    values = [point.value for point in series]
    median_value = median(values)
    direction, slope = _estimate_trend(timed_values, median_value=median_value)
    change_percent = None
    if slope is not None and abs(median_value) > _ZERO_TOLERANCE:
        change_percent = slope * timed_values[-1][0] / abs(median_value) * 100

    return SeriesSummary(
        points=len(series),
        first_value=round(values[0], 4),
        last_value=round(values[-1], 4),
        median_value=round(median_value, 4),
        min_value=round(min(values), 4),
        max_value=round(max(values), 4),
        change_percent=round(change_percent, 3) if change_percent is not None else None,
        slope_per_day=round(slope, 6) if slope is not None else None,
        direction=direction,
        series=series,
    )


def _metric_source_type(metric: HealthMetric) -> AnalyticsSourceType:
    return "external_csv" if metric.source_type == "external_csv" else "manual"


def _summarize_metrics(metrics: Sequence[HealthMetric]) -> tuple[AnalyticsSummary, ...]:
    summaries = []
    for field_name, label, unit, chart in _TREND_FIELDS:
        points = []
        for metric in metrics:
            value = getattr(metric, field_name)
            if value is not None:
                points.append(
                    AnalyticsPoint(
                        observed_at=metric.recorded_at,
                        value=float(value),
                        source_type=_metric_source_type(metric),
                        source_id=metric.id,
                    )
                )
        summaries.append(
            AnalyticsSummary(
                metric=field_name,
                label=label,
                unit=unit,
                chart=chart,
                trend=summarize_series(points),
            )
        )
    return tuple(summaries)


def _unit_key(unit: str | None) -> str | None:
    """Join spellings of one unit; different units are never converted or merged."""
    compact = "".join((unit or "").split()).casefold()
    if not compact:
        return None
    # casefold() already maps the micro sign to the Greek letter. The health score
    # treats IU/L and U/L as the same enzyme unit, so the charts do too.
    return "u/l" if compact == "iu/l" else compact


def _summarize_lab_results(
    observations: Sequence[HealthReportObservationModel],
) -> tuple[LabTrend, ...]:
    ordered = sorted(
        (
            observation
            for observation in observations
            if observation.value_numeric is not None
            and math.isfinite(float(observation.value_numeric))
        ),
        key=lambda observation: (
            observation.observed_at,
            observation.created_at,
            str(observation.id),
        ),
    )
    by_code: dict[str, dict[str | None, list[HealthReportObservationModel]]] = {}
    for observation in ordered:
        by_unit = by_code.setdefault(observation.code.strip().upper(), {})
        by_unit.setdefault(_unit_key(observation.unit), []).append(observation)

    trends = []
    for code, by_unit in sorted(by_code.items()):
        # The newest spelling of a unit or name is the one shown.
        unit_labels = {key: (rows[-1].unit if key else None) for key, rows in by_unit.items()}
        for unit_key in sorted(by_unit, key=lambda key: (key is None, key or "")):
            rows = by_unit[unit_key]
            trends.append(
                LabTrend(
                    code=code,
                    label=rows[-1].display_name,
                    unit=unit_labels[unit_key],
                    other_units=tuple(
                        unit_labels[key]
                        for key in sorted(by_unit, key=lambda key: (key is None, key or ""))
                        if key != unit_key
                    ),
                    trend=summarize_series(
                        AnalyticsPoint(
                            observed_at=row.observed_at,
                            value=float(row.value_numeric),
                            source_type="report",
                            source_id=row.id,
                            source_name=row.report.source_name,
                        )
                        for row in rows
                        if row.value_numeric is not None
                    ),
                )
            )
    return tuple(trends)


def build_health_analytics(
    metrics: Sequence[HealthMetric],
    observations: Sequence[HealthReportObservationModel] = (),
    *,
    period_days: int,
) -> HealthAnalytics:
    return HealthAnalytics(
        period_days=period_days,
        summaries=_summarize_metrics(metrics),
        lab_trends=_summarize_lab_results(observations),
    )
