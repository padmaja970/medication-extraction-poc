# Architecture

The POC is a **local web application**: one Python process (`python -m medextract` / `python run.py`, optional flags `--port`, `--no-browser`, `--host`) serves a single-page frontend and a small JSON API from `127.0.0.1`, opening the browser on startup. The frontend calls the same pipeline functions the backend exposes — there is no separate command-line workflow.

## 1. One case, one request

```
                         ┌──────────────────────────────────────────────────────────┐
 case_01.pdf ──► pdf.py  │ LoadedCase: per page {number, kind: text|scanned, text|png} │
                         └───────────────────────────┬──────────────────────────────┘
                                                     │
                                     ExtractionProvider.extract(case)
                                   ┌─────────────────┴──────────────────┐
                        anthropic_provider.py                 heuristic_provider.py
                        (Claude Opus 5.5, structured          (offline regex baseline,
                         outputs, vision, fallbacks)            $0, text pages only)
                                   └─────────────────┬──────────────────┘
                                                     │ ProviderExtraction {medications[], usage, model, warnings}
                                                     ▼
                                               pipeline.py
                     ┌───────────────────────────────┼────────────────────────────────┐
                     │ normalize.py                  │ grounding.py                   │ cost.py
                     │ re-normalise every field      │ verify evidence_quote on page  │ usage × pricing.yaml
                     └───────────────────────────────┼────────────────────────────────┘
                                                     ▼
                         CaseResult ──► extraction.json · medications.csv · review.html
                                        run_summary.json ──► evaluate.py ──► eval_report.{json,md}
```

The pipeline is linear and stateless: a case PDF goes in, a `CaseResult` comes out. Nothing is shared between cases except the system prompt (which the API caches server-side across requests). The UI's **Run** button (and **Run all cases**) invokes this flow through `POST /api/cases/<id>/run`; the Evaluation tab re-runs `evaluate_case` over the saved `extraction.json` files on every visit.

## 2. Components

| Module | Responsibility |
|---|---|
| `medextract/pdf.py` | Opens the PDF with PyMuPDF. For every physical page: extract the embedded text layer, measure the largest image's coverage of the page, classify `text` vs `scanned`. Scanned pages are rasterised to PNG at 150 dpi (enough for 9–10 pt print; ~2.8k vision tokens per page). |
| `medextract/prompts.py` | `SYSTEM_PROMPT` (extraction rubric, prompt v1) and `build_user_content()` which lays pages out in order as `=== PAGE n (typed text) ===` text blocks or `=== PAGE n (scanned image) ===` + base64 PNG image blocks, followed by the extraction instruction. |
| `medextract/schema.py` | `LLMMedication` / `LLMExtraction` (the structured-output schema sent to Claude) and the output records `MedicationFinding`, `PageInfo`, `CostBreakdown`, `CaseResult`. |
| `medextract/providers/base.py` | `ExtractionProvider` interface; typed `ProviderError`, `ProviderRefusal`, `ProviderTruncated`. |
| `medextract/providers/anthropic_provider.py` | Builds and sends one `client.beta.messages.parse(...)` request per case; translates SDK errors; extracts parsed output, served model, request id and token usage. |
| `medextract/providers/heuristic_provider.py` | Offline rules baseline: table-row parser + inline `drug … dose` matcher on text-layer pages; skips scanned pages with a warning. |
| `medextract/normalize.py` | Pure functions: `normalize_dose`, `normalize_frequency`, `normalize_start_date`, `normalize_prescriber`, `normalize_medication_name`, `normalize_finding_fields`. |
| `medextract/grounding.py` | Punctuation/case/whitespace-insensitive quote search against the cited page text; returns the `CitationStatus`. |
| `medextract/cost.py` + `pricing.yaml` | Pricing table (USD per 1M tokens, dated) and `compute_cost(model, usage)`. |
| `medextract/pipeline.py` | `process_case`, `run_directory`, `write_case_outputs`, `summarise`. |
| `medextract/evaluate.py` | Gold-label loader, one-to-one matching, field scoring, distractor detection, markdown report. |
| `medextract/report.py` | Static reviewer HTML per case. |
| `medextract/synthetic.py` | Deterministic generator for the 3 synthetic PDFs (reportlab → rasterise/degrade via PIL+numpy for scans) and gold JSON. |
| `medextract/webapp.py` | Local web UI backend: `AppState` (workspace paths, case catalog, run/review/evaluation actions), JSON API handler, page-image renderer with evidence highlight, static file server, launcher (`main`). |
| `medextract/web/` | Single-page frontend with no build step or external CDN: `index.html`, `app.js` (hash-routed views: Cases, Review, Evaluation, Settings), `styles.css`. |

