"""Import of the iPhone Health app's export, with synthetic files only."""

from __future__ import annotations

import io
import tracemalloc
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import ORIGIN, DMLStatementObserver, csrf_headers, register
from fastapi.testclient import TestClient
from healthy.domain import apple_health
from healthy.domain.apple_health import (
    AppleHealthExport,
    AppleHealthImportError,
    AppleHealthKind,
    AppleHealthTooLargeError,
    read_export,
)
from healthy.presentation.error_codes import ERROR_CODE_HEADER

NOW = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
QUANTITY = "HKQuantityTypeIdentifier"
SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis"
SLEEP = "HKCategoryValueSleepAnalysis"
# The shape Apple writes: a DTD without entities, then the export date and the records.
DTD = """<!DOCTYPE HealthData [
<!-- HealthKit Export Version: 14 -->
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout)*)>
<!ATTLIST HealthData
  locale CDATA #REQUIRED
>
<!ELEMENT ExportDate EMPTY>
<!-- Note: Any Records that appear as children of a correlation also appear as
     top-level records in this document. -->
<!ATTLIST Record
  type          CDATA #REQUIRED
  unit          CDATA #IMPLIED
>
]>
"""


def record(
    kind: str,
    value: str | float,
    unit: str | None,
    start: str,
    end: str | None = None,
    *,
    source: str = "iPhone",
    zone: str = "+0800",
) -> str:
    kind = kind if kind.startswith("HK") else QUANTITY + kind
    unit_attribute = "" if unit is None else f'unit="{unit.replace("<", "&lt;")}" '
    return (
        f'<Record type="{kind}" sourceName="{source}" {unit_attribute}'
        f'creationDate="{start} {zone}" startDate="{start} {zone}" '
        f'endDate="{end or start} {zone}" value="{value}">'
        '<MetadataEntry key="HKWasUserEntered" value="0"/></Record>\n'
    )


def export_xml(*records: str, exported: str = "2026-12-26 12:00:00 +0800", dtd: str = DTD) -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n{dtd}<HealthData locale="zh_TW">\n'
        f'<ExportDate value="{exported}"/>\n<Me HKCharacteristicTypeIdentifierBloodType="x"/>\n'
        f"{''.join(records)}</HealthData>\n"
    ).encode()


def zipped(
    files: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED, **options: Any
) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression, **options) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def read(payload: bytes, now: datetime = NOW) -> AppleHealthExport:
    return read_export(io.BytesIO(payload), now=now)


def values(export: AppleHealthExport) -> list[tuple[str, str, str]]:
    """(kind, local date, value) of every row, as a person would check them."""
    shown = []
    for row in export.rows:
        v = row.values
        value = {
            AppleHealthKind.WEIGHT: f"{v.weight_kg}",
            AppleHealthKind.BLOOD_PRESSURE: f"{v.systolic_bp_mm_hg}/{v.diastolic_bp_mm_hg}",
            AppleHealthKind.HEART_RATE: f"{v.heart_rate_bpm}",
            AppleHealthKind.STEPS: f"{v.steps}",
            AppleHealthKind.BLOOD_GLUCOSE: f"{v.blood_glucose_mg_dl}",
            AppleHealthKind.SLEEP: f"{v.sleep_hours}",
        }[row.kind]
        shown.append((row.kind.value, row.local_date.isoformat(), value))
    return shown


def skips(export: AppleHealthExport) -> dict[str, int]:
    return {f"{kind}:{reason}": count for (kind, reason), count in export.skipped.items()}


