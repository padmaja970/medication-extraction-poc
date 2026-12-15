"""Offline rules-based baseline provider (no AI, no network, zero cost).

Purpose:
* lets the whole pipeline, test suite and evaluation harness run without API
  credentials;
* gives a measured *floor* for accuracy: the evaluation report shows how much
  the Claude provider adds over plain pattern matching.

What it does: on text-layer pages only, finds ``<drug> <dose>`` patterns and
nearby frequency / date / prescriber / status cues. It has no understanding of
layout semantics, so it cannot read scanned pages, cannot tell a superseded
medication list from a current one, and cannot reliably exclude family-history
or negation distractors. Those failures are expected and are exactly what the
evaluation highlights.
"""

from __future__ import annotations

import re

from ..normalize import (
    canonical_name_key,
    normalize_dose,
    normalize_frequency,
    normalize_prescriber,
    normalize_start_date,
)
from ..pdf import LoadedCase
from ..schema import LLMMedication, ProviderExtraction, TokenUsage
from .base import ExtractionProvider

MODEL_NAME = "heuristic-rules-v1"

_HEADER_NOISE = re.compile(r"NOT REAL PHI|^Fictional patient|^Case .* \| Page \d+ of \d+$|^Page \d+ of \d+$")
# A line that starts a clearly excluded section (allergies, supplements, family history).
_LINE_SKIP = re.compile(r"^(?:allerg(?:y|ies)\s*:|supplements?\s*:|family history)", re.IGNORECASE)
# A sentence/segment inside a line that must be ignored (denial, family member's medication).
_SEGMENT_SKIP = re.compile(
    r"^(?:allerg(?:y|ies)\s*:|supplements?\s*:|family history)|"
    r"\b(?:denies|deny|denied)\b|\b(?:mother|father|sister|brother|spouse|son|daughter|wife|husband)\s+takes\b",
    re.IGNORECASE,
)
_TABLE_HEADER_WORDS = {
    "medication", "dose & route", "frequency", "start date", "prescriber", "status",
    "outcome / status", "strength", "first fill", "last filled", "medication taken", "dose", "response", "date",
}
_STOPWORDS = {
    "taking", "takes", "take", "continues", "continue", "continued", "with", "and", "or", "of", "on", "the",
    "a", "an", "by", "from", "to", "for", "at", "in", "reports", "reported", "start", "started", "starting",
    "stop", "stopped", "discontinued", "was", "were", "is", "are", "as", "plus", "tapering", "increase",
    "increased", "decrease", "decreased", "dose", "doses", "we", "he", "she", "patient", "using", "uses",
    "also", "then", "than", "her", "his", "their", "per", "every", "once", "twice", "daily", "weekly",
    "subcutaneously", "orally", "oral", "tablet", "tablets", "capsule", "capsules", "rx", "tab", "tabs",
    "receiving", "on", "since", "about", "approximately", "over-the-counter", "otc",
    "trial", "requested", "medication", "drug", "medications", "note", "regimen", "table", "product",
}

_DOSE_RE = re.compile(r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>mcg|mg|units?|iu|ml|g)\b", re.IGNORECASE)
_NAME_TOKEN = re.compile(r"^[A-Za-z][A-Za-z\-/']*$")
_DATE_RE = re.compile(
    r"\b(\d{1,2}/\d{1,2}/\d{2,4}|\d{1,2}/\d{4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4})\b",
    re.IGNORECASE,
)
_PRESCRIBER_RE = re.compile(
    r"(?:Dr\.?\s+)?([A-Z][a-zA-Z'\-]+(?:\s+[A-Z]\.)?\s+[A-Z][a-zA-Z'\-]+),?\s+(?:M\.?D\.?|D\.?O\.?|NP|FNP-C|PA-C)\b"
)
_FREQ_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"once daily at bedtime",
        r"every \d+ hours as needed",
        r"every \d+ hours",
        r"every \d+ weeks?",
        r"once (?:daily|weekly|monthly)",
        r"(?:twice|three times|four times) daily",
        r"every 2 weeks",
        r"at bedtime",
        r"as needed",
        r"\b(?:QD|BID|TID|QID|qHS|qAM|PRN|q\d+h)\b",
        r"\b(?:daily|weekly|monthly)\b",
        r"\bonce (?:a day|a week|a month)\b",
        r"\btwice (?:a day|daily)\b",
    )
]
_STATUS_DISCONTINUED = re.compile(r"\bdiscontinued\b|\bstopped\b|\bfailed\b", re.IGNORECASE)
_STATUS_REQUESTED = re.compile(r"\brequested\b|\bprior authorization\b|\bpending\b", re.IGNORECASE)


def _clean_lines(page_text: str) -> list[str]:
    lines = []
    for raw in page_text.splitlines():
        line = raw.strip()
        if not line or _HEADER_NOISE.search(line):
            continue
        lines.append(line)
    return lines


