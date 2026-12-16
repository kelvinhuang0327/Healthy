from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_measure_module() -> ModuleType:
    path = ROOT / "scripts" / "measure_ocr_golden_corpus.py"
    spec = importlib.util.spec_from_file_location("measure_ocr_golden_corpus", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure_module = _load_measure_module()


def test_golden_corpus_matches_recorded_baseline() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    assert measure_module.check_baseline(corpus, result["summary"]) == []


def test_golden_corpus_is_synthetic_only() -> None:
    corpus = measure_module.load_corpus()
    assert corpus["cases"]
    assert all(case["provenance"] == "synthetic" for case in corpus["cases"])
    languages = {case["language"] for case in corpus["cases"]}
    assert {"eng", "chi_tra"} <= languages


def test_golden_corpus_rejects_identifiable_or_real_data() -> None:
    corpus = measure_module.load_corpus()

    real_data = copy.deepcopy(corpus)
    real_data["cases"][0]["provenance"] = "real"
    with pytest.raises(measure_module.CorpusError, match="real health data"):
        measure_module.validate_corpus(real_data)

    identifiable = copy.deepcopy(corpus)
    identifiable["cases"][0]["lines"][0]["text"] = "Contact synthetic@example.com"
    with pytest.raises(measure_module.CorpusError, match="identifiable"):
        measure_module.validate_corpus(identifiable)

    long_digits = copy.deepcopy(corpus)
    long_digits["cases"][0]["lines"][0]["text"] = "Record 123456789"
    with pytest.raises(measure_module.CorpusError, match="identifiable"):
        measure_module.validate_corpus(long_digits)

    # H2 provenance guards: Taiwan-ID shape, separator-grouped mobile, and
    # identifiable data hiding outside the OCR lines are all rejected.
    taiwan_id = copy.deepcopy(corpus)
    taiwan_id["cases"][0]["lines"][0]["text"] = "ID A123456789"
    with pytest.raises(measure_module.CorpusError, match="identifiable"):
        measure_module.validate_corpus(taiwan_id)

    grouped_mobile = copy.deepcopy(corpus)
    grouped_mobile["cases"][0]["lines"][0]["text"] = "Tel 0912-345-678"
    with pytest.raises(measure_module.CorpusError, match="identifiable"):
        measure_module.validate_corpus(grouped_mobile)

    hidden_in_expected = copy.deepcopy(corpus)
    hidden_in_expected["cases"][0]["expected"][0]["unit"] = "synthetic@example.com"
    with pytest.raises(measure_module.CorpusError, match="identifiable"):
        measure_module.validate_corpus(hidden_in_expected)

    # Anonymized is allowed only with a recorded review; without one the
    # case is rejected even though the provenance value itself is allowed.
    unreviewed = copy.deepcopy(corpus)
    unreviewed["cases"][0]["provenance"] = "anonymized"
    with pytest.raises(measure_module.CorpusError, match="anonymization_review"):
        measure_module.validate_corpus(unreviewed)

    reviewed = copy.deepcopy(corpus)
    reviewed["cases"][0]["provenance"] = "anonymized"
    reviewed["cases"][0]["anonymization_review"] = (
        "Synthetic stand-in reviewed for this guard test; no identifiers present."
    )
    measure_module.validate_corpus(reviewed)


def test_golden_corpus_english_single_space_table_gap_is_closed() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    # The only non-exact case allowed is a deliberately recorded known gap;
    # every other case must stay exact so a parser regression cannot hide
    # inside the gap case's baseline.
    known_gap_ids = {case["id"] for case in corpus["cases"] if case.get("known_gap")}
    assert known_gap_ids == {"known-gap-table-separators"}
    assert [case["id"] for case in result["per_case"] if not case["exact_case"]] == [
        "known-gap-table-separators"
    ]
    by_id = {case["id"]: case for case in result["per_case"]}
    assert by_id["eng-single-space-table"]["exact_case"]
    assert by_id["eng-single-space-table-aliases-and-ranges"]["exact_case"]
    assert by_id["eng-single-space-unknown-and-narrative-rejected"]["exact_case"]


def test_golden_corpus_mixed_fullwidth_boundary_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 6 boundary coverage: mixed fullwidth/halfwidth Chinese-English
    # panels, fullwidth single-space rows with compact units, and additional
    # Chinese aliases with a Chinese reference-range label.
    assert by_id["mixed-fullwidth-chi-eng-panel"]["exact_case"]
    assert by_id["fullwidth-single-space-and-compact-unit"]["exact_case"]
    assert by_id["chi-aliases-and-reference-label"]["exact_case"]


def test_golden_corpus_bracket_reference_and_spaced_unit_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 7 boundary coverage: square-bracket reference ranges, spaced
    # unit slashes, and Chinese/fullwidth-bracket rows with rejection guards.
    assert by_id["bracket-reference-ranges"]["exact_case"]
    assert by_id["spaced-unit-slash"]["exact_case"]
    assert by_id["chi-bracket-and-spaced-unit-rejections"]["exact_case"]


def test_golden_corpus_lenticular_bracket_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 8 boundary coverage: lenticular-bracket (U+3010/U+3011) reference
    # ranges, Chinese rows, and flag/unknown/narrative rejection guards.
    assert by_id["lenticular-bracket-reference-ranges"]["exact_case"]
    assert by_id["chi-lenticular-bracket-and-rejections"]["exact_case"]


def test_golden_corpus_spaced_unit_letter_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 9 boundary coverage: OCR spacing between unit letters
    # (m g/dL, m g / d L, g/d L, m m o l/L), Chinese rows, and
    # narrative/unknown rejection guards.
    assert by_id["spaced-unit-letters"]["exact_case"]
    assert by_id["chi-spaced-unit-letters-and-rejections"]["exact_case"]


def test_golden_corpus_partially_spaced_unit_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 10 boundary coverage: partially spaced units (m Eq/L, m mol/L,
    # m IU/L, m mol / L), Chinese rows, and narrative/unknown rejection guards.
    assert by_id["partially-spaced-unit-prefix"]["exact_case"]
    assert by_id["chi-partially-spaced-unit-and-rejections"]["exact_case"]


def test_golden_corpus_partially_spaced_unit_non_single_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 11 boundary coverage: partially spaced units whose first segment
    # is not a single letter (mm ol/L, mE q/L, mm ol / L), Chinese rows, and
    # narrative/unknown rejection guards.
    assert by_id["partially-spaced-unit-non-single-prefix"]["exact_case"]
    assert by_id["chi-partially-spaced-unit-non-single-and-rejections"]["exact_case"]


def test_golden_corpus_spaced_pressure_unit_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 12 boundary coverage: spaced pressure units without a slash
    # denominator (k Pa, mm Hg, m mHg) collapsed via a case-sensitive
    # allowlist, Chinese rows, and narrative/unknown rejection guards.
    assert by_id["spaced-pressure-unit-no-slash"]["exact_case"]
    assert by_id["chi-spaced-pressure-unit-and-rejections"]["exact_case"]


def test_golden_corpus_tilde_reference_range_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 13 boundary coverage: tilde reference-range separators
    # (65~99, fullwidth 65～99, spaced and labelled forms) canonicalised
    # to the hyphen form, Chinese rows, and lone-tilde/unknown/narrative
    # rejection guards.
    assert by_id["tilde-reference-ranges"]["exact_case"]
    assert by_id["chi-tilde-reference-and-rejections"]["exact_case"]


def test_golden_corpus_inequality_symbol_reference_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 14 boundary coverage: single-glyph inequality reference
    # bounds (≤6.0, ≥65, CJK ≦/≧, spaced and labelled forms)
    # canonicalised to the ASCII <=/>= form, Chinese rows, and
    # lone-glyph/unknown/narrative rejection guards.
    assert by_id["inequality-symbol-reference-ranges"]["exact_case"]
    assert by_id["chi-inequality-symbol-and-rejections"]["exact_case"]


def test_golden_corpus_dash_variant_reference_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 15 boundary coverage: dash-variant reference-range
    # separators (en dash, spaced em dash, minus sign, labelled and
    # bracketed forms) canonicalised to the hyphen form, Chinese rows,
    # and lone-dash/unknown/narrative rejection guards.
    assert by_id["dash-variant-reference-ranges"]["exact_case"]
    assert by_id["chi-dash-variant-and-rejections"]["exact_case"]


def test_golden_corpus_wave_dash_reference_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 16 boundary coverage: wave-dash (U+301C) reference-range
    # separators (compact, spaced, labelled and bracketed forms)
    # canonicalised to the hyphen form, Chinese rows, and
    # lone-wave-dash/unknown/narrative rejection guards.
    assert by_id["wave-dash-reference-ranges"]["exact_case"]
    assert by_id["chi-wave-dash-and-rejections"]["exact_case"]


def test_golden_corpus_zhi_reference_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 17 boundary coverage: Chinese zhi reference-range
    # separators (compact, spaced, labelled and bracketed forms)
    # canonicalised to the hyphen form, Chinese rows, and
    # lone-zhi/unknown/narrative rejection guards.
    assert by_id["zhi-reference-ranges"]["exact_case"]
    assert by_id["chi-zhi-and-rejections"]["exact_case"]


def test_golden_corpus_dao_reference_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 18 boundary coverage: Chinese dao reference-range
    # separators (compact, spaced, labelled and bracketed forms)
    # canonicalised to the hyphen form, Chinese rows, and
    # lone-dao/unknown/narrative rejection guards.
    assert by_id["dao-reference-ranges"]["exact_case"]
    assert by_id["chi-dao-and-rejections"]["exact_case"]


def test_golden_corpus_tortoise_shell_bracket_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 19 boundary coverage: tortoise-shell bracket (U+3014/U+3015)
    # reference ranges (compact, spaced, inequality and labelled forms),
    # Chinese rows, and flag/unknown/narrative rejection guards.
    assert by_id["tortoise-shell-bracket-reference-ranges"]["exact_case"]
    assert by_id["chi-tortoise-shell-and-rejections"]["exact_case"]


def test_golden_corpus_double_angle_bracket_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # Phase 20 boundary coverage: double angle bracket (U+300A/U+300B)
    # reference ranges (compact, spaced, inequality and labelled forms),
    # Chinese rows, and flag/unknown/narrative rejection guards.
    assert by_id["double-angle-bracket-reference-ranges"]["exact_case"]
    assert by_id["chi-double-angle-bracket-and-rejections"]["exact_case"]


def test_golden_corpus_h2_layout_cases_are_exact() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    # H2 layout coverage: separator/compact forms (fullwidth colon, equals
    # sign, no-space colon, compact unit/percent), H/L/arrow/(H) flags and
    # label/unit case variants, a Chinese lipid panel with table-header
    # rejection, and page-header rejection with a Chinese panel.
    assert by_id["eng-separator-and-compact-layouts"]["exact_case"]
    assert by_id["eng-flag-and-case-layouts"]["exact_case"]
    assert by_id["chi-lipid-panel-and-header-rejections"]["exact_case"]
    assert by_id["mixed-page-header-and-chi-panel"]["exact_case"]


def test_golden_corpus_h2_known_gap_is_measured_not_hidden() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    by_id = {case["id"]: case for case in result["per_case"]}
    gap = by_id["known-gap-table-separators"]
    # Pipe-separated and numbered-list rows are rejected outright and the
    # tab-separated bare reference range is dropped: 1 of 3 expected
    # candidates parses, none field-exact. If a future parser change closes
    # this, this test and the corpus baseline must be updated deliberately.
    assert not gap["exact_case"]
    assert gap["expected_count"] == 3
    assert gap["actual_count"] == 1
    assert gap["true_positives"] == 1
    assert gap["field_exact"] == 0
    assert gap["known_gap"]
