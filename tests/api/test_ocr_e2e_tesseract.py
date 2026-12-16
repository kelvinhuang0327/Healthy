from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Floor, not a target: synthetic panels at fixture size should OCR almost
# perfectly, so anything under this is a real end-to-end regression (tool,
# model, rendering, or parser), not noise. Raise it deliberately as the
# measured CI numbers allow; never lower it to make a red run pass.
MIN_END_TO_END_F1 = 0.75


def _load_e2e_module() -> ModuleType:
    path = ROOT / "scripts" / "measure_ocr_e2e_tesseract.py"
    spec = importlib.util.spec_from_file_location("measure_ocr_e2e_tesseract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


e2e_module = _load_e2e_module()


def test_e2e_panels_are_synthetic_only() -> None:
    assert e2e_module.PANELS
    assert all(panel["provenance"] == "synthetic" for panel in e2e_module.PANELS)
    languages = {panel["language"] for panel in e2e_module.PANELS}
    assert {"eng", "chi_tra+eng"} <= languages


def test_end_to_end_tesseract_measurement(tmp_path: Path) -> None:
    status = e2e_module.tools_status()
    tools_ready = (
        status["tesseract_binary"] and all(status["language_models"].values()) and status["font"]
    )
    if not tools_ready:
        # CI installs tesseract + chi_tra + fonts-noto-cjk and sets
        # HEALTHY_REQUIRE_CI_OCR_FIXTURES, so there a missing tool is a
        # failure, not a skip: the measurement must actually run in CI.
        if os.environ.get("HEALTHY_REQUIRE_CI_OCR_FIXTURES") == "true":
            pytest.fail(f"CI OCR tools required but unavailable: {status}")
        pytest.skip(f"End-to-end OCR tools unavailable locally: {status}")

    result = e2e_module.measure()

    # CI-visible output without a workflow change: JSON report next to the
    # test artifacts and a Markdown table on the run summary page. The
    # end-to-end numbers stay in their own fields, separate from the
    # parser-level baseline reference.
    report_path = Path(
        os.environ.get("HEALTHY_OCR_E2E_REPORT_PATH", tmp_path / "ocr-e2e-report.json")
    )
    report_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with Path(summary_file).open("a", encoding="utf-8") as handle:
            handle.write(e2e_module.markdown_summary(result))
    print(e2e_module.markdown_summary(result))

    assert result["measurement_level"] == "end_to_end_tesseract"
    assert result["provenance"] == "synthetic"
    assert result["parser_level_reference"]["measurement_level"] == (
        "parser_only_simulated_ocr_text"
    )
    summary = result["summary"]
    assert summary["panels"] == len(e2e_module.PANELS)
    assert summary["expected_candidates"] == sum(
        len(panel["expected"]) for panel in e2e_module.PANELS
    )
    assert summary["f1"] >= MIN_END_TO_END_F1, result["panels"]
