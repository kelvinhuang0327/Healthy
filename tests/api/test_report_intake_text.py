from datetime import UTC, datetime
from decimal import Decimal

import pytest
from healthy.domain.report_intakes import parse_extracted_text


@pytest.mark.parametrize(
    ("label", "english", "code"),
    [
        ("血糖", "Glucose", "GLUCOSE"),
        ("空腹血糖", "Fasting blood glucose", "GLUCOSE"),
        ("糖化血紅素", "HbA1c", "HEMOGLOBIN_A1C"),
        ("糖化血色素", "Hemoglobin A1c", "HEMOGLOBIN_A1C"),
        ("尿酸", "Uric Acid", "URIC_ACID"),
        ("膽固醇", "Total Cholesterol", "TOTAL_CHOLESTEROL"),
        ("總膽固醇", "Total Cholesterol", "TOTAL_CHOLESTEROL"),
        ("低密度脂蛋白膽固醇", "LDL", "LDL"),
        ("高密度脂蛋白膽固醇", "HDL", "HDL"),
        ("三酸甘油脂", "Triglycerides", "TRIGLYCERIDES"),
        ("三酸甘油酯", "Triglycerides", "TRIGLYCERIDES"),
        ("血紅素", "Hemoglobin", "HEMOGLOBIN"),
        ("丙胺酸轉氨酶", "GPT", "ALT"),
        ("天門冬胺酸轉氨酶", "GOT", "AST"),
    ],
)
def test_chinese_whitelist_maps_to_exact_english_canonical_code(
    label: str, english: str, code: str
) -> None:
    parsed = parse_extracted_text(
        text=f"{label} １２．５ mg/dL\n{english}: 12.5 mg/dL",
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert len(parsed.observations) == 2
    for observation in parsed.observations:
        assert observation.code == code
        assert observation.value_numeric == Decimal("12.5")
        assert observation.unit == "mg/dL"
        assert observation.reference_range is None  # No inferred medical thresholds.
    assert parsed.observations[0].display_name == label


def test_fullwidth_metadata_values_and_extracted_reference_keep_line_source() -> None:
    text = (
        "來源：合成檢驗所\r\n"
        "報告日期：２０２６／１０／０１\r\n"
        "血糖：９２．２５ ｍｇ／ｄＬ （參考範圍：６５－９９）\r\n"
        "ＨｂＡ１ｃ＝５．８ ％\r\n"
        "三酸甘油脂：１３５ mg/dL"
    )
    parsed = parse_extracted_text(
        text=text,
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
        line_confidences=(None, None, Decimal("0.91"), None, None),
    )
    assert parsed.source_name == "合成檢驗所"
    assert parsed.reported_at == datetime(2026, 10, 1, tzinfo=UTC)
    assert parsed.extracted_character_count == len(text)
    glucose, a1c, triglycerides = parsed.observations
    assert glucose.value_numeric == Decimal("92.25")
    assert glucose.unit == "mg/dL"
    assert glucose.reference_range == "65-99"
    assert glucose.observed_at == parsed.reported_at
    assert glucose.parser_provenance == "digital_pdf:line-3"
    assert glucose.parser_confidence == Decimal("0.9100")
    assert a1c.code == "HEMOGLOBIN_A1C"
    assert a1c.value_numeric == Decimal("5.8")
    assert a1c.unit == "%"
    assert triglycerides.reference_range is None


def test_english_single_space_table_rows_for_exact_known_labels() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose 92 mg/dL\n"
            "Hemoglobin A1c 5.8 %\n"
            "Fasting Blood Glucose 95 mg/dL\n"
            "Total Cholesterol 180 mg/dL (125-200)\n"
            "Glucose 92 mg/dL reference: 65-99"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [(item.code, item.value_numeric, item.unit) for item in parsed.observations] == [
        ("GLUCOSE", Decimal("92"), "mg/dL"),
        ("HEMOGLOBIN_A1C", Decimal("5.8"), "%"),
        ("GLUCOSE", Decimal("95"), "mg/dL"),
        ("TOTAL_CHOLESTEROL", Decimal("180"), "mg/dL"),
        ("GLUCOSE", Decimal("92"), "mg/dL"),
    ]
    assert parsed.observations[3].reference_range == "125-200"
    assert parsed.observations[4].reference_range == "65-99"


def test_single_space_unknown_or_narrative_lines_are_not_candidates() -> None:
    parsed = parse_extracted_text(
        text="Unknown Marker 12 mg/dL\nGlucose monitoring 92 mg/dL\nALT: 25 U/L",
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [item.code for item in parsed.observations] == ["ALT"]


def test_bracket_reference_ranges_and_spaced_unit_slashes() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg / dL [65-99]\n"
            "Uric Acid: 5.4 mg/dL [ 3.5 - 7.2 ]\n"
            "HbA1c: 5.8 % [ < 6.5 ]\n"
            "ALT: 25 U / L\n"
            "LDL: 110 mg/ dL\n"
            "血糖：92 mg / dL ［65-99］\n"
            "Glucose: 92 mg/dL [H]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.4"), "mg/dL", "3.5-7.2"),
        ("HEMOGLOBIN_A1C", Decimal("5.8"), "%", "<6.5"),
        ("ALT", Decimal("25"), "U/L", None),
        ("LDL", Decimal("110"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        # A bracketed flag is not a reference range.
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_lenticular_bracket_reference_ranges() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL 【65-99】\n"
            "Uric Acid: 5.4 mg/dL 【 3.5 - 7.2 】\n"
            "HbA1c: 5.8 % 【< 6.5】\n"
            "Total Cholesterol: 180 mg/dL reference: 【125-200】\n"
            "血糖：92 mg/dL 【65-99】\n"
            "Glucose: 92 mg/dL 【H】"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.4"), "mg/dL", "3.5-7.2"),
        ("HEMOGLOBIN_A1C", Decimal("5.8"), "%", "<6.5"),
        ("TOTAL_CHOLESTEROL", Decimal("180"), "mg/dL", "125-200"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        # A lenticular-bracketed flag is not a reference range.
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_spaced_unit_letters_are_collapsed_without_swallowing_narrative() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 m g/dL (65-99)\n"
            "Uric Acid: 5.4 m g / d L [3.5-7.2]\n"
            "Hemoglobin: 14 g/d L\n"
            "Glucose: 5.1 m m o l/L\n"
            "血糖：92 m g/dL 【65-99】\n"
            # A following narrative word or flag is not part of the unit.
            "Glucose: 92 m g/dL high\n"
            "Glucose: 92 mg/dL H"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.4"), "mg/dL", "3.5-7.2"),
        ("HEMOGLOBIN", Decimal("14"), "g/dL", None),
        ("GLUCOSE", Decimal("5.1"), "mmol/L", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_partially_spaced_unit_prefix_is_collapsed_without_swallowing_narrative() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 5.1 m Eq/L\n"
            "Glucose: 5.1 m mol/L\n"
            "Uric Acid: 0.35 m mol/L [0.2-0.4]\n"
            "ALT: 25 m IU/L\n"
            "Glucose: 5.1 m Eq / L\n"
            "血糖：5.1 m mol/L 【3.9-5.5】\n"
            # A following narrative word is not part of the unit, and a
            # narrative word after a one-letter unit is not swallowed either
            # (no slash denominator follows it).
            "Glucose: 5.1 m Eq/L high\n"
            "Glucose: 92 m high"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("5.1"), "mEq/L", None),
        ("GLUCOSE", Decimal("5.1"), "mmol/L", None),
        ("URIC_ACID", Decimal("0.35"), "mmol/L", "0.2-0.4"),
        ("ALT", Decimal("25"), "mIU/L", None),
        ("GLUCOSE", Decimal("5.1"), "mEq/L", None),
        ("GLUCOSE", Decimal("5.1"), "mmol/L", "3.9-5.5"),
        ("GLUCOSE", Decimal("5.1"), "mEq/L", None),
        ("GLUCOSE", Decimal("92"), "m", None),
    ]


def test_partially_spaced_unit_non_single_prefix_is_collapsed() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 5.1 mm ol/L\n"
            "Glucose: 5.1 mE q/L\n"
            "Uric Acid: 0.35 mm ol/L [0.2-0.4]\n"
            "Glucose: 5.1 mm ol / L\n"
            # A following narrative word is not part of the unit, and a
            # narrative word after a unit without a slash denominator is
            # not swallowed either.
            "Glucose: 5.1 mm ol/L high\n"
            "Glucose: 92 mm high\n"
            "Glucose: 92 mg daily"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("5.1"), "mmol/L", None),
        ("GLUCOSE", Decimal("5.1"), "mEq/L", None),
        ("URIC_ACID", Decimal("0.35"), "mmol/L", "0.2-0.4"),
        ("GLUCOSE", Decimal("5.1"), "mmol/L", None),
        ("GLUCOSE", Decimal("5.1"), "mmol/L", None),
        ("GLUCOSE", Decimal("92"), "mm", None),
        ("GLUCOSE", Decimal("92"), "mg", None),
    ]


