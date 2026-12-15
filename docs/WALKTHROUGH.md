# How MedExtract works — illustrated walkthrough

MedExtract is a **local web app** that turns prior-authorization case packets (typed, scanned or mixed PDFs) into a reviewed, structured medication list — with a page-level citation for every record and a measured AI cost per case.

This guide walks through the whole flow in order of use. Every screenshot is a real capture of the running app on the three bundled synthetic cases. They were captured with the **Offline baseline ($0)** provider so anyone can reproduce them without an API key; switching to **Claude API** runs the same flow and additionally shows real token counts and cost on every case.

![How a case flows through MedExtract](images/00-pipeline-overview.svg)

*Figure 0 — Pipeline overview: per-page load → one Claude structured-output request → deterministic checks → outputs → live evaluation against gold labels.*

---

## 1. Launch and open the Cases page

Start the app (`python run.py`, or `uv run python -m medextract` on a normal `uv sync` setup). Your browser opens on the **Cases** page.

![Cases page](images/01-cases-page.png)

*Figure 1 — Cases page: provider bar, upload area and case list (after running the offline baseline on the 3 synthetic cases).*

Three areas, top to bottom:

- **Provider bar** — choose *Claude API* or *Offline baseline ($0)*, the model (Claude Opus 5.5 by default, Sonnet 5.5, Haiku 5.5) and reasoning effort. Choices persist in the browser. **Run all cases** executes the whole list.
- **Add case PDFs** — drag-and-drop or browse. Up to 40 MB per PDF; each file becomes one case in `uploads/`, named after its file. Typed, scanned and mixed packets are all accepted.
- **Case list** — one row per case: source and gold-label badges, page count and which pages are scanned, the last extraction (provider, model, medication count, cost, review progress), accuracy against gold labels, and actions (**Review**, **Re-run**, clear/delete). **Regenerate synthetic cases** rebuilds the bundled PDFs and their `.gold.json` labels.

The bundled **synthetic cases** (fictional patients; every page stamped `SYNTHETIC — NOT REAL PHI`):

| Case | Pages | Layout | Stresses | Gold meds |
|---|---|---|---|---:|
| `case_01_typed_clean` | 5 | typed | clean tables + narrative notes, requested drug, missing start date, allergy/family/denial distractors | 9 |
| `case_02_scanned_mixed` | 6 | pages 1, 2, 3, 5 scanned images; 4, 6 typed | vision reading of degraded scans in the same PDF as typed pages, pharmacy fill history, month-precision date, duplicates across pages | 7 |
| `case_03_messy_typed` | 6 | typed, messy | two-column note, superseded historical med list with outdated doses, "Not documented" start date, OTC med, more distractors | 8 |

## 2. Run extraction

Select a provider and click **Run** on a case (or **Run all cases**). For each PDF:

1. **Per-page load** — a page with an embedded text layer is sent as numbered text. An image-only page is rendered to a PNG at 150 dpi and sent as an image block to the model's vision. A mixed packet is handled page by page inside the same request.
2. **One structured-output request** — Claude reads every page against a fixed extraction rubric and must answer in the JSON schema the API enforces: `medication`, `name_as_written`, `dose`, `frequency`, `start_date`, `prescriber`, `page`, `evidence_quote`, `status`. The rubric is cached across cases; server-side refusal fallbacks are enabled.
3. **Deterministic post-processing** — dose, frequency, ISO start date (with day/month precision), prescriber and drug name are re-normalised in code; `evidence_quote` is verified against the cited page text; token usage is priced from the dated `pricing.yaml`.
4. **Writing results** — `extraction.json`, `medications.csv`, `review.html`, `run_summary.json` are written under `outputs/<case_id>/`; the case row updates with provider, medication count, measured cost and accuracy.

## 3. Review a case

Click **Review** on a case to open its review page.

![Review page](images/02-review-page.png)

*Figure 2 — Review page for `case_02_scanned_mixed` after a baseline run: the warning shows the offline baseline skipped the scanned pages.*

From top to bottom:

