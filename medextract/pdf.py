"""PDF loading: per-page text-layer extraction and scanned-page rasterisation.

Each page is classified independently, so a packet that mixes digital pages
and scanned pages (the common real-world case) is handled page by page:

* ``text``    – the page has a usable embedded text layer; we pass the text.
* ``scanned`` – the page is an image (no usable text layer); we render it to a
  PNG at ``render_dpi`` and pass the image to the vision-capable model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pymupdf

PageKind = Literal["text", "scanned"]

# A page with fewer non-whitespace characters than this is treated as scanned.
# (Stray stamps / Bates numbers on an image-only page are typically shorter than this.)
MIN_TEXT_CHARS = 40
# If a page is mostly covered by one large image and has little text, treat as scanned
# even when it exceeds MIN_TEXT_CHARS (e.g. a scanned page with a short OCR header).
LARGE_IMAGE_COVERAGE = 0.6
LARGE_IMAGE_MAX_CHARS = 250


@dataclass
class LoadedPage:
    number: int                      # 1-based physical page number
    kind: PageKind
    text: str = ""
    image_png: bytes | None = None
    image_width: int | None = None
    image_height: int | None = None


@dataclass
class LoadedCase:
    case_id: str
    path: Path
    pages: list[LoadedPage] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def page(self, number: int) -> LoadedPage | None:
        if 1 <= number <= len(self.pages):
            return self.pages[number - 1]
        return None


def _non_ws_len(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _largest_image_coverage(page: "pymupdf.Page") -> float:
    area = abs(page.rect.width * page.rect.height) or 1.0
    largest = 0.0
    try:
        for info in page.get_image_info():
            bbox = info.get("bbox")
            if not bbox:
                continue
            w = max(0.0, bbox[2] - bbox[0])
            h = max(0.0, bbox[3] - bbox[1])
            largest = max(largest, (w * h) / area)
    except Exception:  # pragma: no cover - defensive against malformed PDFs
        return 0.0
    return min(largest, 1.0)


def classify_page(raw_text: str, image_coverage: float) -> PageKind:
    chars = _non_ws_len(raw_text)
    if chars < MIN_TEXT_CHARS:
        return "scanned"
    if image_coverage >= LARGE_IMAGE_COVERAGE and chars < LARGE_IMAGE_MAX_CHARS:
        return "scanned"
    return "text"


def describe_pdf(path: str | Path) -> tuple[int, list[int]]:
    """Cheap page census (no rasterisation): returns ``(page_count, scanned_page_numbers)``."""
    doc = pymupdf.open(str(path))
    try:
        scanned = [
            index
            for index, page in enumerate(doc, start=1)
            if classify_page(page.get_text("text") or "", _largest_image_coverage(page)) == "scanned"
        ]
        return len(doc), scanned
    finally:
        doc.close()


def load_pdf(path: str | Path, render_dpi: int = 150) -> LoadedCase:
    """Load a case PDF into per-page text or rendered images."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")
    doc = pymupdf.open(path)
    pages: list[LoadedPage] = []
    try:
        for index, page in enumerate(doc, start=1):
            raw_text = page.get_text("text") or ""
            coverage = _largest_image_coverage(page)
            kind = classify_page(raw_text, coverage)
            if kind == "text":
                pages.append(LoadedPage(number=index, kind="text", text=raw_text.strip()))
            else:
                pix = page.get_pixmap(dpi=render_dpi, alpha=False)
                pages.append(
                    LoadedPage(
                        number=index,
                        kind="scanned",
                        image_png=pix.tobytes("png"),
                        image_width=pix.width,
                        image_height=pix.height,
                    )
                )
    finally:
        doc.close()
    return LoadedCase(case_id=path.stem, path=path, pages=pages)
