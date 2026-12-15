"""Deterministic normalisation of extracted medication fields.

The model is asked to return canonical values, but prompts are not guarantees.
These pure functions re-normalise every field in code so that downstream
consumers (rules engine, reviewer UI, evaluation harness) see one consistent
representation regardless of provider. They never invent information: anything
not documented maps to ``None``.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------
_DASHES = "‐‑‒–—―−"


def _clean(value: str | None) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    for dash in _DASHES:
        text = text.replace(dash, "-")
    text = text.replace(" ", " ").replace("’", "'")
    return re.sub(r"\s+", " ", text).strip()


_NULLISH = {
    "", "none", "null", "n/a", "na", "unknown", "not documented", "not stated",
    "not specified", "not available", "not recorded", "unspecified", "-", "--", "—",
}


def _is_nullish(value: str | None) -> bool:
    return _clean(value).lower().strip(" .;:") in _NULLISH


# ---------------------------------------------------------------------------
# Medication name
# ---------------------------------------------------------------------------
# Salt / ester suffixes that are part of a product name but not the generic drug.
_SALT_SUFFIX = re.compile(
    r"\s+(?:hcl|hydrochloride|sodium|potassium|tartrate|fumarate|succinate|sulfate|"
    r"sulphate|maleate|citrate|mesylate|besylate|acetate|phosphate|calcium|dihydrate|"
    r"monohydrate|anhydrous)$",
    re.IGNORECASE,
)


def normalize_medication_name(value: str | None) -> str | None:
    """Canonical generic name: no parenthetical brand/salt, no salt suffix, Title Case."""
    text = _clean(value)
    if _is_nullish(text):
        return None
    text = re.sub(r"\s*\([^)]*\)", "", text)          # "Adalimumab (Humira)" -> "Adalimumab"
    text = re.sub(r"\s*/\s*", "/", text)
    text = text.strip(" .,;:-")
    text = _SALT_SUFFIX.sub("", text)
    if not text:
        return None
    # "INSULIN GLARGINE" / "metformin" -> "Insulin glargine" / "Metformin"
    if text.isupper() or text.islower():
        text = text.capitalize()
    return text


# ---------------------------------------------------------------------------
# Dose
# ---------------------------------------------------------------------------
_ROUTE_WORDS = re.compile(
    r"\b(?:oral(?:ly)?|p\.?\s?o\.?|per os|by mouth|subcutaneous(?:ly)?|subq|subcut|s\.?\s?q\.?|s\.?c\.|"
    r"i\.?v\.?|intravenous(?:ly)?|i\.?m\.?|intramuscular(?:ly)?|topical(?:ly)?|inhaled|transdermal(?:ly)?|"
    r"rectal(?:ly)?|ophthalmic|nasal|sl|sublingual(?:ly)?|tablets?|tabs?|capsules?|caps?|puffs?|drops?)\b",
    re.IGNORECASE,
)
_DOSE_TOKEN = re.compile(
    r"(?P<num>\d+(?:\.\d+)?|\d+\s*/\s*\d+)\s*(?P<unit>mcg|ug|µg|mg|g|kg|ml|l|units?|iu|%)\b",
    re.IGNORECASE,
)


def normalize_dose(value: str | None) -> str | None:
    """Strength + unit only: ``"15 mg oral"`` -> ``"15 mg"``; route/form words removed."""
    text = _clean(value)
    if _is_nullish(text):
        return None
    # Remove parenthetical hints like "(as base)" or "(2 x 500 mg)" kept simple.
    text = _ROUTE_WORDS.sub(" ", text)
    text = text.replace("mL", "ml")
    text = re.sub(r"\s+", " ", text).strip(" ,.;")
    # Canonical spacing/format for every number+unit occurrence.
    def _fmt(m: re.Match[str]) -> str:
        num = re.sub(r"\s+", "", m.group("num"))
        unit = m.group("unit").lower()
        if unit == "µg" or unit == "ug":
            unit = "mcg"
        if unit in {"unit", "units"}:
            unit = "units"
        return f"{num} {unit}"

    text = _DOSE_TOKEN.sub(_fmt, text)
    text = re.sub(r"\s+", " ", text).strip(" ,.;")
    return text or None


# ---------------------------------------------------------------------------
# Frequency
# ---------------------------------------------------------------------------
_Q_HOURS = re.compile(r"\bq\.?\s*(\d+)\s*h(?:rs?|ours?)?\b", re.IGNORECASE)
_FREQ_ABBREV = [
    # Lookarounds like (?!\w) instead of a trailing \b so dotted forms ("q.d.", "b.i.d.") match whole.
    (re.compile(r"(?<!\w)(?:q\.?d\.?|od\.?)(?!\w)", re.IGNORECASE), "once daily"),
    (re.compile(r"(?<!\w)b\.?i\.?d\.?(?!\w)", re.IGNORECASE), "twice daily"),
    (re.compile(r"(?<!\w)t\.?i\.?d\.?(?!\w)", re.IGNORECASE), "three times daily"),
    (re.compile(r"(?<!\w)q\.?i\.?d\.?(?!\w)", re.IGNORECASE), "four times daily"),
    (re.compile(r"(?<!\w)(?:q\.?\s?h\.?s\.?|hs\.?)(?!\w)", re.IGNORECASE), "at bedtime"),
    (re.compile(r"(?<!\w)q\.?\s?am\.?(?!\w)", re.IGNORECASE), "every morning"),
    (re.compile(r"(?<!\w)q\.?\s?week(?!\w)", re.IGNORECASE), "once weekly"),
    (re.compile(r"(?<!\w)q\.?\s?month(?!\w)", re.IGNORECASE), "once monthly"),
    (re.compile(r"(?<!\w)q\.?\s?2\s?w(?:ks?|eeks?)?(?!\w)", re.IGNORECASE), "every 2 weeks"),
    (re.compile(r"(?<!\w)p\.?r\.?n\.?(?!\w)", re.IGNORECASE), "as needed"),
    (re.compile(r"(?<!\w)stat\.?(?!\w)", re.IGNORECASE), "once"),
]
_FREQ_PHRASES = [
    (r"\bonce a day\b|\b1 time (?:a|per) day\b|\bevery day\b", "once daily"),
    (r"\btwice a day\b|\b2 times (?:a|per) day\b|\btwice per day\b", "twice daily"),
    (r"\bthree times a day\b|\b3 times (?:a|per) day\b", "three times daily"),
    (r"\bfour times a day\b|\b4 times (?:a|per) day\b", "four times daily"),
    (r"\bonce a week\b|\b1 time (?:a|per) week\b", "once weekly"),
    (r"\bevery two weeks\b|\bbiweekly\b|\bevery other week\b", "every 2 weeks"),
    (r"\bonce a month\b|\bevery month\b", "once monthly"),
    (r"\bat night\b|\bbefore bed\b", "at bedtime"),
    (r"\bwhen needed\b|\bas required\b", "as needed"),
    # Bare words last, and never inside an already-canonical phrase.
    (r"(?<!once )(?<!twice )(?<!three times )(?<!four times )\bdaily\b", "once daily"),
    (r"(?<!once )(?<!twice )(?<!every )(?<!per )\bweekly\b", "once weekly"),
    (r"(?<!once )(?<!every )(?<!per )\bmonthly\b", "once monthly"),
    (r"(?<!at )\bnightly\b", "at bedtime"),
]


def normalize_frequency(value: str | None) -> str | None:
    """Expand SIG abbreviations to canonical plain English.

    ``"BID"`` -> ``"twice daily"``; ``"q8h PRN"`` -> ``"every 8 hours as needed"``.
    Unknown phrasing is preserved (lower-cased, whitespace-collapsed) rather than dropped.
    """
    text = _clean(value)
    if _is_nullish(text):
        return None
    text = text.rstrip(".")
    text = _Q_HOURS.sub(lambda m: f"every {int(m.group(1))} hours", text)
    for pattern, replacement in _FREQ_ABBREV:
        text = pattern.sub(replacement, text)
    lowered = text.lower()
    for pattern, replacement in _FREQ_PHRASES:
        lowered = re.sub(pattern, replacement, lowered)
    lowered = re.sub(r"\s+", " ", lowered).strip(" ,.;")
    # "twice daily as needed" etc. keep order; "as needed every 8 hours" is uncommon.
    lowered = re.sub(r"\bevery 1 hours\b", "every hour", lowered)
    return lowered or None


# ---------------------------------------------------------------------------
# Start date
# ---------------------------------------------------------------------------
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_RE = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_PREFIX = re.compile(r"^(?:on|in|since|started(?:\s+on)?|start(?:\s+date)?[:\s]+|around|approx\.?|approximately|about|~)\s*", re.IGNORECASE)


def normalize_start_date(value: str | None) -> tuple[str | None, str | None]:
    """Return ``(iso_value, precision)`` where precision is day/month/year, or ``(None, None)``.

    Accepts ISO strings, US numeric dates (MM/DD/YYYY), month-name dates
    ("March 4, 2025", "4 Mar 2025", "July 2023") and bare years. Never invents a
    day or month that is not in the input: "07/2023" -> ("2023-07", "month").
    Unparseable non-empty input is returned cleaned with precision ``"unknown"``.
    """
    text = _clean(value)
    if _is_nullish(text):
        return None, None
    text = _DATE_PREFIX.sub("", text).strip(" .,;")

    # ISO forms
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        iso = _safe_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return (iso, "day") if iso else (text, "unknown")
    m = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if m and 1 <= int(m.group(2)) <= 12 and 1900 <= int(m.group(1)) <= 2100:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}", "month"
    m = re.fullmatch(r"(\d{4})", text)
    if m and 1900 <= int(m.group(1)) <= 2100:
        return f"{int(m.group(1)):04d}", "year"

    # Numeric MM/DD/YYYY, MM-DD-YYYY, MM/DD/YY
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2}|\d{4})", text)
    if m:
        month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        iso = _safe_iso(year, month, day)
        return (iso, "day") if iso else (text, "unknown")

    # Numeric MM/YYYY or MM-YYYY (month precision)
    m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", text)
    if m and 1 <= int(m.group(1)) <= 12 and 1900 <= int(m.group(2)) <= 2100:
        return f"{int(m.group(2)):04d}-{int(m.group(1)):02d}", "month"

    # Month-name forms
    m = re.fullmatch(_MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", text, re.IGNORECASE)
    if m:
        month, day, year = _MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        iso = _safe_iso(year, month, day)
        return (iso, "day") if iso else (text, "unknown")
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH_RE + r",?\s+(\d{4})", text, re.IGNORECASE)
    if m:
        day, month, year = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
        iso = _safe_iso(year, month, day)
        return (iso, "day") if iso else (text, "unknown")
    m = re.fullmatch(_MONTH_RE + r",?\s+(\d{4})", text, re.IGNORECASE)
    if m:
        month, year = _MONTHS[m.group(1).lower()], int(m.group(2))
        if 1900 <= year <= 2100:
            return f"{year:04d}-{month:02d}", "month"

    return text, "unknown"


def _safe_iso(year: int, month: int, day: int) -> str | None:
    if not 1900 <= year <= 2100:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Prescriber
# ---------------------------------------------------------------------------
_TITLE_PREFIX = re.compile(r"^(?:dr\.?|doctor|prescribed by|prescriber[:\s]+|ordered by)\s*", re.IGNORECASE)
_CREDENTIALS = re.compile(
    r"(?:,?\s*\b(?:m\.?d\.?|d\.?o\.?|dnp|fnp(?:-c|-bc)?|np(?:-c)?|pa(?:-c)?|aprn|rn|pharmd|"
    r"mbbs|mbchb|do|md|phd|msc|bsc)\b\.?)+$",
    re.IGNORECASE,
)


def normalize_prescriber(value: str | None) -> str | None:
    """Full name without title or credentials: ``"Dr. Elena Vasquez, MD"`` -> ``"Elena Vasquez"``."""
    text = _clean(value)
    if _is_nullish(text):
        return None
    text = text.strip(" ,;.")
    text = _CREDENTIALS.sub("", text).strip(" ,;.")
    text = _TITLE_PREFIX.sub("", text).strip(" ,;.")
    # Tidy internal whitespace and stray periods from "M.D." style remnants.
    text = re.sub(r"\s+", " ", text).strip(" ,;.")
    return text or None


# ---------------------------------------------------------------------------
# Combined helper
# ---------------------------------------------------------------------------
def normalize_finding_fields(
    medication: str | None,
    name_as_written: str | None,
    dose: str | None,
    frequency: str | None,
    start_date: str | None,
    prescriber: str | None,
) -> tuple[dict, list[str]]:
    """Normalise all textual fields of a finding; returns ``(fields, notes)``."""
    notes: list[str] = []

    med = normalize_medication_name(medication)
    raw_name = _clean(name_as_written) or _clean(medication)

    dose_n = normalize_dose(dose)
    if dose_n != (None if _is_nullish(dose) else _clean(dose)):
        notes.append(f"dose normalised: {dose!r} -> {dose_n!r}")

    freq_n = normalize_frequency(frequency)
    if freq_n != (None if _is_nullish(frequency) else _clean(frequency).lower().rstrip(".")):
        notes.append(f"frequency normalised: {frequency!r} -> {freq_n!r}")

    date_iso, precision = normalize_start_date(start_date)
    if date_iso != (None if _is_nullish(start_date) else _clean(start_date)):
        notes.append(f"start_date normalised: {start_date!r} -> {date_iso!r}")

    prescriber_n = normalize_prescriber(prescriber)
    if prescriber_n != (None if _is_nullish(prescriber) else _clean(prescriber)):
        notes.append(f"prescriber normalised: {prescriber!r} -> {prescriber_n!r}")

    fields = {
        "medication": med or raw_name,
        "name_as_written": raw_name,
        "dose": dose_n,
        "frequency": freq_n,
        "start_date": date_iso,
        "start_date_precision": precision,
        "prescriber": prescriber_n,
    }
    return fields, notes


def canonical_name_key(name: str | None) -> str:
    """Key used to match medication names across prediction and gold."""
    text = _clean(name)
    text = re.sub(r"\s*\([^)]*\)", "", text)
    text = _SALT_SUFFIX.sub("", text.strip(" .,;:-"))
    text = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()
