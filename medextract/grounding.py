"""Citation grounding checks.

Every extracted record carries a ``page`` number and a verbatim
``evidence_quote``. For text-layer pages we can verify that the quote really
occurs on the cited page; mismatches are surfaced to the reviewer and counted
in evaluation. Scanned pages have no text layer to check against, so their
citations are reported as ``unverifiable_scanned`` rather than silently passed.
"""

from __future__ import annotations

import re
import unicodedata

from .pdf import LoadedCase

_DASHES = "‐‑‒–—―−"


def normalize_for_matching(text: str | None) -> str:
    """Case-, punctuation- and whitespace-insensitive form used to locate a quote on a page."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    for dash in _DASHES:
        s = s.replace(dash, "-")
    s = s.casefold()
    s = re.sub(r"[^0-9a-z]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def quote_on_page(quote: str | None, page_text: str) -> bool:
    needle = normalize_for_matching(quote)
    if not needle:
        return False
    haystack = normalize_for_matching(page_text)
    return needle in haystack


def check_citation(quote: str | None, page_number: int, case: LoadedCase):
    """Return the CitationStatus for a finding against the loaded case."""
    page = case.page(page_number)
    if page is None:
        return "page_out_of_range"
    if page.kind == "scanned":
        return "unverifiable_scanned"
    return "verified" if quote_on_page(quote, page.text) else "quote_not_found"
