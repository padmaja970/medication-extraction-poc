# Extraction Specification v1

This is the written contract between the extraction pipeline and its consumers (evaluator, reviewer screen, future rules engine). It defines **what counts as a medication**, **which fields are extracted**, and **how values are normalised**. The same rules are stated to the model in `medextract/prompts.py` (`SYSTEM_PROMPT`, `prompt_version: v1`) and enforced in code by `medextract/normalize.py`.

Because the client's three sample PDFs have not been seen yet, every judgement call below is written down explicitly so it can be confirmed or adjusted in one place. [Open questions for the client](#open-questions-for-the-client) lists the ones most likely to matter.

---

## 1. Scope

Input: one **case packet** PDF — typically a prior-authorization request plus supporting records (medication lists, office notes, prior-therapy history, pharmacy/fax records). Pages may be typed text, scanned images, or a mix.

Output: **one record per distinct medication documented for the patient in the packet**, with six required fields from the brief plus three supporting fields:

| Field | Type | Meaning |
|---|---|---|
| `medication` | string | Generic drug name, Title Case, no brand, no salt (`Adalimumab`, `Insulin glargine`, `Folic acid`) |
| `dose` | string \| null | Strength + unit only, `"<number> <unit>"` (`500 mg`, `0.5 mg`, `20 units`). No route, no form |
| `frequency` | string \| null | Canonical plain-English frequency (`twice daily`, `every 8 hours as needed`) |
| `start_date` | string \| null | ISO-8601 `YYYY-MM-DD`, or `YYYY-MM` when only month/year is documented |
| `prescriber` | string \| null | Full name without title or credentials (`Elena Vasquez`) |
| `page` | integer | 1-based physical page number of the PDF where the evidence appears |
| `evidence_quote` | string | Short **verbatim** quote from the cited page supporting the record (≤ 300 chars) |
| `name_as_written` | string | Drug name exactly as written in the evidence |
| `status` | enum | `active` \| `discontinued` \| `requested` \| `unknown` |

Additional output-only fields (added deterministically after extraction): `start_date_precision` (`day` / `month` / `year`), `citation_status`, `normalisation_notes`.

---

## 2. Inclusion rules

Include every medication documented **for this patient** in the packet:

1. **Medication lists / reconciliation lists** — the primary source for structured fields.
2. **Active orders, prescriptions and plan statements** (e.g. "Continue metformin 1000 mg twice daily").
3. **The medication requested in the prior-authorization request** — `status: "requested"`, `start_date` = the *planned* start date when stated. The PA request form is the authoritative citation for it.
4. **Prior-therapy / trial history** — medications tried and stopped: `status: "discontinued"`.
5. **Medications the patient is documented as taking**, including **over-the-counter** medications when a dose is stated (e.g. "patient reports taking over-the-counter acetaminophen 500 mg every 6 hours as needed"). `prescriber: null` unless one is documented.

A record is emitted even when some fields are missing; missing fields are `null`. A medication mentioned with no dose anywhere (e.g. "continue atorvastatin") is **not** a separate record — it is a duplicate mention of an existing one.

## 3. Exclusion rules

Never output as medications:

| Excluded | Example from the synthetic cases |
|---|---|
| Allergy / intolerance entries | `Allergies: Sulfamethoxazole-trimethoprim (hives); penicillin (rash).` |
| Medications taken by family members | `Family history: father takes metformin 500 mg twice daily` |
| Medications the patient denies taking | `Patient denies taking herbal supplements or opioids.` |
| Medications documented as never started | `Lisinopril/HCTZ combination product was never started.` |
| Vitamins, multivitamins, dietary / herbal supplements | `Supplements: Multivitamin, once daily (patient-reported).` |

The golden rule: **if the patient is not the one taking it, or did not start it, it is not a medication record.** These items are tracked as *distractor hits* in evaluation.

## 4. Authority hierarchy and de-duplication

The packet may mention the same medication on several pages, sometimes with different values (older vs. newer). Rules:

1. **One record per distinct medication** (by generic name).
2. When the same medication appears more than once, choose the **most current and most authoritative** mention:
   - PA request form — authoritative for the **requested** medication
   - current medication list / reconciliation — authoritative for current and recently discontinued medications
   - pharmacy fill history — supports start dates ("first fill") when the list lacks them
   - narrative notes and diary entries — least authoritative; confirm or duplicate only
3. **Superseded historical records are ignored** when a current list exists. A list marked superseded / historical is not a source of current values and does not create additional records.
4. `page` + `evidence_quote` are the citation **for the chosen (authoritative) mention**.