- **Header & badges** — case id, source (Synthetic / Uploaded), gold-labelled or not, page count and scanned page numbers. Actions: run again, open the source PDF, download JSON/CSV, printable report.
- **Run metadata** — provider + model, prompt version, timestamp, tokens in/out, cache write/read, measured AI cost.
- **Warnings** — e.g. unverified citations, or the baseline warning shown above.
- **Stat tiles** — medications, verified citations, scanned-page citations to check visually, records needing review, reviewer progress, cost.
- **Medications table** — the six work-sample fields plus evidence:

| Column | Meaning |
|---|---|
| Medication | generic name; "as written" shown when different; "normalised in code" marker when deterministic post-processing changed the model's value |
| Dose / Frequency / Start date / Prescriber | canonical values; `—` means not documented (`null`), never guessed; partial dates show their precision (e.g. "month precision") |
| Page | 1-based physical page of the cited evidence |
| Status | `active` (green) · `discontinued` (amber) · `requested` (blue) · `unknown` (grey) |
| Evidence & citation | the verbatim quote plus a grounding badge (see below) and **View on page** |

**Citation badges**

| Badge | Meaning |
|---|---|
| **verified on page text** | the quote was found verbatim on the cited text-layer page |
| **scanned · verify visually** | the cited page is an image with no text layer — the model read it from the page image; check visually |
| **quote not found — review** | text page exists but the quote was not located — flagged |
| **page out of range — review** | cited page does not exist — flagged |
| **reviewer entry** | record edited or added by a human reviewer in the overlay |

## 4. Check the evidence on the page

Click **View on page** on any record. The cited PDF page is rendered and the quoted evidence is highlighted.

![Evidence viewer with highlighted quote](images/03-evidence-viewer-highlighted.png)

*Figure 3 — Evidence viewer for Methotrexate (case 1, page 2): every fragment of the quoted table row is highlighted on the actual page.*

The highlight works on text-layer pages by locating the longest fragments of the quote that can be found on the page (so quotes spanning table cells or wrapped lines still light up). A scanned page has no text layer, so its image opens unhighlighted with a note asking for a visual check — the same distinction the `scanned · verify visually` badge makes.

## 5. Correct and sign off — the reviewer overlay

The right-hand **Review** column turns the table into a correction screen:

![Reviewer overlay with accept, flag and inline edit](images/04-reviewer-corrections.png)

*Figure 4 — Reviewer overlay on `case_03_messy_typed`: row 1 accepted (green), row 2 flagged (amber), row 3 open in inline edit mode; changes autosave.*

- **Accept / Flag** — toggle a decision per record (row tinted green / amber).
- **Edit** (pencil) — edit any field inline: medication, dose, frequency, start date, prescriber, page (validated), status, evidence quote. Saving marks the record as a reviewer entry (`manual`).
- **Delete** (trash) — remove a spurious record.
- **Add medication** — add a record the model missed.
- **Reviewer notes** — free text for the adjuster.
- Everything **autosaves** to `outputs/<case_id>/review.json` (see the "Review saved" indicator and the *Reviewer overlay active* badge). **Reset to model output** discards the overlay; re-running extraction starts fresh.

The model output in `extraction.json` is never overwritten: the reviewer overlay is a separate file. Exports on the header follow the same rule — **JSON** / **CSV** download the final version (overlay applied when it exists), while **Model JSON** always downloads the untouched model output.

## 6. Scanned pages

When a page has no usable text layer it is rendered to an image and sent to the model's vision in the same request as the typed pages.

![Scanned page example](images/05-scanned-page-example.jpg)

*Figure 5 — A scanned page as the model receives it: page 2 of `case_02_scanned_mixed` rendered at 150 dpi (skew, noise and fax stamp included; top portion of the page shown).*

Because there is no text layer, a quote from a scanned page cannot be string-verified in code — such records are labelled `unverifiable_scanned` ("scanned · verify visually") instead of being claimed as verified. The offline baseline cannot read image-only pages at all, which is why it scores 0% on this case (it only sees the two typed pages); Claude's vision reads the scans directly. No separate OCR engine is needed.

## 7. Evaluation — accuracy and cost against gold labels

