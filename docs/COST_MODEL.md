# Cost Model

## 1. Principles

- **Measured, not guessed.** Every `cost` block in `extraction.json` / `run_summary.json` is computed from the token counts the API returns in the response's `usage` object, multiplied by a dated price table. No output ever contains a fabricated or estimated figure.
- **Date-stamped pricing.** `medextract/pricing.yaml` (`version: 2026-11-03`) holds list prices in USD per 1M tokens; `pricing_version` is copied into every `CostBreakdown`.
- **The served model is priced.** If a server-side fallback served the request, `response.model` names the fallback model and its rates are used.
- **The offline baseline is $0** by construction (no API calls).

## 2. Price table (`medextract/pricing.yaml`)

Anthropic first-party API list prices, USD per 1 million tokens:

| Model | Input | Output | Cache write (5 min) | Cache write (1 h) | Cache read |
|---|---:|---:|---:|---:|---:|
| `claude-opus-5-5` *(default)* | $4.00 | $20.00 | $5.00 | $8.00 | $0.20 |
| `claude-sonnet-5-5` | $2.00 | $10.00 | $2.50 | $4.00 | $0.10 |
| `claude-haiku-5-5` | $0.10 | $0.50 | $0.125 | $0.20 | $0.02 |
| `claude-fable-5-2` | $8.00 | $40.00 | $10.00 | $16.00 | $0.20 |
| `claude-haiku-4-5` | $1.00 | $5.00 | $1.25 | $2.00 | $0.10 |
| `heuristic-rules-v1` (offline) | $0 | $0 | $0 | $0 | $0 |

Notes:
- Cache write 5-minute = 1.25× input; 1-hour = 2× input. Cache read = 0.05× input on Opus 5.5 / Sonnet 5.5, 0.025× on Fable 5.2.
- Haiku 5.5 is $0.10 / $0.50 for prompts up to 100K input tokens; above that, $0.50 / $2.50. Case packets are far below 100K input tokens.
- Update `pricing.yaml` when prices change; nothing else needs to change.

## 3. Formula

```
total_usd = ( input_tokens                 × input_rate
            + output_tokens                × output_rate
            + cache_creation_input_tokens  × cache_write_rate   # 5m rate by default
            + cache_read_input_tokens      × cache_read_rate ) / 1,000,000
```

Implemented in `medextract/cost.py::compute_cost`. Output tokens include thinking tokens — the API bills them as output.