## 5. Status values

| Status | When |
|---|---|
| `active` | Currently taken, listed as active, or continued in the plan |
| `discontinued` | Stopped, prior trial, failed therapy ("discontinued 10/08/2024 due to nausea") |
| `requested` | Requested in this prior authorization and not yet started (planned start date) |
| `unknown` | Documented but status genuinely unclear |

A row such as `Discontinued 10/08/2024` is `discontinued`; the stop date is not part of v1's schema (open question 4).

## 6. Normalisation rules (deterministic, `medextract/normalize.py`)

The model is asked to return canonical values; the pipeline **re-normalises every field in code** so output is identical regardless of provider phrasing. Normalisation only reformats — it never adds information.

### 6.1 Medication name
- Drop parenthetical brand/salt: `Adalimumab (Humira)` → `Adalimumab`.
- Drop trailing salt/ester suffixes: `metformin HCl` → `Metformin`.
- Title-case ALL-CAPS / all-lowercase names; single-word capitalisation otherwise (`Insulin glargine` stays).

### 6.2 Dose
- Keep strength + unit only; strip route and form words (`oral`, `PO`, `P.O.`, `subcutaneous`, `subcutaneously`, `IV`, `IM`, `topical`, `tablet(s)`, `capsule(s)`, `puff(s)`, `drop(s)`).
- Lower-case units, one space between number and unit, `mL` → `ml`, `µg`/`ug` → `mcg`, `unit(s)` → `units`.

| As written | Normalised |
|---|---|
| `15 mg oral` | `15 mg` |
| `40 mg subcutaneously` | `40 mg` |
| `20 units subcutaneous` | `20 units` |
| `15mg PO` | `15 mg` |
| not stated | `null` |

### 6.3 Frequency
SIG abbreviations expand to canonical plain English; unknown phrasing is preserved lower-cased rather than dropped.

| As written | Normalised |
|---|---|
| `QD`, `q.d.`, `daily`, `once a day`, `every day` | `once daily` |
| `BID`, `b.i.d.`, `twice a day` | `twice daily` |
| `TID` / `QID` | `three times daily` / `four times daily` |
| `qHS`, `hs`, `at bedtime`, `nightly` | `at bedtime` |
| `qAM` | `every morning` |
| `weekly`, `once a week` | `once weekly` |
| `q2w`, `every two weeks`, `biweekly` | `every 2 weeks` |
| `monthly`, `once a month` | `once monthly` |
| `q8h` / `q8h PRN` | `every 8 hours` / `every 8 hours as needed` |
| `PRN`, `as needed`, `when needed` | `as needed` |
| `BID PRN` | `twice daily as needed` |
| `once daily at bedtime` | `once daily at bedtime` |
| `with meals` (unmapped) | `with meals` (preserved) |

### 6.4 Start date
Accepted inputs → ISO with precision. Never infers a missing day or month.

| As written | `start_date` | precision |
|---|---|---|
| `04/15/2025`, `4/15/25`, `2025-04-15`, `April 15, 2025`, `15 Apr 2025` | `2025-04-15` | day |
| `07/2023`, `July 2023`, `Jul 2023` | `2023-07` | month |
| `2019` | `2019` | year |
| `Not documented`, blank, "start date not documented" | `null` | – |
| invalid calendar date (`02/30/2025`) | returned as-is | `unknown` |

US numeric convention is assumed: `MM/DD/YYYY`. `01/10/2025` = 10 January 2025. Prefixes such as "started", "on", "in", "since" are stripped before parsing.

**What counts as a start date:** the date the medication was started (including planned start for a requested medication, and a pharmacy "first fill" date when the note says the start date is not documented). A dose-change date is **not** a start date (case 3: "lisinopril increased from 10 mg to 20 mg in February 2025" — lisinopril started 2022-02-14).

### 6.5 Prescriber
- Remove titles and credentials: `Dr. Elena Vasquez, MD` → `Elena Vasquez`; `Priya Raman, M.D.` → `Priya Raman`; `Jordan Ellis, FNP-C` → `Jordan Ellis`.
- Expand initials to the full name when the packet gives it unambiguously (`S. Ortiz, MD` elsewhere `Samuel Ortiz, MD` → `Samuel Ortiz`).
- `null` when no prescriber is documented (self-directed OTC medication).

### 6.6 Page and evidence quote
- `page` is the **1-based physical page** in the PDF (the same number a human sees in a PDF viewer), regardless of printed page labels.
- `evidence_quote` is copied (or transcribed, for scanned images) **verbatim** from that page — for a table, the row text. It must be contiguous text on the page; punctuation, case and line wrapping are ignored during verification.

