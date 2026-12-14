from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter


def _digital_pdf(lines: tuple[str, ...]) -> bytes:
    commands = []
    for index, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 18 Tf 60 {730 - index * 28} Td ({escaped}) Tj ET")
    stream = "\n".join(commands).encode("ascii")
    stream_content = stream + b"\n"
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length "
        + str(len(stream_content)).encode("ascii")
        + b" >>\nstream\n"
        + stream_content
        + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    )
    document = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, item in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode("ascii"))
        document.extend(item)
        document.extend(b"\nendobj\n")
    xref_offset = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF"
    ).encode("ascii")
    document.extend(trailer)
    return bytes(document)


def _font_path() -> Path:
    candidates = (
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Install a CJK font such as fonts-noto-cjk for synthetic OCR PDFs")


def _scanned_pdf(lines: tuple[str, ...], font_path: Path) -> bytes:
    image = Image.new("RGB", (1800, 1000), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path), 58)
    for index, line in enumerate(lines):
        draw.text((64, 90 + index * 170), line, fill="black", font=font)
    output = BytesIO()
    image.save(output, format="PDF", resolution=150)
    image.close()
    return output.getvalue()


def _multi_page_pdf(*pages: bytes) -> bytes:
    writer = PdfWriter()
    for page in pages:
        writer.append(BytesIO(page))
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _mixed_page_pdf(
    digital_lines: tuple[str, ...], scanned_lines: tuple[str, ...], font_path: Path
) -> bytes:
    # pypdf 7 only merges into pages that already belong to a writer.
    writer = PdfWriter()
    writer.append(BytesIO(_digital_pdf(digital_lines)))
    scanned_page = PdfReader(BytesIO(_scanned_pdf(scanned_lines, font_path))).pages[0]
    writer.pages[0].merge_page(scanned_page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def generate(output_dir: Path, tessdata_source: Path) -> None:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite non-empty fixture directory: {output_dir}")
    source = tessdata_source.resolve(strict=True)
    for model_name in ("eng.traineddata", "chi_tra.traineddata"):
        if not (source / model_name).is_file():
            raise FileNotFoundError(
                f"Required installed OCR model is missing: {source / model_name}"
            )
    output_dir.mkdir(parents=True, exist_ok=True)
    font_path = _font_path()

    supplement_page_one = _digital_pdf(
        (
            "Source: Synthetic Cross Page Lab",
            "Report Date: 2026-10-01",
            "Glucose: 95 mg/dL (65-99)",
        )
    )
    supplement_page_two = _scanned_pdf(
        ("Synthetic image page heading", "血糖: 92 mg/dL (65-99)"), font_path
    )
    scanned = _scanned_pdf(
        (
            "Source: Synthetic Local OCR Lab",
            "Report Date: 2026-10-01",
            "血糖: 92 mg/dL (65-99)",
            "糖化血紅素: 5.8 %",
        ),
        font_path,
    )
    mixed = _mixed_page_pdf(
        ("Source: Synthetic Mixed Lab", "Report Date: 2026-10-01"),
        ("血糖: 92 mg/dL (65-99)",),
        font_path,
    )
    fallback = _mixed_page_pdf(("Synthetic heading",), ("血糖: 92 mg/dL (65-99)",), font_path)
    wrong_retry = _scanned_pdf(("Source: Synthetic Different Lab", "血糖: 88 mg/dL"), font_path)

    fixtures = {
        "cross-page-supplement.pdf": _multi_page_pdf(supplement_page_one, supplement_page_two),
        "scanned.pdf": scanned,
        "mixed.pdf": mixed,
        "fallback.pdf": fallback,
        "wrong-retry.pdf": wrong_retry,
    }
    for name, content in fixtures.items():
        (output_dir / name).write_bytes(content)

    retry_tessdata = output_dir / "retry-tessdata"
    retry_tessdata.mkdir()
    (retry_tessdata / "eng.traineddata").symlink_to(source / "eng.traineddata")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic PDFs for Healthy browser CI.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--tessdata-source", type=Path, required=True)
    arguments = parser.parse_args()
    generate(arguments.output_dir, arguments.tessdata_source)


if __name__ == "__main__":
    main()
