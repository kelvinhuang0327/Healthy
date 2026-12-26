"""Read the export of the iPhone Health app and turn it into measurement rows.

The export is a zip with one XML file that can be larger than the computer's memory,
so it is read once, in small pieces, and only totals are kept. The file is untrusted:
sizes, file count, nesting and element size are limited, and entities never expand.

How several Apple records become one row:

* Weight, blood pressure and blood glucose: one row for each measurement.
* Steps: one row a day. The iPhone and the Apple Watch count the same steps, so each
  hour uses only the source with the most steps. A record longer than three hours is a
  total written by another app; it is compared with the day's sum, never added to it.
* Heart rate: one row a day, the median of the hourly medians. A workout is measured
  every few seconds, so a plain median would show the workout instead of the day.
* Sleep: one row a night, 18:00 to 18:00, dated by the day it ends. Only time asleep
  counts, and time that two sources both report counts once.

A day belongs to the time zone Apple wrote with the record.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.parsers.expat
import zipfile
import zlib
from array import array
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from statistics import median
from typing import IO, NoReturn, cast

from healthy.domain import metrics as metrics_domain
from healthy.domain.external_imports import ParsedHealthMetricRow

MAX_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_XML_BYTES = 2 * 1024 * 1024 * 1024
MAX_ZIP_ENTRIES = 20_000
MAX_ZIP_DIRECTORY_BYTES = 4 * 1024 * 1024
MAX_ZIP_RATIO = 200
ZIP_RATIO_CHECKED_FROM_BYTES = 10 * 1024 * 1024
MAX_XML_DEPTH = 16
MAX_ELEMENT_BYTES = 1024 * 1024
MAX_PROLOG_BYTES = 256 * 1024
MAX_ROWS = 30_000
MAX_BUCKETS = 600_000
READ_BYTES = 64 * 1024

NOTE_PREFIX = "Apple 健康"

HOUR = 3600
DAY = 24 * HOUR
NIGHT_SHIFT = 6 * HOUR
LONG_STEP_RECORD = 3 * HOUR
EPOCH = date(1970, 1, 1)
EARLIEST_YEAR = 1900

# Exact by definition: the international pound, the stone, the ounce, and the
# millimetre of mercury in kilopascals.
POUND_KG = Decimal("0.45359237")
KG_PER_UNIT = {
    "kg": Decimal(1),
    "g": Decimal("0.001"),
    "lb": POUND_KG,
    "st": POUND_KG * 14,
    "oz": POUND_KG / 16,
}
MM_HG_PER_UNIT = {"mmHg": Decimal(1), "kPa": 1 / Decimal("0.133322387415")}
# One mmol of glucose weighs 180.15588 mg. Apple writes that number into the unit.
GLUCOSE_MG_PER_MMOL = Decimal("180.15588")
MG_DL_PER_MMOL_L = GLUCOSE_MG_PER_MMOL / 10
MMOL_UNIT = re.compile(r"mmol(?:<(\d{1,4}(?:\.\d{1,20})?)>)?/L")

ROOT = re.compile(rb"<HealthData[\s/>]")
DOCTYPE = re.compile(rb"<!DOCTYPE\s+HealthData\s*(?:\[.*?\]\s*)?>", re.DOTALL)
WINDOWS_DRIVE = re.compile(r"[A-Za-z]:")


class AppleHealthImportError(ValueError):
    """The file is not an export that can be read safely."""


class AppleHealthTooLargeError(AppleHealthImportError):
    """The file is over a size limit."""


class AppleHealthKind(StrEnum):
    WEIGHT = "weight"
    BLOOD_PRESSURE = "blood_pressure"
    HEART_RATE = "heart_rate"
    STEPS = "steps"
    BLOOD_GLUCOSE = "blood_glucose"
    SLEEP = "sleep"


class SkipReason(StrEnum):
    VOIDED = "voided"
    EXISTING_RECORD = "existing_record"
    REPEATED_IN_FILE = "repeated_in_file"
    INCOMPLETE_DAY = "incomplete_day"
    MISSING_UNIT = "missing_unit"
    UNKNOWN_UNIT = "unknown_unit"
    INVALID_VALUE = "invalid_value"
    OUT_OF_RANGE = "out_of_range"
    INVALID_DATE = "invalid_date"
    FUTURE_DATE = "future_date"
    UNPAIRED_BLOOD_PRESSURE = "unpaired_blood_pressure"
    NOT_ASLEEP = "not_asleep"


SYSTOLIC = "HKQuantityTypeIdentifierBloodPressureSystolic"
DIASTOLIC = "HKQuantityTypeIdentifierBloodPressureDiastolic"
KINDS = {
    "HKQuantityTypeIdentifierBodyMass": AppleHealthKind.WEIGHT,
    SYSTOLIC: AppleHealthKind.BLOOD_PRESSURE,
    DIASTOLIC: AppleHealthKind.BLOOD_PRESSURE,
    "HKQuantityTypeIdentifierHeartRate": AppleHealthKind.HEART_RATE,
    "HKQuantityTypeIdentifierStepCount": AppleHealthKind.STEPS,
    "HKQuantityTypeIdentifierBloodGlucose": AppleHealthKind.BLOOD_GLUCOSE,
    "HKCategoryTypeIdentifierSleepAnalysis": AppleHealthKind.SLEEP,
}
ASLEEP = {
    f"HKCategoryValueSleepAnalysis{value}"
    for value in ("Asleep", "AsleepUnspecified", "AsleepCore", "AsleepDeep", "AsleepREM")
}
NOT_ASLEEP = {f"HKCategoryValueSleepAnalysis{value}" for value in ("InBed", "Awake")}

# What each row says about itself, so the value can be told from a typed one.
NOTES = {
    AppleHealthKind.WEIGHT: f"{NOTE_PREFIX}：體重",
    AppleHealthKind.BLOOD_PRESSURE: f"{NOTE_PREFIX}：血壓",
    AppleHealthKind.HEART_RATE: f"{NOTE_PREFIX}：當日心率中位數（每小時中位數的中位數）",
    AppleHealthKind.STEPS: f"{NOTE_PREFIX}：當日步數合計",
    AppleHealthKind.BLOOD_GLUCOSE: f"{NOTE_PREFIX}：血糖",
    AppleHealthKind.SLEEP: f"{NOTE_PREFIX}：前一晚睡著的時間合計",
}


@dataclass(frozen=True, slots=True)
class AppleHealthRow:
    kind: AppleHealthKind
    local_date: date
    # Another record of the same kind in this period already covers this row.
    covers_from: datetime
    covers_until: datetime
    values: ParsedHealthMetricRow


@dataclass(frozen=True, slots=True)
class AppleHealthExport:
    rows: list[AppleHealthRow]
    skipped: Counter[tuple[AppleHealthKind, SkipReason]]
    ignored_record_count: int


class _Skip(Exception):
    def __init__(self, reason: SkipReason) -> None:
        super().__init__(reason)
        self.reason = reason


# --- Opening the file -----------------------------------------------------------


class _BoundedReads:
    """Refuse one huge read, so a zip cannot make zipfile load a huge file list."""

    def __init__(self, file: IO[bytes]) -> None:
        self._file = file

    def read(self, size: int = -1) -> bytes:
        if not 0 <= size <= MAX_ZIP_DIRECTORY_BYTES:
            raise AppleHealthImportError("The zip file holds too many files.")
        return self._file.read(size)

    def seek(self, offset: int, whence: int = 0) -> int:
        return self._file.seek(offset, whence)

    def tell(self) -> int:
        return self._file.tell()

    def seekable(self) -> bool:
        return True


def _unsafe_path(name: str) -> bool:
    return (
        name.startswith("/")
        or "\\" in name
        or WINDOWS_DRIVE.match(name) is not None
        or ".." in name.split("/")
    )


def _export_member(entries: list[zipfile.ZipInfo]) -> zipfile.ZipInfo:
    """Find the export. An iPhone set to Chinese also gives the file a Chinese name."""
    if len(entries) > MAX_ZIP_ENTRIES:
        raise AppleHealthImportError("The zip file holds too many files.")
    # Nothing is ever unpacked to a path; such a name still means the zip was made to harm.
    if any(_unsafe_path(entry.orig_filename) for entry in entries):
        raise AppleHealthImportError("The zip file contains an unsafe file path.")
    candidates = [
        entry
        for entry in entries
        if entry.filename.lower().endswith(".xml")
        and entry.filename.count("/") <= 1
        and not entry.filename.lower().endswith("_cda.xml")
    ]
    named = [e for e in candidates if e.filename.lower().rsplit("/")[-1] == "export.xml"]
    candidates = named or candidates
    if len(candidates) != 1:
        raise AppleHealthImportError("The file does not contain an Apple Health export.")
    return candidates[0]


@contextmanager
def _open_xml(file: IO[bytes]) -> Iterator[IO[bytes]]:
    file.seek(0)
    is_zip = file.read(2) == b"PK"
    file.seek(0)
    if not is_zip:
        yield file
        return
    try:
        with zipfile.ZipFile(cast(IO[bytes], _BoundedReads(file))) as archive:
            member = _export_member(archive.infolist())
            if member.file_size > MAX_XML_BYTES:
                raise AppleHealthTooLargeError(
                    "The Apple Health data is larger than the 2 GB limit."
                )
            if (
                member.file_size > ZIP_RATIO_CHECKED_FROM_BYTES
                and member.file_size > member.compress_size * MAX_ZIP_RATIO
            ):
                raise AppleHealthImportError(
                    "The zip file unpacks to far more data than an export does."
                )
            if member.flag_bits & 0x1 or member.compress_type not in (
                zipfile.ZIP_STORED,
                zipfile.ZIP_DEFLATED,
            ):
                raise AppleHealthImportError("The zip file is damaged or encrypted.")
            with archive.open(member) as xml_file:
                yield xml_file
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError) as error:
        raise AppleHealthImportError("The zip file is damaged or encrypted.") from error


# --- Reading the XML ------------------------------------------------------------


def _instant(text: str | None) -> tuple[int, int]:
    """Return seconds since 1970 and the record's own offset from UTC."""
    if text is None:
        raise _Skip(SkipReason.INVALID_DATE)
    # Apple writes "2026-12-20 08:12:33 +0800"; ISO has no space before the offset.
    normalized = text[:19] + text[20:] if text[19:20] == " " else text
    try:
        value = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise _Skip(SkipReason.INVALID_DATE) from error
    offset = value.utcoffset()
    if offset is None or value.year < EARLIEST_YEAR:
        raise _Skip(SkipReason.INVALID_DATE)
    return int(value.timestamp()), int(offset.total_seconds())


