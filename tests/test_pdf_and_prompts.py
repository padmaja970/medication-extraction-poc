"""Tests for PDF page classification, rendering and prompt construction.

Uses the committed synthetic PDFs in ``cases/`` (regenerate with
``python -m medextract generate-cases``).
"""

from pathlib import Path

import pytest

from medextract.pdf import classify_page, load_pdf
from medextract.prompts import SYSTEM_PROMPT, build_user_content

CASES = Path(__file__).resolve().parent.parent / "cases"


def test_classify_page_rules():
    assert classify_page("", 0.0) == "scanned"
    assert classify_page("short stamp", 1.0) == "scanned"
    assert classify_page("x" * 100, 0.0) == "text"
    # Mostly an image with only a short stray text layer -> scanned
    assert classify_page("page 1 of 4 " * 4, 0.9) == "scanned"
    # Text page with a small logo image -> text
    assert classify_page("x" * 400, 0.1) == "text"


@pytest.mark.skipif(not (CASES / "case_01_typed_clean.pdf").exists(), reason="synthetic cases not generated")
def test_load_typed_case():
    case = load_pdf(CASES / "case_01_typed_clean.pdf")
    assert case.case_id == "case_01_typed_clean"
    assert case.page_count == 5
    assert all(p.kind == "text" for p in case.pages)
    assert "Methotrexate" in case.pages[1].text
    assert "NOT REAL PHI" in case.pages[0].text
    # Sanitised ASCII text: no replacement characters in the text layer.
    assert "�" not in "".join(p.text for p in case.pages)


@pytest.mark.skipif(not (CASES / "case_02_scanned_mixed.pdf").exists(), reason="synthetic cases not generated")
def test_load_mixed_case_detects_scanned_pages_and_renders_images():
    case = load_pdf(CASES / "case_02_scanned_mixed.pdf")
    kinds = {p.number: p.kind for p in case.pages}
    assert kinds == {1: "scanned", 2: "scanned", 3: "scanned", 4: "text", 5: "scanned", 6: "text"}
    for p in case.pages:
        if p.kind == "scanned":
            assert p.image_png and p.image_png.startswith(b"\x89PNG")
            assert p.image_width and p.image_height
        else:
            assert p.image_png is None
            assert p.text


@pytest.mark.skipif(not (CASES / "case_02_scanned_mixed.pdf").exists(), reason="synthetic cases not generated")
def test_build_user_content_interleaves_text_and_images():
    case = load_pdf(CASES / "case_02_scanned_mixed.pdf")
    content = build_user_content(case)
    texts = [c["text"] for c in content if c["type"] == "text"]
    images = [c for c in content if c["type"] == "image"]
    assert len(images) == 4
    assert all(img["source"]["media_type"] == "image/png" and img["source"]["type"] == "base64" for img in images)
    joined = "\n".join(texts)
    for n in range(1, 7):
        assert f"=== PAGE {n} (" in joined
    assert "Scanned image pages: 1, 2, 3, 5" in texts[0]
    # Final block is the extraction instruction.
    assert content[-1]["type"] == "text" and "Extract every medication" in content[-1]["text"]


def test_system_prompt_covers_key_rules():
    low = SYSTEM_PROMPT.lower()
    for needle in ["allergies", "family members", "denies", "superseded", "one record per distinct",
                   "evidence_quote", "page", "null", "iso-8601", "scanned"]:
        assert needle in low, f"system prompt missing rule about {needle!r}"