# --- Every kind and unit ------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "value", "unit", "expected"),
    [
        ("BodyMass", "70.456", "kg", ("weight", "70.46")),
        ("BodyMass", "154", "lb", ("weight", "69.85")),
        ("BodyMass", "11", "st", ("weight", "69.85")),
        ("BodyMass", "2464", "oz", ("weight", "69.85")),
        ("BodyMass", "70500", "g", ("weight", "70.50")),
        ("BloodGlucose", "95.5", "mg/dL", ("blood_glucose", "95.50")),
        ("BloodGlucose", "5.5", "mmol<180.1558800000541>/L", ("blood_glucose", "99.09")),
        ("BloodGlucose", "5.5", "mmol/L", ("blood_glucose", "99.09")),
        ("HeartRate", "72", "count/min", ("heart_rate", "72")),
        ("StepCount", "8000", "count", ("steps", "8000")),
    ],
)
def test_each_unit_has_one_fixed_conversion(
    kind: str, value: str, unit: str, expected: tuple[str, str]
) -> None:
    export = read(export_xml(record(kind, value, unit, "2026-12-20 08:12:33")))
    assert values(export) == [(expected[0], "2026-12-20", expected[1])]
    assert skips(export) == {}


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (record("BodyMass", 70, None, "2026-12-20 08:00:00"), "weight:missing_unit"),
        (record("BodyMass", 70, "", "2026-12-20 08:00:00"), "weight:missing_unit"),
        (record("BodyMass", 70, "stone", "2026-12-20 08:00:00"), "weight:unknown_unit"),
        (record("BodyMass", "x", "kg", "2026-12-20 08:00:00"), "weight:invalid_value"),
        (record("BodyMass", "NaN", "kg", "2026-12-20 08:00:00"), "weight:invalid_value"),
        (record("BodyMass", "1e999999", "g", "2026-12-20 08:00:00"), "weight:out_of_range"),
        (record("BodyMass", 900, "kg", "2026-12-20 08:00:00"), "weight:out_of_range"),
        (record("BodyMass", 70, "kg", "2026-13-20 08:00:00"), "weight:invalid_date"),
        (record("BodyMass", 70, "kg", "2026-12-20 08:00:00", zone=""), "weight:invalid_date"),
        (record("BodyMass", 70, "kg", "2027-01-20 08:00:00"), "weight:future_date"),
        (record("StepCount", 5, "km", "2026-12-20 08:00:00"), "steps:unknown_unit"),
        (record("StepCount", -5, "count", "2026-12-20 08:00:00"), "steps:out_of_range"),
        (
            record("StepCount", 5, "count", "2026-12-20 08:00:00", "2026-12-20 07:00:00"),
            "steps:invalid_date",
        ),
        (record("HeartRate", 5, "count/min", "2026-12-20 08:00:00"), "heart_rate:out_of_range"),
        (record("HeartRate", 72, None, "2026-12-20 08:00:00"), "heart_rate:missing_unit"),
        (
            # Same prefix as glucose, but the weight of another molecule.
            record("BloodGlucose", 5, "mmol<386.65>/L", "2026-12-20 08:00:00"),
            "blood_glucose:unknown_unit",
        ),
        (
            record("BloodPressureSystolic", 120, "mmHg", "2026-12-20 08:00:00"),
            "blood_pressure:unpaired_blood_pressure",
        ),
        (
            record(SLEEP_TYPE, f"{SLEEP}InBed", None, "2026-12-20 00:00:00", "2026-12-20 07:00:00"),
            "sleep:not_asleep",
        ),
        (
            record(SLEEP_TYPE, "Future", None, "2026-12-20 00:00:00", "2026-12-20 07:00:00"),
            "sleep:invalid_value",
        ),
    ],
)
def test_a_record_that_cannot_be_used_is_skipped_with_its_reason(bad: str, reason: str) -> None:
    good = record("BodyMass", 71, "kg", "2026-12-19 08:00:00")
    export = read(export_xml(bad, good))
    assert values(export) == [("weight", "2026-12-19", "71.00")]
    assert skips(export) == {reason: 1}


def test_other_types_are_counted_and_not_imported() -> None:
    export = read(
        export_xml(
            record("DietaryWater", 200, "mL", "2026-12-20 08:00:00"),
            record("SomethingApple2030", 1, "count", "2026-12-20 08:00:00"),
            '<Workout workoutActivityType="HKWorkoutActivityTypeWalking" duration="30"/>',
            '<ActivitySummary dateComponents="2026-12-20"/>',
        )
    )
    assert values(export) == []
    assert export.ignored_record_count == 2
    assert skips(export) == {}


def test_blood_pressure_pairs_by_time_and_source() -> None:
    morning = [
        record("BloodPressureSystolic", "121.6", "mmHg", "2026-12-20 08:00:00", source="Cuff"),
        record("BloodPressureDiastolic", 79, "mmHg", "2026-12-20 08:00:00", source="Cuff"),
    ]
    export = read(
        export_xml(
            *morning,
            record("BloodPressureDiastolic", "10.6", "kPa", "2026-12-20 20:00:00", source="Cuff"),
            record("BloodPressureSystolic", "16", "kPa", "2026-12-20 20:00:00", source="Cuff"),
            # Two halves from different devices are not one measurement.
            record("BloodPressureSystolic", 150, "mmHg", "2026-12-21 08:00:00", source="A"),
            record("BloodPressureDiastolic", 95, "mmHg", "2026-12-21 08:00:00", source="B"),
            # Apple repeats a pair inside a Correlation.
            '<Correlation type="HKCorrelationTypeIdentifierBloodPressure">'
            f"{''.join(morning)}</Correlation>",
        )
    )
    assert values(export) == [
        ("blood_pressure", "2026-12-20", "122/79"),
        ("blood_pressure", "2026-12-20", "120/80"),
    ]
    assert skips(export) == {"blood_pressure:unpaired_blood_pressure": 2}


