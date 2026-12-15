"""Generate the synthetic evaluation packets (3 case PDFs) and their gold labels.

The client's real work-sample PDFs are only sent to shortlisted candidates, so
the POC ships with three self-made synthetic packets that exercise the shapes
those PDFs are likely to include:

1. ``case_01_typed_clean``  – 5 typed pages; clean tables + narrative notes; allergies,
   family-history and denial distractors.
2. ``case_02_scanned_mixed`` – 6 pages: 4 scanned image pages (skew, noise, fax stamp)
   and 2 typed pages in the same PDF; pharmacy/fax history; month-precision start date.
3. ``case_03_messy_typed``  – 6 typed pages; two-column note, superseded historical
   medication list, "Not documented" start date, OTC medication, route/form noise.

All names, IDs, phone numbers and clinical details are invented. Every page is
stamped "SYNTHETIC — NOT REAL PHI". No real patient data is used anywhere.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PAGE_W, PAGE_H = letter
MARGIN_X = 0.75 * inch
MARGIN_TOP = 0.95 * inch
MARGIN_BOTTOM = 0.8 * inch

HEADER_BLUE = colors.HexColor("#1F3A5F")
LIGHT_GRAY = colors.HexColor("#EEF1F5")
MID_GRAY = colors.HexColor("#9AA5B1")
RED = colors.HexColor("#B42318")

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14.5, spaceAfter=6)
BODY_SMALL = ParagraphStyle("body_small", fontName="Helvetica", fontSize=8.5, leading=12, spaceAfter=4)
TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=14.5, leading=18, textColor=HEADER_BLUE, spaceAfter=4)
SUBTITLE = ParagraphStyle("subtitle", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=HEADER_BLUE, spaceBefore=6, spaceAfter=4)
NOTICE = ParagraphStyle("notice", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=RED, spaceAfter=6, alignment=1)
CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=8.8, leading=11.2)
CELL_HEAD = ParagraphStyle("cell_head", fontName="Helvetica-Bold", fontSize=8.8, leading=11.2, textColor=colors.white)
CELL_BOLD = ParagraphStyle("cell_bold", fontName="Helvetica-Bold", fontSize=8.8, leading=11.2)


_ASCII_MAP = {
    "—": "-", "–": "-", "−": "-", "·": "|", "•": "*",
    "‘": "'", "’": "'", "“": '"', "”": '"', " ": " ", "…": "...",
}


def ascii_sanitize(text: str) -> str:
    """Keep PDF text plain ASCII so every extractor reads the same clean characters.

    The built-in PDF fonts give non-ASCII punctuation (em dash, middle dot) a
    replacement glyph in extracted text; '-' and '|' stay readable everywhere.
    """
    for src, dst in _ASCII_MAP.items():
        text = text.replace(src, dst)
    return text.encode("ascii", "replace").decode("ascii")


def esc(text: str) -> str:
    text = ascii_sanitize(text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def p(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(ascii_sanitize(text), style)


def h2(text: str) -> Paragraph:
    return Paragraph(esc(text), SUBTITLE)


def kv_table(rows: list[tuple[str, str]], label_ratio: float = 0.28, value_ratio: float = 0.72) -> Table:
    """Two-column label/value block with the two pairs laid out as 4 columns."""
    data = [
        [
            Paragraph(f"<b>{esc(a)}</b>", CELL), Paragraph(esc(b), CELL),
            Paragraph(f"<b>{esc(c)}</b>", CELL), Paragraph(esc(d), CELL),
        ]
        for a, b, c, d in rows
    ]
    return make_table(
        data,
        col_widths=[1.3 * inch, 2.2 * inch, 1.3 * inch, 2.2 * inch],
        header=False,
        zebra=False,
        box=False,
    )


def make_table(
    rows: list[list[Any]],
    col_widths: list[float],
    header: bool = True,
    zebra: bool = True,
    box: bool = True,
    header_bg: Any = HEADER_BLUE,
) -> Table:
    data: list[list[Any]] = []
    for r, row in enumerate(rows):
        out_row = []
        for cell in row:
            if isinstance(cell, Paragraph):
                out_row.append(cell)
            elif r == 0 and header:
                out_row.append(Paragraph(esc(cell), CELL_HEAD))
            else:
                out_row.append(Paragraph(esc(cell), CELL))
        data.append(out_row)
    tbl = Table(data, colWidths=col_widths, repeatRows=1 if header else 0)
    style: list[tuple] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]
    if box:
        style.append(("BOX", (0, 0), (-1, -1), 0.6, MID_GRAY))
        style.append(("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C7CDD4")))
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), header_bg))
    if zebra:
        start = 1 if header else 0
        for r in range(start, len(data)):
            if (r - start) % 2 == 1:
                style.append(("BACKGROUND", (0, r), (-1, r), LIGHT_GRAY))
    tbl.setStyle(TableStyle(style))
    return tbl


# ---------------------------------------------------------------------------
# Page specs + rendering
# ---------------------------------------------------------------------------
@dataclass
class PageSpec:
    flowables: list[Any]
    scanned: bool = False
    rotate: float = 0.7


@dataclass
class CaseSpec:
    case_id: str
    title: str
    pages: list[PageSpec] = field(default_factory=list)
    gold: dict[str, Any] = field(default_factory=dict)


def _decorate(case_id: str, page_no: int, total_pages: int):
    def _draw(canvas, doc):  # noqa: ANN001
        canvas.saveState()
        # Header band
        canvas.setFillColor(HEADER_BLUE)
        canvas.rect(0, PAGE_H - 0.62 * inch, PAGE_W, 0.62 * inch, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 8.5)
        canvas.drawString(MARGIN_X, PAGE_H - 0.38 * inch, "SYNTHETIC CASE  |  NOT REAL PHI  |  GENERATED FOR EVALUATION ONLY")
        canvas.setFont("Helvetica", 8.5)
        canvas.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 0.38 * inch, f"Case {case_id}  |  Page {page_no} of {total_pages}")
        # Footer
        canvas.setStrokeColor(MID_GRAY)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN_X, 0.62 * inch, PAGE_W - MARGIN_X, 0.62 * inch)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(MARGIN_X, 0.45 * inch, "Fictional patient and provider details. No real protected health information.")
        canvas.drawRightString(PAGE_W - MARGIN_X, 0.45 * inch, f"Page {page_no} of {total_pages}")
        canvas.restoreState()

    return _draw


def _render_text_page(flowables: list[Any], case_id: str, page_no: int, total_pages: int) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=MARGIN_TOP, bottomMargin=MARGIN_BOTTOM,
        title=f"{case_id} page {page_no}", author="medextract synthetic generator",
    )
    doc.build(list(flowables), onFirstPage=_decorate(case_id, page_no, total_pages),
              onLaterPages=_decorate(case_id, page_no, total_pages))
    return buf.getvalue()


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _scan_look(png_bytes: bytes, seed: int, rotate_deg: float) -> bytes:
    """Turn a crisp rendered page into something that looks like a faxed/photocopied scan."""
    import numpy as np

    rng = np.random.default_rng(seed)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    rotated = img.rotate(rotate_deg, resample=Image.BICUBIC, expand=False, fillcolor=(246, 245, 241))

    arr = np.asarray(rotated).astype(np.float32)
    # Slight contrast reduction + uniform lightening + sensor noise.
    arr = (arr - 128.0) * 0.90 + 128.0 + 14.0
    arr += rng.normal(0.0, 5.0, arr.shape).astype(np.float32)
    # Subtle vertical shading (darker towards the edges) like a flatbed scan.
    h, w, _ = arr.shape
    shade = 1.0 - 0.05 * np.abs(np.linspace(-1.0, 1.0, w))[None, :, None]
    arr *= shade
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    out = Image.fromarray(arr)

    # Fax / received stamp just below the header band, top-right.
    draw = ImageDraw.Draw(out)
    stamp_font = _font(17)
    stamp_text = "RECEIVED BY FAX"
    tw = draw.textlength(stamp_text, font=stamp_font)
    x1 = w - int(tw) - 78
    y1 = 100
    draw.rectangle([x1 - 10, y1 - 5, x1 + tw + 12, y1 + 23], outline=(95, 95, 95), width=2)
    draw.text((x1, y1), stamp_text, fill=(100, 100, 100), font=stamp_font)

    buffer = io.BytesIO()
    out.save(buffer, format="JPEG", quality=86, optimize=True)
    return buffer.getvalue()


def render_case(case: CaseSpec, out_pdf: Path) -> None:
    """Render a CaseSpec into a PDF, mixing typed pages and scanned image pages."""
    import pymupdf

    total = len(case.pages)
    out = pymupdf.open()
    for idx, spec in enumerate(case.pages, start=1):
        pdf_bytes = _render_text_page(spec.flowables, case.case_id, idx, total)
        src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            if len(src) != 1:
                raise RuntimeError(
                    f"{case.case_id} page {idx} overflowed onto {len(src)} pages; shorten its content."
                )
            if spec.scanned:
                pix = src[0].get_pixmap(dpi=150, alpha=False)
                png = _scan_look(pix.tobytes("png"), seed=1000 + idx, rotate_deg=spec.rotate)
                page = out.new_page(width=PAGE_W, height=PAGE_H)
                page.insert_image(page.rect, stream=png)
            else:
                out.insert_pdf(src)
        finally:
            src.close()
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_pdf, garbage=3, deflate=True)
    out.close()


# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------
def _pa_request_form(
    *,
    patient: str, dob: str, member_id: str, provider: str, org: str,
    diagnosis: str, medication_line: str, planned_start: str, duration: str,
    signer: str, signed_date: str,
) -> list[Any]:
    return [
        p("PRIOR AUTHORIZATION REQUEST — MEDICATION", TITLE),
        p("Sample Health Plan · Utilization Management · Form PA-100", BODY_SMALL),
        Spacer(1, 6),
        kv_table([
            ("Patient", esc(patient), "DOB", esc(dob)),
            ("Member ID", esc(member_id), "Plan", "Sample Health PPO"),
            ("Requesting provider", esc(provider), "Organization", esc(org)),
            ("Diagnosis", esc(diagnosis), "Request date", esc(signed_date)),
        ]),
        Spacer(1, 12),
        h2("Medication requested"),
        p(f"Medication: <b>{esc(medication_line)}</b>"),
        p(f"Planned start date: <b>{esc(planned_start)}</b>"),
        p(f"Duration requested: {esc(duration)}"),
        p(f"Prescriber: {esc(provider)}"),
        Spacer(1, 16),
        p(f"Prescriber signature: {esc(signer)} &nbsp;&nbsp;&nbsp;&nbsp; Date: {esc(signed_date)}"),
    ]


def _med_list_page(title: str, banner: str, rows: list[list[str]], footer_lines: list[str], col_widths: list[float] | None = None) -> list[Any]:
    header = ["Medication", "Dose & Route", "Frequency", "Start Date", "Prescriber", "Status"]
    widths = col_widths or [1.25 * inch, 1.25 * inch, 1.35 * inch, 0.95 * inch, 1.35 * inch, 0.85 * inch]
    flow: list[Any] = [
        p(title, TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        make_table([header] + rows, col_widths=widths),
        Spacer(1, 10),
    ]
    for line in footer_lines:
        flow.append(p(line, BODY_SMALL))
    return flow


PATIENT_BANNER = "Patient: {name}  ·  DOB: {dob}  ·  Member ID: {mid}"


# ---------------------------------------------------------------------------
# Case 1 — typed, clean
# ---------------------------------------------------------------------------
def build_case_01() -> CaseSpec:
    cid = "case_01_typed_clean"
    name, dob, mid = "Jordan A. Sample", "03/12/1978", "SYN-4471-0001"
    banner = PATIENT_BANNER.format(name=name, dob=dob, mid=mid)
    pages: list[PageSpec] = []

    pages.append(PageSpec(_pa_request_form(
        patient=name, dob=dob, member_id=mid, provider="Elena Vasquez, MD",
        org="Pacific Coast Rheumatology", diagnosis="Rheumatoid arthritis, seropositive (M05.79)",
        medication_line="Adalimumab (Humira) 40 mg subcutaneously every 2 weeks",
        planned_start="04/15/2025", duration="12 months",
        signer="Elena Vasquez, MD", signed_date="03/28/2025",
    )))

    pages.append(PageSpec(_med_list_page(
        "CURRENT MEDICATION LIST — MEDICATION RECONCILIATION (03/28/2025)",
        banner + "  ·  Reconciled by: Elena Vasquez, MD",
        [
            ["Methotrexate", "15 mg oral", "once weekly", "01/10/2025", "Elena Vasquez, MD", "Active"],
            ["Folic acid", "1 mg oral", "once daily", "01/10/2025", "Elena Vasquez, MD", "Active"],
            ["Prednisone", "10 mg oral", "once daily", "02/03/2025", "Elena Vasquez, MD", "Active"],
            ["Ibuprofen", "600 mg oral", "every 8 hours as needed", "01/10/2025", "Elena Vasquez, MD", "Active"],
            ["Lisinopril", "10 mg oral", "once daily", "06/12/2023", "Marcus Okafor, MD", "Active"],
            ["Atorvastatin", "20 mg oral", "at bedtime", "09/05/2022", "Marcus Okafor, MD", "Active"],
        ],
        [
            "Allergies: Sulfamethoxazole-trimethoprim (hives); penicillin (rash).",
            "Supplements: None reported.",
        ],
    )))

    pages.append(PageSpec([
        p("RHEUMATOLOGY PROGRESS NOTE", TITLE),
        p("Date of service: 03/28/2025  ·  " + banner, BODY_SMALL),
        p("Provider: Elena Vasquez, MD — Pacific Coast Rheumatology", BODY_SMALL),
        Spacer(1, 6),
        h2("Subjective"),
        p("47-year-old patient with seropositive rheumatoid arthritis presents for follow-up. Patient continues "
          "methotrexate 15 mg weekly with folic acid 1 mg daily. Prednisone 10 mg daily, tapering by 1 mg every "
          "2 weeks. Ibuprofen 600 mg every 8 hours as needed for joint pain."),
        p("Patient denies taking herbal supplements or opioids. Family history: mother takes methotrexate for "
          "rheumatoid arthritis."),
        h2("Assessment"),
        p("Persistent synovitis despite an adequate methotrexate trial. Adalimumab requested for step therapy."),
        h2("Plan"),
        p("Continue current medications. Start adalimumab 40 mg subcutaneously every 2 weeks pending prior "
          "authorization; planned start date 04/15/2025."),
        Spacer(1, 10),
        p("Electronically signed: Elena Vasquez, MD — 03/28/2025", BODY_SMALL),
    ]))

    pages.append(PageSpec([
        p("PRIOR THERAPY HISTORY — MEDICATION TRIALS", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        make_table(
            [
                ["Medication", "Dose & Route", "Frequency", "Start Date", "Prescriber", "Outcome / Status"],
                ["Hydroxychloroquine", "400 mg oral", "once daily", "08/14/2023", "Elena Vasquez, MD",
                 "Discontinued 12/02/2024 — inadequate response"],
            ],
            col_widths=[1.25 * inch, 1.0 * inch, 0.95 * inch, 0.9 * inch, 1.3 * inch, 1.6 * inch],
        ),
        Spacer(1, 12),
        p("Prior NSAID trial: Naproxen 500 mg twice daily — start date not documented; discontinued in 2023 due "
          "to GI intolerance. Prescriber: Marcus Okafor, MD."),
        p("No other disease-modifying therapy trials documented."),
    ]))

    pages.append(PageSpec([
        p("PRESCRIBER ATTESTATION", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 8),
        p("I certify that the information in this prior authorization request is accurate and that the requested "
          "medication is medically necessary for the patient named above."),
        Spacer(1, 8),
        p("Requested medication: adalimumab 40 mg subcutaneously every 2 weeks"),
        p("Prescriber: Elena Vasquez, MD"),
        Spacer(1, 18),
        p("Signature: Elena Vasquez, MD &nbsp;&nbsp;&nbsp;&nbsp; Date: 03/28/2025"),
    ]))

    gold = {
        "case_id": cid,
        "pdf": f"{cid}.pdf",
        "description": "Typed, clean 5-page packet: PA request form, current medication list, progress note, prior therapy history, attestation.",
        "patient": "Jordan A. Sample (synthetic)",
        "medications": [
            {"medication": "Adalimumab", "aliases": ["Humira"], "dose": "40 mg", "frequency": "every 2 weeks",
             "start_date": "2025-04-15", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 1, "status": "requested"},
            {"medication": "Methotrexate", "aliases": [], "dose": "15 mg", "frequency": "once weekly",
             "start_date": "2025-01-10", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 2, "status": "active"},
            {"medication": "Folic acid", "aliases": ["folic acid"], "dose": "1 mg", "frequency": "once daily",
             "start_date": "2025-01-10", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 2, "status": "active"},
            {"medication": "Prednisone", "aliases": [], "dose": "10 mg", "frequency": "once daily",
             "start_date": "2025-02-03", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 2, "status": "active"},
            {"medication": "Ibuprofen", "aliases": [], "dose": "600 mg", "frequency": "every 8 hours as needed",
             "start_date": "2025-01-10", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 2, "status": "active"},
            {"medication": "Lisinopril", "aliases": [], "dose": "10 mg", "frequency": "once daily",
             "start_date": "2023-06-12", "start_date_precision": "day", "prescriber": "Marcus Okafor", "page": 2, "status": "active"},
            {"medication": "Atorvastatin", "aliases": [], "dose": "20 mg", "frequency": "at bedtime",
             "start_date": "2022-09-05", "start_date_precision": "day", "prescriber": "Marcus Okafor", "page": 2, "status": "active"},
            {"medication": "Hydroxychloroquine", "aliases": [], "dose": "400 mg", "frequency": "once daily",
             "start_date": "2023-08-14", "start_date_precision": "day", "prescriber": "Elena Vasquez", "page": 4, "status": "discontinued"},
            {"medication": "Naproxen", "aliases": [], "dose": "500 mg", "frequency": "twice daily",
             "start_date": None, "start_date_precision": None, "prescriber": "Marcus Okafor", "page": 4, "status": "discontinued"},
        ],
        "excluded": [
            {"name": "Sulfamethoxazole-trimethoprim", "aliases": ["sulfamethoxazole", "trimethoprim", "bactrim"], "reason": "allergy", "page": 2},
            {"name": "Penicillin", "aliases": [], "reason": "allergy", "page": 2},
            {"name": "Opioids", "aliases": ["opioid"], "reason": "denied by patient", "page": 3},
            {"name": "Herbal supplements", "aliases": ["herbal supplement"], "reason": "denied by patient / supplement", "page": 3},
        ],
    }
    return CaseSpec(cid, "Typed clean case", pages, gold)


# ---------------------------------------------------------------------------
# Case 2 — scanned + mixed
# ---------------------------------------------------------------------------
def build_case_02() -> CaseSpec:
    cid = "case_02_scanned_mixed"
    name, dob, mid = "Taylor R. Example", "07/22/1985", "SYN-4471-0002"
    banner = PATIENT_BANNER.format(name=name, dob=dob, mid=mid)
    pages: list[PageSpec] = []

    # Page 1 (scanned): PA request form
    pages.append(PageSpec(_pa_request_form(
        patient=name, dob=dob, member_id=mid, provider="Priya Raman, MD",
        org="Summit Neurology Associates", diagnosis="Chronic migraine without aura (G43.709)",
        medication_line="Erenumab (Aimovig) 140 mg subcutaneously once monthly",
        planned_start="05/01/2025", duration="6 months",
        signer="Priya Raman, MD", signed_date="03/29/2025",
    ), scanned=True, rotate=0.9))

    # Page 2 (scanned): current medication list
    pages.append(PageSpec(_med_list_page(
        "CURRENT MEDICATION LIST (03/29/2025)",
        banner + "  ·  Reconciled by: Priya Raman, MD",
        [
            ["Topiramate", "50 mg oral", "twice daily", "02/10/2025", "Priya Raman, MD", "Active"],
            ["Amitriptyline", "25 mg oral", "at bedtime", "03/02/2025", "Priya Raman, MD", "Active"],
            ["Sumatriptan", "50 mg oral", "as needed", "09/15/2021", "Priya Raman, MD", "Active"],
            ["Ondansetron", "4 mg oral", "every 8 hours as needed", "02/10/2025", "Priya Raman, MD", "Active"],
            ["Propranolol", "40 mg oral", "twice daily", "11/18/2024", "Daniel Cho, MD", "Discontinued 01/20/2025"],
        ],
        [
            "Allergies: Codeine (nausea).",
            "Supplements: None.",
        ],
    ), scanned=True, rotate=-0.6))

    # Page 3 (scanned): neurology office note
    pages.append(PageSpec([
        p("NEUROLOGY OFFICE NOTE — 03/29/2025", TITLE),
        p(banner + "  ·  Provider: Priya Raman, MD — Summit Neurology Associates", BODY_SMALL),
        Spacer(1, 6),
        h2("Subjective"),
        p("Ms. Example returns for follow-up of chronic migraine. She continues topiramate 50 mg twice daily and "
          "amitriptyline 25 mg at bedtime. Sumatriptan 50 mg as needed provides partial relief. Ondansetron 4 mg "
          "every 8 hours as needed for nausea."),
        h2("Medication history"),
        p("Propranolol 40 mg twice daily was discontinued on 01/20/2025 due to fatigue and has not been restarted."),
        p("She denies taking daily pain medications. Her sister takes sumatriptan for migraine."),
        h2("Plan"),
        p("Requesting erenumab 140 mg subcutaneously once monthly; planned start 05/01/2025 pending approval."),
        Spacer(1, 10),
        p("Electronically signed: Priya Raman, MD — 03/29/2025", BODY_SMALL),
    ], scanned=True, rotate=0.5))

    # Page 4 (typed): headache diary summary
    pages.append(PageSpec([
        p("HEADACHE DIARY SUMMARY — PATIENT-REPORTED MEDICATION USE", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        make_table(
            [
                ["Date", "Medication taken", "Dose", "Response"],
                ["03/01/2025", "Sumatriptan", "50 mg", "partial relief"],
                ["03/08/2025", "Sumatriptan", "50 mg", "partial relief"],
                ["03/15/2025", "Ondansetron", "4 mg", "nausea relief"],
                ["03/22/2025", "Sumatriptan", "50 mg", "partial relief"],
            ],
            col_widths=[1.1 * inch, 2.0 * inch, 1.0 * inch, 2.9 * inch],
        ),
        Spacer(1, 10),
        p("Diary entries confirm as-needed use of sumatriptan and ondansetron. No new medications were started during "
          "the diary period."),
    ]))

    # Page 5 (scanned): pharmacy fax cover / fill history
    pages.append(PageSpec([
        p("PHARMACY FAX COVER — FILL HISTORY (Sample Rx #4021)", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        make_table(
            [
                ["Medication", "Strength", "First Fill", "Prescriber", "Last Filled"],
                ["Sumatriptan", "50 mg", "09/15/2021", "Priya Raman, MD", "03/18/2025"],
                ["Topiramate", "50 mg", "02/10/2025", "Priya Raman, MD", "03/18/2025"],
                ["Amitriptyline", "25 mg", "03/02/2025", "Priya Raman, MD", "03/18/2025"],
                ["Ondansetron", "4 mg", "02/10/2025", "Priya Raman, MD", "03/18/2025"],
                ["Propranolol", "40 mg", "11/18/2024", "Daniel Cho, MD", "12/15/2024 (discontinued)"],
            ],
            col_widths=[1.2 * inch, 0.85 * inch, 1.0 * inch, 1.45 * inch, 2.5 * inch],
        ),
        Spacer(1, 10),
        p("First Fill = date of first dispensed prescription at Sample Rx. Total fax pages: 6.", BODY_SMALL),
        p("Questions? Call 555-0142 or fax 555-0188.", BODY_SMALL),
    ], scanned=True, rotate=-0.8))

    # Page 6 (typed): prior treatment history
    pages.append(PageSpec([
        p("PRIOR TREATMENT HISTORY", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 8),
        h2("Prior medication trials"),
        p("Propranolol 40 mg twice daily — trial from 11/18/2024 to 01/20/2025; discontinued due to fatigue. "
          "Prescriber: Daniel Cho, MD."),
        p("Nortriptyline 10 mg at bedtime — started 07/2023, discontinued 08/2023 (intolerable dry mouth). "
          "Prescriber: Priya Raman, MD."),
        h2("Other history"),
        p("Allergies: codeine (nausea)."),
        p("No prior biologic therapy. No prior authorization requests on file."),
    ]))

    gold = {
        "case_id": cid,
        "pdf": f"{cid}.pdf",
        "description": "Mixed 6-page packet: pages 1, 2, 3 and 5 are scanned images (skew, noise, fax stamp); pages 4 and 6 are typed.",
        "patient": "Taylor R. Example (synthetic)",
        "medications": [
            {"medication": "Erenumab", "aliases": ["Aimovig"], "dose": "140 mg", "frequency": "once monthly",
             "start_date": "2025-05-01", "start_date_precision": "day", "prescriber": "Priya Raman", "page": 1, "status": "requested"},
            {"medication": "Topiramate", "aliases": [], "dose": "50 mg", "frequency": "twice daily",
             "start_date": "2025-02-10", "start_date_precision": "day", "prescriber": "Priya Raman", "page": 2, "status": "active"},
            {"medication": "Amitriptyline", "aliases": [], "dose": "25 mg", "frequency": "at bedtime",
             "start_date": "2025-03-02", "start_date_precision": "day", "prescriber": "Priya Raman", "page": 2, "status": "active"},
            {"medication": "Sumatriptan", "aliases": [], "dose": "50 mg", "frequency": "as needed",
             "start_date": "2021-09-15", "start_date_precision": "day", "prescriber": "Priya Raman", "page": 2, "status": "active"},
            {"medication": "Ondansetron", "aliases": [], "dose": "4 mg", "frequency": "every 8 hours as needed",
             "start_date": "2025-02-10", "start_date_precision": "day", "prescriber": "Priya Raman", "page": 2, "status": "active"},
            {"medication": "Propranolol", "aliases": [], "dose": "40 mg", "frequency": "twice daily",
             "start_date": "2024-11-18", "start_date_precision": "day", "prescriber": "Daniel Cho", "page": 2, "status": "discontinued"},
            {"medication": "Nortriptyline", "aliases": [], "dose": "10 mg", "frequency": "at bedtime",
             "start_date": "2023-07", "start_date_precision": "month", "prescriber": "Priya Raman", "page": 6, "status": "discontinued"},
        ],
        "excluded": [
            {"name": "Codeine", "aliases": [], "reason": "allergy", "page": 2},
            {"name": "Sumatriptan (sister's)", "aliases": [], "reason": "family history mention only (same drug is legitimately the patient's elsewhere)", "page": 3},
        ],
    }
    return CaseSpec(cid, "Scanned + mixed case", pages, gold)


# ---------------------------------------------------------------------------
# Case 3 — messy typed
# ---------------------------------------------------------------------------
def build_case_03() -> CaseSpec:
    cid = "case_03_messy_typed"
    name, dob, mid = "Morgan L. Sample-Case", "11/03/1971", "SYN-4471-0003"
    banner = PATIENT_BANNER.format(name=name, dob=dob, mid=mid)
    pages: list[PageSpec] = []

    pages.append(PageSpec(_pa_request_form(
        patient=name, dob=dob, member_id=mid, provider="Samuel Ortiz, MD",
        org="Valley Endocrine Clinic", diagnosis="Type 2 diabetes mellitus with hyperglycemia (E11.65)",
        medication_line="Tirzepatide (Mounjaro) 5 mg subcutaneously once weekly",
        planned_start="04/20/2025", duration="12 months",
        signer="Samuel Ortiz, MD", signed_date="04/02/2025",
    )))

    # Page 2: superseded historical list
    pages.append(PageSpec([
        p("MEDICATION HISTORY — HISTORICAL (LAST UPDATED 06/2022)", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 4),
        p("SUPERSEDED — DO NOT USE FOR CURRENT REGIMEN. See current medication list dated 04/02/2025.", NOTICE),
        make_table(
            [
                ["Medication", "Dose & Route", "Frequency", "Start Date", "Prescriber", "Status"],
                ["Metformin", "500 mg oral", "twice daily", "01/15/2019", "Samuel Ortiz, MD", "Active"],
                ["Lisinopril", "10 mg oral", "once daily", "02/14/2022", "Hannah Kim, MD", "Active"],
            ],
            col_widths=[1.25 * inch, 1.25 * inch, 1.35 * inch, 0.95 * inch, 1.35 * inch, 0.85 * inch],
        ),
        Spacer(1, 12),
        p("This historical list was captured in June 2022 and is retained for record-keeping only. Doses have since "
          "changed; refer to the current medication list dated 04/02/2025.", BODY_SMALL),
    ]))

    # Page 3: two-column consultation note
    left_col: list[Any] = [
        h2("Subjective"),
        p("53-year-old man with type 2 diabetes referred for intensification of therapy. He reports taking "
          "metformin 1000 mg orally twice daily, insulin glargine 20 units subcutaneously once daily at bedtime, "
          "empagliflozin 10 mg orally once daily, atorvastatin 40 mg orally once daily, and lisinopril 20 mg "
          "orally once daily.", BODY_SMALL),
        h2("Additional history"),
        p("Semaglutide 0.5 mg subcutaneously once weekly was discontinued on 10/08/2024 due to persistent nausea. "
          "Patient reports taking over-the-counter acetaminophen 500 mg every 6 hours as needed for knee pain. "
          "He denies use of herbal supplements or cannabis.", BODY_SMALL),
        p("Family history: father takes metformin 500 mg twice daily for type 2 diabetes. Mother has hypertension.",
          BODY_SMALL),
    ]
    right_col: list[Any] = [
        h2("Objective"),
        p("BP 138/84, HR 76, weight 108 kg. Recent A1c 8.9%.", BODY_SMALL),
        p("Allergies: penicillin (anaphylaxis).", BODY_SMALL),
        h2("Assessment & Plan"),
        p("1. Type 2 diabetes mellitus, uncontrolled — continue metformin, insulin glargine, and empagliflozin. "
          "Semaglutide discontinued (intolerance).", BODY_SMALL),
        p("2. Start tirzepatide 5 mg subcutaneously once weekly pending prior authorization; planned start "
          "04/20/2025.", BODY_SMALL),
        p("3. Continue atorvastatin and lisinopril (lisinopril increased from 10 mg to 20 mg in February 2025).",
          BODY_SMALL),
        p("4. Return in 3 months with A1c.", BODY_SMALL),
        Spacer(1, 8),
        p("Samuel Ortiz, MD", BODY_SMALL),
    ]
    two_col = Table([[left_col, right_col]], colWidths=[3.5 * inch, 3.5 * inch])
    two_col.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 14),
        ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    pages.append(PageSpec([
        p("ENDOCRINOLOGY CONSULTATION NOTE — 04/02/2025", TITLE),
        p(banner + "  ·  Provider: Samuel Ortiz, MD — Valley Endocrine Clinic", BODY_SMALL),
        Spacer(1, 6),
        two_col,
    ]))

    # Page 4: current medication list
    pages.append(PageSpec(_med_list_page(
        "CURRENT MEDICATION LIST (04/02/2025)",
        banner + "  ·  Reconciled by: Samuel Ortiz, MD",
        [
            ["Metformin", "1000 mg oral", "twice daily", "01/15/2019", "Samuel Ortiz, MD", "Active"],
            ["Insulin glargine", "20 units subcutaneous", "once daily at bedtime", "03/04/2025", "Samuel Ortiz, MD", "Active"],
            ["Empagliflozin", "10 mg oral", "once daily", "07/22/2024", "Samuel Ortiz, MD", "Active"],
            ["Semaglutide", "0.5 mg subcutaneous", "once weekly", "05/12/2024", "Samuel Ortiz, MD", "Discontinued 10/08/2024"],
            ["Atorvastatin", "40 mg oral", "once daily", "Not documented", "Hannah Kim, MD", "Active"],
            ["Lisinopril", "20 mg oral", "once daily", "02/14/2022", "Hannah Kim, MD", "Active"],
        ],
        [
            "Supplements: Multivitamin, once daily (patient-reported).",
            "Allergies: Penicillin (anaphylaxis).",
        ],
    )))

    # Page 5: pharmacy summary
    pages.append(PageSpec([
        p("PHARMACY SUMMARY — SAMPLE RX (PATIENT COPY)", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        make_table(
            [
                ["Medication", "Strength", "First Fill", "Prescriber"],
                ["Metformin", "1000 mg", "01/15/2019", "Samuel Ortiz, MD"],
                ["Insulin glargine", "20 units", "03/04/2025", "Samuel Ortiz, MD"],
                ["Empagliflozin", "10 mg", "07/22/2024", "Samuel Ortiz, MD"],
                ["Semaglutide", "0.5 mg", "05/12/2024", "Samuel Ortiz, MD"],
                ["Lisinopril", "20 mg", "02/14/2022", "Hannah Kim, MD"],
            ],
            col_widths=[1.5 * inch, 1.0 * inch, 1.2 * inch, 1.8 * inch],
        ),
        Spacer(1, 10),
        p("First Fill = date of first dispensed prescription at Sample Rx.", BODY_SMALL),
        p("Questions? Call 555-0142 or fax 555-0188.", BODY_SMALL),
    ]))

    # Page 6: care coordination notes (two columns)
    left6: list[Any] = [
        h2("Prior authorization status"),
        p("Tirzepatide 5 mg once weekly — prior authorization submitted 04/02/2025; status: Pending.", BODY_SMALL),
        p("Semaglutide trial failed (discontinued 10/08/2024).", BODY_SMALL),
        p("No prior authorization requests on file before this request.", BODY_SMALL),
    ]
    right6: list[Any] = [
        h2("Pharmacy benefit notes"),
        p("Lisinopril/HCTZ combination product was never started. No sample medications were dispensed.", BODY_SMALL),
        p("Sample mail-order pharmacy: 1-800-555-0123 (fax 1-800-555-0124).", BODY_SMALL),
        p("Case reference: SYN-003.", BODY_SMALL),
    ]
    two_col6 = Table([[left6, right6]], colWidths=[3.5 * inch, 3.5 * inch])
    two_col6.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 14),
        ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    pages.append(PageSpec([
        p("CARE COORDINATION NOTES — 04/02/2025", TITLE),
        p(banner, BODY_SMALL),
        Spacer(1, 6),
        two_col6,
    ]))

    gold = {
        "case_id": cid,
        "pdf": f"{cid}.pdf",
        "description": "Messy typed 6-page packet: two-column notes, superseded historical med list, 'Not documented' start date, OTC medication, denial/allergy/family distractors.",
        "patient": "Morgan L. Sample-Case (synthetic)",
        "medications": [
            {"medication": "Tirzepatide", "aliases": ["Mounjaro"], "dose": "5 mg", "frequency": "once weekly",
             "start_date": "2025-04-20", "start_date_precision": "day", "prescriber": "Samuel Ortiz", "page": 1, "status": "requested"},
            {"medication": "Metformin", "aliases": [], "dose": "1000 mg", "frequency": "twice daily",
             "start_date": "2019-01-15", "start_date_precision": "day", "prescriber": "Samuel Ortiz", "page": 4, "status": "active"},
            {"medication": "Insulin glargine", "aliases": ["Lantus"], "dose": "20 units", "frequency": "once daily at bedtime",
             "start_date": "2025-03-04", "start_date_precision": "day", "prescriber": "Samuel Ortiz", "page": 4, "status": "active"},
            {"medication": "Empagliflozin", "aliases": ["Jardiance"], "dose": "10 mg", "frequency": "once daily",
             "start_date": "2024-07-22", "start_date_precision": "day", "prescriber": "Samuel Ortiz", "page": 4, "status": "active"},
            {"medication": "Semaglutide", "aliases": ["Ozempic"], "dose": "0.5 mg", "frequency": "once weekly",
             "start_date": "2024-05-12", "start_date_precision": "day", "prescriber": "Samuel Ortiz", "page": 4, "status": "discontinued"},
            {"medication": "Atorvastatin", "aliases": ["Lipitor"], "dose": "40 mg", "frequency": "once daily",
             "start_date": None, "start_date_precision": None, "prescriber": "Hannah Kim", "page": 4, "status": "active"},
            {"medication": "Lisinopril", "aliases": [], "dose": "20 mg", "frequency": "once daily",
             "start_date": "2022-02-14", "start_date_precision": "day", "prescriber": "Hannah Kim", "page": 4, "status": "active"},
            {"medication": "Acetaminophen", "aliases": ["Tylenol"], "dose": "500 mg", "frequency": "every 6 hours as needed",
             "start_date": None, "start_date_precision": None, "prescriber": None, "page": 3, "status": "active"},
        ],
        "excluded": [
            {"name": "Penicillin", "aliases": [], "reason": "allergy", "page": 3},
            {"name": "Multivitamin", "aliases": ["multivitamin", "vitamin"], "reason": "supplement", "page": 4},
            {"name": "Herbal supplements", "aliases": ["herbal supplement"], "reason": "denied / supplement", "page": 3},
            {"name": "Cannabis", "aliases": [], "reason": "denied", "page": 3},
            {"name": "Lisinopril/HCTZ", "aliases": ["lisinopril/hctz", "hydrochlorothiazide"], "reason": "never started", "page": 6},
        ],
    }
    return CaseSpec(cid, "Messy typed case", pages, gold)


def all_cases() -> list[CaseSpec]:
    return [build_case_01(), build_case_02(), build_case_03()]


GOLD_SUFFIX = ".gold.json"


def generate_all(out_cases_dir: str | Path) -> list[Path]:
    """Render every synthetic PDF into ``out_cases_dir`` and write its gold label beside it.

    Each case lives in the same folder as a pair: ``<case_id>.pdf`` and ``<case_id>.gold.json``.
    Returns the PDF paths.
    """
    out_cases_dir = Path(out_cases_dir)
    out_cases_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for case in all_cases():
        pdf_path = out_cases_dir / f"{case.case_id}.pdf"
        render_case(case, pdf_path)
        (out_cases_dir / f"{case.case_id}{GOLD_SUFFIX}").write_text(
            json.dumps(case.gold, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        written.append(pdf_path)
    return written
