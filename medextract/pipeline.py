"""Processing pipeline: PDF -> provider -> normalise -> ground citations -> cost -> outputs."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .cost import compute_cost, load_pricing
from .grounding import check_citation
from .normalize import normalize_finding_fields
from .pdf import load_pdf
from .prompts import PROMPT_VERSION
from .providers.base import ExtractionProvider
from .schema import CaseResult, CostBreakdown, MedicationFinding, PageInfo, TokenUsage

CSV_COLUMNS = [
    "medication", "name_as_written", "dose", "frequency", "start_date", "start_date_precision",
    "prescriber", "page", "status", "citation_status", "evidence_quote",
]


def process_case(case_path: str | Path, provider: ExtractionProvider, render_dpi: int = 150) -> CaseResult:
    """Run one case PDF end-to-end and return the structured, grounded result."""
    case_path = Path(case_path)
    loaded = load_pdf(case_path, render_dpi=render_dpi)
    raw = provider.extract(loaded)

    findings: list[MedicationFinding] = []
    warnings: list[str] = list(raw.warnings)
    for item in raw.medications:
        fields, notes = normalize_finding_fields(
            medication=item.medication,
            name_as_written=item.name_as_written,
            dose=item.dose,
            frequency=item.frequency,
            start_date=item.start_date,
            prescriber=item.prescriber,
        )
        citation_status = check_citation(item.evidence_quote, item.page, loaded)
        if citation_status == "quote_not_found":
            warnings.append(
                f"Citation not verified for {fields['medication']}: evidence quote not found on page {item.page}."
            )
        elif citation_status == "page_out_of_range":
            warnings.append(f"Citation page out of range for {fields['medication']}: page {item.page}.")
        findings.append(
            MedicationFinding(
                **fields,
                page=item.page,
                evidence_quote=item.evidence_quote,
                status=item.status,
                normalisation_notes=notes,
                citation_status=citation_status,
            )
        )

    usage: TokenUsage = raw.usage
    cost: CostBreakdown = compute_cost(raw.model, usage)

    return CaseResult(
        case_id=loaded.case_id,
        source_pdf=case_path.name,
        provider=raw.provider,
        model=raw.model,
        prompt_version=PROMPT_VERSION,
        pages=[
            PageInfo(page=p.number, kind=p.kind, char_count=len(p.text), image_width=p.image_width, image_height=p.image_height)
            for p in loaded.pages
        ],
        medications=findings,
        warnings=warnings,
        usage=usage,
        cost=cost,
    )


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------
def write_case_outputs(result: CaseResult, out_dir: str | Path) -> Path:
    case_dir = Path(out_dir) / result.case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "extraction.json").write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    with (case_dir / "medications.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for med in result.medications:
            row = med.model_dump()
            row["start_date_precision"] = row["start_date_precision"] or ""
            writer.writerow(row)
    return case_dir


def find_case_pdfs(cases_dir: str | Path) -> list[Path]:
    return sorted(Path(cases_dir).glob("*.pdf"))


@dataclass
class RunResult:
    results: list[CaseResult]
    out_dir: Path
    summary_path: Path

    @property
    def total_cost_usd(self) -> float:
        return round(sum(r.cost.total_usd for r in self.results), 6)

    @property
    def avg_cost_per_case_usd(self) -> float:
        return round(self.total_cost_usd / len(self.results), 6) if self.results else 0.0


def summarise(results: list[CaseResult]) -> dict:
    usage = TokenUsage()
    for r in results:
        usage.input_tokens += r.usage.input_tokens
        usage.output_tokens += r.usage.output_tokens
        usage.cache_creation_input_tokens += r.usage.cache_creation_input_tokens
        usage.cache_read_input_tokens += r.usage.cache_read_input_tokens
    total_usd = round(sum(r.cost.total_usd for r in results), 6)
    pricing = load_pricing()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pricing_version": pricing.version,
        "prompt_version": PROMPT_VERSION,
        "cases": [
            {
                "case_id": r.case_id,
                "provider": r.provider,
                "model": r.model,
                "pages": len(r.pages),
                "scanned_pages": [p.page for p in r.pages if p.kind == "scanned"],
                "medications": len(r.medications),
                "warnings": len(r.warnings),
                "usage": r.usage.model_dump(),
                "cost_usd": r.cost.total_usd,
            }
            for r in results
        ],
        "totals": {
            "cases": len(results),
            "pages": sum(len(r.pages) for r in results),
            "medications": sum(len(r.medications) for r in results),
            "usage": usage.model_dump(),
            "total_usd": total_usd,
            "avg_usd_per_case": round(total_usd / len(results), 6) if results else 0.0,
        },
    }


def write_run_summary(out_dir: str | Path) -> Path:
    """Rebuild ``run_summary.json`` from every ``<out_dir>/<case>/extraction.json`` currently on disk."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[CaseResult] = []
    for path in sorted(out_dir.glob("*/extraction.json")):
        try:
            results.append(CaseResult.model_validate_json(path.read_text(encoding="utf-8")))
        except Exception:  # pragma: no cover - skip unreadable/corrupt result files
            continue
    summary_path = out_dir / "run_summary.json"
    summary_path.write_text(json.dumps(summarise(results), indent=2) + "\n", encoding="utf-8")
    return summary_path


def run_directory(
    cases_dir: str | Path,
    out_dir: str | Path,
    provider: ExtractionProvider,
    render_dpi: int = 150,
) -> RunResult:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[CaseResult] = []
    for pdf_path in find_case_pdfs(cases_dir):
        result = process_case(pdf_path, provider, render_dpi=render_dpi)
        write_case_outputs(result, out_dir)
        results.append(result)
    summary = summarise(results)
    summary_path = out_dir / "run_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return RunResult(results=results, out_dir=out_dir, summary_path=summary_path)
