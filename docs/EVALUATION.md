# Evaluation

## 1. Dataset

The client's three synthetic work-sample PDFs are not public, so the POC ships with three self-authored synthetic packets (`cases/`), each stored beside its gold label (`cases/<case_id>.gold.json`), generated deterministically by `medextract/synthetic.py`. Every page is stamped `SYNTHETIC CASE | NOT REAL PHI | GENERATED FOR EVALUATION ONLY`; all names, IDs, providers and phone numbers are invented.

| Case | Pages | Page types | Gold meds | Distractors | What it tests |
|---|---|---:|---:|---:|---|
| `case_01_typed_clean` | 5 | all typed | 9 | 4 | Requested drug with planned start; current med list table; progress note with wrapped lines; prior-therapy table + prose trial with no start date; allergies, denied substances, family-history mention |
| `case_02_scanned_mixed` | 6 | **scanned: 1, 2, 3, 5**; typed: 4, 6 | 7 | 2 | Vision reading of degraded scans (≈0.5–0.9° skew, contrast loss, sensor noise, fax stamp) mixed with typed pages; pharmacy "first fill" history; month-precision date (`07/2023`); same drugs repeated on 4 pages with different authority |
| `case_03_messy_typed` | 6 | all typed | 8 | 5 | Two-column note; **superseded** 2022 med list with outdated doses; "Not documented" start date; OTC medication with no prescriber; dose-increase sentence that is not a start date; supplement, allergy, family-history, denied and never-started distractors; pharmacy summary |

Gold labels (`cases/<case_id>.gold.json`, beside the PDF) store the canonical answer for each record — medication (+ brand aliases), dose, frequency, start_date (+ precision), prescriber, page, status — plus an `excluded` list of distractor entities with the reason each must not be output. Gold values are stored in the same canonical form the pipeline produces (a test asserts this).

## 2. Scoring methodology (`medextract/evaluate.py`)

**Record matching.** Predictions and gold records are matched one-to-one by canonical medication name: lower-cased, punctuation-stripped, parenthetical brand ignored, salt suffix ignored; a prediction matches if its canonical name equals the gold generic name **or** any listed brand alias (`Humira` → Adalimumab, `Mounjaro` → Tirzepatide, `Aimovig` → Erenumab …). Matching is greedy in gold order.

**Field comparison** (values re-normalised with the same deterministic functions before comparing):

| Field | Compared as |
|---|---|
| `dose` | `normalize_dose` on both sides (`"15 mg oral"` ≡ `"15 mg"`) |
| `frequency` | `normalize_frequency` on both sides (`"BID"` ≡ `"twice daily"`) |
| `start_date` | ISO value from `normalize_start_date` on both sides — **precision matters**: gold `2023-07` does not accept `2023-07-01` |
| `prescriber` | `normalize_prescriber` on both sides (`"Dr. Elena Vasquez, MD"` ≡ `"Elena Vasquez"`) |
| `page` | exact integer equality |
| `status` | exact (`active` / `discontinued` / `requested` / `unknown`) |

A gold `null` (value not documented) is correct only when the prediction is also `null` — guessing a value is an error, leaving it empty when the gold is non-null is also an error.

**Metrics.**

- **Precision / Recall / F1** at record level: TP = matched gold/prediction pairs; FP = predictions matching no gold record; FN = gold records not found.
- **Field accuracy** on matched records, per field.
- **Record exact rate** — matched pairs where *all six* fields (dose, frequency, start_date, prescriber, page, status) are correct.
- **End-to-end exact rate** — fully correct matched records ÷ **all** gold records (misses hurt twice: as FN and as non-exact). This is the headline accuracy.
- **Citation grounding** — counts per `citation_status`; `citation_verification_rate_text_pages` = verified ÷ (verified + quote_not_found).
- **Distractor hits** — excluded entities (allergy, family history, denied, never started, supplement) that were output as medications. An exclusion entry is ignored if the same drug is also a genuine patient medication in that case (e.g. the sister's sumatriptan mention in case 2 when sumatriptan is legitimately the patient's own).

Outputs: the **Evaluation** tab in the UI renders the full report live from `outputs/*/extraction.json` vs the `*.gold.json` labels in `cases/` (per-case table, field accuracy, grounding counts, error explorer with per-record field errors, missing/spurious lists and distractor hits). `examples/heuristic_baseline/eval_report.json` + `.md` are a committed snapshot of the same report for the offline baseline. Reviewer edits in `review.json` are **not** scored — accuracy always reflects the model extraction.

## 3. Results

### Heuristic rules baseline (offline, $0) — measured

From the committed run in `examples/heuristic_baseline/`:

| Case | Gold | Pred | TP | FP | FN | Precision | Recall | Record exact | End-to-end exact | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| case_01_typed_clean | 9 | 9 | 9 | 0 | 0 | 1.00 | 1.00 | 77.8% | 77.8% | 0.0000 |
| case_02_scanned_mixed | 7 | 4 | 4 | 0 | 3 | 1.00 | 0.57 | 0.0% | 0.0% | 0.0000 |
| case_03_messy_typed | 8 | 8 | 8 | 0 | 0 | 1.00 | 1.00 | 12.5% | 12.5% | 0.0000 |
| **All** | **24** | **21** | **21** | **0** | **3** | **1.00** | **0.88** | **38.1%** | **33.3%** | **0.0000** |