## 3. Web UI and API

### Screens

| View (hash route) | What it does |
|---|---|
| **Cases** (`#/cases`) | Provider/model/effort selector (persisted in `localStorage`), drag-and-drop PDF upload, case list with source + gold badges, page/scanned counts, last extraction (provider, model, medication count, cost, review progress), accuracy vs gold, per-case **Run / Re-run**, **Run all cases**, delete/clear, and **Regenerate synthetic cases**. |
| **Review** (`#/case/<id>`) | Run metadata strip, stat tiles, warnings, editable medications table with evidence quotes and citation badges, **View on page** modal (rendered PDF page with highlighted quote), **Accept / Flag** toggles, inline **Edit**, **Add medication**, **Delete**, reviewer notes, **Reset to model output**, exports (`JSON`, `CSV` — final with overlay; `Model JSON`; printable `Report`; `Open PDF`). Reviewer state autosaves to `outputs/<case>/review.json`. |
| **Evaluation** (`#/evaluation`) | Live aggregate of the evaluation harness: KPI tiles, per-case table, per-field accuracy bars, citation grounding counts, error explorer (missing/spurious/distractor hits/field errors per case). Reflects model output, not the reviewer overlay. |
| **Settings** (`#/settings`) | Workspace path, versions, Anthropic credential status + setup hints, `ANTHROPIC_BASE_URL` notice, pricing table, pipeline explainer. |

The UI only reads the JSON API below; there is no server-side session state beyond the workspace files.

### JSON API (all under `127.0.0.1`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/meta` | Version info, pricing version, UI models/efforts, credential detection, workspace path |
| GET | `/api/pricing` | Pricing table rows |
| GET | `/api/cases` | Case catalog with per-case summary (pages, scanned pages, result summary, review summary, gold evaluation summary) |
| POST | `/api/cases/upload` | `{filename, data_base64}` → validates `.pdf`, size ≤ 40 MB, `%PDF-` header, name not colliding with a synthetic case; saves to `uploads/<case_id>.pdf` |
| POST | `/api/synthetic/generate` | Rebuild `cases/` — each case as `<case_id>.pdf` + `<case_id>.gold.json` |
| GET | `/api/cases/<id>` | Detail: summary + full `extraction` + `review` overlay + gold |
| DELETE | `/api/cases/<id>` | Uploaded: delete PDF + outputs. Synthetic: clear outputs only |
| POST | `/api/cases/<id>/run` | `{provider, model?, effort?}` → runs extraction, writes outputs, rebuilds `run_summary.json`, clears stale overlay; returns updated detail + elapsed seconds |
| POST / DELETE | `/api/cases/<id>/review` | Save (validated `MedicationFinding[]` + decisions + notes) or discard the reviewer overlay |
| GET | `/api/cases/<id>/page/<n>.png?quote=…` | Renders page n (110 dpi) with the quoted evidence highlighted on text-layer pages; response header `X-Quote-Highlighted: 1|0` |
| GET | `/api/cases/<id>/pdf` | Raw PDF passthrough |
| GET | `/api/cases/<id>/download/extraction.json[?final=1]` and `…/medications.csv[?final=1]` | Structured-file download; `final=1` applies the reviewer overlay when present |
| GET | `/api/cases/<id>/report.html` | Printable static report |
| GET | `/api/evaluation` | Live evaluation report over gold-labelled cases that have results (+ `not_run` list) |

Errors are returned as `{"error": "..."}` with meaningful status codes (400 validation, 404 unknown case/page, 409 review before run / synthetic name clash, 413 upload too large, 502 provider failure). Static files are served from `medextract/web/` with a path-traversal guard and deny-by-default content types.

### Evidence highlight (`render_page_image` / `find_highlight_rects`)

