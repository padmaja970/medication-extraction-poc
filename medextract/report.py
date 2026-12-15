"""Static reviewer-friendly HTML report for one processed case (self-contained, no JS)."""

from __future__ import annotations

import html
from pathlib import Path

from .schema import CaseResult

_CSS = """
:root { --ink:#1c2430; --muted:#5b6675; --line:#d8dee6; --bg:#f5f7fa; --card:#ffffff;
        --accent:#1f3a5f; --ok:#1a7f37; --okbg:#e6f4ea; --warn:#9a6700; --warnbg:#fff4d6; --info:#0b5cad; --infobg:#e7f0fb; }
* { box-sizing: border-box; }
body { margin:0; font: 14px/1.45 "Segoe UI", system-ui, -apple-system, Arial, sans-serif; color:var(--ink); background:var(--bg); }
header { background:var(--accent); color:#fff; padding:18px 28px; }
header h1 { margin:0 0 4px; font-size:20px; }
header p { margin:0; opacity:.85; font-size:13px; }
main { max-width:1180px; margin:0 auto; padding:22px 28px 40px; }
.tiles { display:flex; gap:14px; flex-wrap:wrap; margin-bottom:18px; }
.tile { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px 16px; min-width:150px; }
.tile .k { font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); }
.tile .v { font-size:22px; font-weight:600; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:6px 0; margin-bottom:18px; }
table { width:100%; border-collapse:collapse; }
th, td { text-align:left; padding:9px 12px; border-bottom:1px solid var(--line); vertical-align:top; }
th { font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); background:#fafbfc; }
tr:last-child td { border-bottom:none; }
.med { font-weight:600; }
.raw { color:var(--muted); font-size:12px; }
.badge { display:inline-block; padding:2px 8px; border-radius:10px; font-size:11px; font-weight:600; white-space:nowrap; }
.b-ok { background:var(--okbg); color:var(--ok); }
.b-warn { background:var(--warnbg); color:var(--warn); }
.b-info { background:var(--infobg); color:var(--info); }
.quote { color:#333; font-style:italic; }
.null { color:var(--muted); }
ul.warnings { margin:6px 0; padding-left:22px; color:var(--warn); }
footer { color:var(--muted); font-size:12px; margin-top:24px; }
"""

_STATUS_BADGE = {
    "active": ("b-ok", "active"),
    "discontinued": ("b-warn", "discontinued"),
    "requested": ("b-info", "requested"),
    "unknown": ("b-warn", "unknown"),
}
_CITATION_BADGE = {
    "verified": ("b-ok", "verified on page text"),
    "quote_not_found": ("b-warn", "quote not found on page - review"),
    "unverifiable_scanned": ("b-info", "scanned page - visually verify"),
    "page_out_of_range": ("b-warn", "page out of range - review"),
    "manual": ("b-info", "manual review entry"),
}


def _e(value) -> str:
    if value is None or value == "":
        return '<span class="null">-</span>'
    return html.escape(str(value))


def render_review_html(result: CaseResult) -> str:
    scanned = [str(p.page) for p in result.pages if p.kind == "scanned"]
    verified = sum(1 for m in result.medications if m.citation_status == "verified")
    unverifiable = sum(1 for m in result.medications if m.citation_status == "unverifiable_scanned")
    flagged = len(result.medications) - verified - unverifiable

    rows = []
    for i, m in enumerate(result.medications, start=1):
        cls, label = _STATUS_BADGE.get(m.status, ("b-warn", m.status))
        c_cls, c_label = _CITATION_BADGE.get(m.citation_status, ("b-warn", m.citation_status))
        display = html.escape(m.medication)
        strip_hint = ""
        if m.name_as_written and m.name_as_written.strip().lower() != m.medication.strip().lower():
            strip_hint = f' <span class="raw">(as written: {html.escape(m.name_as_written)})</span>'
        start = _e(m.start_date)
        if m.start_date and m.start_date_precision not in (None, "day"):
            start += f' <span class="raw">({m.start_date_precision} precision)</span>'
        rows.append(
            "<tr>"
            f"<td>{i}</td>"
            f'<td><span class="med">{display}</span>{strip_hint}</td>'
            f"<td>{_e(m.dose)}</td>"
            f"<td>{_e(m.frequency)}</td>"
            f"<td>{start}</td>"
            f"<td>{_e(m.prescriber)}</td>"
            f"<td>p. {m.page}</td>"
            f'<td><span class="badge {cls}">{label}</span></td>'
            f'<td><span class="badge {c_cls}">{c_label}</span><br><span class="quote">&ldquo;{html.escape(m.evidence_quote)}&rdquo;</span></td>'
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="9" class="null">No medications extracted.</td></tr>')

    warnings_html = ""
    if result.warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in result.warnings)
        warnings_html = f'<div class="card"><ul class="warnings">{items}</ul></div>'

    page_summary = f"{len(result.pages)} pages" + (f" (scanned image pages: {', '.join(scanned)})" if scanned else " (all typed text)")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Review - {html.escape(result.case_id)}</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <h1>Medication extraction review &mdash; {html.escape(result.case_id)}</h1>
  <p>{html.escape(result.source_pdf)} &middot; {page_summary} &middot; provider: {html.escape(result.provider)} ({html.escape(result.model)}) &middot; prompt {html.escape(result.prompt_version)}</p>
</header>
<main>
  <div class="tiles">
    <div class="tile"><div class="k">Medications</div><div class="v">{len(result.medications)}</div></div>
    <div class="tile"><div class="k">Citations verified</div><div class="v">{verified}</div></div>
    <div class="tile"><div class="k">Scanned (visual check)</div><div class="v">{unverifiable}</div></div>
    <div class="tile"><div class="k">Flagged for review</div><div class="v">{flagged}</div></div>
    <div class="tile"><div class="k">AI cost (USD)</div><div class="v">{result.cost.total_usd:.4f}</div></div>
  </div>
  {warnings_html}
  <div class="card">
    <table>
      <thead><tr><th>#</th><th>Medication</th><th>Dose</th><th>Frequency</th><th>Start date</th><th>Prescriber</th><th>Page</th><th>Status</th><th>Evidence &amp; grounding</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
  <footer>Generated {html.escape(result.generated_at)} &middot; tokens in {result.usage.input_tokens} / out {result.usage.output_tokens} &middot; pricing {html.escape(result.cost.pricing_version)} &middot; Synthetic / de-identified data only.</footer>
</main>
</body>
</html>
"""


def write_review_html(result: CaseResult, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_review_html(result), encoding="utf-8")
    return path