def test_spaced_pressure_unit_without_slash_is_collapsed_via_allowlist() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 5.3 k Pa\n"
            "Glucose: 120 mm Hg\n"
            "Glucose: 120 m mHg [90-120]\n"
            "血糖：5.3 k Pa 【4.7-6.0】\n"
            # A following narrative word is not part of the unit, and
            # non-allowlisted spellings (lowercase second segment or a
            # narrative word after a bare prefix) are not swallowed.
            "Glucose: 5.3 k Pa high\n"
            "Glucose: 92 k high\n"
            "Glucose: 92 mm high\n"
            "Glucose: 5.3 k pa"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("5.3"), "kPa", None),
        ("GLUCOSE", Decimal("120"), "mmHg", None),
        ("GLUCOSE", Decimal("120"), "mmHg", "90-120"),
        ("GLUCOSE", Decimal("5.3"), "kPa", "4.7-6.0"),
        ("GLUCOSE", Decimal("5.3"), "kPa", None),
        ("GLUCOSE", Decimal("92"), "k", None),
        ("GLUCOSE", Decimal("92"), "mm", None),
        ("GLUCOSE", Decimal("5.3"), "k", None),
    ]


def test_tilde_reference_range_separator_is_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL [65~99]\n"
            "Glucose: 5.3 mmol/L (3.9 ~ 5.5)\n"
            "Uric Acid: 5.5 mg/dL reference: 3.4~7.0\n"
            "Hemoglobin A1C: 5.6 % [4.0～6.0]\n"
            "血糖：92 mg/dL 【65～99】\n"
            "血糖：92 mg/dL 參考範圍：65~99\n"
            # A lone leading/trailing tilde is an approximation marker, not
            # a two-bound range, so it is not turned into a reference range
            # and the following narrative word is not swallowed either.
            "Glucose: 92 mg/dL [~99]\n"
            "Glucose: 92 mg/dL [65~] high"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("5.3"), "mmol/L", "3.9-5.5"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "3.4-7.0"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "4.0-6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_inequality_symbol_reference_bounds_are_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Hemoglobin A1C: 5.6 % (≤6.0)\n"
            "Glucose: 92 mg/dL [≥65]\n"
            "Uric Acid: 5.5 mg/dL reference: ≦7.0\n"
            "Glucose: 92 mg/dL reference: ≤ 99\n"
            "血糖：92 mg/dL 【≤99】\n"
            "糖化血色素：5.6 % 參考範圍：≦6.0\n"
            # A lone inequality glyph with no numeric bound is not a
            # reference range, and a following narrative word is not
            # swallowed either.
            "Glucose: 92 mg/dL [≤]\n"
            "Glucose: 92 mg/dL [≤high]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "<=6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", ">=65"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "<=7.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "<=99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "<=99"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "<=6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_dash_variant_reference_range_separators_are_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL [65–99]\n"
            "Glucose: 92 mg/dL [65 — 99]\n"
            "Uric Acid: 5.5 mg/dL reference: 3.5−7.2\n"
            "Glucose: 92 mg/dL (65–99)\n"
            "血糖：92 mg/dL 【65–99】\n"
            "糖化血色素：5.6 % 參考範圍：4.0—6.0\n"
            # A lone leading/trailing dash is not a reference range, and
            # a following narrative word is not swallowed either.
            "Glucose: 92 mg/dL [–99]\n"
            "Glucose: 92 mg/dL [65–high]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "3.5-7.2"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "4.0-6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_wave_dash_reference_range_separators_are_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL [65〜99]\n"
            "Glucose: 92 mg/dL [65 〜 99]\n"
            "Uric Acid: 5.5 mg/dL reference: 3.5〜7.2\n"
            "Glucose: 92 mg/dL (65〜99)\n"
            "血糖：92 mg/dL 【65〜99】\n"
            "糖化血色素：5.6 % 參考範圍：4.0〜6.0\n"
            # A lone leading/trailing wave dash is not a reference range,
            # and a following narrative word is not swallowed either.
            "Glucose: 92 mg/dL [〜99]\n"
            "Glucose: 92 mg/dL [65〜high]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "3.5-7.2"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "4.0-6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_zhi_reference_range_separators_are_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL [65至99]\n"
            "Glucose: 92 mg/dL [65 至 99]\n"
            "Uric Acid: 5.5 mg/dL reference: 3.5至7.2\n"
            "Glucose: 92 mg/dL (65至99)\n"
            "血糖：92 mg/dL 【65至99】\n"
            "糖化血色素：5.6 % 參考範圍：4.0至6.0\n"
            # A lone leading/trailing zhi is not a reference range,
            # and a following narrative word is not swallowed either.
            "Glucose: 92 mg/dL [至99]\n"
            "Glucose: 92 mg/dL [65至high]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "3.5-7.2"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "4.0-6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_dao_reference_range_separators_are_canonicalised() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL [65到99]\n"
            "Glucose: 92 mg/dL [65 到 99]\n"
            "Uric Acid: 5.5 mg/dL reference: 3.5到7.2\n"
            "Glucose: 92 mg/dL (65到99)\n"
            "血糖：92 mg/dL 【65到99】\n"
            "糖化血色素：5.6 % 參考範圍：4.0到6.0\n"
            # A lone leading/trailing dao is not a reference range,
            # and a following narrative word is not swallowed either.
            "Glucose: 92 mg/dL [到99]\n"
            "Glucose: 92 mg/dL [65到high]"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.5"), "mg/dL", "3.5-7.2"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("HEMOGLOBIN_A1C", Decimal("5.6"), "%", "4.0-6.0"),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_tortoise_shell_bracket_reference_ranges() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL 〔65-99〕\n"
            "Uric Acid: 5.4 mg/dL 〔 3.5 - 7.2 〕\n"
            "HbA1c: 5.8 % 〔< 6.5〕\n"
            "Total Cholesterol: 180 mg/dL reference: 〔125-200〕\n"
            "血糖：92 mg/dL 〔65-99〕\n"
            "Glucose: 92 mg/dL 〔H〕"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.4"), "mg/dL", "3.5-7.2"),
        ("HEMOGLOBIN_A1C", Decimal("5.8"), "%", "<6.5"),
        ("TOTAL_CHOLESTEROL", Decimal("180"), "mg/dL", "125-200"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        # A tortoise-shell-bracketed flag is not a reference range.
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_double_angle_bracket_reference_ranges() -> None:
    parsed = parse_extracted_text(
        text=(
            "Glucose: 92 mg/dL 《65-99》\n"
            "Uric Acid: 5.4 mg/dL 《 3.5 - 7.2 》\n"
            "HbA1c: 5.8 % 《< 6.5》\n"
            "Total Cholesterol: 180 mg/dL reference: 《125-200》\n"
            "血糖：92 mg/dL 《65-99》\n"
            "Glucose: 92 mg/dL 《H》"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [
        (item.code, item.value_numeric, item.unit, item.reference_range)
        for item in parsed.observations
    ] == [
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        ("URIC_ACID", Decimal("5.4"), "mg/dL", "3.5-7.2"),
        ("HEMOGLOBIN_A1C", Decimal("5.8"), "%", "<6.5"),
        ("TOTAL_CHOLESTEROL", Decimal("180"), "mg/dL", "125-200"),
        ("GLUCOSE", Decimal("92"), "mg/dL", "65-99"),
        # A double-angle-bracketed flag is not a reference range.
        ("GLUCOSE", Decimal("92"), "mg/dL", None),
    ]


def test_unknown_chinese_or_mixed_labels_are_not_stripped_into_lab_codes() -> None:
    parsed = parse_extracted_text(
        text=(
            "姓名：Synthetic Patient\n"
            "地址Glucose：92\n"
            "血糖說明：180\n"
            "未辨識檢驗：12\n"
            "Glucose: 92\n"
            "GPT comments: 42"
        ),
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    assert [item.code for item in parsed.observations] == ["GLUCOSE", "GPT_COMMENTS"]
    assert parsed.observations[0].parser_provenance == "digital_pdf:line-5"


_TABLE_SEPARATORS = ["-", "~", "〜", "〰", "∼", "⁓", "–", "—", "−", "‒", "―", "‐", "‑", "至", "到"]
_TABLE_BRACKETS = [
    ("(", ")"),
    ("[", "]"),
    ("【", "】"),
    ("〔", "〕"),
    ("〖", "〗"),
    ("〘", "〙"),
    ("《", "》"),
]


def _glucose_reference(value_text: str) -> str | None:
    parsed = parse_extracted_text(
        text=f"Glucose: 92 mg/dL {value_text}",
        filename="synthetic.pdf",
        extraction_method="digital_pdf",
        page_count=1,
    )
    [observation] = parsed.observations
    assert (observation.code, observation.value_numeric, observation.unit) == (
        "GLUCOSE",
        Decimal("92"),
        "mg/dL",
    )
    return observation.reference_range


@pytest.mark.parametrize("separator", _TABLE_SEPARATORS)
@pytest.mark.parametrize(("opening", "closing"), _TABLE_BRACKETS)
@pytest.mark.parametrize("spacing", ["", " "])
def test_every_separator_and_bracket_canonicalises_to_one_range(
    separator: str, opening: str, closing: str, spacing: str
) -> None:
    text = f"{opening}65{spacing}{separator}{spacing}99{closing}"
    assert _glucose_reference(text) == "65-99"


@pytest.mark.parametrize("separator", _TABLE_SEPARATORS)
@pytest.mark.parametrize("value_text", ["[{sep}99]", "[65{sep}]", "[65{sep}high]"])
def test_lone_separator_is_not_a_reference_range(separator: str, value_text: str) -> None:
    assert _glucose_reference(value_text.format(sep=separator)) is None


@pytest.mark.parametrize(
    ("glyph", "ascii_form"),
    [("≤", "<="), ("≦", "<="), ("⩽", "<="), ("≥", ">="), ("≧", ">="), ("⩾", ">=")],
)
def test_every_inequality_glyph_canonicalises(glyph: str, ascii_form: str) -> None:
    assert _glucose_reference(f"[{glyph} 6.0]") == f"{ascii_form}6.0"
    assert _glucose_reference(f"[{glyph}]") is None