def _unit(attributes: dict[str, str]) -> str:
    unit = attributes.get("unit", "").strip()
    if not unit:
        raise _Skip(SkipReason.MISSING_UNIT)
    return unit


def _number(attributes: dict[str, str], factors: dict[str, Decimal]) -> Decimal:
    """Return the value in Healthy's unit, not rounded yet."""
    factor = factors.get(_unit(attributes))
    if factor is None:
        raise _Skip(SkipReason.UNKNOWN_UNIT)
    try:
        value = Decimal(attributes.get("value", "")) * factor
    except ArithmeticError as error:
        raise _Skip(SkipReason.INVALID_VALUE) from error
    if not value.is_finite():
        raise _Skip(SkipReason.INVALID_VALUE)
    return value


def _in_range(
    value: Decimal, minimum: Decimal | int, maximum: Decimal | int, places: int = 0
) -> Decimal:
    # Compare first: rounding a number with a huge exponent would fail.
    if not minimum - 1 <= value <= maximum + 1:
        raise _Skip(SkipReason.OUT_OF_RANGE)
    rounded = value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    if not minimum <= rounded <= maximum:
        raise _Skip(SkipReason.OUT_OF_RANGE)
    return rounded


def _glucose_factors(unit: str) -> dict[str, Decimal]:
    if match := MMOL_UNIT.fullmatch(unit):
        weight = Decimal(match[1]) if match[1] else GLUCOSE_MG_PER_MMOL
        if abs(weight - GLUCOSE_MG_PER_MMOL) < Decimal("0.01"):
            return {unit: MG_DL_PER_MMOL_L}
    return {"mg/dL": Decimal(1)}


