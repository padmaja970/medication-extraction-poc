# MedExtract documentation

Start with the illustrated walkthrough; the rest is reference material.

| # | Document | What it covers |
|---|---|---|
| 1 | [WALKTHROUGH.md](WALKTHROUGH.md) | **Start here.** Step-by-step tour of the app with screenshots: Cases → Run → Review → evidence viewer → reviewer corrections → scanned pages → Evaluation → Settings |
| 2 | [EXTRACTION_SPEC.md](EXTRACTION_SPEC.md) | What counts as a medication, field definitions, inclusion/exclusion rules, normalisation rules, worked examples, open questions for the client |
| 3 | [ARCHITECTURE.md](ARCHITECTURE.md) | Pipeline and components, the Claude request, JSON API, evidence highlighting, failure handling, security/PHI posture, test strategy |
| 4 | [COST_MODEL.md](COST_MODEL.md) | Price table, cost formula, token anatomy of a request, measured vs projected cost, cost levers |
| 5 | [EVALUATION.md](EVALUATION.md) | Synthetic dataset, scoring methodology, results, baseline error analysis, threats to validity |

## Images

All screenshots are real captures of the running app on the bundled synthetic cases with the Offline baseline ($0) provider; the Claude API flow is identical and adds real token counts and cost. Files are numbered in the order they appear in the walkthrough.

| File | Shows |
|---|---|
| [`images/00-pipeline-overview.svg`](images/00-pipeline-overview.svg) | Pipeline overview: per-page load → Claude structured extraction → deterministic checks → outputs → evaluation |
| [`images/01-cases-page.png`](images/01-cases-page.png) | Cases page: provider bar, PDF upload, case list with status, cost and accuracy |
| [`images/02-review-page.png`](images/02-review-page.png) | Review page: run metadata, warning, stat tiles, medications table with evidence and citation badges |
| [`images/03-evidence-viewer-highlighted.png`](images/03-evidence-viewer-highlighted.png) | "View on page" viewer with the quoted evidence highlighted on the cited PDF page |
| [`images/04-reviewer-corrections.png`](images/04-reviewer-corrections.png) | Reviewer overlay: accepted / flagged rows, inline edit form, reviewer notes |
| [`images/05-scanned-page-example.jpg`](images/05-scanned-page-example.jpg) | A scanned page as the model's vision receives it (skew, noise, fax stamp; no text layer) |
| [`images/06-evaluation-page.png`](images/06-evaluation-page.png) | Evaluation tab: KPIs, per-case results, field accuracy, citation grounding, error explorer |
| [`images/07-settings-page.png`](images/07-settings-page.png) | Settings: environment, credential status, pricing table, pipeline summary |
