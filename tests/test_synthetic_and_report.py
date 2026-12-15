from __future__ import annotations

from pathlib import Path

import pytest

from medextract import synthetic
from medextract.normalize import (
    normalize_dose,
    normalize_frequency,
    normalize_prescriber,
    normalize_start_date,
)
from medextract.pdf import load_pdf
from medextract.report import render_review_html, write_review_html
from medextract.schema import CaseResult, CostBreakdown, MedicationFinding

VALID_STATUS = {"active", "discontinued", "requested", "unknown"}
FIELDS = {"medication", "dose", "frequency", "start_date", "prescriber", "page", "status"}


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    base = tmp_path_factory.mktemp("syn")
    synthetic.generate_all(base / "cases")
    return base


def test_three_cases_generated_with_expected_shape(generated):
    pdfs = sorted((generated / "cases").glob("*.pdf"))
    assert [p.name for p in pdfs] == [
        "case_01_typed_clean.pdf", "case_02_scanned_mixed.pdf", "case_03_messy_typed.pdf",
    ]
    # Gold labels live in the same folder as their PDFs: <case_id>.gold.json
    golds = sorted(p.name for p in (generated / "cases").glob("*.gold.json"))
    assert golds == [
        "case_01_typed_clean.gold.json", "case_02_scanned_mixed.gold.json", "case_03_messy_typed.gold.json",
    ]
    total_gold = 0
    for pdf in pdfs:
        case = load_pdf(pdf)
        gold = synthetic.all_cases()[[c.case_id for c in synthetic.all_cases()].index(pdf.stem)].gold
        assert gold["case_id"] == pdf.stem
        for med in gold["medications"]:
            total_gold += 1
            assert FIELDS <= set(med), f"gold record missing fields: {med}"
            assert 1 <= med["page"] <= case.page_count
            assert med["status"] in VALID_STATUS
            # Gold values are stored in the same canonical form the pipeline produces.
            assert normalize_dose(med["dose"]) == med["dose"]
            assert normalize_frequency(med["frequency"]) == med["frequency"]
            assert normalize_start_date(med["start_date"])[0] == med["start_date"]
            if med["prescriber"] is not None:
                assert normalize_prescriber(med["prescriber"]) == med["prescriber"]
    assert total_gold == 24


def test_case_02_has_scanned_and_typed_pages(generated):
    case = load_pdf(generated / "cases" / "case_02_scanned_mixed.pdf")
    kinds = [p.kind for p in case.pages]
    assert kinds == ["scanned", "scanned", "scanned", "text", "scanned", "text"]


def test_case_03_includes_superseded_marker_and_partial_date(generated):
    case = load_pdf(generated / "cases" / "case_03_messy_typed.pdf")
    assert "SUPERSEDED" in case.pages[1].text
    assert "Not\nNot documented" not in case.pages[3].text
    assert "Not documented" in case.pages[3].text.replace("\n", " ")
    gold = synthetic.build_case_03().gold
    atorva = next(m for m in gold["medications"] if m["medication"] == "Atorvastatin")
    assert atorva["start_date"] is None
    sema = next(m for m in gold["medications"] if m["medication"] == "Semaglutide")
    assert sema["status"] == "discontinued"


def _result():
    return CaseResult(
        case_id="demo_case",
        source_pdf="demo_case.pdf",
        provider="scripted",
        model="claude-opus-5-5",
        prompt_version="v1",
        medications=[
            MedicationFinding(
                medication="Methotrexate", name_as_written="Methotrexate", dose="15 mg", frequency="once weekly",
                start_date="2025-01-10", start_date_precision="day", prescriber="Elena Vasquez", page=2,
                evidence_quote="Methotrexate <script>alert(1)</script>", status="active", citation_status="verified",
            ),
            MedicationFinding(
                medication="Adalimumab", name_as_written="Adalimumab (Humira)", dose="40 mg", frequency="every 2 weeks",
                start_date="2025-04-15", start_date_precision="day", prescriber="Elena Vasquez", page=1,
                evidence_quote="Medication: Adalimumab (Humira) 40 mg", status="requested",
                citation_status="unverifiable_scanned",
            ),
        ],
        warnings=["Citation not verified for X"],
        cost=CostBreakdown(model="claude-opus-5-5", total_usd=0.0812),
    )


def test_review_html_is_escaped_and_contains_findings(tmp_path):
    html = render_review_html(_result())
    assert "Methotrexate" in html and "Adalimumab" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "verified on page text" in html and "scanned page" in html
    assert "0.0812" in html
    out = write_review_html(_result(), tmp_path / "review.html")
    assert out.exists() and out.read_text(encoding="utf-8").startswith("<!doctype html>")