| Field (matched records) | Correct | Total | Accuracy |
|---|---:|---:|---:|
| dose | 19 | 21 | 90.5% |
| frequency | 17 | 21 | 81.0% |
| start_date | 16 | 21 | 76.2% |
| prescriber | 13 | 21 | 61.9% |
| page | 13 | 21 | 61.9% |
| status | 18 | 21 | 85.7% |

Citation grounding: 21 verified (all findings are on text pages), 0 quote not found, 0 page out of range. Distractor hits: 0 (the baseline skips allergy/family-history lines by keyword, and the distractors in the synthetic packets are cleanly delimited lines — this is a best case for a rules engine).

### Claude Opus 5.5 (live) — measured on your API key

No Anthropic credential was available in the build environment, so this row is intentionally **not** filled with estimates. To produce it in the UI:

1. Add your key to `.env` (or export `ANTHROPIC_API_KEY` / use `ant auth login`), then launch the app (`uv run python -m medextract` or `python run.py`).
2. On the **Cases** page choose **Claude API** (default model Claude Opus 5.5, effort high) and click **Run all cases**.
3. Open **Evaluation** — the page now shows this provider's precision, recall, per-field accuracy, citation grounding, distractor hits and measured cost per case, next to the same per-case error explorer.

Expected qualitative differences, to be confirmed by that run: scanned pages read (recovers Erenumab, Topiramate, Amitriptyline and the page-2 citations), superseded list rejected, wrapped phrases and status semantics handled.

## 4. Error analysis of the baseline (what the 33% is made of)

1. **Scanned pages are invisible (case 2, 0% exact).** Without OCR the baseline skips pages 1, 2, 3, 5: Erenumab, Topiramate and Amitriptyline are missing (3 FN). Sumatriptan and Ondansetron are picked up only from the typed diary (page 4), so `page`, `start_date` (the diary row date `2025-03-08` / `2025-03-22` instead of the medication-list start date), `prescriber` and `frequency` are all wrong. Propranolol and Nortriptyline are found on page 6 but their page should be the authoritative medication list (page 2) and the prescriber on the following wrapped line is missed.
2. **Superseded vs. current list (case 3).** First-seen dedupe keeps the 2022 historical values: Metformin `500 mg` p.2 instead of `1000 mg` p.4; Lisinopril `10 mg` p.2 instead of `20 mg` p.4. The baseline has no notion of "the current list is authoritative".
3. **Page order vs. authority (case 3).** The narrative note (page 3) is parsed before the current list (page 4), so Insulin glargine, Empagliflozin and Semaglutide are attributed to page 3 with no start date or prescriber. Semaglutide's `discontinued` status sits on the next wrapped line, so it is marked `active`.
4. **Wrapped lines break field extraction.** `every 8 hours as` / `needed` and `every 6` / `hours as needed` lose "as needed" (Acetaminophen frequency `null`); `once daily at` / `bedtime` loses "at bedtime" (Insulin glargine).
5. **Semantics of `requested` vs `active`.** Adalimumab and Tirzepatide on the PA request forms carry no keyword the baseline recognises for status, so they are labelled `active`.
6. **Prescriber on a later sentence.** "…start date not documented; discontinued in 2023 due to GI intolerance. Prescriber: Marcus Okafor, MD." — the prescriber follows the extracted segment (Naproxen prescriber `null`).

Every one of these is a category the prompt rubric explicitly addresses for the Claude provider (read scanned images; current list beats superseded; authority hierarchy for page citation; status definitions; verbatim quotes), which is why the baseline is a floor and not a competitor.

## 5. Threats to validity (read before quoting the numbers)

- **Self-authored test set.** I wrote both the packets and the gold labels. The Claude provider will very likely score near ceiling on these three packets and that is **not** evidence about the client's PDFs. The client's real synthetic packets are the first honest test; they should be labelled by hand (or by the clinician) before any accuracy claim is made to them.
- **Cleanliness of synthetic scans.** Degradation is mild: skew < 1°, printed text, noise, JPEG-like compression, a fax stamp. No handwriting, no cell-phone photos, no 90°/180° rotations, no low-contrast carbon copies, no tables that span page breaks. Real work-sample PDFs will be harder.
- **Few distractors and few records.** 24 gold medications across 3 cases. One record is ~4 percentage points of end-to-end accuracy; differences under ~10 points are not meaningful at this size.
- **Normalisation choices define "correct".** E.g. gold `once daily at bedtime`, month-precision dates, `prescriber: null` for OTC. On the client's packets, the open questions in [EXTRACTION_SPEC.md §8](EXTRACTION_SPEC.md#8-open-questions-for-the-client) must be settled first or disagreements will be scored as errors.
- **Provider non-determinism.** Claude responses vary run to run; a single run per case is reported. For a stable estimate, run each case 3× and report mean ± range (the harness can be looped unchanged).

## 6. Reproducing

Everything is reproducible from the UI:

1. Launch the app (`uv run python -m medextract`, or `python run.py` on locked-down machines).
2. On the **Cases** page pick **Offline baseline ($0)** or **Claude API**, then **Run all cases** (or per-case **Run**).
3. Open **Evaluation** — scores are recomputed live from `outputs/*/extraction.json` against the `*.gold.json` labels in `cases/`; cases that have not been run are listed separately and excluded from the aggregate.
4. To reset, use the trash/clear action on a case row (or delete `outputs/`), then re-run.

Automated checks:

```bash
uv run pytest                      # 62 tests incl. the web API against a live local server
node scripts/ui_smoke.mjs          # optional: drives the running UI in headless Chrome (13 checks)
```

The committed snapshot in `examples/heuristic_baseline/` was produced by the offline baseline on the three synthetic cases and matches the numbers in §3.
