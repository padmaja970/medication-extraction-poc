import pytest

from medextract.cost import compute_cost, load_pricing, price_for, reproject_cost
from medextract.schema import TokenUsage


def test_pricing_file_loads_and_has_expected_models():
    table = load_pricing()
    assert "claude-opus-5-5" in table.models
    assert "claude-sonnet-5-5" in table.models
    assert "claude-haiku-5-5" in table.models
    assert table.version


def test_opus_cost_calculation():
    usage = TokenUsage(input_tokens=10_000, output_tokens=2_000)
    cost = compute_cost("claude-opus-5-5", usage)
    # $4 / 1M input, $20 / 1M output
    assert cost.input_usd == pytest.approx(0.04)
    assert cost.output_usd == pytest.approx(0.04)
    assert cost.total_usd == pytest.approx(0.08)


def test_cache_tokens_are_priced():
    usage = TokenUsage(
        input_tokens=1_000,
        output_tokens=500,
        cache_creation_input_tokens=2_000,
        cache_read_input_tokens=8_000,
    )
    cost = compute_cost("claude-opus-5-5", usage)
    assert cost.cache_write_usd == pytest.approx(2_000 * 5.00 / 1e6)
    assert cost.cache_read_usd == pytest.approx(8_000 * 0.20 / 1e6)
    expected = (1_000 * 4.00 + 500 * 20.00 + 2_000 * 5.00 + 8_000 * 0.20) / 1e6
    assert cost.total_usd == pytest.approx(expected)


def test_cache_ttl_1h_uses_higher_write_rate():
    usage = TokenUsage(cache_creation_input_tokens=1_000_000)
    cost_5m = compute_cost("claude-opus-5-5", usage, cache_ttl="5m")
    cost_1h = compute_cost("claude-opus-5-5", usage, cache_ttl="1h")
    assert cost_5m.total_usd == pytest.approx(5.00)
    assert cost_1h.total_usd == pytest.approx(8.00)


def test_offline_model_is_free():
    cost = compute_cost("heuristic-rules-v1", TokenUsage(input_tokens=123, output_tokens=45))
    assert cost.total_usd == 0.0


def test_unknown_model_raises_with_helpful_message():
    with pytest.raises(KeyError) as excinfo:
        price_for("no-such-model")
    assert "pricing.yaml" in str(excinfo.value)


def test_reproject_cost_uses_other_model_rates():
    usage = TokenUsage(input_tokens=10_000, output_tokens=2_000)
    opus = reproject_cost(usage, "claude-opus-5-5")
    sonnet = reproject_cost(usage, "claude-sonnet-5-5")
    haiku = reproject_cost(usage, "claude-haiku-5-5")
    assert opus.total_usd == pytest.approx(0.08)
    assert sonnet.total_usd == pytest.approx(0.04)
    assert haiku.total_usd == pytest.approx(0.002)