# --- One value a day ------------------------------------------------------------


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        pytest.param(
            [
                ("2026-12-20 08:00:00", "2026-12-20 08:30:00", 3000, "iPhone"),
                ("2026-12-20 08:00:10", "2026-12-20 08:29:00", 3200, "Watch"),
                # Later the phone stays on the desk, and then the watch is charging.
                ("2026-12-20 12:00:00", "2026-12-20 12:30:00", 1000, "Watch"),
                ("2026-12-20 19:00:00", "2026-12-20 19:30:00", 500, "iPhone"),
            ],
            [("2026-12-20", 4700)],
            id="phone and watch count the same steps once",
        ),
        pytest.param(
            [
                ("2026-12-20 23:50:00", "2026-12-21 00:10:00", 1000, "iPhone"),
                ("2026-12-21 09:00:00", "2026-12-21 09:10:00", 300, "iPhone"),
            ],
            [("2026-12-20", 500), ("2026-12-21", 800)],
            id="a walk over midnight is split by time",
        ),
        pytest.param(
            [
                ("2026-12-20 00:00:00", "2026-12-20 23:59:59", 8000, "Other app"),
                ("2026-12-20 08:00:00", "2026-12-20 08:30:00", 3000, "iPhone"),
                ("2026-12-20 18:00:00", "2026-12-20 18:30:00", 4000, "iPhone"),
            ],
            [("2026-12-20", 8000)],
            id="a whole-day total is compared, not added",
        ),
        pytest.param(
            [("2026-12-20 08:00:00", "2026-12-20 08:30:00", 0, "iPhone")],
            [("2026-12-20", 0)],
            id="zero steps",
        ),
    ],
)
def test_daily_steps(
    records: list[tuple[str, str, int, str]], expected: list[tuple[str, int]]
) -> None:
    export = read(
        export_xml(
            *(record("StepCount", n, "count", start, end, source=s) for start, end, n, s in records)
        )
    )
    assert values(export) == [("steps", day, str(steps)) for day, steps in expected]


def test_heart_rate_is_the_median_of_hourly_medians() -> None:
    resting = [
        record("HeartRate", bpm, "count/min", f"2026-12-20 {hour:02}:15:00")
        for hour, bpm in ((7, 60), (9, 64), (13, 70), (21, 66))
    ]
    workout = [
        record("HeartRate", 150, "count/min", f"2026-12-20 18:{minute:02}:{second:02}")
        for minute in range(30)
        for second in range(0, 60, 5)
    ]
    export = read(export_xml(*resting, *workout))
    # A plain median of the 364 readings would be 150.
    assert values(export) == [("heart_rate", "2026-12-20", "66")]
    note = export.rows[0].values.note
    assert note == "Apple 健康：當日心率中位數（每小時中位數的中位數）"


def test_sleep_counts_time_asleep_once_for_the_night_it_ends() -> None:
    def segment(value: str, start: str, end: str, source: str = "Watch") -> str:
        return record(SLEEP_TYPE, SLEEP + value, None, start, end, source=source)

    export = read(
        export_xml(
            segment("InBed", "2026-12-19 22:30:00", "2026-12-20 07:00:00", "iPhone"),
            segment("AsleepCore", "2026-12-19 23:00:00", "2026-12-20 01:00:00"),
            segment("AsleepDeep", "2026-12-20 01:00:00", "2026-12-20 02:00:00"),
            segment("Awake", "2026-12-20 02:00:00", "2026-12-20 02:30:00"),
            segment("AsleepREM", "2026-12-20 02:30:00", "2026-12-20 03:00:00"),
            # The phone reports part of the same sleep, and 20 minutes more.
            segment("AsleepUnspecified", "2026-12-20 00:30:00", "2026-12-20 02:00:00", "iPhone"),
            segment("Asleep", "2026-12-20 06:00:00", "2026-12-20 06:20:00", "iPhone"),
            # After 18:00 a new night starts.
            segment("AsleepCore", "2026-12-20 18:30:00", "2026-12-20 19:00:00"),
        )
    )
    assert values(export) == [
        ("sleep", "2026-12-20", "3.83"),
        ("sleep", "2026-12-21", "0.50"),
    ]
    assert skips(export) == {"sleep:not_asleep": 2}