def _looks_like_drug_name_line(line: str) -> bool:
    low = line.lower().strip(" .:")
    if low in _TABLE_HEADER_WORDS or line.endswith(":"):
        return False
    if _LINE_SKIP.search(line) or "|" in line or ":" in line:
        return False
    if _DATE_RE.search(line) or _DOSE_RE.search(line):
        return False
    words = line.split()
    if not (1 <= len(words) <= 2):
        return False
    return all(_NAME_TOKEN.match(w) for w in words)


def _next_line_is_dose(lines: list[str], i: int) -> bool:
    """Table layout: the row's dose cell starts directly below the drug-name cell."""
    if i + 1 >= len(lines):
        return False
    nxt = lines[i + 1]
    return bool(_DOSE_RE.match(nxt))


def _first_frequency(text: str) -> str | None:
    # Prefer the longest / most specific pattern (list is ordered specific-first).
    best: tuple[int, str] | None = None
    for pattern in _FREQ_PATTERNS:
        m = pattern.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), m.group(0))
    if best is None:
        return None
    return normalize_frequency(best[1])


def _status_from_text(text: str, default: str = "active") -> str:
    if _STATUS_DISCONTINUED.search(text):
        return "discontinued"
    if _STATUS_REQUESTED.search(text):
        return "requested"
    return default


def _assemble(
    name: str, dose_raw: str, context: str, page_no: int, quote: str,
    start_raw: str | None = None, prescriber_raw: str | None = None, status: str | None = None,
) -> LLMMedication | None:
    name = name.strip(" .,;:-()")
    if not name or name.lower() in _STOPWORDS or not re.search(r"[A-Za-z]{3,}", name):
        return None
    dose = normalize_dose(dose_raw)
    if not dose:
        return None
    freq = _first_frequency(context)
    start_date, _precision = normalize_start_date(start_raw)
    return LLMMedication(
        medication=name[:1].upper() + name[1:],
        name_as_written=name,
        dose=dose,
        frequency=freq,
        start_date=start_date,
        prescriber=normalize_prescriber(prescriber_raw),
        page=page_no,
        evidence_quote=quote[:300],
        status=status or _status_from_text(context),
    )


def _name_before_dose(segment_before_dose: str) -> str | None:
    """Take the drug name immediately left of the dose token (1–2 words, skipping stopwords)."""
    # Drop parenthetical brand/salt notes so "Adalimumab (Humira) 40 mg" yields "Adalimumab".
    cleaned = re.sub(r"\([^)]*\)", " ", segment_before_dose)
    tokens = [t for t in re.split(r"\s+", cleaned.strip()) if t]
    if not tokens:
        return None
    collected: list[str] = []
    idx = len(tokens) - 1
    while idx >= 0:
        raw_tok = tokens[idx]
        if raw_tok.endswith(":"):
            # A label ("Trial:", "Medication:") is a hard boundary.
            break
        tok = raw_tok.strip(".,;:()")
        if not _NAME_TOKEN.match(tok):
            break
        if tok.lower() in _STOPWORDS:
            idx -= 1
            if collected:
                break
            continue
        collected.insert(0, tok)
        idx -= 1
        if len(collected) == 2:
            break
    if not collected:
        return None
    return " ".join(collected)


def _extract_inline(lines: list[str], i: int, page_no: int) -> list[LLMMedication]:
    """Extract ``<drug> <dose>`` mentions from free text lines (one or more per line)."""
    line = lines[i]
    if _LINE_SKIP.search(line):
        return []
    out: list[LLMMedication] = []
    # Split into sentence-ish segments on , ; and sentence-ending periods (not decimals).
    segments = re.split(r"(?<=[.;])\s+|,\s+(?=[A-Za-z])", line)
    for seg in segments:
        if _SEGMENT_SKIP.search(seg):
            continue
        for m in _DOSE_RE.finditer(seg):
            before = seg[: m.start()]
            after = seg[m.end():]
            name = _name_before_dose(before)
            if not name:
                continue
            dose_raw = f"{m.group('num')} {m.group('unit')}"
            freq = _first_frequency(after) or _first_frequency(seg)
            date_m = _DATE_RE.search(seg)
            presc_m = _PRESCRIBER_RE.search(seg) or _PRESCRIBER_RE.search(line)
            # Form-style lookahead: "Medication: X 40 mg ..." then "Planned start date: ..." / "Prescriber: ..."
            if date_m is None or presc_m is None:
                for k in range(i + 1, min(i + 4, len(lines))):
                    nxt = lines[k]
                    low = nxt.lower()
                    if date_m is None and low.startswith(("start date", "planned start", "start:")):
                        dm = _DATE_RE.search(nxt)
                        if dm:
                            date_m = dm
                    if presc_m is None and low.startswith(("prescriber", "prescribed by", "requesting provider")):
                        pm = _PRESCRIBER_RE.search(nxt)
                        if pm:
                            presc_m = pm
            context_for_status = seg
            quote = seg.strip() if len(seg.strip()) >= 12 else line.strip()
            med = _assemble(
                name=name,
                dose_raw=dose_raw,
                context=context_for_status,
                page_no=page_no,
                quote=quote,
                start_raw=date_m.group(0) if date_m else None,
                prescriber_raw=presc_m.group(0) if presc_m else None,
                status=_status_from_text(context_for_status, default="active") if freq else _status_from_text(context_for_status, default="active"),
            )
            if med is not None:
                # If no status cue in the segment itself, a line-level cue still applies.
                if med.status == "active":
                    med.status = _status_from_text(line, default="active")
                out.append(med)
    return out


