# Medication Extraction POC — Medical Document AI for Health Insurance

A **local web app** that reads a prior-authorization case packet (typed **and** scanned PDFs) and pulls out every medication — **medication, dose, frequency, start date, prescriber and page number** — into a structured file, with tests, setup instructions and a measured AI cost per case.

Upload PDFs, run extraction with **Claude Opus 5.5** (`claude-opus-5-5`) or the offline rules baseline ($0), review each record against the highlighted source page, accept/flag/edit/add corrections, export JSON/CSV, and watch accuracy and cost update live on the Evaluation tab. No command-line workflow — one command starts the local server and opens the browser.

![How a case flows through MedExtract](docs/images/00-pipeline-overview.svg)

> **Client's 3 sample PDFs:** they are only sent to shortlisted candidates, so the repo ships **3 self-authored synthetic packets** with gold labels (every page stamped `SYNTHETIC — NOT REAL PHI`): typed-clean, scanned/mixed and messy-typed, 24 gold records over 17 pages (4 scanned). When the real PDFs arrive, drag them onto the Cases page — no code changes.

## What's included

- **Web UI** — Cases (provider/model selector, drag-and-drop upload, run), Review (editable findings, accept/flag, inline edit, add/delete, reviewer notes, evidence page viewer with the quote highlighted, JSON/CSV/report exports), Evaluation (precision, recall, field accuracy, citation grounding, error explorer, cost), Settings (credentials, pricing). Screenshots: [docs/images/](docs/images/).
- **Two providers** — Claude API via one structured-output request per case (schema enforced by the API, vision for scanned pages, refusal fallbacks, cached rubric), and an offline rules baseline for $0 runs and tests.
- **Trustworthy output** — every record carries a verbatim `evidence_quote` verified against the cited page; dose, frequency, ISO date, prescriber and name are re-normalised in code; missing values stay `null`. Reviewer edits live in a separate overlay (`review.json`) and never overwrite the model output.
- **Measured cost** — token usage from every API response is priced from the dated [pricing.yaml](medextract/pricing.yaml); shown per case and in totals.
- **Tests** — 62 `pytest` tests + a headless-Chrome UI smoke test ([scripts/ui_smoke.mjs](scripts/ui_smoke.mjs), 13 checks).
- **Docs** — illustrated walkthrough plus spec, architecture, cost model and evaluation ([docs/README.md](docs/README.md)).

## Quickstart

Prerequisites: Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python -m medextract     # starts the UI at http://127.0.0.1:8765 and opens your browser
uv run pytest                   # 62 tests
```

- The app binds to `127.0.0.1` only; optional flags `--port`, `--no-browser`, `--host`.
- **No API key needed to explore:** the Cases page defaults to the **Offline baseline ($0)**.
- **To use Claude:** copy `.env.example` → `.env` in the project folder (git-ignored, loaded at startup) and set `ANTHROPIC_API_KEY=…`, then restart and choose **Claude API** — or export the variable, or authenticate once with `ant auth login`. If `ANTHROPIC_BASE_URL` is set in your shell, the UI warns that requests will go to that endpoint instead of `api.anthropic.com`.
- **Locked-down machine where `.venv` binaries are blocked?** Install deps into a local folder once and use the launcher (`python run.py` looks for `./.deps`, `$MEDEXTRACT_DEPS` or a sibling `medextract-local-deps` folder):

```bash
uv pip install --target .deps --python "$(python -c 'import sys;print(sys.executable)')" \
    "anthropic>=1.0" "pydantic>=2.7" "pymupdf>=1.24" "pyyaml>=6.0" "pillow>=10.0" "pytest>=8.0" "reportlab>=4.1"
python run.py && python -m pytest
```

## Results

Measured on the synthetic set (the Evaluation tab recomputes this live; snapshot in [examples/heuristic_baseline/](examples/heuristic_baseline/)):

| Provider | Found (TP / FP / FN) | Precision | Recall | End-to-end exact (of 24) | Cost |
|---|---|---|---|---|---:|
| Offline rules baseline | 21 / 0 / 3 | 1.00 | 0.88 | **33.3%** (8/24) | $0.0000 |
| Claude Opus 5.5 | _run it in the UI → Evaluation tab_ | | | | measured per case |

The baseline's misses are the point of the POC: it cannot read scanned pages, keeps the superseded historical doses, loses wrapped phrases and misses `requested` vs `active` status. Full breakdown: [docs/EVALUATION.md](docs/EVALUATION.md).

## Using your own case PDFs

1. Launch the app, choose **Claude API** (or the baseline) and drag the PDFs onto the Cases page.
2. Click **Run all cases**, open **Review**, check each quote with **View on page**, accept/flag/edit/add as needed.
3. Download **JSON** / **CSV** from the Review page. To score a case, put a `<case_id>.gold.json` next to its PDF (same format as the bundled gold files).

Uploaded PDFs live in `uploads/`, results in `outputs/<case_id>/`. No gold label → the case simply isn't scored.

## Project layout

```
medication-extraction-poc/
├── medextract/
│   ├── webapp.py              # local UI backend: stdlib HTTP server, JSON API, evidence page renderer
│   ├── web/                   # single-page frontend (no build step, no CDN): index.html, app.js, styles.css
│   ├── pdf.py · prompts.py · schema.py      # page load, extraction rubric, structured-output schema
│   ├── providers/             # anthropic_provider.py (Claude) · heuristic_provider.py (offline baseline)
│   ├── normalize.py · grounding.py · cost.py + pricing.yaml
│   ├── pipeline.py · evaluate.py · report.py
│   └── synthetic.py           # deterministic generator for the 3 synthetic cases + gold labels
├── cases/                     # 3 synthetic cases: <case_id>.pdf + <case_id>.gold.json
├── examples/heuristic_baseline/   # committed snapshot of the offline baseline run
├── tests/                     # 62 pytest tests (incl. web API against a live local server)
├── scripts/ui_smoke.mjs       # headless-Chrome end-to-end UI test
├── docs/                      # WALKTHROUGH.md (illustrated) + spec, architecture, cost, evaluation + images/
├── run.py · conftest.py · pyproject.toml · uv.lock · .env.example · .gitignore
└── uploads/ · outputs/        # created at runtime by the UI (git-ignored)
```

## Documentation

| Document | What it covers |
|---|---|
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | **Illustrated walkthrough** — how it works screen by screen, with numbered images |
| [docs/EXTRACTION_SPEC.md](docs/EXTRACTION_SPEC.md) | Field definitions, inclusion/exclusion rules, normalisation, worked examples, open questions for the client |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, Claude request, JSON API, grounding, security/PHI posture, testing |
| [docs/COST_MODEL.md](docs/COST_MODEL.md) | Pricing, formula, token anatomy, measured vs projected cost, levers |
| [docs/EVALUATION.md](docs/EVALUATION.md) | Dataset, scoring method, results, error analysis, limitations |
| [docs/README.md](docs/README.md) | Documentation index and image list |

## Limitations and next steps

| Now (POC) | Next (90-day plan) |
|---|---|
| Synthetic records only; 3 packets | **Day 30:** run on the client's real PDFs; expand to ~30 labelled cases |
| Scanned quotes are visually verified only | **Day 45:** second-pass quote check for scanned pages, per-field confidence, accuracy on the labelled set |
| Single-user local UI, no auth | **Day 60:** auth, encryption, audit log, no-training model agreement, production persistence |
| Extraction only, no rules engine | **Day 60–90:** clinical rules layer (medication rules first), adjuster + reviewer screens built out from this review UI, supervised pilot |
