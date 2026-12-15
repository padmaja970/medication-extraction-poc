"""Provider tests: offline baseline extraction rules + Anthropic request/response handling with a fake client."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from medextract.pdf import LoadedCase, LoadedPage
from medextract.providers.anthropic_provider import AnthropicProvider, FALLBACK_BETA
from medextract.providers.heuristic_provider import HeuristicProvider, extract_from_page
from medextract.providers import ProviderRefusal, ProviderTruncated

CASES = Path(__file__).resolve().parent.parent / "cases"


# ---------------------------------------------------------------------------
# Heuristic provider
# ---------------------------------------------------------------------------
TABLE_TEXT = """Medication
Dose & Route
Frequency
Start Date
Prescriber
Status
Metformin
1000 mg oral
twice daily
01/15/2019
Elena Vasquez, MD
Active
Ibuprofen
600 mg oral
every 8 hours as
needed
01/10/2025
Elena Vasquez, MD
Active
Allergies: Sulfamethoxazole-trimethoprim (hives); penicillin (rash).
Supplements: None reported.
"""


def test_heuristic_table_rows():
    meds = extract_from_page(TABLE_TEXT, 4)
    names = [m.medication for m in meds]
    assert names == ["Metformin", "Ibuprofen"]
    met, ibu = meds
    assert (met.dose, met.frequency, met.start_date, met.prescriber, met.page, met.status) == (
        "1000 mg", "twice daily", "2019-01-15", "Elena Vasquez", 4, "active",
    )
    assert ibu.frequency == "every 8 hours as needed"
    # Allergy and supplement lines are not extracted.
    assert all("cillin" not in n for n in names)


def test_heuristic_inline_prose_and_exclusions():
    text = (
        "Patient continues methotrexate 15 mg weekly with folic acid 1 mg daily. "
        "Patient denies taking herbal supplements. Family history: mother takes methotrexate.\n"
        "Start adalimumab 40 mg subcutaneously every 2 weeks pending prior authorization; planned start date 04/15/2025."
    )
    meds = extract_from_page(text, 3)
    by_name = {m.medication.lower(): m for m in meds}
    assert "methotrexate" in by_name and by_name["methotrexate"].dose == "15 mg"
    assert "folic acid" in by_name
    assert "adalimumab" in by_name and by_name["adalimumab"].status == "requested"


def test_heuristic_provider_reports_scanned_pages_and_dedupes():
    case = LoadedCase(
        case_id="x", path=Path("x.pdf"),
        pages=[
            LoadedPage(number=1, kind="scanned", image_png=b"img"),
            LoadedPage(number=2, kind="text", text="Aspirin 81 mg once daily\nAspirin 81 mg once daily"),
        ],
    )
    result = HeuristicProvider().extract(case)
    assert result.provider == "heuristic" and result.model == "heuristic-rules-v1"
    assert result.usage.input_tokens == 0 and result.usage.output_tokens == 0
    assert [m.medication for m in result.medications] == ["Aspirin"]
    assert any("scanned pages [1]" in w for w in result.warnings)


# ---------------------------------------------------------------------------
# Anthropic provider (no network: fake SDK client)
# ---------------------------------------------------------------------------
def _fake_case():
    return LoadedCase(case_id="demo", path=Path("demo.pdf"), pages=[LoadedPage(number=1, kind="text", text="Metformin 500 mg twice daily")])


class _FakeParse:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls: list[dict] = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.response


class _FakeClient:
    def __init__(self, parse_callable):
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=parse_callable))


def _response(**overrides):
    from medextract.schema import LLMExtraction, LLMMedication

    base = SimpleNamespace(
        stop_reason="end_turn",
        stop_details=None,
        parsed_output=LLMExtraction(medications=[LLMMedication(
            medication="Metformin", name_as_written="Metformin", dose="500 mg", frequency="twice daily",
            start_date=None, prescriber=None, page=1, evidence_quote="Metformin 500 mg twice daily", status="active",
        )]),
        usage=SimpleNamespace(input_tokens=1200, output_tokens=150, cache_creation_input_tokens=900, cache_read_input_tokens=0),
        model="claude-opus-5-5",
        _request_id="req_test_123",
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


def test_anthropic_request_shape_default_opus():
    fake = _FakeParse(response=_response())
    provider = AnthropicProvider(client=_FakeClient(fake))
    result = provider.extract(_fake_case())

    kwargs = fake.calls[0]
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["max_tokens"] == 16000
    assert kwargs["output_config"] == {"effort": "high"}
    assert kwargs["fallbacks"] == "default" and kwargs["betas"] == [FALLBACK_BETA]
    # System prompt is cacheable and stable.
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kwargs["messages"][0]["role"] == "user"
    # Structured output schema comes from the Pydantic LLMExtraction model.
    assert kwargs["output_format"].__name__ == "LLMExtraction"

    assert result.provider == "anthropic"
    assert result.model == "claude-opus-5-5"
    assert result.raw_response_id == "req_test_123"
    assert result.usage.input_tokens == 1200
    assert result.usage.cache_creation_input_tokens == 900
    assert result.medications[0].medication == "Metformin"


def test_anthropic_no_fallbacks_for_haiku():
    fake = _FakeParse(response=_response(model="claude-haiku-5-5"))
    provider = AnthropicProvider(model="claude-haiku-5-5", effort="medium", client=_FakeClient(fake))
    provider.extract(_fake_case())
    kwargs = fake.calls[0]
    assert "fallbacks" not in kwargs and "betas" not in kwargs
    assert kwargs["output_config"] == {"effort": "medium"}


def test_anthropic_refusal_raises():
    resp = _response(stop_reason="refusal", stop_details=SimpleNamespace(category="bio", explanation="nope"))
    provider = AnthropicProvider(client=_FakeClient(_FakeParse(response=resp)))
    with pytest.raises(ProviderRefusal) as excinfo:
        provider.extract(_fake_case())
    assert excinfo.value.category == "bio"


def test_anthropic_truncation_raises():
    resp = _response(stop_reason="max_tokens")
    provider = AnthropicProvider(client=_FakeClient(_FakeParse(response=resp)))
    with pytest.raises(ProviderTruncated):
        provider.extract(_fake_case())


def test_anthropic_error_translation():
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(401, request=request)
    exc = anthropic.AuthenticationError("bad key", response=response, body=None)
    provider = AnthropicProvider(client=_FakeClient(_FakeParse(exc=exc)))
    with pytest.raises(Exception) as excinfo:
        provider.extract(_fake_case())
    assert "authentication failed" in str(excinfo.value).lower()


def test_anthropic_provider_through_real_sdk_serializer():
    """Exercise the real anthropic SDK request serializer + response parser over an in-memory transport."""
    import json

    import anthropic
    import httpx2

    captured: dict = {}

    def handler(request: httpx2.Request):
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        payload = {
            "id": "msg_mock", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": json.dumps({"medications": [{
                "medication": "Metformin", "name_as_written": "Metformin", "dose": "500 mg",
                "frequency": "twice daily", "start_date": None, "prescriber": None, "page": 1,
                "evidence_quote": "Metformin 500 mg twice daily", "status": "active",
            }]})}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 120, "cache_creation_input_tokens": 800, "cache_read_input_tokens": 0},
        }
        return httpx2.Response(200, json=payload, headers={"request-id": "req_mock_1"})

    client = anthropic.Anthropic(
        api_key="test-key", base_url="https://api.anthropic.com",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )
    result = AnthropicProvider(client=client).extract(_fake_case())

    assert captured["url"].endswith("/v1/messages")
    assert captured["headers"].get("anthropic-beta") == FALLBACK_BETA
    body = captured["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert body["output_config"]["effort"] == "high"
    fmt = body["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    # The generated schema is closed (additionalProperties: false) with all fields required.
    med_schema = fmt["schema"]["$defs"]["LLMMedication"]
    assert med_schema["additionalProperties"] is False
    assert set(med_schema["required"]) == {
        "medication", "name_as_written", "dose", "frequency", "start_date",
        "prescriber", "page", "evidence_quote", "status",
    }
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    # Parsed structured output + usage came back through the SDK.
    assert [m.medication for m in result.medications] == ["Metformin"]
    assert result.usage.cache_creation_input_tokens == 800
    assert result.raw_response_id == "req_mock_1"
