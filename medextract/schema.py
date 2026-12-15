"""Data models shared across the pipeline.

Two layers of models:

* ``LLM*`` models are the structured-output schema sent to the model. They are
  intentionally small and flat (Anthropic structured outputs require
  ``additionalProperties: false`` and nullable fields are expressed as ``anyOf``).
* ``MedicationFinding`` / ``CaseResult`` are the deterministic, post-processed
  records we write to disk. They add normalisation provenance, citation
  grounding status and cost.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["active", "discontinued", "requested", "unknown"]

CitationStatus = Literal[
    "verified",               # quote found verbatim on the cited text-layer page
    "quote_not_found",        # quote not found on the cited text-layer page
    "unverifiable_scanned",   # cited page is a scanned image (no text layer to check)
    "page_out_of_range",      # cited page does not exist in the PDF
    "manual",                 # added or confirmed by a human reviewer in the UI
]


# --------------------------------------------------------------------------
# Model-facing schema (structured outputs)
# --------------------------------------------------------------------------
class LLMMedication(BaseModel):
    """One medication record as returned by the extraction model."""

    medication: str = Field(description="Generic drug name, Title Case, without brand or salt.")
    name_as_written: str = Field(description="Drug name exactly as written in the cited evidence.")
    dose: str | None = Field(description='Strength + unit, e.g. "500 mg", "20 units". No route. null if not documented.')
    frequency: str | None = Field(description='Canonical plain-English frequency, e.g. "twice daily". null if not documented.')
    start_date: str | None = Field(description='ISO-8601 "YYYY-MM-DD" (or "YYYY-MM" if only month/year documented). null if not documented.')
    prescriber: str | None = Field(description='Full name without title/credentials, e.g. "Elena Vasquez". null if not documented.')
    page: int = Field(description="1-based page number of the evidence quote.")
    evidence_quote: str = Field(description="Short verbatim quote from the cited page supporting the record.")
    status: Status = Field(description="active | discontinued | requested | unknown")


class LLMExtraction(BaseModel):
    """Top-level structured output for one case packet."""

    medications: list[LLMMedication]


# --------------------------------------------------------------------------
# Pipeline records (written to disk)
# --------------------------------------------------------------------------
class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


class CostBreakdown(BaseModel):
    model: str
    pricing_version: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    input_usd: float = 0.0
    output_usd: float = 0.0
    cache_write_usd: float = 0.0
    cache_read_usd: float = 0.0
    total_usd: float = 0.0


class MedicationFinding(BaseModel):
    """A normalised, citation-checked medication record for one case."""

    medication: str
    name_as_written: str
    dose: str | None = None
    frequency: str | None = None
    start_date: str | None = None
    start_date_precision: Literal["day", "month", "year", "unknown"] | None = None
    prescriber: str | None = None
    page: int
    evidence_quote: str
    status: Status = "unknown"
    # Value the model returned before deterministic normalisation (only set when
    # normalisation changed something, otherwise None).
    normalisation_notes: list[str] = Field(default_factory=list)
    citation_status: CitationStatus = "unverifiable_scanned"


class PageInfo(BaseModel):
    page: int
    kind: Literal["text", "scanned"]
    char_count: int = 0
    image_width: int | None = None
    image_height: int | None = None


class CaseResult(BaseModel):
    case_id: str
    source_pdf: str
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    provider: str
    model: str
    prompt_version: str
    pages: list[PageInfo] = Field(default_factory=list)
    medications: list[MedicationFinding] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost: CostBreakdown


class ProviderExtraction(BaseModel):
    """Raw provider output for one case, before normalisation/grounding."""

    model_config = {"arbitrary_types_allowed": True}

    medications: list[LLMMedication]
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model: str
    provider: str
    raw_response_id: str | None = None
    warnings: list[str] = Field(default_factory=list)