@pytest.mark.parametrize(
    ("zone", "day", "noon"),
    [
        ("+0800", "2026-12-20", "2026-12-20T04:00:00+00:00"),
        ("-0500", "2026-12-20", "2026-12-20T17:00:00+00:00"),
        ("+0545", "2026-12-20", "2026-12-20T06:15:00+00:00"),
    ],
)
def test_a_day_is_the_day_in_the_time_zone_of_the_record(zone: str, day: str, noon: str) -> None:
    export = read(
        export_xml(
            record("StepCount", 100, "count", f"{day} 00:05:00", f"{day} 00:06:00", zone=zone),
            record("StepCount", 200, "count", f"{day} 23:50:00", f"{day} 23:55:00", zone=zone),
        )
    )
    assert values(export) == [("steps", day, "300")]
    assert export.rows[0].values.recorded_at.isoformat() == noon


@pytest.mark.parametrize(
    ("exported", "expected"),
    [
        # The night of the 20th is over at 18:00, the day of the 20th at midnight.
        ("2026-12-20 17:00:00 +0800", []),
        ("2026-12-20 19:00:00 +0800", ["sleep"]),
        ("2026-12-21 00:01:00 +0800", ["heart_rate", "sleep", "steps"]),
    ],
)
def test_a_day_that_was_not_over_is_left_for_the_next_export(
    exported: str, expected: list[str]
) -> None:
    export = read(
        export_xml(
            record("StepCount", 100, "count", "2026-12-20 08:00:00", "2026-12-20 08:10:00"),
            record("HeartRate", 70, "count/min", "2026-12-20 08:00:00"),
            record(
                SLEEP_TYPE, f"{SLEEP}Asleep", None, "2026-12-20 00:00:00", "2026-12-20 07:00:00"
            ),
            exported=exported,
        )
    )
    assert sorted(row.kind for row in export.rows) == expected
    assert sum(export.skipped.values()) == 3 - len(expected)
    assert {key.split(":")[1] for key in skips(export)} <= {"incomplete_day"}


# --- Files that are not a safe export -------------------------------------------

GOOD = export_xml(record("BodyMass", 70, "kg", "2026-12-20 08:00:00"))
ENTITY_DTD = '<!DOCTYPE HealthData [<!ENTITY a "aaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
OUTSIDE_DTD = '<!DOCTYPE HealthData [<!ENTITY x SYSTEM "file:///etc/passwd">]>'


def bomb() -> bytes:
    return zipped({"apple_health_export/export.xml": GOOD + b" " * (11 * 1024 * 1024)})


def with_declared_size(payload: bytes, size: int) -> bytes:
    """Rewrite the unpacked size in the zip's file list."""
    entry = payload.rindex(b"PK\x01\x02")
    return payload[: entry + 24] + size.to_bytes(4, "little") + payload[entry + 28 :]


def with_encryption_flag(payload: bytes) -> bytes:
    entry = payload.rindex(b"PK\x01\x02")
    return payload[: entry + 8] + b"\x01\x00" + payload[entry + 10 :]


