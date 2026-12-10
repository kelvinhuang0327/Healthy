"""Measure report-intake OCR candidate parsing against a synthetic golden corpus.

The corpus (tests/fixtures/ocr_golden_corpus.json) contains invented samples
only: simulated OCR output lines with per-line confidence, plus the candidate
observations the parser should produce. This script never reads real health
reports. It reports candidate precision/recall/F1, the exact-case rate, and
the field-exact rate, and can check the result against the baseline recorded
in the corpus so parser changes must update the baseline deliberately.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from healthy.domain.report_intakes import (  # noqa: E402
    NoCandidateObservationsError,
    parse_extracted_text,
)

DEFAULT_CORPUS = ROOT / "tests" / "fixtures" / "ocr_golden_corpus.json"
ALLOWED_PROVENANCE = {"synthetic", "anonymized"}
# Guard rails against accidentally committing identifiable data: no email
# addresses and no long digit runs (phone / record-number shaped) in samples.
_FORBIDDEN_PATTERNS = (
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"\d{9,}"),
)


class CorpusError(ValueError):
    """Raised when the golden corpus does not satisfy its schema/guards."""


def _decimal(value: Any, context: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as error:
        raise CorpusError(f"{context}: not a decimal: {value!r}") from error
    if not parsed.is_finite():
        raise CorpusError(f"{context}: not finite: {value!r}")
    return parsed


def validate_corpus(corpus: dict[str, Any]) -> list[dict[str, Any]]:
    if corpus.get("schema_version") != 1:
        raise CorpusError("schema_version must be 1")
    cases = corpus.get("cases")
    if not isinstance(cases, list) or not cases:
        raise CorpusError("cases must be a non-empty list")
    seen_ids: set[str] = set()
    for case in cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise CorpusError("every case needs a non-empty id")
        if case_id in seen_ids:
            raise CorpusError(f"duplicate case id: {case_id}")
        seen_ids.add(case_id)
        if case.get("provenance") not in ALLOWED_PROVENANCE:
            raise CorpusError(
                f"{case_id}: provenance must be one of {sorted(ALLOWED_PROVENANCE)}; "
                "real health data is not allowed in the corpus"
            )
        lines = case.get("lines")
        if not isinstance(lines, list) or not lines:
            raise CorpusError(f"{case_id}: lines must be a non-empty list")
        for line in lines:
            text = line.get("text")
            if not isinstance(text, str) or not text.strip():
                raise CorpusError(f"{case_id}: every line needs non-empty text")
            for pattern in _FORBIDDEN_PATTERNS:
                if pattern.search(text):
                    raise CorpusError(
                        f"{case_id}: line looks like identifiable data and is rejected: {text!r}"
                    )
            confidence = line.get("confidence")
            if confidence is not None and not (
                Decimal("0") <= _decimal(confidence, f"{case_id} confidence") <= Decimal("1")
            ):
                raise CorpusError(f"{case_id}: confidence must be within [0, 1]")
        expected = case.get("expected")
        if not isinstance(expected, list):
            raise CorpusError(f"{case_id}: expected must be a list")
        for item in expected:
            if not isinstance(item.get("code"), str) or not item["code"]:
                raise CorpusError(f"{case_id}: expected items need a code")
            _decimal(item.get("value"), f"{case_id} expected value")
    return cases


def load_corpus(path: Path = DEFAULT_CORPUS) -> dict[str, Any]:
    corpus = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(corpus, dict):
        raise CorpusError("corpus root must be a JSON object")
    validate_corpus(corpus)
    return corpus


def _expected_tuple(item: dict[str, Any]) -> tuple[str, Decimal, str | None, str | None]:
    return (
        item["code"],
        _decimal(item["value"], "expected value"),
        item.get("unit"),
        item.get("reference_range"),
    )


def measure_case(case: dict[str, Any]) -> dict[str, Any]:
    lines = case["lines"]
    text = "\n".join(line["text"] for line in lines)
    confidences = tuple(
        None if line.get("confidence") is None else _decimal(line["confidence"], "confidence")
        for line in lines
    )
    provenances = tuple(f"ocr_image:line-{index + 1}" for index in range(len(lines)))
    try:
        parsed = parse_extracted_text(
            text=text,
            filename="synthetic-golden-corpus.png",
            extraction_method="ocr_image",
            page_count=1,
            line_confidences=confidences,
            line_provenances=provenances,
        )
        actual = [
            (
                observation.code,
                observation.value_numeric,
                observation.unit,
                observation.reference_range,
            )
            for observation in parsed.observations
        ]
    except NoCandidateObservationsError:
        actual = []
    expected = [_expected_tuple(item) for item in case["expected"]]

    # Greedy multiset match on (code, value) for precision/recall; a match is
    # field-exact only when unit and reference range also agree.
    unmatched_actual = list(actual)
    true_positives = 0
    field_exact = 0
    missing: list[str] = []
    for code, value, unit, reference in expected:
        match_index = next(
            (
                index
                for index, candidate in enumerate(unmatched_actual)
                if candidate[0] == code and candidate[1] == value
            ),
            None,
        )
        if match_index is None:
            missing.append(code)
            continue
        candidate = unmatched_actual.pop(match_index)
        true_positives += 1
        if candidate[2] == unit and candidate[3] == reference:
            field_exact += 1
    unexpected = [candidate[0] for candidate in unmatched_actual]
    return {
        "id": case["id"],
        "language": case.get("language"),
        "known_gap": case.get("known_gap"),
        "expected_count": len(expected),
        "actual_count": len(actual),
        "true_positives": true_positives,
        "field_exact": field_exact,
        "exact_case": actual == expected,
        "missing_codes": missing,
        "unexpected_codes": unexpected,
    }


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


def measure(corpus: dict[str, Any]) -> dict[str, Any]:
    cases = validate_corpus(corpus)
    per_case = [measure_case(case) for case in cases]
    expected_total = sum(case["expected_count"] for case in per_case)
    actual_total = sum(case["actual_count"] for case in per_case)
    true_positives = sum(case["true_positives"] for case in per_case)
    field_exact = sum(case["field_exact"] for case in per_case)
    exact_cases = sum(1 for case in per_case if case["exact_case"])
    precision = _rate(true_positives, actual_total)
    recall = _rate(true_positives, expected_total)
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0
    summary = {
        "cases": len(per_case),
        "exact_cases": exact_cases,
        "exact_case_rate": _rate(exact_cases, len(per_case)),
        "expected_candidates": expected_total,
        "actual_candidates": actual_total,
        "true_positives": true_positives,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "field_exact_rate": _rate(field_exact, expected_total),
    }
    return {"summary": summary, "per_case": per_case}


def check_baseline(corpus: dict[str, Any], summary: dict[str, Any]) -> list[str]:
    baseline = corpus.get("baseline")
    if not isinstance(baseline, dict):
        return ["corpus has no recorded baseline object"]
    return [
        f"{key}: baseline={baseline.get(key)!r} measured={summary.get(key)!r}"
        for key in sorted(summary)
        if baseline.get(key) != summary.get(key)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument(
        "--check-baseline",
        action="store_true",
        help="Fail when measured metrics differ from the recorded corpus baseline.",
    )
    arguments = parser.parse_args()
    try:
        corpus = load_corpus(arguments.corpus)
        result = measure(corpus)
    except (CorpusError, OSError, json.JSONDecodeError) as error:
        print(f"OCR golden corpus error: {error}", file=sys.stderr)
        return 2
    if arguments.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        summary = result["summary"]
        print(
            "OCR golden corpus: "
            f"{summary['exact_cases']}/{summary['cases']} exact cases, "
            f"precision={summary['precision']:.4f} recall={summary['recall']:.4f} "
            f"f1={summary['f1']:.4f} field_exact_rate={summary['field_exact_rate']:.4f} "
            f"({summary['true_positives']}/{summary['expected_candidates']} expected candidates)"
        )
        for case in result["per_case"]:
            if not case["exact_case"]:
                print(
                    f"  non-exact {case['id']}: missing={case['missing_codes']} "
                    f"unexpected={case['unexpected_codes']}"
                    + (f" known_gap={case['known_gap']}" if case["known_gap"] else "")
                )
    if arguments.check_baseline:
        differences = check_baseline(corpus, result["summary"])
        if differences:
            print("Baseline mismatch (update the corpus baseline deliberately):", file=sys.stderr)
            for difference in differences:
                print(f"  {difference}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
