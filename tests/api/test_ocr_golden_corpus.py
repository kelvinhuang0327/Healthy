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


def test_golden_corpus_known_gap_is_reported_not_hidden() -> None:
    corpus = measure_module.load_corpus()
    result = measure_module.measure(corpus)
    non_exact = [case for case in result["per_case"] if not case["exact_case"]]
    assert [case["id"] for case in non_exact] == ["eng-single-space-table-known-gap"]
    assert non_exact[0]["missing_codes"] == ["GLUCOSE"]
    assert non_exact[0]["known_gap"]