BAD_FILES = {
    "empty": (b"", "apple_health_not_found"),
    "not xml": (b"recorded_at,steps\n", "apple_health_not_found"),
    "other xml": (b"<ClinicalDocument/>", "apple_health_not_found"),
    "root below another": (b"<a><HealthData/></a>", "apple_health_not_found"),
    "cut off": (GOOD[:-20], "apple_health_xml_damaged"),
    "bad nesting": (GOOD.replace(b"</Record>", b"</Rec>"), "apple_health_xml_damaged"),
    "undeclared entity": (GOOD.replace(b'"70"', b'"&a;"'), "apple_health_xml_damaged"),
    "entities": (export_xml(dtd=ENTITY_DTD), "apple_health_xml_unsafe"),
    "outside entity": (export_xml(dtd=OUTSIDE_DTD), "apple_health_xml_unsafe"),
    "parameter entity": (
        export_xml(dtd='<!DOCTYPE HealthData [<!ENTITY % p SYSTEM "http://127.0.0.1/p"> %p;]>'),
        "apple_health_xml_unsafe",
    ),
    "outside dtd": (
        export_xml(dtd='<!DOCTYPE HealthData SYSTEM "http://127.0.0.1/a.dtd">'),
        "apple_health_xml_unsafe",
    ),
    "dtd hidden behind a comment": (
        b"<!-- <HealthData > -->" + ENTITY_DTD.encode() + b"<HealthData/>",
        "apple_health_xml_unsafe",
    ),
    "too deep": (
        export_xml("<a>" * 20 + "</a>" * 20),
        "apple_health_xml_too_deep",
    ),
    "huge element": (
        export_xml(f'<Record type="{"x" * (2 * 1024 * 1024)}"/>'),
        "apple_health_element_too_large",
    ),
    "broken zip": (zipped({"export.xml": GOOD})[:-30], "apple_health_zip_damaged"),
    "zip with damaged data": (
        zipped({"export.xml": GOOD}, zipfile.ZIP_STORED).replace(b'"70"', b'"71"'),
        "apple_health_zip_damaged",
    ),
    "encrypted zip": (
        with_encryption_flag(zipped({"export.xml": GOOD})),
        "apple_health_zip_damaged",
    ),
    "bzip2 zip": (zipped({"export.xml": GOOD}, zipfile.ZIP_BZIP2), "apple_health_zip_damaged"),
    "zip without export": (zipped({"notes.txt": b"x"}), "apple_health_not_found"),
    "zip with only the clinical file": (
        zipped({"apple_health_export/export_cda.xml": GOOD}),
        "apple_health_not_found",
    ),
    "zip with two exports": (zipped({"a.xml": GOOD, "b.xml": GOOD}), "apple_health_not_found"),
    "path above": (zipped({"../export.xml": GOOD}), "apple_health_zip_path"),
    "path above inside": (
        zipped({"export.xml": GOOD, "a/../../x.txt": b"x"}),
        "apple_health_zip_path",
    ),
    "absolute path": (zipped({"export.xml": GOOD, "/etc/x": b"x"}), "apple_health_zip_path"),
    "windows path": (zipped({"export.xml": GOOD, "C:\\x.txt": b"x"}), "apple_health_zip_path"),
    "zip bomb": (bomb(), "apple_health_zip_bomb"),
}


@pytest.mark.parametrize("name", BAD_FILES)
def test_unsafe_or_damaged_files_are_refused_and_write_nothing(
    client: TestClient, dml_observer: DMLStatementObserver, name: str
) -> None:
    payload, code = BAD_FILES[name]
    assert register(client).status_code == 201
    person_id = _person_id(client)
    with dml_observer.capture() as statements:
        for path in ("apple-health/preview", "apple-health"):
            response = _send(client, person_id, payload, path)
            assert response.status_code == 422, response.text
            assert response.headers[ERROR_CODE_HEADER] == code
            assert set(response.json()) == {"detail"}
    assert statements == []


