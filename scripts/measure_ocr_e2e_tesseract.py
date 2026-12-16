"""End-to-end Tesseract OCR measurement over synthetic rendered panels.

This is deliberately separate from the parser-level golden corpus
(scripts/measure_ocr_golden_corpus.py): that measurement feeds simulated OCR
text to the parser, while this one renders invented synthetic panels to
images, runs the real Tesseract binary through the same extraction helper
the report intake uses, and only then parses. The two F1 numbers measure
different things and must never be averaged or substituted for each other;
the JSON output keeps them in separate fields for that reason.

Panels are invented test data only (provenance: synthetic). No real health
report is read, rendered, or printed. OCR output lines are included in the
report because they are OCR of the synthetic panels above, nothing else.

Usage:
    uv run python scripts/measure_ocr_e2e_tesseract.py --format json
    uv run python scripts/measure_ocr_e2e_tesseract.py --output report.json

Exit codes: 0 measured (and --min-f1 met when given), 1 below --min-f1,
2 required tools (tesseract binary, language models, CJK font) unavailable.
In CI the test suite runs this measurement and appends the Markdown summary
to $GITHUB_STEP_SUMMARY when that variable is set, so the numbers are
visible on the run page without any workflow change.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(ROOT / "scripts"))

import measure_ocr_golden_corpus as parser_measure  # noqa: E402
from healthy.domain import report_intakes as reports  # noqa: E402

# Synthetic panels only. Lines mirror the layouts the parser corpus covers;
# expected lists the candidates a perfect OCR + parse would produce.
PANELS: tuple[dict[str, Any], ...] = (
    {
        "id": "eng-panel",
        "language": "eng",
        "provenance": "synthetic",
        "lines": [
            "Source: Synthetic Golden Lab",
            "Glucose: 92 mg/dL (65-99)",
            "Hemoglobin A1c: 5.8 %",
            "Total Cholesterol: 180 mg/dL",
        ],
        "expected": [
            {"code": "GLUCOSE", "value": "92", "unit": "mg/dL", "reference_range": "65-99"},
            {"code": "HEMOGLOBIN_A1C", "value": "5.8", "unit": "%", "reference_range": None},
            {
                "code": "TOTAL_CHOLESTEROL",
                "value": "180",
                "unit": "mg/dL",
                "reference_range": None,
            },
        ],
    },
    {
        "id": "chi-tra-panel",
        "language": "chi_tra+eng",
        "provenance": "synthetic",
        "lines": [
            "血糖: 92 mg/dL (65-99)",
            "糖化血紅素: 5.8 %",
            "總膽固醇: 180 mg/dL",
        ],
        "expected": [
            {"code": "GLUCOSE", "value": "92", "unit": "mg/dL", "reference_range": "65-99"},
            {"code": "HEMOGLOBIN_A1C", "value": "5.8", "unit": "%", "reference_range": None},
            {
                "code": "TOTAL_CHOLESTEROL",
                "value": "180",
                "unit": "mg/dL",
                "reference_range": None,
            },
        ],
    },
    {
        "id": "mixed-panel",
        "language": "chi_tra+eng",
        "provenance": "synthetic",
        "lines": [
            "血糖: 92 mg/dL (65-99)",
            "Hemoglobin A1c: 5.8 %",
            "總膽固醇: 180 mg/dL (<200)",
        ],
        "expected": [
            {"code": "GLUCOSE", "value": "92", "unit": "mg/dL", "reference_range": "65-99"},
            {"code": "HEMOGLOBIN_A1C", "value": "5.8", "unit": "%", "reference_range": None},
            {
                "code": "TOTAL_CHOLESTEROL",
                "value": "180",
                "unit": "mg/dL",
                "reference_range": "<200",
            },
        ],
    },
)

_FONT_CANDIDATES = (
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/System/Library/Fonts/STHeiti Medium.ttc"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)


class ToolsUnavailableError(RuntimeError):
    """Raised when tesseract, its language models, or a CJK font is missing."""


def _font_path() -> Path | None:
    return next((path for path in _FONT_CANDIDATES if path.exists()), None)


def tools_status() -> dict[str, Any]:
    """Report which end-to-end prerequisites are present, without running OCR."""
    tessdata = os.environ.get("HEALTHY_OCR_TESSDATA_DIR")
    models: dict[str, bool] = {}
    for language in ("eng", "chi_tra"):
        if tessdata:
            models[language] = (Path(tessdata) / f"{language}.traineddata").is_file()
        else:
            models[language] = shutil.which("tesseract") is not None
    return {
        "tesseract_binary": shutil.which("tesseract"),
        "tessdata_dir": tessdata,
        "language_models": models,
        "font": str(_font_path()) if _font_path() else None,
    }


def _require_tools() -> Path:
    status = tools_status()
    missing = []
    if not status["tesseract_binary"]:
        missing.append("tesseract binary")
    missing.extend(
        f"{language} traineddata"
        for language, present in status["language_models"].items()
        if not present
    )
    if not status["font"]:
        missing.append("CJK font (fonts-noto-cjk)")
    if missing:
        raise ToolsUnavailableError("End-to-end OCR measurement requires: " + ", ".join(missing))
    return Path(status["font"])


def _render_panel(lines: list[str], font_path: Path) -> Any:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1800, 240 + 160 * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path), 60)
    for index, line in enumerate(lines):
        draw.text((60, 80 + index * 160), line, fill="black", font=font)
    return image


def measure_panel(panel: dict[str, Any], font_path: Path) -> dict[str, Any]:
    image = _render_panel(panel["lines"], font_path)
    try:
        text, confidences = reports._extract_pil_image_text(image, language=panel["language"])
    finally:
        image.close()
    ocr_lines = text.splitlines() if text else []
    # Reuse the parser-corpus scorer so candidate matching means the same
    # thing in both measurements; only the input (real OCR vs simulated
    # text) and therefore the interpretation of the numbers differ.
    scored = parser_measure.measure_case(
        {
            "id": panel["id"],
            "language": "chi_tra" if "chi_tra" in panel["language"] else "eng",
            "lines": [
                {
                    "text": line,
                    "confidence": (
                        None
                        if index >= len(confidences) or confidences[index] is None
                        else str(confidences[index])
                    ),
                }
                for index, line in enumerate(ocr_lines)
            ]
            or [{"text": "(no OCR text)", "confidence": None}],
            "expected": panel["expected"],
        }
    )
    known = [value for value in confidences if value is not None]
    mean_confidence = round(float(sum(known, Decimal("0")) / len(known)), 4) if known else None
    return {
        **scored,
        "ocr_language": panel["language"],
        "provenance": panel["provenance"],
        "rendered_lines": panel["lines"],
        "ocr_lines": ocr_lines,
        "mean_line_confidence": mean_confidence,
    }


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


def measure() -> dict[str, Any]:
    font_path = _require_tools()
    panels = [measure_panel(panel, font_path) for panel in PANELS]
    expected_total = sum(panel["expected_count"] for panel in panels)
    actual_total = sum(panel["actual_count"] for panel in panels)
    true_positives = sum(panel["true_positives"] for panel in panels)
    field_exact = sum(panel["field_exact"] for panel in panels)
    exact_panels = sum(1 for panel in panels if panel["exact_case"])
    precision = _rate(true_positives, actual_total)
    recall = _rate(true_positives, expected_total)
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0
    corpus = parser_measure.load_corpus()
    return {
        "measurement_level": "end_to_end_tesseract",
        "provenance": "synthetic",
        "note": (
            "Rendered synthetic panels -> real Tesseract -> parser. "
            "Not comparable to, and never averaged with, the parser-level "
            "golden-corpus F1 recorded separately below."
        ),
        "summary": {
            "panels": len(panels),
            "exact_panels": exact_panels,
            "expected_candidates": expected_total,
            "actual_candidates": actual_total,
            "true_positives": true_positives,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "field_exact_rate": _rate(field_exact, expected_total),
        },
        "panels": panels,
        "parser_level_reference": {
            "measurement_level": "parser_only_simulated_ocr_text",
            "baseline": corpus.get("baseline"),
        },
    }


def markdown_summary(result: dict[str, Any]) -> str:
    summary = result["summary"]
    lines = [
        "## OCR end-to-end Tesseract measurement (synthetic panels)",
        "",
        "Rendered image -> real Tesseract -> parser. Separate from the "
        "parser-level golden-corpus F1; do not average the two.",
        "",
        "| Panel | OCR language | Expected | Actual | TP | Exact | Mean line confidence |",
        "|---|---|---:|---:|---:|---|---:|",
    ]
    for panel in result["panels"]:
        confidence = panel["mean_line_confidence"]
        lines.append(
            f"| {panel['id']} | {panel['ocr_language']} | {panel['expected_count']} "
            f"| {panel['actual_count']} | {panel['true_positives']} "
            f"| {'yes' if panel['exact_case'] else 'no'} "
            f"| {confidence if confidence is not None else 'n/a'} |"
        )
    baseline = result["parser_level_reference"]["baseline"] or {}
    lines.extend(
        [
            "",
            f"**End-to-end:** precision={summary['precision']:.4f} "
            f"recall={summary['recall']:.4f} f1={summary['f1']:.4f} "
            f"field_exact_rate={summary['field_exact_rate']:.4f} "
            f"({summary['true_positives']}/{summary['expected_candidates']} "
            "expected candidates, "
            f"{summary['exact_panels']}/{summary['panels']} exact panels)",
            "",
            f"**Parser-level reference (simulated OCR text, separate):** "
            f"f1={baseline.get('f1')} over {baseline.get('cases')} cases / "
            f"{baseline.get('expected_candidates')} expected candidates "
            f"(measured {baseline.get('measured_on')})",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--output", type=Path, help="Also write the JSON report here.")
    parser.add_argument(
        "--min-f1",
        type=float,
        default=None,
        help="Fail (exit 1) when end-to-end F1 is below this value.",
    )
    arguments = parser.parse_args()
    try:
        result = measure()
    except ToolsUnavailableError as error:
        print(f"OCR end-to-end measurement unavailable: {error}", file=sys.stderr)
        return 2
    if arguments.output:
        arguments.output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with Path(summary_file).open("a", encoding="utf-8") as handle:
            handle.write(markdown_summary(result))
    if arguments.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        summary = result["summary"]
        print(
            "OCR end-to-end Tesseract (synthetic panels): "
            f"{summary['exact_panels']}/{summary['panels']} exact panels, "
            f"precision={summary['precision']:.4f} recall={summary['recall']:.4f} "
            f"f1={summary['f1']:.4f} field_exact_rate={summary['field_exact_rate']:.4f} "
            f"({summary['true_positives']}/{summary['expected_candidates']} "
            "expected candidates)"
        )
        for panel in result["panels"]:
            if not panel["exact_case"]:
                print(
                    f"  non-exact {panel['id']}: missing={panel['missing_codes']} "
                    f"unexpected={panel['unexpected_codes']} ocr_lines={panel['ocr_lines']}"
                )
    if arguments.min_f1 is not None and result["summary"]["f1"] < arguments.min_f1:
        print(
            f"End-to-end F1 {result['summary']['f1']:.4f} below --min-f1 {arguments.min_f1:.4f}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
