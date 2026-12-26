"""Stable codes for the messages a failed report intake keeps.

Only the message is stored, so the code is read back from it. Intakes that failed
before codes existed get one too. A message without a code is shown as it is.
"""

from __future__ import annotations

import re

_NO_PARTIAL = r" No partial candidates were saved; enter results manually\."
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (code, re.compile(pattern))
    for code, pattern in (
        ("ocr_unavailable", r"Local Tesseract OCR is unavailable\."),
        ("ocr_language_missing", r"Scanned PDF OCR requires local eng and chi_tra .*"),
        ("ocr_pdf_tool_missing", r"Scanned PDF OCR requires the optional local pypdfium2 .*"),
        ("ocr_failed", r"OCR failed or exceeded the 8 second page limit\. .*"),
        ("image_ocr_unavailable", r"Image OCR is unavailable on this server\."),
        ("image_too_large", r"The image exceeds the 8 million pixel limit\."),
        ("image_unreadable", r"The image could not be read safely\."),
        ("image_without_text", r"No readable text was found in the image\."),
        ("pdf_encrypted", r"Encrypted PDF reports are not supported\."),
        ("pdf_unreadable", r"The PDF could not be read safely\."),
        ("pdf_processing_failed", r"The PDF could not be processed safely\."),
        ("pdf_timeout", r"PDF processing exceeded the 30 second limit\. .*"),
        ("pdf_page_count", r"PDF reports must contain between 1 and 10 pages\."),
        ("pdf_file_too_large", r"The PDF exceeds the 10 MB upload limit\."),
        ("pdf_too_much_text", r"The PDF contains too much extracted text\."),
        ("pdf_page_size_invalid", r"The PDF page dimensions are invalid\."),
        (
            "pdf_page_too_large",
            r"PDF page (?P<page>\d+) exceeds the 8 million pixel render limit\."
            r"|The rendered PDF page is too large\.",
        ),
        ("pdf_total_too_large", r"The PDF exceeds the 40 million pixel total OCR limit\."),
        ("pdf_image_resources_invalid", r"Invalid PDF image resources\."),
        ("pdf_image_resources_too_many", r"PDF image resources exceed .*"),
        (
            "pdf_form_cyclic",
            rf"Cyclic PDF Form resources cannot be inspected safely\.{_NO_PARTIAL}",
        ),
        ("pdf_form_too_deep", rf"PDF Form nesting exceeds .*{_NO_PARTIAL}"),
        (
            "pdf_image_not_separable",
            r"PDF page (?P<page>\d+) image region cannot be separated safely from digital text\."
            rf"{_NO_PARTIAL}",
        ),
        (
            "pdf_page_not_reliable",
            r"(?:PDF OCR fallback|Scanned PDF) page (?P<page>\d+) could not be parsed reliably\."
            rf"{_NO_PARTIAL}",
        ),
        ("too_many_candidates", r"The report exceeds the 100 candidate limit\. .*"),
        ("no_candidates", r"No candidate observations were found in the report\."),
    )
)

CODES: tuple[str, ...] = tuple(code for code, _ in _PATTERNS)


def describe(message: str | None) -> tuple[str | None, int | None]:
    """Return the code of a stored message and the PDF page it is about, if any."""
    for code, pattern in _PATTERNS:
        match = pattern.fullmatch(message or "")
        if match is not None:
            page = match.groupdict().get("page")
            return code, None if page is None else int(page)
    return None, None