def test_size_and_count_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    archive = zipped({"apple_health_export/export.xml": GOOD})
    # A file list that claims less than the file holds is caught as damage.
    with pytest.raises(AppleHealthImportError, match="damaged"):
        read(with_declared_size(archive, 100))
    with pytest.raises(AppleHealthTooLargeError, match="2 GB"):
        read(with_declared_size(archive, 3 * 1024**3))
    many = {f"apple_health_export/route_{index}.gpx": b"" for index in range(30)}
    archive = zipped({"apple_health_export/export.xml": GOOD, **many})
    assert len(read(archive).rows) == 1
    for name, limit, payload, message in [
        ("MAX_ZIP_ENTRIES", 30, archive, "too many files"),
        ("MAX_ZIP_DIRECTORY_BYTES", 1024, archive, "too many files"),
        ("MAX_XML_BYTES", 200, GOOD, "2 GB"),
        ("MAX_ROWS", 0, GOOD, "more measurements"),
        (
            "MAX_BUCKETS",
            0,
            export_xml(record("HeartRate", 70, "count/min", "2026-12-20 08:00:00")),
            "more measurements",
        ),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(apple_health, name, limit)
            with pytest.raises(AppleHealthImportError, match=message):
                read(payload)


def test_upload_over_the_limit_stops_early(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register(client).status_code == 201
    monkeypatch.setattr(apple_health, "MAX_UPLOAD_BYTES", 100)
    response = _send(client, _person_id(client), GOOD, "apple-health/preview")
    assert response.status_code == 413
    assert response.headers[ERROR_CODE_HEADER] == "apple_health_file_too_large"


@pytest.mark.parametrize(
    "payload",
    [
        GOOD,
        export_xml(record("BodyMass", 70, "kg", "2026-12-20 08:00:00"), dtd=""),
        # iOS 16 wrote a DTD that is not valid XML.
        GOOD.replace(b"  unit          CDATA #IMPLIED\n>", b">\n  unit CDATA #IMPLIED\n"),
        zipped({"apple_health_export/export.xml": GOOD}),
        # An iPhone set to Chinese.
        zipped(
            {"apple_health_export/輸出.xml": GOOD, "apple_health_export/export_cda.xml": b"<x/>"}
        ),
        zipped({"export.xml": GOOD, "apple_health_export/workout-routes/a/b.xml": b"<x/>"}),
        zipped({"apple_health_export/export.xml": GOOD}, zipfile.ZIP_STORED),
    ],
    ids=["xml", "no dtd", "broken dtd", "zip", "chinese name", "other xml", "stored"],
)
def test_every_form_of_a_real_export_is_read(payload: bytes) -> None:
    assert values(read(payload)) == [("weight", "2026-12-20", "70.00")]


def test_the_file_is_only_read_in_small_pieces() -> None:
    line = record("StepCount", 1, "count", "2026-12-20 08:00:00", "2026-12-20 08:01:00")
    payload = export_xml(line * 5_000)
    assert len(payload) > 20 * apple_health.READ_BYTES

    class Recorded(io.BytesIO):
        sizes: list[int | None] = []

        def read(self, size: int | None = -1) -> bytes:
            self.sizes.append(size)
            return super().read(size)

    assert values(read_export(Recorded(payload), now=NOW)) == [("steps", "2026-12-20", "5000")]
    assert set(Recorded.sizes) == {2, apple_health.READ_BYTES}


def test_memory_stays_small_while_a_large_file_is_read(tmp_path: Path) -> None:
    path = tmp_path / "export.xml"
    start, end = export_xml().split(b"</HealthData>")
    first = date(2020, 1, 1)
    with path.open("wb") as file:
        file.write(start)
        for number in range(60_000):
            day = first + timedelta(days=number // 100)
            hour = number % 100 % 24
            file.write(
                record(
                    "StepCount", 7, "count", f"{day} {hour:02}:00:00", f"{day} {hour:02}:05:00"
                ).encode()
            )
        file.write(b"</HealthData>" + end)
    size_mb = path.stat().st_size / 1024 / 1024
    assert size_mb > 15
    # Counts what Python and the XML parser allocate.
    tracemalloc.start()
    try:
        with path.open("rb") as file:
            rows = read_export(file, now=NOW).rows
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(rows) == 600
    assert peak < 8 * 1024 * 1024


# --- Preview, import and import again -------------------------------------------


def _person_id(client: TestClient) -> str:
    return client.get("/v1/persons").json()[0]["id"]


def _send(client: TestClient, person_id: str, payload: bytes, path: str = "apple-health"):
    return client.post(
        f"/v1/persons/{person_id}/metrics/imports/{path}",
        headers={"Content-Type": "application/octet-stream", **csrf_headers(client)},
        content=payload,
    )


def _summary(client: TestClient, person_id: str, payload: bytes, path: str = "apple-health"):
    response = _send(client, person_id, payload, path)
    assert response.status_code == 200, response.text
    summary = response.json()
    kinds = {item.pop("kind"): item for item in summary.pop("kinds")}
    assert set(kinds) == {kind.value for kind in AppleHealthKind}
    for total, part in (("new_count", "new_count"), ("duplicate_count", "duplicate_count")):
        assert summary[total] == sum(kind[part] for kind in kinds.values())
    skipped = {name: {s["reason"]: s["count"] for s in k["skipped"]} for name, k in kinds.items()}
    assert summary["skipped_count"] == sum(sum(item.values()) for item in skipped.values())
    return summary, kinds, skipped


def _metrics(client: TestClient, person_id: str) -> list[dict[str, Any]]:
    return client.get(f"/v1/persons/{person_id}/metrics").json()


FULL = export_xml(
    record("BodyMass", 154, "lb", "2025-06-01 07:00:00"),
    record("BodyMass", 153, "lb", "2025-06-03 07:00:00"),
    record("BloodPressureSystolic", 120, "mmHg", "2025-06-01 07:05:00"),
    record("BloodPressureDiastolic", 80, "mmHg", "2025-06-01 07:05:00"),
    record("HeartRate", 64, "count/min", "2025-06-01 08:00:00"),
    record("StepCount", 6000, "count", "2025-06-01 09:00:00", "2025-06-01 09:50:00"),
    record("StepCount", 5000, "count", "2025-06-02 09:00:00", "2025-06-02 09:50:00"),
    record("BloodGlucose", 5.5, "mmol<180.1558800000541>/L", "2025-06-01 07:10:00"),
    record(SLEEP_TYPE, f"{SLEEP}AsleepCore", None, "2025-05-31 23:00:00", "2025-06-01 06:30:00"),
    record("BodyMass", 154, None, "2025-06-02 07:00:00"),
    record("DietaryWater", 200, "mL", "2025-06-01 08:00:00"),
    exported="2025-06-04 12:00:00 +0800",
)


def test_preview_writes_nothing_and_the_import_adds_what_it_showed(
    client: TestClient, dml_observer: DMLStatementObserver
) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    archive = zipped({"apple_health_export/export.xml": FULL})

    with dml_observer.capture() as statements:
        preview, kinds, skipped = _summary(client, person_id, archive, "apple-health/preview")
    assert statements == []
    assert _metrics(client, person_id) == []
    assert preview == {
        "imported": False,
        "new_count": 8,
        "duplicate_count": 0,
        "skipped_count": 1,
        "ignored_record_count": 1,
    }
    assert {
        name: (kind["day_count"], kind["first_date"], kind["last_date"], kind["new_count"])
        for name, kind in kinds.items()
    } == {
        "weight": (2, "2025-06-01", "2025-06-03", 2),
        "blood_pressure": (1, "2025-06-01", "2025-06-01", 1),
        "heart_rate": (1, "2025-06-01", "2025-06-01", 1),
        "steps": (2, "2025-06-01", "2025-06-02", 2),
        "blood_glucose": (1, "2025-06-01", "2025-06-01", 1),
        "sleep": (1, "2025-06-01", "2025-06-01", 1),
    }
    assert skipped["weight"] == {"missing_unit": 1}

    imported, imported_kinds, _ = _summary(client, person_id, archive)
    assert imported == {**preview, "imported": True}
    assert imported_kinds == kinds
    rows = _metrics(client, person_id)
    assert len(rows) == 8
    assert {row["source_type"] for row in rows} == {"external_csv"}
    assert all(row["note"].startswith("Apple 健康：") for row in rows)
    fields = ("weight_kg", "systolic_bp_mm_hg", "heart_rate_bpm", "steps", "sleep_hours")
    assert [
        sorted(row[name] for row in rows if row[name] is not None)
        for name in (*fields, "blood_glucose_mg_dl")
    ] == [[69.4, 69.85], [120], [64], [5000, 6000], [7.5], [99.09]]

    # The same file again, and then the XML without the zip.
    for payload in (archive, FULL):
        again, _, _ = _summary(client, person_id, payload)
        assert (again["new_count"], again["duplicate_count"]) == (0, 8)
    assert _metrics(client, person_id) == rows


def test_a_later_export_adds_only_new_days(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)

    def steps(day: int, count: int, zone: str = "+0800") -> str:
        return record(
            "StepCount",
            count,
            "count",
            f"2025-06-{day:02} 09:00:00",
            f"2025-06-{day:02} 09:50:00",
            zone=zone,
        )

    first = export_xml(steps(1, 6000), steps(2, 900), exported="2025-06-02 10:00:00 +0800")
    _, kinds, skipped = _summary(client, person_id, first)
    assert kinds["steps"]["new_count"] == 1
    assert skipped["steps"] == {"incomplete_day": 1}

    # Day 1 has 40 late steps from the watch, and the phone has moved to Japan.
    second = export_xml(
        steps(1, 6040, "+0900"), steps(2, 7000, "+0900"), exported="2025-06-03 10:00:00 +0900"
    )
    _, kinds, _ = _summary(client, person_id, second)
    assert (kinds["steps"]["new_count"], kinds["steps"]["duplicate_count"]) == (1, 1)
    assert sorted(row["steps"] for row in _metrics(client, person_id)) == [6000, 7000]


def test_records_the_person_typed_or_voided_win_over_the_file(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)

    def type_in(recorded_at: str, **reading: float) -> dict[str, Any]:
        response = client.post(
            f"/v1/persons/{person_id}/metrics",
            headers=csrf_headers(client),
            json={"recorded_at": recorded_at, **reading},
        )
        assert response.status_code == 201, response.text
        return response.json()

    def void(metric: dict[str, Any], action: str = "void") -> None:
        response = client.post(
            f"/v1/persons/{person_id}/metrics/{metric['id']}/{action}",
            headers=csrf_headers(client),
        )
        assert response.status_code == 200, response.text

    # Late on 1 June in Taipei is still the same day there, but already 15:30 in UTC.
    typed_steps = type_in("2025-06-01T23:30:00+08:00", steps=7777)
    # The same minute as the file's weight; the file's other weight is two days later.
    typed_weight = type_in("2025-06-01T07:00:20+08:00", weight_kg=70)
    # The typed glucose is another time of the day, so both count.
    type_in("2025-06-01T12:00:00+08:00", blood_glucose_mg_dl=110)
    # A typed value that was voided does not stand for anything.
    wrong_sleep = type_in("2025-06-01T08:00:00+08:00", sleep_hours=1)
    void(wrong_sleep)

    _, kinds, skipped = _summary(client, person_id, FULL)
    assert skipped["steps"] == {"existing_record": 1}
    assert skipped["weight"] == {"existing_record": 1, "missing_unit": 1}
    assert [kinds[name]["new_count"] for name in ("steps", "weight", "blood_glucose", "sleep")] == [
        1,
        1,
        1,
        1,
    ]
    rows = {row["id"]: row for row in _metrics(client, person_id)}
    assert rows[typed_steps["id"]] == typed_steps
    assert rows[typed_weight["id"]] == typed_weight
    assert wrong_sleep["id"] not in rows

    # Void an imported day and edit another; the next import leaves both alone.
    imported_steps = next(row for row in rows.values() if row["steps"] == 5000)
    void(imported_steps)
    imported_rate = next(row for row in rows.values() if row["heart_rate_bpm"] == 64)
    edited = client.put(
        f"/v1/persons/{person_id}/metrics/{imported_rate['id']}",
        headers=csrf_headers(client),
        json={"recorded_at": imported_rate["recorded_at"], "heart_rate_bpm": 58},
    )
    assert edited.status_code == 200, edited.text
    before = _metrics(client, person_id)
    again, _, skipped = _summary(client, person_id, FULL)
    assert again["new_count"] == 0
    assert skipped["steps"] == {"existing_record": 1, "voided": 1}
    assert _metrics(client, person_id) == before
    voided = client.get(f"/v1/persons/{person_id}/voided-records").json()["metrics"]
    assert {row["id"] for row in voided} == {imported_steps["id"], wrong_sleep["id"]}

    # Restored, it is a normal duplicate again.
    void(imported_steps, "restore")
    again, _, _ = _summary(client, person_id, FULL)
    assert (again["new_count"], again["duplicate_count"]) == (0, 6)


def test_an_import_belongs_to_one_person_of_one_account(client: TestClient) -> None:
    assert register(client).status_code == 201
    person_id = _person_id(client)
    other = client.post(
        "/v1/persons",
        headers=csrf_headers(client),
        json={"display_name": "Family member", "relationship": "family"},
    ).json()["id"]
    summary, _, _ = _summary(client, person_id, FULL)
    assert summary["new_count"] == 8
    assert _metrics(client, other) == []
    history = client.get(f"/v1/persons/{other}/history")
    assert history.json() == []
    # The same file is new for the other person: nothing leaks through the duplicate check.
    summary, _, _ = _summary(client, other, FULL, "apple-health/preview")
    assert (summary["new_count"], summary["duplicate_count"]) == (8, 0)

    client.cookies.clear()
    for path in ("apple-health/preview", "apple-health"):
        signed_out = _send(client, person_id, FULL, path)
        assert signed_out.status_code == 401
    assert register(client, email="stranger@example.com").status_code == 201
    for path in ("apple-health/preview", "apple-health"):
        refused = _send(client, person_id, FULL, path)
        assert refused.status_code == 404
        assert refused.json() == {"detail": "Person not found"}
        no_token = client.post(
            f"/v1/persons/{_person_id(client)}/metrics/imports/{path}",
            headers={"Origin": ORIGIN},
            content=FULL,
        )
        assert no_token.status_code == 403