For a text-layer page, the quote is tokenised and the longest token window (≤ 10 tokens) that `page.search_for()` locates is highlighted, advancing through the quote and shrinking the window down to single tokens. This handles quotes that span table cells or wrapped lines; each matched fragment gets a translucent amber rectangle (the page is rendered to PNG after drawing). Scanned pages have no text layer, so the image is returned unhighlighted and the UI labels it "verify visually".

### Workspace layout managed by the UI

```
cases/            bundled synthetic cases, PDF + gold label side by side:
                  <case_id>.pdf and <case_id>.gold.json
uploads/          PDFs uploaded through the UI (an optional <case_id>.gold.json beside a PDF is scored too)
outputs/<case_id>/   extraction.json, medications.csv, review.html, review.json
outputs/run_summary.json     rebuilt from outputs/*/extraction.json after every run/delete
.env              optional local credentials (git-ignored; loaded at startup by load_dotenv)
```

Gold lookup (`AppState.gold_for(case_id)`) simply checks for `<case_id>.gold.json` next to the case PDF; the evaluation endpoint loads every `*.gold.json` found in `cases/` and `uploads/`.

`MEDEXTRACT_WORKSPACE` relocates the workspace root; `AppState` takes explicit directories, which is how the API tests run against a temporary workspace.

## 4. The Claude request

One request per case, built in `AnthropicProvider._request_kwargs`:

| Parameter | Value | Why |
|---|---|---|
| `model` | `claude-opus-5-5` (default; chosen in the UI provider bar, or `MEDEXTRACT_MODEL`) | Highest accuracy on messy, multi-page medical documents. Structured outputs, vision, 1M context. |
| `max_tokens` | `16000` | Thinking tokens count toward the cap; 16k leaves room for thinking + JSON without needing streaming. Truncation raises `ProviderTruncated` rather than returning partial records. |
| `system` | rubric text, `cache_control: {"type": "ephemeral"}` | Stable across cases; cached prefix is shared between the 3 requests of a run (512-token minimum on Opus 5.5). |
| `messages[0].content` | page blocks, then final instruction | Typed pages as text, scanned pages as base64 PNG `image` blocks; explicit page labels so `page` citations are accurate. |
| `output_format` | `LLMExtraction` (Pydantic) → merged into `output_config.format` as a JSON schema | Schema enforced by the API: every field present, nullable where undocumented, `status` enum, `additionalProperties: false`. |
| `output_config.effort` | `high` (default; chosen in the UI provider bar, or `MEDEXTRACT_EFFORT`) | Accuracy-focused; `medium` / `low` are measured cost levers (see COST_MODEL.md). |
| `betas` + `fallbacks` | `["server-side-fallback-2026-07-01"]`, `fallbacks="default"` — only for models that support them (`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-fable-5-2/5-1`, `claude-opus-5`) | If a safety classifier declines, the API retries on Anthropic's recommended fallback model in the same call. If the final `stop_reason` is `refusal`, we raise `ProviderRefusal` with category/explanation. |
| credentials | zero-arg `anthropic.Anthropic()` | Resolves `ANTHROPIC_API_KEY` → `ANTHROPIC_AUTH_TOKEN` → `ant auth login` profile. |

No sampling parameters are sent (current models reject `temperature`/`top_p`/`top_k`). Opus 5.5 runs adaptive thinking by default; `effort` is the depth control.

**Why structured outputs instead of a prompt-and-parse-JSON loop:** schema-valid JSON is guaranteed, so there is no retry-on-bad-JSON branch; Pydantic validates the response into `LLMMedication` objects and any schema violation surfaces as a clear error. Citations (`citations.enabled`) are incompatible with `output_config.format`, so page-level evidence is modelled as explicit schema fields (`page`, `evidence_quote`) and verified in code — which also works for scanned pages.

**Why vision for scanned pages:** a page without a text layer is rendered to PNG and sent in the same request as the typed pages. The model fuses transcription and extraction in one pass, so a mixed packet is still one request. Trade-off: scanned-page quotes cannot be string-verified against a text layer, so they are labelled `unverifiable_scanned` and surfaced in the review UI with a "visually verify" badge. A local OCR engine (Tesseract / RapidOCR) could be added as an `OCRBackend` for on-prem or verification use; nothing in the pipeline assumes vision is the only option.

