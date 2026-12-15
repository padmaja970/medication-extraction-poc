"""Provider factory."""

from __future__ import annotations

from .base import ExtractionProvider, ProviderError, ProviderRefusal, ProviderTruncated


def create_provider(name: str, **kwargs) -> ExtractionProvider:
    """Instantiate a provider by name: ``anthropic`` (Claude API) or ``heuristic`` (offline baseline)."""
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(**kwargs)
    if name == "heuristic":
        from .heuristic_provider import HeuristicProvider

        return HeuristicProvider()
    raise ValueError(f"Unknown provider {name!r}. Choose 'anthropic' or 'heuristic'.")


__all__ = [
    "ExtractionProvider",
    "ProviderError",
    "ProviderRefusal",
    "ProviderTruncated",
    "create_provider",
]
