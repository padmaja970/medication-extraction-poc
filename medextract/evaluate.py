"""Evaluation harness: score extraction outputs against gold labels.

Methodology (documented in docs/EVALUATION.md):
* Record matching: a predicted medication matches a gold medication when their
  canonical names match (generic name, brand alias, or salt/parenthetical-free
  form). Matching is one-to-one, gold order first.
* Field accuracy is computed over matched pairs for each of the six work-sample
  fields: dose, frequency, start_date, prescriber, page (plus status as an
  extra). Values are compared after the same deterministic normalisation used by
  the pipeline. A gold ``null`` is correct only when the prediction is null too.
* ``record_exact_rate`` = matched pairs where all six fields are correct.
* ``end_to_end_exact_rate`` = gold records with a matched, fully correct
  prediction divided by ALL gold records (misses and field errors both hurt).
* Distractor hits: excluded entities (allergies, family-history mentions,
  denied medications, supplements) that appear as predicted medications.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .normalize import (
    canonical_name_key,
    normalize_dose,
    normalize_frequency,
    normalize_prescriber,
    normalize_start_date,
)
from .schema import CaseResult, MedicationFinding

SCORED_FIELDS = ["dose", "frequency", "start_date", "prescriber", "page", "status"]
FIELDS = ["dose", "frequency", "start_date", "prescriber", "page", "status"]
CITATION_STATUSES = ["verified", "quote_not_found", "unverifiable_scanned", "page_out_of_range", "manual"]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def load_gold(*gold_dirs: str | Path) -> dict[str, dict]:
    """Load gold labels named ``<case_id>.gold.json`` from one or more case folders."""
    gold: dict[str, dict] = {}
    for gold_dir in gold_dirs:
        directory = Path(gold_dir)
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.gold.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            gold[data["case_id"]] = data
    return gold


def load_predictions(out_dir: str | Path) -> dict[str, CaseResult]:
    preds: dict[str, CaseResult] = {}
    for path in sorted(Path(out_dir).glob("*/extraction.json")):
        result = CaseResult.model_validate_json(path.read_text(encoding="utf-8"))
        preds[result.case_id] = result
    return preds


# ---------------------------------------------------------------------------
# Matching + comparison
# ---------------------------------------------------------------------------
def _gold_keys(gold_entry: dict) -> set[str]:
    keys = {canonical_name_key(gold_entry.get("medication"))}
    for alias in gold_entry.get("aliases", []) or []:
        keys.add(canonical_name_key(alias))
    keys.discard("")
    return keys


def name_matches(pred_name: str | None, gold_entry: dict) -> bool:
    return canonical_name_key(pred_name) in _gold_keys(gold_entry)


def _norm_field(field: str, value):
    if field == "dose":
        return normalize_dose(value)
    if field == "frequency":
        return normalize_frequency(value)
    if field == "start_date":
        return normalize_start_date(value)[0]
    if field == "prescriber":
        return normalize_prescriber(value)
    if field == "page":
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return value
    if field == "status":
        return (value or "").strip().lower() or None
    return value


def field_matches(pred: MedicationFinding, gold_entry: dict, field: str) -> tuple[bool, object, object]:
    pred_val = _norm_field(field, getattr(pred, field))
    gold_val = _norm_field(field, gold_entry.get(field))
    return pred_val == gold_val, pred_val, gold_val


def match_records(
    predictions: list[MedicationFinding], gold_meds: list[dict]
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """One-to-one greedy matching in gold order. Returns (pairs, unmatched_pred_idx, unmatched_gold_idx)."""
    used_pred: set[int] = set()
    pairs: list[tuple[int, int]] = []
    unmatched_gold: list[int] = []
    for gi, gold in enumerate(gold_meds):
        found = None
        for pi, pred in enumerate(predictions):
            if pi in used_pred:
                continue
            if name_matches(pred.medication, gold):
                found = pi
                break
        if found is None:
            unmatched_gold.append(gi)
        else:
            used_pred.add(found)
            pairs.append((found, gi))
    unmatched_pred = [pi for pi in range(len(predictions)) if pi not in used_pred]
    return pairs, unmatched_pred, unmatched_gold


def _prf(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def evaluate_case(pred_result: CaseResult | None, gold: dict) -> dict:
    gold_meds: list[dict] = gold.get("medications", [])
    predictions: list[MedicationFinding] = list(pred_result.medications) if pred_result else []
    pairs, unmatched_pred, unmatched_gold = match_records(predictions, gold_meds)

    field_counts = {f: {"correct": 0, "total": 0} for f in FIELDS}
    field_errors: list[dict] = []
    exact_records = 0
    for pi, gi in pairs:
        pred, gold_entry = predictions[pi], gold_meds[gi]
        all_ok = True
        for field in FIELDS:
            ok, pred_val, gold_val = field_matches(pred, gold_entry, field)
            field_counts[field]["total"] += 1
            if ok:
                field_counts[field]["correct"] += 1
            else:
                all_ok = False
                field_errors.append({
                    "medication": gold_entry["medication"],
                    "field": field,
                    "predicted": pred_val,
                    "expected": gold_val,
                })
        if all_ok:
            exact_records += 1

    grounding = {k: 0 for k in CITATION_STATUSES}
    for pred in predictions:
        grounding[pred.citation_status] = grounding.get(pred.citation_status, 0) + 1

    # Distractor hits: excluded entities that were output as medications.
    gold_keys_union: set[str] = set()
    for g in gold_meds:
        gold_keys_union |= _gold_keys(g)
    distractor_hits: list[dict] = []
    for ex in gold.get("excluded", []) or []:
        ex_entry = {"medication": ex.get("name", ""), "aliases": ex.get("aliases", [])}
        if _gold_keys(ex_entry) & gold_keys_union:
            # The same drug is legitimately the patient's medication elsewhere; skip.
            continue
        for pred in predictions:
            if name_matches(pred.medication, ex_entry):
                distractor_hits.append({"name": ex.get("name"), "reason": ex.get("reason"), "predicted_page": pred.page})
                break

    tp = len(pairs)
    fp = len(unmatched_pred)
    fn = len(unmatched_gold)
    field_accuracy = {
        f: {"correct": c["correct"], "total": c["total"], "rate": round(c["correct"] / c["total"], 4) if c["total"] else None}
        for f, c in field_counts.items()
    }
    return {
        "case_id": gold["case_id"],
        "gold_count": len(gold_meds),
        "pred_count": len(predictions),
        "tp": tp, "fp": fp, "fn": fn,
        **_prf(tp, fp, fn),
        "field_accuracy": field_accuracy,
        "record_exact_rate": round(exact_records / tp, 4) if tp else None,
        "end_to_end_exact_rate": round(exact_records / len(gold_meds), 4) if gold_meds else None,
        "exact_records": exact_records,
        "missing": [gold_meds[i]["medication"] for i in unmatched_gold],
        "spurious": [predictions[i].medication for i in unmatched_pred],
        "field_errors": field_errors,
        "grounding": grounding,
        "distractor_hits": distractor_hits,
        "warnings": pred_result.warnings if pred_result else ["no prediction found"],
        "cost_usd": pred_result.cost.total_usd if pred_result else 0.0,
        "provider": pred_result.provider if pred_result else None,
        "model": pred_result.model if pred_result else None,
    }


def evaluate(out_dir: str | Path, *gold_dirs: str | Path) -> dict:
    gold = load_gold(*gold_dirs)
    preds = load_predictions(out_dir)
    cases = {cid: evaluate_case(preds.get(cid), g) for cid, g in gold.items()}
    if not cases:
        raise FileNotFoundError(f"No gold files (*.gold.json) found in {', '.join(str(d) for d in gold_dirs)}")
    return build_report(cases)


def build_report(cases: dict[str, dict]) -> dict:
    """Aggregate per-case evaluation dicts (from ``evaluate_case``) into a report."""
    if not cases:
        raise ValueError("No evaluated cases to aggregate.")

    tp = sum(c["tp"] for c in cases.values())
    fp = sum(c["fp"] for c in cases.values())
    fn = sum(c["fn"] for c in cases.values())
    field_totals = {f: {"correct": 0, "total": 0} for f in FIELDS}
    for c in cases.values():
        for f in FIELDS:
            field_totals[f]["correct"] += c["field_accuracy"][f]["correct"]
            field_totals[f]["total"] += c["field_accuracy"][f]["total"]
    grounding_total = {k: sum(c["grounding"].get(k, 0) for c in cases.values()) for k in CITATION_STATUSES}
    exact_records = sum(c["exact_records"] for c in cases.values())
    gold_count = sum(c["gold_count"] for c in cases.values())
    text_page_citations = grounding_total["verified"] + grounding_total["quote_not_found"]
    overall = {
        "gold_count": gold_count,
        "pred_count": sum(c["pred_count"] for c in cases.values()),
        "tp": tp, "fp": fp, "fn": fn,
        **_prf(tp, fp, fn),
        "field_accuracy": {
            f: {"correct": v["correct"], "total": v["total"],
                "rate": round(v["correct"] / v["total"], 4) if v["total"] else None}
            for f, v in field_totals.items()
        },
        "exact_records": exact_records,
        "record_exact_rate": round(exact_records / tp, 4) if tp else None,
        "end_to_end_exact_rate": round(exact_records / gold_count, 4) if gold_count else None,
        "grounding": grounding_total,
        "citation_verification_rate_text_pages": (
            round(grounding_total["verified"] / text_page_citations, 4) if text_page_citations else None
        ),
        "distractor_hits": sum(len(c["distractor_hits"]) for c in cases.values()),
        "total_cost_usd": round(sum(c["cost_usd"] for c in cases.values()), 6),
        "avg_cost_per_case_usd": round(sum(c["cost_usd"] for c in cases.values()) / len(cases), 6),
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cases": cases,
        "overall": overall,
    }


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------
def render_markdown(report: dict) -> str:
    o = report["overall"]
    lines: list[str] = []
    lines.append("| Case | Gold | Pred | TP | FP | FN | Precision | Recall | Record exact | End-to-end exact | Cost (USD) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for cid, c in report["cases"].items():
        lines.append(
            f"| {cid} | {c['gold_count']} | {c['pred_count']} | {c['tp']} | {c['fp']} | {c['fn']} | "
            f"{c['precision']:.2f} | {c['recall']:.2f} | "
            f"{_pct(c['record_exact_rate'])} | {_pct(c['end_to_end_exact_rate'])} | {c['cost_usd']:.4f} |"
        )
    lines.append(
        f"| **All** | {o['gold_count']} | {o['pred_count']} | {o['tp']} | {o['fp']} | {o['fn']} | "
        f"{o['precision']:.2f} | {o['recall']:.2f} | {_pct(o['record_exact_rate'])} | {_pct(o['end_to_end_exact_rate'])} | {o['total_cost_usd']:.4f} |"
    )
    lines.append("")
    lines.append("Field accuracy on matched records:")
    lines.append("")
    lines.append("| Field | Correct | Total | Accuracy |")
    lines.append("|---|---:|---:|---:|")
    for f, v in o["field_accuracy"].items():
        lines.append(f"| {f} | {v['correct']} | {v['total']} | {_pct(v['rate'])} |")
    lines.append("")
    g = o["grounding"]
    lines.append(
        "Citation grounding: "
        f"{g['verified']} verified, {g['quote_not_found']} quote not found, "
        f"{g['unverifiable_scanned']} unverifiable (scanned page), {g['page_out_of_range']} page out of range."
    )
    lines.append("")
    lines.append(f"Distractor hits (allergy/family-history/denied/supplement entities output as medications): {o['distractor_hits']}")
    return "\n".join(lines) + "\n"


def _pct(value) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def write_eval_report(report: dict, out_dir: str | Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "eval_report.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out_dir / "eval_report.md").write_text(render_markdown(report), encoding="utf-8")
    return json_path