### 6.7 Citation grounding status

| `citation_status` | Meaning |
|---|---|
| `verified` | Normalised quote found on the cited text-layer page |
| `quote_not_found` | Text-layer page exists but quote not found → warning added, reviewer must check |
| `unverifiable_scanned` | Cited page is an image with no text layer — model read it visually; reviewer verifies visually |
| `page_out_of_range` | Cited page does not exist in the PDF → warning added |
| `manual` | Reviewer-entered or reviewer-edited record in the review overlay (`review.json`) — never present in raw model output |

---

## 7. Worked examples (from the synthetic cases)

**Requested drug, form layout, case 1 page 1**
> `Medication: Adalimumab (Humira) 40 mg subcutaneously every 2 weeks` / `Planned start date: 04/15/2025` / `Prescriber: Elena Vasquez, MD`

→ `medication: Adalimumab`, `dose: 40 mg`, `frequency: every 2 weeks`, `start_date: 2025-04-15`, `prescriber: Elena Vasquez`, `page: 1`, `status: requested`.

**Month-precision date, case 2 page 6**
> `Nortriptyline 10 mg at bedtime — started 07/2023, discontinued 08/2023 (intolerable dry mouth). Prescriber: Priya Raman, MD.`

→ `start_date: 2023-07` (precision `month`), `status: discontinued`, `page: 6`. (08/2023 is a stop date, not the start.)

**Missing value stays missing, case 3 page 4**
> `Atorvastatin | 40 mg oral | once daily | Not documented | Hannah Kim, MD | Active`

→ `start_date: null`, `prescriber: Hannah Kim`, `status: active`, `page: 4`.

**Superseded list ignored, case 3 pages 2 vs 4**
> Page 2: `SUPERSEDED — DO NOT USE FOR CURRENT REGIMEN` … `Metformin | 500 mg oral | twice daily | 01/15/2019`
> Page 4: `CURRENT MEDICATION LIST (04/02/2025)` … `Metformin | 1000 mg oral | twice daily | 01/15/2019 | Samuel Ortiz, MD | Active`

→ one record: `dose: 1000 mg`, `page: 4`.

**Self-directed OTC, case 3 page 3**
> `Patient reports taking over-the-counter acetaminophen 500 mg every 6 hours as needed for knee pain.`

→ `medication: Acetaminophen`, `dose: 500 mg`, `frequency: every 6 hours as needed`, `start_date: null`, `prescriber: null`, `status: active`, `page: 3`.

**Distractors that must not appear**
- `Allergies: Codeine (nausea).` → not a medication record.
- `Her sister takes sumatriptan for migraine.` → not a separate record (sumatriptan is output once, from the patient's own list).
- `Family history: father takes metformin 500 mg twice daily` → not a record; and the father's 500 mg must not overwrite the patient's 1000 mg.
- `Supplements: Multivitamin, once daily` → excluded (supplement).
- `Lisinopril/HCTZ combination product was never started.` → excluded.

---

## 8. Open questions for the client

These are the places where two reasonable reviewers could disagree. The defaults above are what the POC implements; each is a one-line rule change once confirmed.

1. **Discontinued / prior-therapy medications** — include them with `status: "discontinued"` (current default), or only current + requested medications?
2. **Vitamins and supplements** — currently excluded. Include prescribed vitamins (e.g. folic acid is kept as a prescription medication; a multivitamin is dropped) or drop all?
3. **OTC medications** — currently included when a dose is stated, with `prescriber: null`. Confirm, or restrict to prescription medications.
4. **Stop dates** — the brief asks for start date only; should discontinued medications also carry `stop_date` (e.g. `10/08/2024`)?
5. **Duplicate mentions** — one record per distinct medication citing the most authoritative page (current default), or one record per mention with all pages?
6. **Planned start date vs. actual start** — for the requested medication we treat the planned start date on the PA form as `start_date` with `status: "requested"`. Confirm.
7. **Date convention** — US `MM/DD/YYYY` assumed. Confirm all client packets are US-formatted.
8. **Requested medication brand name** — `medication` returns the generic name (`Erenumab`), `name_as_written` keeps the form text (`Erenumab (Aimovig)`). If the review team wants the brand isolated, add `brand` to the schema.
9. **Prescriber for self-directed OTC** — currently `null`; alternative is `"self"` / `"patient"`.
10. **Same drug, two strengths** (e.g. prednisone taper 10 mg → 5 mg) — v1 emits one record (the current/most authoritative dose); a taper-aware schema would list dose phases. Confirm expected behaviour.
