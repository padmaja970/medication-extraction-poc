"""Tests for the local web UI backend (stdlib HTTP server + JSON API).

Spins the real server on an ephemeral localhost port against a temporary
workspace containing freshly generated synthetic cases.
"""

from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from medextract import synthetic
from medextract.webapp import AppState, create_server, load_dotenv, medications_to_csv

STATIC_DIR = Path(__file__).resolve().parent.parent / "medextract" / "web"


class Client:
    def __init__(self, base: str):
        self.base = base

    def request(self, method: str, path: str, body: dict | None = None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
                return resp.status, dict(resp.headers), raw
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, dict(exc.headers), raw

    def json(self, method: str, path: str, body: dict | None = None):
        status, headers, raw = self.request(method, path, body)
        try:
            return status, json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            return status, raw


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    root = tmp_path_factory.mktemp("workspace")
    synthetic.generate_all(root / "cases")
    state = AppState(
        root=root,
        cases_dir=root / "cases",
        uploads_dir=root / "uploads",
        outputs_dir=root / "outputs",
        static_dir=STATIC_DIR,
    )
    server = create_server(state, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = Client(f"http://127.0.0.1:{server.server_address[1]}")
    try:
        yield client, state, root
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _no_credentials(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# Static assets + meta
# ---------------------------------------------------------------------------
def test_static_index_and_assets_are_served(workspace):
    client, _state, _root = workspace
    status, headers, raw = client.request("GET", "/")
    assert status == 200 and "text/html" in headers["Content-Type"]
    assert b"MedExtract" in raw and b"/static/app.js" in raw
    status, headers, raw = client.request("GET", "/static/app.js")
    assert status == 200 and "javascript" in headers["Content-Type"] and b"openPageViewer" in raw
    status, headers, raw = client.request("GET", "/static/styles.css")
    assert status == 200 and "text/css" in headers["Content-Type"]


def test_static_path_traversal_is_blocked(workspace):
    client, _state, _root = workspace
    for path in ("/static/../webapp.py", "/static/%2e%2e/webapp.py", "/static/..%2fwebapp.py", "/static/sub/evil.js"):
        status, _headers, _raw = client.request("GET", path)
        assert status == 404, path


def test_meta_endpoint(workspace):
    client, _state, _root = workspace
    status, meta = client.json("GET", "/api/meta")
    assert status == 200
    assert meta["default_model"] == "claude-opus-5-5"
    assert [m["id"] for m in meta["models"]] == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    assert meta["default_effort"] == "high"
    assert meta["has_anthropic_credentials"] is False
    assert meta["anthropic_base_url_set"] is False
    assert meta["prompt_version"] == "v1"


# ---------------------------------------------------------------------------
# Case listing + uploads
# ---------------------------------------------------------------------------
def test_cases_listing_for_synthetic_cases(workspace):
    client, _state, _root = workspace
    status, data = client.json("GET", "/api/cases")
    assert status == 200
    cases = {c["case_id"]: c for c in data["cases"]}
    assert set(cases) == {"case_01_typed_clean", "case_02_scanned_mixed", "case_03_messy_typed"}
    assert cases["case_01_typed_clean"]["pages_total"] == 5
    assert cases["case_01_typed_clean"]["scanned_pages"] == []
    assert cases["case_02_scanned_mixed"]["scanned_pages"] == [1, 2, 3, 5]
    assert all(c["source"] == "synthetic" and c["has_gold"] for c in cases.values())
    assert all(c["result"] is None for c in cases.values())


def test_upload_validation_errors(workspace):
    client, _state, _root = workspace
    status, data = client.json("POST", "/api/cases/upload", {"filename": "notes.txt", "data_base64": ""})
    assert status == 400 and "pdf" in data["error"].lower()
    status, data = client.json("POST", "/api/cases/upload", {"filename": "x.pdf", "data_base64": "!!!not-base64!!!"})
    assert status == 400
    status, data = client.json("POST", "/api/cases/upload", {
        "filename": "x.pdf", "data_base64": base64.b64encode(b"hello world").decode()})
    assert status == 400 and "pdf" in data["error"].lower()
    # Retyping the name of a bundled synthetic case is rejected.
    pdf_b64 = base64.b64encode((Path(_root / "cases" / "case_01_typed_clean.pdf")).read_bytes()).decode()
    status, data = client.json("POST", "/api/cases/upload", {"filename": "case_01_typed_clean.pdf", "data_base64": pdf_b64})
    assert status == 409 and "synthetic" in data["error"].lower()


def test_upload_valid_pdf_creates_uploaded_case(workspace):
    client, state, root = workspace
    pdf_b64 = base64.b64encode((root / "cases" / "case_01_typed_clean.pdf").read_bytes()).decode()
    status, data = client.json("POST", "/api/cases/upload", {"filename": "my client packet!.pdf", "data_base64": pdf_b64})
    assert status == 201
    case = data["case"]
    assert case["source"] == "uploaded" and case["has_gold"] is False
    assert case["pages_total"] == 5
    assert case["case_id"] == "my_client_packet"  # sanitised stem
    assert (state.uploads_dir / "my_client_packet.pdf").is_file()

    status, data = client.json("GET", "/api/cases")
    ids = [c["case_id"] for c in data["cases"]]
    assert "my_client_packet" in ids

    # Uploaded case runs and produces outputs without a gold evaluation.
    status, detail = client.json("POST", "/api/cases/my_client_packet/run", {"provider": "heuristic"})
    assert status == 200
    assert detail["summary"]["evaluation"] is None
    assert detail["summary"]["result"]["medications_count"] == 9
    assert (state.outputs_dir / "my_client_packet" / "extraction.json").is_file()


# ---------------------------------------------------------------------------
# Running extraction
# ---------------------------------------------------------------------------
def test_run_heuristic_case(workspace):
    client, state, _root = workspace
    status, detail = client.json("POST", "/api/cases/case_01_typed_clean/run", {"provider": "heuristic"})
    assert status == 200
    ex = detail["extraction"]
    assert ex["provider"] == "heuristic" and ex["model"] == "heuristic-rules-v1"
    assert len(ex["medications"]) == 9
    assert detail["summary"]["result"]["medications_count"] == 9
    assert detail["summary"]["result"]["cost_usd"] == 0.0
    ev = detail["summary"]["evaluation"]
    assert ev["gold_count"] == 9 and ev["tp"] == 9 and ev["fp"] == 0 and ev["fn"] == 0
    assert ev["end_to_end_exact_rate"] == pytest.approx(7 / 9, abs=1e-3)
    assert "elapsed_seconds" in detail

    case_dir = state.outputs_dir / "case_01_typed_clean"
    for name in ("extraction.json", "medications.csv", "review.html"):
        assert (case_dir / name).is_file(), name
    csv_first = (case_dir / "medications.csv").read_text(encoding="utf-8").splitlines()[0]
    assert csv_first.startswith("medication,name_as_written,dose,frequency,start_date")
    summary = json.loads((state.outputs_dir / "run_summary.json").read_text(encoding="utf-8"))
    summary_ids = [c["case_id"] for c in summary["cases"]]
    assert "case_01_typed_clean" in summary_ids
    assert summary["totals"]["cases"] == len(summary_ids)

    # CSV helper keeps columns aligned when values are None.
    csv_text = medications_to_csv([{"medication": "X", "name_as_written": "X", "page": 1, "status": "active"}])
    assert csv_text.splitlines()[1].startswith("X,X,") and ",1,active," in csv_text


def test_run_scanned_case_reports_warnings_and_scanned_citations(workspace):
    client, _state, _root = workspace
    status, detail = client.json("POST", "/api/cases/case_02_scanned_mixed/run", {"provider": "heuristic"})
    assert status == 200
    ex = detail["extraction"]
    assert any("scanned pages" in w for w in ex["warnings"])
    assert detail["summary"]["result"]["medications_count"] == 4
    kinds = {p["page"]: p["kind"] for p in ex["pages"]}
    assert kinds[2] == "scanned" and kinds[4] == "text"


def test_run_errors(workspace):
    client, _state, _root = workspace
    status, data = client.json("POST", "/api/cases/case_01_typed_clean/run", {"provider": "openai"})
    assert status == 400
    status, data = client.json("POST", "/api/cases/case_01_typed_clean/run", {"provider": "anthropic", "model": "not-a-model"})
    assert status == 400
    status, data = client.json("POST", "/api/cases/no_such_case/run", {"provider": "heuristic"})
    assert status == 404
    status, data = client.json("GET", "/api/cases/no_such_case")
    assert status == 404


# ---------------------------------------------------------------------------
# Reviewer overlay
# ---------------------------------------------------------------------------
def test_review_roundtrip_and_exports(workspace):
    client, state, _root = workspace
    case_id = "case_03_messy_typed"
    # Cannot save a review before extraction exists.
    status, data = client.json("POST", f"/api/cases/{case_id}/review", {"medications": [], "decisions": [], "notes": ""})
    assert status == 409

    status, detail = client.json("POST", f"/api/cases/{case_id}/run", {"provider": "heuristic"})
    assert status == 200
    meds = detail["extraction"]["medications"]
    assert len(meds) == 8

    # Sanity: decisions length must match medications length.
    status, data = client.json("POST", f"/api/cases/{case_id}/review", {"medications": meds, "decisions": ["accepted"], "notes": ""})
    assert status == 400

    reviewed = [dict(m) for m in meds]
    reviewed[0] = dict(reviewed[0], dose="7.5 mg", citation_status="manual")
    decisions = ["accepted"] + [None] * (len(reviewed) - 2) + ["flagged"]
    status, detail = client.json("POST", f"/api/cases/{case_id}/review", {
        "medications": reviewed, "decisions": decisions, "notes": "Checked against source pages.",
    })
    assert status == 200
    rev = detail["review"]
    assert rev["notes"] == "Checked against source pages."
    assert rev["medications"][0]["dose"] == "7.5 mg"
    assert rev["decisions"][0] == "accepted" and rev["decisions"][-1] == "flagged"
    summary = detail["summary"]["review"]
    assert summary["accepted"] == 1 and summary["flagged"] == 1 and summary["decided"] == 2
    assert (state.outputs_dir / case_id / "review.json").is_file()

    # Final export includes reviewer edits; plain export keeps model output.
    status, _h, raw_final = client.request("GET", f"/api/cases/{case_id}/download/extraction.json?final=1")
    assert status == 200
    final = json.loads(raw_final)
    assert final["medications"][0]["dose"] == "7.5 mg"
    assert final["review"]["notes"] == "Checked against source pages."
    status, _h, raw_model = client.request("GET", f"/api/cases/{case_id}/download/extraction.json")
    model_out = json.loads(raw_model)
    assert model_out["medications"][0]["dose"] != "7.5 mg"
    assert "review" not in model_out

    status, _h, csv_final = client.request("GET", f"/api/cases/{case_id}/download/medications.csv?final=1")
    assert status == 200 and "7.5 mg" in csv_final.decode("utf-8")

    # Re-running clears the stale overlay.
    status, detail = client.json("POST", f"/api/cases/{case_id}/run", {"provider": "heuristic"})
    assert status == 200 and detail["review"] is None

    # Delete review endpoint returns the model output again.
    status, detail = client.json("POST", f"/api/cases/{case_id}/review", {"medications": reviewed, "decisions": decisions, "notes": ""})
    assert status == 200 and detail["review"] is not None
    status, detail = client.json("DELETE", f"/api/cases/{case_id}/review")
    assert status == 200 and detail["review"] is None


# ---------------------------------------------------------------------------
# Page images with evidence highlight
# ---------------------------------------------------------------------------
def test_page_image_highlight_text_page(workspace):
    client, _state, _root = workspace
    quote = urllib.parse.quote("Methotrexate 15 mg oral once weekly 01/10/2025 Elena Vasquez, MD Active")
    status, headers, raw = client.request("GET", f"/api/cases/case_01_typed_clean/page/2.png?quote={quote}")
    assert status == 200
    assert headers["Content-Type"] == "image/png"
    assert raw.startswith(b"\x89PNG")
    assert headers.get("X-Quote-Highlighted") == "1"


def test_page_image_without_quote_and_scanned_page(workspace):
    client, _state, _root = workspace
    status, headers, raw = client.request("GET", "/api/cases/case_01_typed_clean/page/1.png")
    assert status == 200 and raw.startswith(b"\x89PNG") and headers.get("X-Quote-Highlighted") == "0"
    # Scanned page: renders the page image; no text layer to highlight.
    status, headers, raw = client.request("GET", "/api/cases/case_02_scanned_mixed/page/2.png?quote=Topiramate%2050%20mg")
    assert status == 200 and raw.startswith(b"\x89PNG") and headers.get("X-Quote-Highlighted") == "0"
    # Out-of-range page and unknown routes.
    status, _h, _r = client.request("GET", "/api/cases/case_01_typed_clean/page/99.png")
    assert status == 404
    status, _h, _r = client.request("GET", "/api/cases/case_01_typed_clean/page/abc.png")
    assert status == 404
    # Raw PDF passthrough.
    status, headers, raw = client.request("GET", "/api/cases/case_01_typed_clean/pdf")
    assert status == 200 and raw.startswith(b"%PDF-") and headers["Content-Type"] == "application/pdf"


# ---------------------------------------------------------------------------
# Evaluation endpoint + delete + regenerate
# ---------------------------------------------------------------------------
def test_evaluation_endpoint_before_and_after_runs(workspace):
    client, state, _root = workspace
    # Fresh outputs dir: nothing evaluated yet.
    import shutil
    if state.outputs_dir.exists():
        shutil.rmtree(state.outputs_dir)
    status, rep = client.json("GET", "/api/evaluation")
    assert status == 200 and rep["available"] is False
    assert set(rep["gold_cases"]) == {"case_01_typed_clean", "case_02_scanned_mixed", "case_03_messy_typed"}

    client.json("POST", "/api/cases/case_01_typed_clean/run", {"provider": "heuristic"})
    client.json("POST", "/api/cases/case_03_messy_typed/run", {"provider": "heuristic"})
    status, rep = client.json("GET", "/api/evaluation")
    assert status == 200 and rep["available"] is True
    assert rep["not_run"] == ["case_02_scanned_mixed"]
    assert rep["cases"]["case_02_scanned_mixed"]["not_run"] is True
    o = rep["overall"]
    # Only the two evaluated cases count toward the aggregate: 9 + 8 = 17 gold records, all matched.
    assert o["gold_count"] == 17 and o["tp"] == 17 and o["fp"] == 0 and o["fn"] == 0
    assert o["total_cost_usd"] == 0.0
    # Baseline gets 2 of the 17 doses wrong across these two cases (metformin & lisinopril from the superseded list).
    assert o["field_accuracy"]["dose"]["correct"] == 15 and o["field_accuracy"]["dose"]["total"] == 17
    assert set(o["grounding"]) >= {"verified", "quote_not_found", "unverifiable_scanned", "page_out_of_range"}


def test_delete_and_regenerate(workspace):
    client, state, root = workspace
    # Uploaded case: delete removes PDF + outputs.
    pdf_b64 = base64.b64encode((root / "cases" / "case_03_messy_typed.pdf").read_bytes()).decode()
    status, data = client.json("POST", "/api/cases/upload", {"filename": "temp_case.pdf", "data_base64": pdf_b64})
    assert status == 201
    client.json("POST", "/api/cases/temp_case/run", {"provider": "heuristic"})
    assert (state.uploads_dir / "temp_case.pdf").is_file()
    status, data = client.json("DELETE", "/api/cases/temp_case")
    assert status == 200 and data == {"ok": True}
    assert not (state.uploads_dir / "temp_case.pdf").exists()
    assert not (state.outputs_dir / "temp_case").exists()
    status, data = client.json("GET", "/api/cases/temp_case")
    assert status == 404

    # Synthetic case: delete clears outputs only, the case stays.
    client.json("POST", "/api/cases/case_01_typed_clean/run", {"provider": "heuristic"})
    status, data = client.json("DELETE", "/api/cases/case_01_typed_clean")
    assert status == 200
    assert not (state.outputs_dir / "case_01_typed_clean").exists()
    assert (state.cases_dir / "case_01_typed_clean.pdf").is_file()
    status, detail = client.json("GET", "/api/cases/case_01_typed_clean")
    assert status == 200 and detail["extraction"] is None

    # Regenerate synthetic cases.
    status, data = client.json("POST", "/api/synthetic/generate")
    assert status == 200
    synthetic_cases = [c for c in data["cases"] if c["source"] == "synthetic"]
    assert len(synthetic_cases) == 3


# ---------------------------------------------------------------------------
# .env loader (moved from the old CLI module)
# ---------------------------------------------------------------------------
def test_load_dotenv_sets_missing_vars_and_keeps_existing(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nMEDEXTRACT_TEST_KEY=from-file\n"
        'export MEDEXTRACT_TEST_QUOTED="quoted value"\n'
        "MEDEXTRACT_TEST_EXISTING=from-file\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("MEDEXTRACT_TEST_KEY", raising=False)
    monkeypatch.delenv("MEDEXTRACT_TEST_QUOTED", raising=False)
    monkeypatch.setenv("MEDEXTRACT_TEST_EXISTING", "from-env")
    load_dotenv(env_file)
    import os
    assert os.environ["MEDEXTRACT_TEST_KEY"] == "from-file"
    assert os.environ["MEDEXTRACT_TEST_QUOTED"] == "quoted value"
    assert os.environ["MEDEXTRACT_TEST_EXISTING"] == "from-env"
    load_dotenv(tmp_path / "missing.env")  # no-op
