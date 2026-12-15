"""Anthropic Messages API provider (Claude Opus 5.5 by default).

One structured-output request per case packet:
* system prompt = stable extraction rubric (marked cacheable; shared across cases)
* user content  = numbered pages, typed text or scanned page images
* output_config = effort + JSON schema generated from ``LLMExtraction``
* refusal fallbacks enabled server-side for models that support them
Token usage is read from the response and priced in ``medextract.cost``.
"""

from __future__ import annotations

import os

from ..pdf import LoadedCase
from ..prompts import SYSTEM_PROMPT, build_user_content
from ..schema import LLMExtraction, ProviderExtraction, TokenUsage
from .base import ExtractionProvider, ProviderError, ProviderRefusal, ProviderTruncated

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
DEFAULT_MAX_TOKENS = 16000

# Models for which the API supports server-side refusal fallbacks (`fallbacks: "default"`).
FALLBACK_CAPABLE_MODELS = {
    "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(ExtractionProvider):
    name = "anthropic"

    def __init__(
        self,
        model: str | None = None,
        effort: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        client=None,
        cache_system_prompt: bool = True,
    ):
        self.model = model or os.environ.get("MEDEXTRACT_MODEL") or DEFAULT_MODEL
        self.effort = effort or os.environ.get("MEDEXTRACT_EFFORT") or DEFAULT_EFFORT
        self.max_tokens = max_tokens
        self.cache_system_prompt = cache_system_prompt
        self._client = client

    # -- client -----------------------------------------------------------
    def _get_client(self):
        # Zero-arg Anthropic() resolves credentials the standard SDK way:
        # ANTHROPIC_API_KEY -> ANTHROPIC_AUTH_TOKEN -> `ant auth login` profile.
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    # -- request building ---------------------------------------------------
    def _system_blocks(self) -> list[dict]:
        block: dict = {"type": "text", "text": SYSTEM_PROMPT}
        if self.cache_system_prompt:
            block["cache_control"] = {"type": "ephemeral"}
        return [block]

    def _request_kwargs(self, case: LoadedCase) -> dict:
        kwargs: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": self._system_blocks(),
            "messages": [{"role": "user", "content": build_user_content(case)}],
            "output_format": LLMExtraction,
            "output_config": {"effort": self.effort},
        }
        if self.model in FALLBACK_CAPABLE_MODELS:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    # -- extraction -----------------------------------------------------------
    def extract(self, case: LoadedCase) -> ProviderExtraction:
        import anthropic

        client = self._get_client()
        try:
            response = client.beta.messages.parse(**self._request_kwargs(case))
        except anthropic.AuthenticationError as exc:
            raise ProviderError(
                "Anthropic authentication failed. Set ANTHROPIC_API_KEY or run `ant auth login`."
            ) from exc
        except anthropic.PermissionDeniedError as exc:
            raise ProviderError(f"Anthropic permission denied: {exc.message}") from exc
        except anthropic.NotFoundError as exc:
            raise ProviderError(f"Model or endpoint not found ({self.model}): {exc.message}") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("Anthropic rate limit hit (SDK retries exhausted); retry shortly.") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError(f"Could not reach the Anthropic API: {exc}") from exc

        stop_reason = getattr(response, "stop_reason", None)
        if stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise ProviderRefusal(
                f"Model refused case {case.case_id} (category={getattr(details, 'category', None)}).",
                category=getattr(details, "category", None),
                explanation=getattr(details, "explanation", None),
            )
        if stop_reason == "max_tokens":
            raise ProviderTruncated(
                f"Model output for case {case.case_id} was truncated at max_tokens={self.max_tokens}. "
                "Increase max_tokens or reduce pages per request."
            )

        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise ProviderError(f"Model returned no parsable structured output for case {case.case_id}.")

        usage_obj = response.usage
        usage = TokenUsage(
            input_tokens=getattr(usage_obj, "input_tokens", 0) or 0,
            output_tokens=getattr(usage_obj, "output_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(usage_obj, "cache_creation_input_tokens", 0) or 0,
            cache_read_input_tokens=getattr(usage_obj, "cache_read_input_tokens", 0) or 0,
        )
        # response.model is the model that actually served the request (may be a fallback model).
        served_model = getattr(response, "model", None) or self.model
        return ProviderExtraction(
            medications=list(parsed.medications),
            usage=usage,
            model=served_model,
            provider=self.name,
            raw_response_id=getattr(response, "_request_id", None),
        )