def _day(local_seconds: int) -> date:
    return EPOCH + timedelta(days=local_seconds // DAY)


def _shares(start: int, end: int, size: int) -> Iterator[tuple[int, float]]:
    """Split a period into hours or days, with the part of it that falls in each."""
    if start == end:
        yield start // size, 1.0
        return
    for bucket in range(start // size, (end - 1) // size + 1):
        overlap = min(end, (bucket + 1) * size) - max(start, bucket * size)
        yield bucket, overlap / (end - start)


@dataclass(slots=True)
class _Pressure:
    offset: int
    systolic: int | None = None
    diastolic: int | None = None


@dataclass(slots=True)
class _Collector:
    """Keeps running totals while the file goes by. Local times are seconds since 1970."""

    now: datetime
    exported_at: datetime
    skipped: Counter[tuple[AppleHealthKind, SkipReason]] = field(default_factory=Counter)
    ignored_record_count: int = 0
    depth: int = 0
    sources: dict[str, int] = field(default_factory=dict)
    offsets: dict[date, int] = field(default_factory=dict)
    weights: list[tuple[int, int, Decimal]] = field(default_factory=list)
    glucose: list[tuple[int, int, Decimal]] = field(default_factory=list)
    pressures: dict[tuple[int, int], _Pressure] = field(default_factory=dict)
    hourly_steps: dict[tuple[int, int], float] = field(default_factory=dict)
    daily_steps: dict[tuple[int, int], float] = field(default_factory=dict)
    hourly_heart_rates: dict[int, array[int]] = field(default_factory=dict)
    nights: dict[date, array[int]] = field(default_factory=dict)

    # Called by the XML parser for every opening tag.
    def start_element(self, name: str, attributes: dict[str, str]) -> None:
        self.depth += 1
        if self.depth == 1:
            if name != "HealthData":
                raise AppleHealthImportError("The file does not contain an Apple Health export.")
        elif self.depth == 2:
            if name == "Record":
                self._top_level_record(attributes)
            elif name == "ExportDate":
                self._export_date(attributes.get("value"))
        elif self.depth == 3 and name == "Record":
            # Apple lists the two values of a blood pressure again inside a Correlation.
            # They pair up with, and never add to, the ones at the top level.
            if attributes.get("type") in (SYSTOLIC, DIASTOLIC):
                try:
                    self._record(AppleHealthKind.BLOOD_PRESSURE, attributes)
                except _Skip:
                    pass
        elif self.depth > MAX_XML_DEPTH:
            raise AppleHealthImportError("The Apple Health XML is nested too deeply.")

    def end_element(self, _name: str) -> None:
        self.depth -= 1

    def check_size(self) -> None:
        points = len(self.weights) + len(self.glucose) + len(self.pressures)
        buckets = (
            len(self.hourly_steps)
            + len(self.daily_steps)
            + len(self.hourly_heart_rates)
            + len(self.nights)
        )
        if points > MAX_ROWS or buckets > MAX_BUCKETS:
            raise AppleHealthTooLargeError(
                "The Apple Health file holds more measurements than one import can add."
            )

    def _export_date(self, text: str | None) -> None:
        try:
            seconds, offset = _instant(text)
        except _Skip:
            return
        exported_at = datetime.fromtimestamp(seconds, timezone(timedelta(seconds=offset)))
        self.exported_at = min(exported_at, self.exported_at)

    def _top_level_record(self, attributes: dict[str, str]) -> None:
        kind = KINDS.get(attributes.get("type", ""))
        if kind is None:
            self.ignored_record_count += 1
            return
        try:
            self._record(kind, attributes)
        except _Skip as skip:
            self.skipped[kind, skip.reason] += 1

    def _record(self, kind: AppleHealthKind, attributes: dict[str, str]) -> None:
        start, offset = _instant(attributes.get("startDate"))
        if start > self.now.timestamp() + metrics_domain.RECORDED_AT_MAX_FUTURE_SKEW.seconds:
            raise _Skip(SkipReason.FUTURE_DATE)
        local_start = start + offset
        if kind is AppleHealthKind.WEIGHT:
            weight = _in_range(
                _number(attributes, KG_PER_UNIT),
                metrics_domain.WEIGHT_KG_MIN,
                metrics_domain.WEIGHT_KG_MAX,
                metrics_domain.WEIGHT_KG_DECIMAL_PLACES,
            )
            self.weights.append((start, offset, weight))
        elif kind is AppleHealthKind.BLOOD_GLUCOSE:
            glucose = _in_range(
                _number(attributes, _glucose_factors(_unit(attributes))),
                metrics_domain.BLOOD_GLUCOSE_MG_DL_MIN,
                metrics_domain.BLOOD_GLUCOSE_MG_DL_MAX,
                metrics_domain.BLOOD_GLUCOSE_MG_DL_DECIMAL_PLACES,
            )
            self.glucose.append((start, offset, glucose))
        elif kind is AppleHealthKind.BLOOD_PRESSURE:
            self._pressure(start, offset, attributes)
        elif kind is AppleHealthKind.HEART_RATE:
            rate = _in_range(
                _number(attributes, {"count/min": Decimal(1)}),
                metrics_domain.HEART_RATE_BPM_MIN,
                metrics_domain.HEART_RATE_BPM_MAX,
            )
            self.hourly_heart_rates.setdefault(local_start // HOUR, array("H")).append(int(rate))
            self.offsets.setdefault(_day(local_start), offset)
        elif kind is AppleHealthKind.STEPS:
            self._steps(start, offset, attributes)
        else:
            self._sleep(start, offset, attributes)

    def _source(self, attributes: dict[str, str]) -> int:
        return self.sources.setdefault(attributes.get("sourceName", ""), len(self.sources))

    def _end(self, attributes: dict[str, str], start: int, longest: int) -> int:
        end, _ = _instant(attributes.get("endDate"))
        if not start <= end <= start + longest:
            raise _Skip(SkipReason.INVALID_DATE)
        return end

    def _pressure(self, start: int, offset: int, attributes: dict[str, str]) -> None:
        value = _number(attributes, MM_HG_PER_UNIT)
        key = (start, self._source(attributes))
        if attributes["type"] == SYSTOLIC:
            systolic = _in_range(
                value, metrics_domain.SYSTOLIC_BP_MM_HG_MIN, metrics_domain.SYSTOLIC_BP_MM_HG_MAX
            )
            self.pressures.setdefault(key, _Pressure(offset)).systolic = int(systolic)
        else:
            diastolic = _in_range(
                value, metrics_domain.DIASTOLIC_BP_MM_HG_MIN, metrics_domain.DIASTOLIC_BP_MM_HG_MAX
            )
            self.pressures.setdefault(key, _Pressure(offset)).diastolic = int(diastolic)

    def _steps(self, start: int, offset: int, attributes: dict[str, str]) -> None:
        steps = _in_range(
            _number(attributes, {"count": Decimal(1)}),
            metrics_domain.STEPS_MIN,
            metrics_domain.STEPS_MAX,
        )
        end = self._end(attributes, start, 2 * DAY)
        source = self._source(attributes)
        is_total = end - start > LONG_STEP_RECORD
        totals, size = (self.daily_steps, DAY) if is_total else (self.hourly_steps, HOUR)
        for bucket, share in _shares(start + offset, end + offset, size):
            totals[bucket, source] = totals.get((bucket, source), 0.0) + float(steps) * share
            self.offsets.setdefault(_day(bucket * size), offset)

    def _sleep(self, start: int, offset: int, attributes: dict[str, str]) -> None:
        value = attributes.get("value")
        if value in NOT_ASLEEP:
            raise _Skip(SkipReason.NOT_ASLEEP)
        if value not in ASLEEP:
            raise _Skip(SkipReason.INVALID_VALUE)
        end = self._end(attributes, start, DAY)
        night = _day(start + offset + NIGHT_SHIFT)
        self.nights.setdefault(night, array("q")).extend((start, end))
        self.offsets.setdefault(night, offset)

    # --- Rows, once the whole file has been read ---

    def export(self) -> AppleHealthExport:
        rows: dict[str, AppleHealthRow] = {}
        for row in self._rows():
            fingerprint = row.values.source_record_fingerprint
            if fingerprint in rows:
                self.skipped[row.kind, SkipReason.REPEATED_IN_FILE] += 1
            else:
                rows[fingerprint] = row
        if len(rows) > MAX_ROWS:
            raise AppleHealthTooLargeError(
                "The Apple Health file holds more measurements than one import can add."
            )
        return AppleHealthExport(
            rows=sorted(rows.values(), key=lambda row: row.values.recorded_at),
            skipped=self.skipped,
            ignored_record_count=self.ignored_record_count,
        )

    def _rows(self) -> Iterator[AppleHealthRow]:
        for start, offset, weight in self.weights:
            yield _measurement(AppleHealthKind.WEIGHT, start, offset, weight_kg=weight)
        for start, offset, glucose in self.glucose:
            yield _measurement(
                AppleHealthKind.BLOOD_GLUCOSE, start, offset, blood_glucose_mg_dl=glucose
            )
        for (start, _source), pressure in self.pressures.items():
            if pressure.systolic is None or pressure.diastolic is None:
                self.skipped[
                    AppleHealthKind.BLOOD_PRESSURE, SkipReason.UNPAIRED_BLOOD_PRESSURE
                ] += 1
                continue
            yield _measurement(
                AppleHealthKind.BLOOD_PRESSURE,
                start,
                pressure.offset,
                systolic_bp_mm_hg=pressure.systolic,
                diastolic_bp_mm_hg=pressure.diastolic,
            )
        for day, total in self._step_totals().items():
            if total > metrics_domain.STEPS_MAX:
                self.skipped[AppleHealthKind.STEPS, SkipReason.OUT_OF_RANGE] += 1
            elif self._is_over(AppleHealthKind.STEPS, day):
                yield self._daily(AppleHealthKind.STEPS, day, steps=int(total + 0.5))
        for day, rate in self._heart_rate_medians().items():
            if self._is_over(AppleHealthKind.HEART_RATE, day):
                yield self._daily(AppleHealthKind.HEART_RATE, day, heart_rate_bpm=int(rate + 0.5))
        for night, periods in self.nights.items():
            hours = (Decimal(_covered_seconds(periods)) / HOUR).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )
            if not 0 < hours <= 24:
                self.skipped[AppleHealthKind.SLEEP, SkipReason.OUT_OF_RANGE] += 1
            elif self._is_over(AppleHealthKind.SLEEP, night):
                yield self._daily(AppleHealthKind.SLEEP, night, sleep_hours=hours)

    def _is_over(self, kind: AppleHealthKind, day: date) -> bool:
        """A day that was still going on would keep a too low total for good."""
        shift = NIGHT_SHIFT if kind is AppleHealthKind.SLEEP else 0
        local_export = self.exported_at.astimezone(self._zone(day)) + timedelta(seconds=shift)
        if day < local_export.date():
            return True
        self.skipped[kind, SkipReason.INCOMPLETE_DAY] += 1
        return False

    def _zone(self, day: date) -> timezone:
        return timezone(timedelta(seconds=self.offsets[day]))

    def _step_totals(self) -> dict[date, float]:
        hours: dict[int, float] = {}
        for (hour, _source), steps in self.hourly_steps.items():
            hours[hour] = max(hours.get(hour, 0.0), steps)
        days: dict[date, float] = {}
        for hour, steps in hours.items():
            day = _day(hour * HOUR)
            days[day] = days.get(day, 0.0) + steps
        for (day_number, _source), steps in self.daily_steps.items():
            day = _day(day_number * DAY)
            days[day] = max(days.get(day, 0.0), steps)
        return days

    def _heart_rate_medians(self) -> dict[date, float]:
        days: dict[date, list[float]] = {}
        for hour, rates in self.hourly_heart_rates.items():
            days.setdefault(_day(hour * HOUR), []).append(median(rates))
        return {day: median(medians) for day, medians in days.items()}

    def _daily(
        self,
        kind: AppleHealthKind,
        day: date,
        *,
        steps: int | None = None,
        heart_rate_bpm: int | None = None,
        sleep_hours: Decimal | None = None,
    ) -> AppleHealthRow:
        midnight = datetime(day.year, day.month, day.day, tzinfo=self._zone(day)).astimezone(UTC)
        return AppleHealthRow(
            kind=kind,
            local_date=day,
            covers_from=midnight,
            covers_until=midnight + timedelta(days=1),
            values=ParsedHealthMetricRow(
                recorded_at=midnight + timedelta(hours=12),
                systolic_bp_mm_hg=None,
                diastolic_bp_mm_hg=None,
                heart_rate_bpm=heart_rate_bpm,
                steps=steps,
                weight_kg=None,
                blood_glucose_mg_dl=None,
                sleep_hours=sleep_hours,
                note=NOTES[kind],
                # Without the value: a later export with a corrected total is still
                # the same day, and must not become a second row.
                source_record_fingerprint=_fingerprint(kind, day.isoformat()),
            ),
        )


def _measurement(
    kind: AppleHealthKind,
    start: int,
    offset: int,
    *,
    systolic_bp_mm_hg: int | None = None,
    diastolic_bp_mm_hg: int | None = None,
    weight_kg: Decimal | None = None,
    blood_glucose_mg_dl: Decimal | None = None,
) -> AppleHealthRow:
    minute = datetime.fromtimestamp(start - start % 60, UTC)
    values = (systolic_bp_mm_hg, diastolic_bp_mm_hg, weight_kg, blood_glucose_mg_dl)
    return AppleHealthRow(
        kind=kind,
        local_date=_day(start + offset),
        covers_from=minute,
        covers_until=minute + timedelta(minutes=1),
        values=ParsedHealthMetricRow(
            recorded_at=datetime.fromtimestamp(start, UTC),
            systolic_bp_mm_hg=systolic_bp_mm_hg,
            diastolic_bp_mm_hg=diastolic_bp_mm_hg,
            heart_rate_bpm=None,
            steps=None,
            weight_kg=weight_kg,
            blood_glucose_mg_dl=blood_glucose_mg_dl,
            sleep_hours=None,
            note=NOTES[kind],
            source_record_fingerprint=_fingerprint(
                kind, str(start), *(str(value) for value in values if value is not None)
            ),
        ),
    )


def _fingerprint(kind: AppleHealthKind, *identity: str) -> str:
    # The first item keeps these apart from the fingerprints of CSV rows.
    canonical = json.dumps(["apple_health", kind, *identity], separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _covered_seconds(periods: array[int]) -> int:
    """Add up periods, counting time that several of them cover only once."""
    covered = 0
    last_end = 0
    for start, end in sorted(zip(periods[::2], periods[1::2], strict=True)):
        start = max(start, last_end) if covered else start
        if end > start:
            covered += end - start
            last_end = end
    return covered


def _refuse_document_type(*_arguments: object) -> NoReturn:
    raise AppleHealthImportError("The Apple Health XML declares entities or outside files.")


def _start_of_xml(stream: IO[bytes]) -> bytes:
    """Return the first bytes up to and past the root tag, without the DTD.

    Apple puts a DTD at the top and some iOS versions wrote one that is not valid XML.
    Nothing here needs it, so it is dropped; one that declares an entity or points to
    another file is not Apple's, so that file is refused.
    """
    head = b""
    while (root := ROOT.search(head)) is None and len(head) < MAX_PROLOG_BYTES:
        chunk = stream.read(READ_BYTES)
        if not chunk:
            break
        head += chunk
    prolog = head if root is None else head[: root.start()]
    if b"<!ENTITY" in prolog:
        _refuse_document_type()
    if root is None:
        raise AppleHealthImportError("The file does not contain an Apple Health export.")
    return DOCTYPE.sub(b"", prolog, count=1) + head[root.start() :]


def read_export(file: IO[bytes], *, now: datetime) -> AppleHealthExport:
    """Read a zip or an XML file and return the rows it holds. Nothing is stored."""
    collector = _Collector(now=now, exported_at=now)
    parser = xml.parsers.expat.ParserCreate()
    parser.StartElementHandler = collector.start_element
    parser.EndElementHandler = collector.end_element
    # Whatever is left of a document type after the DTD was dropped is refused.
    parser.StartDoctypeDeclHandler = _refuse_document_type
    parser.EntityDeclHandler = _refuse_document_type
    parser.ExternalEntityRefHandler = _refuse_document_type
    try:
        with _open_xml(file) as stream:
            chunk = _start_of_xml(stream)
            fed = 0
            while chunk:
                parser.Parse(chunk, False)
                fed += len(chunk)
                if fed > MAX_XML_BYTES:
                    raise AppleHealthTooLargeError(
                        "The Apple Health data is larger than the 2 GB limit."
                    )
                # The parser holds an unfinished tag in memory until it ends.
                if fed - parser.CurrentByteIndex > MAX_ELEMENT_BYTES:
                    raise AppleHealthImportError("The Apple Health XML has an oversized element.")
                collector.check_size()
                chunk = stream.read(READ_BYTES)
            parser.Parse(b"", True)
    except xml.parsers.expat.ExpatError as error:
        raise AppleHealthImportError("The Apple Health XML is damaged or incomplete.") from error
    return collector.export()