def _extract_table_rows(lines: list[str], page_no: int) -> list[LLMMedication]:
    """Extract rows from a cell-per-line table (name line followed by dose line)."""
    row_starts = [i for i in range(len(lines)) if _looks_like_drug_name_line(lines[i]) and _next_line_is_dose(lines, i)]
    out: list[LLMMedication] = []
    for n, start in enumerate(row_starts):
        end = row_starts[n + 1] if n + 1 < len(row_starts) else len(lines)
        # Stop at trailing non-table lines such as "Allergies: ..." / "Supplements: ...".
        for k in range(start + 1, end):
            if _LINE_SKIP.search(lines[k]):
                end = k
                break
        name = lines[start]
        cells = lines[start + 1:end]
        if not cells:
            continue
        joined = " ".join(cells)
        dose_m = _DOSE_RE.search(joined)
        if not dose_m:
            continue
        # Frequency: search progressively longer prefixes so a wrapped frequency cell
        # ("every 8 hours as" + "needed") joins correctly before we lock the value in.
        freq_found = None
        for k in range(len(cells)):
            prefix = " ".join(cells[: k + 1])
            f = _first_frequency(prefix)
            if not f:
                continue
            if prefix.rstrip().lower().endswith(" as") and k + 1 < len(cells):
                continue
            freq_found = f
            break
        # Date: first date-like cell that is not part of the dose; "Not documented" -> None.
        start_raw = None
        for c in cells:
            if _DATE_RE.search(c) and not _DOSE_RE.match(c):
                dm = _DATE_RE.search(c)
                # skip a date that is part of a "Discontinued <date>" status cell
                if c.lower().startswith("discontinued"):
                    continue
                start_raw = dm.group(0) if dm else None
                break
        presc_m = _PRESCRIBER_RE.search(joined)
        status = "active"
        if re.search(r"discontinued", joined, re.IGNORECASE):
            status = "discontinued"
        elif re.search(r"requested|pending", joined, re.IGNORECASE):
            status = "requested"
        quote = " ".join([name] + cells)
        med = LLMMedication(
            medication=name[:1].upper() + name[1:],
            name_as_written=name,
            dose=normalize_dose(f"{dose_m.group('num')} {dose_m.group('unit')}"),
            frequency=freq_found,
            start_date=normalize_start_date(start_raw)[0] if start_raw else None,
            prescriber=normalize_prescriber(presc_m.group(0)) if presc_m else None,
            page=page_no,
            evidence_quote=quote[:300],
            status=status,
        )
        out.append(med)
    return out


def extract_from_page(page_text: str, page_no: int) -> list[LLMMedication]:
    lines = _clean_lines(page_text)
    table_rows = _extract_table_rows(lines, page_no)
    table_row_indices = {
        i for i in range(len(lines)) if _looks_like_drug_name_line(lines[i]) and _next_line_is_dose(lines, i)
    }
    # Mark cell lines belonging to table rows so they are not re-parsed as prose.
    cell_lines: set[int] = set()
    for i in table_row_indices:
        cell_lines.add(i)
        j = i + 1
        while j < len(lines) and not _looks_like_drug_name_line(lines[j]):
            if _LINE_SKIP.search(lines[j]):
                break
            cell_lines.add(j)
            j += 1
    inline: list[LLMMedication] = []
    for i, line in enumerate(lines):
        if i in cell_lines:
            continue
        inline.extend(_extract_inline(lines, i, page_no))
    return inline + table_rows


class HeuristicProvider(ExtractionProvider):
    name = "heuristic"
    model = MODEL_NAME

    def extract(self, case: LoadedCase) -> ProviderExtraction:
        warnings: list[str] = []
        scanned = [p.number for p in case.pages if p.kind == "scanned"]
        if scanned:
            warnings.append(
                f"heuristic provider cannot read scanned pages {scanned}; they were skipped (no OCR)."
            )
        findings: list[LLMMedication] = []
        for page in case.pages:
            if page.kind != "text":
                continue
            findings.extend(extract_from_page(page.text, page.number))

        # Naive dedupe: keep the first mention encountered in page order.
        seen: set[str] = set()
        deduped: list[LLMMedication] = []
        for f in findings:
            key = canonical_name_key(f.medication)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(f)
        return ProviderExtraction(
            medications=deduped,
            usage=TokenUsage(),
            model=self.model,
            provider=self.name,
            warnings=warnings,
        )
