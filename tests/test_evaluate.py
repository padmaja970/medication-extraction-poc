from __future__ import annotations

import json

from medextract.evaluate import evaluate, evaluate_case, match_records, render_markdown, write_eval_report
from medextract.pipeline import write_case_outputs
from medextract.schema import CaseResult, CostBreakdown, MedicationFinding


def _finding(**kw):
    base = dict(
        medication="Methotrexate", name_as_written="Methotrexate", dose="15 mg", frequency="once weekly",
        start_date="2025-01-10", start_date_precision="day", prescriber="Elena Vasquez", page=2,
        evidence_quote="Methotrexate 15 mg oral once weekly 01/10/2025 Elena Vasquez, MD Active",
        status="active", citation_status="verified",
    )
    base.update(kw)
    return MedicationFinding(**base)


def _gold_med(**kw):
    base = {
        "medication": "Methotrexate", "aliases": [], "dose": "15 mg", "frequency": "once weekly",
        "start_date": "2025-01-10", "start_date_precision": "day", "prescriber": "Elena Vasquez",
        "page": 2, "status": "active",
    }
    base.update(kw)
    return base


def _gold(meds, excluded=None, case_id="c1"):
    return {"case_id": case_id, "pdf": f"{case_id}.pdf", "medications": meds, "excluded": excluded or []}


def _case_result(case_id, meds, warnings=None):
    return CaseResult(
        case_id=case_id, source_pdf=f"{case_id}.pdf", provider="scripted", model="claude-opus-5-5",
        prompt_version="v1", medications=meds, warnings=warnings or [],
        cost=CostBreakdown(model="claude-opus-5-5", total_usd=0.08),
    )


def test_perfect_match():
    report = evaluate_case(_case_result("c1", [_finding()]), _gold([_gold_med()]))
    assert report["tp"] == 1 and report["fp"] == 0 and report["fn"] == 0
    assert report["record_exact_rate"] == 1.0
    assert report["end_to_end_exact_rate"] == 1.0
    assert all(v["correct"] == 1 for v in report["field_accuracy"].values())
    assert report["distractor_hits"] == []


def test_alias_and_brand_name_match():
    gold = [_gold_med(medication="Adalimumab", aliases=["Humira"], page=1)]
    pred = [_finding(medication="Adalimumab", name_as_written="Adalimumab (Humira)", page=1)]
    report = evaluate_case(_case_result("c1", pred), _gold(gold))
    assert report["tp"] == 1
    pred2 = [_finding(medication="Humira", page=1)]
    assert evaluate_case(_case_result("c1", pred2), _gold(gold))["tp"] == 1


def test_field_errors_missing_and_spurious():
    gold = [
        _gold_med(),
        _gold_med(medication="Naproxen", dose="500 mg", frequency="twice daily", start_date=None,
                  start_date_precision=None, prescriber="Marcus Okafor", page=4, status="discontinued"),
    ]
    preds = [
        _finding(dose="15 mg oral, once weekly"),  # normalises to "15 mg once weekly" -> dose wrong
        _finding(medication="Lisinopril"),         # spurious (not in gold)
    ]
    report = evaluate_case(_case_result("c1", preds), _gold(gold))
    assert report["tp"] == 1 and report["fp"] == 1 and report["fn"] == 1
    assert report["missing"] == ["Naproxen"]
    assert report["spurious"] == ["Lisinopril"]
    errors = {e["field"]: (e["predicted"], e["expected"]) for e in report["field_errors"]}
    assert errors["dose"][1] == "15 mg"
    assert report["end_to_end_exact_rate"] == 0.0


def test_null_gold_requires_null_prediction_and_partial_date_precision():
    gold = [_gold_med(start_date="2023-07", start_date_precision="month", prescriber=None)]
    exact = [_finding(start_date="07/2023", prescriber=None)]
    r1 = evaluate_case(_case_result("c1", exact), _gold(gold))
    assert r1["record_exact_rate"] == 1.0
    wrong = [_finding(start_date="2023-07-01", prescriber="Self")]
    r2 = evaluate_case(_case_result("c1", wrong), _gold(gold))
    fields = {e["field"] for e in r2["field_errors"]}
    assert fields == {"start_date", "prescriber"}
    assert r2["record_exact_rate"] == 0.0


def test_distractor_hits_detected_but_not_when_drug_is_also_a_real_medication():
    gold = _gold(
        [_gold_med(medication="Sumatriptan")],
        excluded=[
            {"name": "Penicillin", "aliases": [], "reason": "allergy", "page": 2},
            {"name": "Sumatriptan (sister's)", "aliases": [], "reason": "family history", "page": 3},
        ],
    )
    preds = [
        _finding(medication="Sumatriptan"),
        _finding(medication="Penicillin"),
    ]
    report = evaluate_case(_case_result("c1", preds), gold)
    assert [d["name"] for d in report["distractor_hits"]] == ["Penicillin"]
    assert report["fp"] == 1  # penicillin is also a spurious medication record


def test_match_records_is_one_to_one():
    preds = [_finding(), _finding()]
    pairs, unmatched_pred, unmatched_gold = match_records(preds, [_gold_med()])
    assert pairs == [(0, 0)]
    assert unmatched_pred == [1]
    assert unmatched_gold == []


def test_evaluate_directory_and_reports(tmp_path):
    out = tmp_path / "out"
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "c1.gold.json").write_text(json.dumps(_gold([_gold_med()], case_id="c1")), encoding="utf-8")
    write_case_outputs(_case_result("c1", [_finding()]), out)

    report = evaluate(out, gold)
    assert report["overall"]["gold_count"] == 1
    assert report["overall"]["tp"] == 1
    assert report["overall"]["avg_cost_per_case_usd"] == 0.08
    md = render_markdown(report)
    assert "| c1 |" in md and "Field accuracy" in md
    path = write_eval_report(report, out)
    assert path.exists() and (out / "eval_report.md").exists()