## 5. Post-processing (deterministic)

For every record returned by any provider:

1. **Normalise** (`normalize_finding_fields`): medication name, dose, frequency, start date (+ precision), prescriber. If the model's value changed, a note is appended to `normalisation_notes` — useful for prompt tuning and transparency.
2. **Ground** (`check_citation`): look up the cited page. Text page → search normalised `evidence_quote` in normalised page text (lower-cased, punctuation → spaces, whitespace collapsed, Unicode NFKC). Scanned page → `unverifiable_scanned`. Bad page → `page_out_of_range`.
3. **Warn**: `quote_not_found` / `page_out_of_range` add a human-readable warning to `CaseResult.warnings` and are rendered as "review" badges in `review.html`.
4. **Price**: `compute_cost(served_model, usage)` — the model that *actually served* the response (`response.model`, which may be a fallback model) is priced.

No record is silently dropped: a record with a bad citation stays in the output, flagged.

## 6. Provider interface

```python
class ExtractionProvider(ABC):
    name: str
    model: str
    @abstractmethod
    def extract(self, case: LoadedCase) -> ProviderExtraction: ...
```

`ProviderExtraction` = `medications: list[LLMMedication]`, `usage: TokenUsage`, `model: str`, `provider: str`, `warnings: list[str]`, `raw_response_id`.

Adding a provider = one class + one branch in `providers/__init__.py` + a pricing entry. The Anthropic provider is the only one that spends money; the heuristic provider implements the same contract with zero usage, which is what lets the whole harness run in CI without credentials.

## 7. Outputs

```
outputs/
├── run_summary.json                 # per-case usage + cost + totals (rebuilt from extraction.json files)
└── <case_id>/
    ├── extraction.json              # full CaseResult (records, pages, warnings, usage, cost)
    ├── medications.csv              # flat table for spreadsheets
    ├── review.html                  # static printable report
    └── review.json                  # reviewer overlay (only once a review is saved):
                                     #   {updated_at, notes, decisions[], medications[]}
```

`examples/heuristic_baseline/` holds a committed snapshot of the offline baseline run (outputs + `eval_report.json` / `eval_report.md` rendered by the evaluation module for documentation). The Evaluation tab computes the same report live from `outputs/`.

## 8. Failure handling

| Failure | Behaviour |
|---|---|
| Unknown case / page / route | HTTP 404 with a JSON error |
| Invalid run payload (provider, model, effort) | HTTP 400 |
| Review saved before extraction exists | HTTP 409 |
| Upload: wrong extension, bad base64, not a PDF, > 40 MB, synthetic name clash | HTTP 400 / 413 / 409 with a readable message shown as a toast |
| Auth / permission / model-not-found / rate limit / API error / connection error | `anthropic_provider` catches the specific SDK exception classes, re-raises `ProviderError` with an actionable message; the API returns HTTP 502 `{error}`; the UI shows an error toast and leaves previous results untouched (the run is atomic: outputs are written only after `process_case` succeeds) |
| `stop_reason == "refusal"` | `ProviderRefusal(category, explanation)` |
| `stop_reason == "max_tokens"` | `ProviderTruncated` — output is not parsed partially |
| `parsed_output is None` | `ProviderError` |
| Unknown model for pricing | `KeyError` naming `pricing.yaml` and the known models |
| Scanned page (heuristic provider) | Warning on the case result; case still succeeds |
| PDF text-layer classification edge cases | Documented thresholds in `pdf.py`: `< 40` non-whitespace chars, or a single image covering ≥ 60% of the page with `< 250` chars → `scanned` |
| Unexpected server exception | Logged to the server console with traceback; HTTP 500 `{error}` without leaking internals to the browser |

The SDK's built-in retries (2 by default) handle transient 429/5xx; the provider does not add its own retry loop. Runs are serialised by a process-wide lock.

## 9. Security and PHI posture

The POC only ever processes synthetic data, but the production path the client described (HIPAA-grade, Day 60 milestone) shapes several decisions:

