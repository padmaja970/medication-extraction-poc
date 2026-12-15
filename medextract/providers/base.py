"""Provider interface: anything that can turn a loaded case packet into raw medication records."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..pdf import LoadedCase
from ..schema import ProviderExtraction


class ProviderError(RuntimeError):
    """Base class for provider failures that should be shown to the user."""


class ProviderRefusal(ProviderError):
    """The model declined the request (stop_reason == "refusal")."""

    def __init__(self, message: str, category: str | None = None, explanation: str | None = None):
        super().__init__(message)
        self.category = category
        self.explanation = explanation


class ProviderTruncated(ProviderError):
    """The model hit max_tokens before finishing its structured output."""


class ExtractionProvider(ABC):
    """Strategy interface implemented by the AI provider and the offline baseline."""

    name: str
    model: str

    @abstractmethod
    def extract(self, case: LoadedCase) -> ProviderExtraction:
        """Return raw (un-normalised, un-grounded) medication records for one case."""
