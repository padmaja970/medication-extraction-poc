"""Token-usage cost accounting.

Prices live in ``pricing.yaml`` next to this module (USD per 1M tokens).
All figures reported by the POC are derived from the ``usage`` block the API
returns for each request — never from estimates.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from .schema import CostBreakdown, TokenUsage

PRICING_PATH = Path(__file__).with_name("pricing.yaml")


class ModelPrice(BaseModel):
    input: float
    output: float
    cache_write_5m: float = 0.0
    cache_write_1h: float = 0.0
    cache_read: float = 0.0


class PricingTable(BaseModel):
    version: str
    models: dict[str, ModelPrice]
    offline_models: dict[str, ModelPrice] = {}


@lru_cache(maxsize=1)
def load_pricing(path: str | None = None) -> PricingTable:
    data = yaml.safe_load(Path(path or PRICING_PATH).read_text(encoding="utf-8"))
    return PricingTable.model_validate(data)


def price_for(model: str, pricing: PricingTable | None = None) -> ModelPrice:
    table = pricing or load_pricing()
    if model in table.models:
        return table.models[model]
    if model in table.offline_models:
        return table.offline_models[model]
    raise KeyError(
        f"No price entry for model {model!r}. Add it to medextract/pricing.yaml "
        f"(known: {', '.join([*table.models, *table.offline_models])})."
    )


def compute_cost(
    model: str,
    usage: TokenUsage,
    cache_ttl: str = "5m",
    pricing: PricingTable | None = None,
) -> CostBreakdown:
    """Cost in USD for one request's reported token usage.

    ``cache_creation_input_tokens`` are billed at the cache-write rate for the
    TTL used (1.25x input for the default 5-minute cache, 2x for 1-hour).
    """
    table = pricing or load_pricing()
    price = price_for(model, table)
    write_rate = price.cache_write_1h if cache_ttl == "1h" else price.cache_write_5m

    input_usd = usage.input_tokens * price.input / 1_000_000
    output_usd = usage.output_tokens * price.output / 1_000_000
    cache_write_usd = usage.cache_creation_input_tokens * write_rate / 1_000_000
    cache_read_usd = usage.cache_read_input_tokens * price.cache_read / 1_000_000
    total = input_usd + output_usd + cache_write_usd + cache_read_usd
    return CostBreakdown(
        model=model,
        pricing_version=table.version,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
        input_usd=round(input_usd, 6),
        output_usd=round(output_usd, 6),
        cache_write_usd=round(cache_write_usd, 6),
        cache_read_usd=round(cache_read_usd, 6),
        total_usd=round(total, 6),
    )


def reproject_cost(usage: TokenUsage, target_model: str, pricing: PricingTable | None = None) -> CostBreakdown:
    """What the same token usage would cost on another model (pricing comparison only)."""
    return compute_cost(target_model, usage, pricing=pricing)