- **Localhost only, no PHI in logs or filenames.** The server binds to `127.0.0.1`; request logging is disabled so URLs, case ids and quotes do not end up in console logs. `uploads/` and `outputs/` are git-ignored, as is `.env`. PDF content never leaves the machine except in the model request you explicitly trigger.
- **Credentials only from the environment / SDK profile / local `.env`.** `.env.example` ships empty; `.env` and `.env.*` are git-ignored; values are never printed or returned by the API (the meta endpoint only reports whether credentials were *detected*).
- **Untrusted text is always escaped.** Every medication field, quote, filename and warning is inserted into the DOM through an HTML-escaping helper; static file names are whitelisted against path traversal; uploads must pass extension, base64, size ≤ 40 MB, `%PDF-` magic and PyMuPDF parse checks before being stored.
- **Data-handling at the model provider.** Production would run under a signed BAA with zero data retention or a no-training agreement — the same requirement the client listed for Day 60. The structured-output request is stateless; no conversation history is stored by the app. Prompt caching (`cache_control: ephemeral`) is opt-in via `cache_system_prompt` and caches only the static rubric text, never documents (a document prefix would only be cached if marked; we do not mark user content).
- **What production adds:** per-user authn/authz, tenant isolation, encryption at rest (S3/KMS or DB TDE) and in transit (HTTPS), append-only audit log of who viewed/extracted/edited which case, retention/deletion schedule, secrets manager, least-privilege model API keys, and a network egress allowlist. The review UI here is a single-user local tool and the seed for the adjuster/reviewer screens — not yet a multi-user production app.
- **Nothing is inferred.** Missing values stay `null`; every record shows whether its citation was verified, unverifiable (scanned), flagged, or entered by a reviewer, so a human knows exactly where to look.
- **Reviewer edits are an overlay.** The model output in `extraction.json` is never mutated by review actions, keeping an auditable separation between machine output and human corrections (`review.json`).

## 10. Test strategy (62 tests + UI smoke test)

- **Pure functions** — every normaliser, grounding matcher, cost formula (including cache-write/read rates and TTL variants), evaluator semantics (alias, null handling, one-to-one matching, distractors).
- **Synthetic generation** — gold labels are checked to be self-consistent: canonical normalised form, valid page numbers, expected 24 records, case 2 has the expected scanned/typed page pattern, case 3 contains the superseded notice and partial date.
- **PDF layer** — real PyMuPDF on the committed synthetic PDFs: page kinds, PNG rendering of scanned pages, ASCII-clean text layer, content-block ordering.
- **Provider layer without network** — `AnthropicProvider` is tested twice: with a fake client object (request kwargs, fallback gating by model, refusal/truncation/auth errors, usage mapping) and through the **real anthropic SDK serializer** over an in-memory `httpx2.MockTransport`, asserting the wire body (model, `fallbacks`, `output_config.effort`, JSON schema with `additionalProperties: false`, cache_control, beta header) and that `parsed_output` + usage come back correctly.
- **Pipeline** — scripted provider exercises normalisation, all citation statuses, warnings, and cost propagation; the offline provider runs end-to-end on the generated PDFs and writes every output file.
- **Web API** (`tests/test_webapp.py`) — spins the real server on an ephemeral port against a temporary workspace and exercises: static assets + traversal blocking, meta, case listing, upload validation (bad type/base64/size/synthetic clash, valid upload with sanitised name), running cases, error statuses, reviewer overlay roundtrip (validation, save, exports with/without overlay, re-run clears overlay, delete overlay), page-image rendering with and without highlight (text vs scanned vs out-of-range), evaluation endpoint before/after runs, delete/regenerate, and the `.env` loader.
- **UI smoke test** (`scripts/ui_smoke.mjs`) — drives the live UI in headless Chrome over the DevTools protocol: cases list, review page, accept toggle (autosave), inline edit, add + delete record, evidence page viewer modal, reset overlay, run button, evaluation page, settings page — failing on any page exception or console error. Last run: 13 checks, no page errors.
- **Report** — HTML escaping of untrusted quote text (XSS-safe).

## 11. Reproducibility notes

- Synthetic cases are deterministic in content (fixed seeds for scan noise): regenerating reproduces identical gold labels, and the PDFs differ only in embedded creation timestamps/IDs.
- Every output embeds `prompt_version` and `pricing_version`.
- Claude responses are not cached to disk; re-running the live provider calls the API again and re-measures usage. (A response-cache keyed by PDF hash + model + prompt version would be a straightforward addition for prompt iteration.)
