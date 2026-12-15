from __future__ import annotations

import json
from pathlib import Path

import pytest

from medextract import synthetic
from medextract.pipeline import CSV_COLUMNS, process_case, run_directory
from medextract.providers.base import ExtractionProvider
from medextract.providers.heuristic_provider import HeuristicProvider
from medextract.schema import LLMMedication, ProviderExtraction, TokenUsage


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    base = tmp_path_factory.mktemp("generated")
    synthetic.generate_all(base / "cases")
    return base


# ---------------------------------------------------------------------------
# Scripted provider to exercise normalisation / grounding / cost plumbing
# ---------------------------------------------------------------------------
class ScriptedProvider(ExtractionProvider):
    name = "scripted"
    model = "claude-opus-5-5"

    def __init__(self, medications, usage=None, warnings=None):
        self.medications = medications
        self.usage = usage or TokenUsage()
        self.warnings = warnings or []

    def extract(self, case):
        return ProviderExtraction(
            medications=self.medications, usage=self.usage, model=self.model,
            provider=self.name, warnings=self.warnings,
        )


def _med(**kw):
    base = dict(
        medication="Methotrexate", name_as_written="Methotrexate", dose="15 mg", frequency="once weekly",
        start_date="2025-01-10", prescriber="Elena Vasquez", page=2,
        evidence_quote="Methotrexate 15 mg oral once weekly 01/10/2025 Elena Vasquez, MD Active", status="active",
    )
    base.update(kw)
    return LLMMedication(**base)


def test_process_case_normalises_grounds_and_prices(generated):
    provider = ScriptedProvider(
        medications=[
            _med(dose="15 mg P.O.", frequency="qweek", start_date="01/10/2025", prescriber="Dr. Elena Vasquez, MD"),
            _med(medication="Folic acid", name_as_written="Folic acid", dose="1 mg oral", frequency="QD",
                 page=2, evidence_quote="Folic acid 1 mg oral once daily 01/10/2025 Elena Vasquez, MD Active"),
            _med(medication="Ibuprofen", page=3, evidence_quote="This sentence is not on the page at all"),
            _med(medication="Ghost drug", page=99, evidence_quote="nowhere"),
        ],
        usage=TokenUsage(input_tokens=10_000, output_tokens=2_000, cache_creation_input_tokens=0),
        warnings=["provider warning"],
    )
    result = process_case(generated / "cases" / "case_01_typed_clean.pdf", provider)

    assert result.case_id == "case_01_typed_clean"
    assert result.provider == "scripted" and result.model == "claude-opus-5-5"
    assert len(result.pages) == 5 and all(p.kind == "text" for p in result.pages)

    meth, folic, ibu, ghost = result.medications
    assert meth.dose == "15 mg" and meth.frequency == "once weekly"
    assert meth.start_date == "2025-01-10" and meth.start_date_precision == "day"
    assert meth.prescriber == "Elena Vasquez"
    assert meth.citation_status == "verified"
    assert any("dose normalised" in n for n in meth.normalisation_notes)
    assert any("prescriber normalised" in n for n in meth.normalisation_notes)

    assert folic.dose == "1 mg" and folic.frequency == "once daily" and folic.citation_status == "verified"

    assert ibu.citation_status == "quote_not_found"
    assert ghost.citation_status == "page_out_of_range"

    assert result.warnings[0] == "provider warning"
    assert any("Ibuprofen" in w and "not found on page 3" in w for w in result.warnings)
    assert any("Ghost drug" in w and "out of range" in w for w in result.warnings)

    # 10k in * $4/1M + 2k out * $20/1M = 0.04 + 0.04
    assert result.cost.total_usd == pytest.approx(0.08)
    assert result.cost.input_usd == pytest.approx(0.04)
    assert result.cost.output_usd == pytest.approx(0.04)


def test_scanned_page_citation_is_marked_unverifiable(generated):
    provider = ScriptedProvider(medications=[_med(page=2, evidence_quote="Whatever the model read from the image")])
    result = process_case(generated / "cases" / "case_02_scanned_mixed.pdf", provider)
    assert result.medications[0].citation_status == "unverifiable_scanned"
    kinds = {p.page: p.kind for p in result.pages}
    assert kinds[2] == "scanned" and kinds[4] == "text"


def test_heuristic_run_writes_all_outputs(generated):
    out_dir = generated / "out"
    run = run_directory(generated / "cases", out_dir, HeuristicProvider())

    assert [r.case_id for r in run.results] == ["case_01_typed_clean", "case_02_scanned_mixed", "case_03_messy_typed"]
    assert run.total_cost_usd == 0.0 and run.avg_cost_per_case_usd == 0.0

    # case 02 heuristic warning about scanned pages
    c2 = run.results[1]
    assert any("scanned pages [1, 2, 3, 5]" in w for w in c2.warnings)
    assert all(m.page in (4, 6) for m in c2.medications)

    # Every heuristic finding on text pages is grounded; none on scanned.
    for r in run.results:
        for m in r.medications:
            assert m.citation_status == "verified"

    # Files on disk
    summary = json.loads((out_dir / "run_summary.json").read_text(encoding="utf-8"))
    assert summary["totals"]["cases"] == 3
    assert summary["totals"]["pages"] == 17
    assert summary["totals"]["total_usd"] == 0.0
    case1 = json.loads((out_dir / "case_01_typed_clean" / "extraction.json").read_text(encoding="utf-8"))
    assert len(case1["medications"]) == len(run.results[0].medications)
    csv_text = (out_dir / "case_01_typed_clean" / "medications.csv").read_text(encoding="utf-8")
    assert csv_text.splitlines()[0] == ",".join(CSV_COLUMNS)
    assert "Methotrexate" in csv_text