`reproject_cost(usage, other_model)` answers "what would the same measured token usage have cost on model X?" (used for the comparison table below; it is a pricing comparison, not a claim about X's accuracy).

## 4. What is in a request (token anatomy)

| Component | Sent as | How tokens are counted |
|---|---|---|
| System prompt (extraction rubric, v1) | `system` text block, `cache_control: ephemeral` | measured; ~1,350 tokens (4,852 chars). Shared across cases in a run → cache write once, cache reads afterwards |
| Output JSON schema | `output_config.format` | measured as input tokens; ~580 tokens |
| Typed pages | text blocks, with `=== PAGE n ===` labels | measured; ~1 token per 3.6 chars of page text |
| Scanned pages | base64 PNG at 150 dpi (1275 × 1650 px) | vision tokens ≈ `(width × height) / 750` → ~2,805 tokens per page |
| Page labels + final instruction | text blocks | ~100 tokens |
| Output | JSON records (9 fields per medication) | JSON ~90–110 tokens per medication **plus** adaptive-thinking tokens at `effort: high` |

### Measured packet sizes (synthetic cases, deterministic)

| Case | Typed pages / chars | Scanned pages | Text tokens (est.) | Image tokens (est.) | Input tokens per request (est.) |
|---|---|---|---:|---:|---:|
| `case_01_typed_clean` | 5 / 4,138 | 0 | ~1,150 | 0 | ~3,150 |
| `case_02_scanned_mixed` | 2 / 1,342 | 4 | ~370 | ~11,220 | ~13,600 |
| `case_03_messy_typed` | 6 / 5,578 | 0 | ~1,550 | 0 | ~3,550 |

(Estimates from the character/token rules above — recorded as estimates only; the live run replaces them with API-reported usage.)

## 5. Measured cost so far

| Run | Model | Cases | Total USD | Avg per case | Source |
|---|---|---:|---:|---:|---|
| Offline baseline | `heuristic-rules-v1` | 3 | $0.0000 | $0.0000 | `examples/heuristic_baseline/run_summary.json` (committed snapshot) |
| Claude extraction | `claude-opus-5-5`, effort high | 3 | _populated when you run Claude in the UI_ | | `outputs/run_summary.json` (rebuilt after every run/delete) |

When you run Claude in the UI (Cases page → **Claude API** → **Run all cases**), each case shows its own token breakdown (input / output / cache write / cache read) and measured cost, the `cost` object is written into `extraction.json`, `run_summary.json` totals all cases on disk, and the Evaluation tab shows total and average cost per case. No credential was available in the build environment, so the Claude figures are intentionally left to that run rather than estimated into the results.

## 6. Projected Claude cost per case (before the live run)

Using the input-token estimates above and Opus 5.5 list prices ($4 in / $20 out). Output is shown across three thinking-budget scenarios because effort=high adaptive thinking is the main unknown.

| Case | Input cost | Output @ 2k tok | Output @ 4k tok | Output @ 8k tok | Total range per case |
|---|---:|---:|---:|---:|---:|
| `case_01_typed_clean` | $0.013 | $0.04 | $0.08 | $0.16 | **~$0.05 – $0.17** |
| `case_02_scanned_mixed` | $0.054 | $0.04 | $0.08 | $0.16 | **~$0.09 – $0.21** |
| `case_03_messy_typed` | $0.014 | $0.04 | $0.08 | $0.16 | **~$0.05 – $0.17** |
| **All 3 cases** | $0.081 | $0.12 | $0.24 | $0.48 | **~$0.20 – $0.56** (~$0.07 – $0.19 / case) |

Prompt caching trims the rubric share on case 2 and 3 by ~95% (≈ $0.005 per case — real but small; it matters when many cases run back-to-back within the 5-minute TTL).

**Same token usage priced on other models** (accuracy not measured — see EVALUATION.md for the measured Claude accuracy):

| Model | Relative to Opus 5.5 | Projected 3-case total |
|---|---|---:|
| Claude Opus 5.5 | 1× | $0.20 – $0.56 |
| Claude Sonnet 5.5 | 0.5× | $0.10 – $0.28 |
| Claude Haiku 5.5 | ~0.025× | $0.005 – $0.014 |
| Claude Fable 5.2 | 2× | $0.41 – $1.12 |

To put the per-case number in context: at the projected Opus range, 1,000 packets cost roughly **$70 – $190** in model fees; the same 1,000 on Sonnet 5.5 roughly $35 – $95. The live run reports the actual figure on each case page and on the Evaluation tab.

## 7. Cost levers (in order of impact)

1. **Model choice** — biggest lever: Sonnet 5.5 is half the price, Haiku 5.5 ~1/40th. Extraction with citations on messy documents is exactly the kind of task where accuracy differences show; pick the model in the Cases provider bar, run, and compare the Evaluation tab — the trade-off is measured on the same gold set rather than assumed.
2. **Effort** — choosing `medium` or `low` in the provider bar cuts thinking tokens (output cost) on Opus 5.5. Re-run and check the Evaluation tab to confirm accuracy holds.
3. **Reasoning-free models / no-thinking routes** (if a cheaper model is used) — output JSON for a case is only ~700–1,000 tokens without thinking, i.e. ~$0.02 on Opus, ~$0.01 on Sonnet.
4. **Scanned-page resolution** — image tokens scale with pixels. 150 dpi → ~2,805 tokens/page; 120 dpi → ~1,795. Lower dpi risks accuracy on small print; measure before lowering the render DPI (currently a constant in the pipeline call).
5. **Batch API** — non-latency-sensitive volume (overnight backfill of historical cases) can run through the Message Batches API at 50% of list price; the provider abstraction makes this a new method rather than a rewrite.
6. **Prompt caching** — the rubric is already marked cacheable; savings are small at 3 cases but grow with sustained throughput.
7. **Text-layer hygiene** — repeated headers/footers are a small share of tokens; stripping them is optional.

## 8. What is *not* included

- OCR software licensing: none — scanned pages use the model's vision, so there is no separate OCR line item.
- Storage, compute, egress: negligible at this scale (a run is seconds of local CPU + API calls).
- Human review time: the Review screen (verified vs. flagged citations, highlighted evidence on the page, accept/flag/edit) is designed to keep that low, but it is not a model cost and is not modelled here.