Open the **Evaluation** tab. It scores each case's `extraction.json` against its gold label (`<case_id>.gold.json`, stored beside the PDF in `cases/`).

![Evaluation page](images/06-evaluation-page.png)

*Figure 6 — Evaluation tab for the offline baseline run: KPIs, per-case results, field accuracy, citation grounding and the error explorer with one case expanded.*

- **End-to-end exact** — gold records that were matched with all six fields correct ÷ all gold records (the headline number). **Record exact** — same, but over matched records only.
- **Precision / Recall** — record-level: TP matched pairs, FP predictions with no gold counterpart, FN gold records not found.
- **Total AI cost / avg per case** — measured from API usage (the baseline is $0; a Claude run shows its real cost here).
- **Distractor hits** — allergy, family-history, denied or supplement entities wrongly output as medications.
- **Per-case results** — click a case name to jump to its review page.
- **Field accuracy** — dose, frequency, start date, prescriber, page, status on matched records.
- **Citation grounding** — counts of verified / quote not found / unverifiable scanned / page out of range.
- **Error explorer** — expand a case to see missing and spurious records, distractor hits, and a predicted-vs-expected table for every field error.

Scores are computed live from the model output; the reviewer overlay is not scored. Baseline result on the synthetic set: **33.3% end-to-end exact** (8 of 24 records), precision 1.00, recall 0.88 — the errors come from unreadable scans, the superseded historical list, wrapped lines and `requested` vs `active` status. Running the same set with Claude API fills the second row of the results table with its measured accuracy and cost.

## 8. Settings

![Settings page](images/07-settings-page.png)

*Figure 7 — Settings: workspace and versions, Anthropic credential status with setup hints, model pricing table, pipeline summary.*

This page shows where the workspace lives, the prompt and pricing versions, whether Anthropic credentials were detected (and how to add them via `.env` or `ant auth login`), the dated per-million-token price table used for every cost figure, and a six-step summary of the pipeline. It also warns if `ANTHROPIC_BASE_URL` is set in the environment (requests would go to that endpoint instead of `api.anthropic.com`).

## 9. What is written to disk

```
cases/                         bundled synthetic cases: <case_id>.pdf + <case_id>.gold.json
uploads/                       PDFs uploaded through the UI (optional <case_id>.gold.json beside one)
outputs/
├── run_summary.json           per-case token usage + cost + totals (rebuilt after every run/delete)
└── <case_id>/
    ├── extraction.json        the structured file (model output) — see README for a sample record
    ├── medications.csv        flat table for spreadsheets
    ├── review.html            static printable report
    └── review.json            reviewer overlay: decisions, edits, notes (only after a review is saved)
```

Each medication record in `extraction.json` carries: `medication`, `name_as_written`, `dose`, `frequency`, `start_date`, `start_date_precision`, `prescriber`, `page`, `evidence_quote`, `status`, `normalisation_notes`, `citation_status`; the case file also has `pages`, `warnings`, `usage` and `cost`.

## 10. Using your own case packets

1. Launch the app and choose **Claude API** (or **Offline baseline**).
2. Drag your PDFs onto the **Cases** page.
3. Click **Run all cases**; each case shows its provider, medication count and measured cost.
4. Open **Review**: check each quote with **View on page**, accept/flag, edit or add records.
5. Download **JSON** or **CSV** for the final structured file.
6. Optionally place a `<case_id>.gold.json` next to a PDF (same format as the bundled gold files) and the **Evaluation** tab scores that case too.

## Where to read more

| Document | What it covers |
|---|---|
| [EXTRACTION_SPEC.md](EXTRACTION_SPEC.md) | Field definitions, inclusion/exclusion rules, normalisation rules, worked examples, open questions for the client |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, the Claude request, JSON API, evidence highlighting, security/PHI posture, test strategy |
| [COST_MODEL.md](COST_MODEL.md) | Pricing table, cost formula, token anatomy, measured vs projected cost, cost levers |
| [EVALUATION.md](EVALUATION.md) | Dataset, scoring methodology, results, error analysis, threats to validity |
| [../README.md](../README.md) | Quickstart, results, project layout |
