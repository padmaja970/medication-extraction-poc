"""Local web UI backend for the medication-extraction POC.

The UI replaces the former command-line workflow: a single local process serves
a static single-page app and a small JSON API (stdlib ``http.server`` — no web
framework dependency). Everything binds to 127.0.0.1; this is a single-user
local tool, not a multi-tenant service.

Layout managed by the UI (all under the workspace root):

    cases/                 bundled synthetic cases: <case_id>.pdf + <case_id>.gold.json
    uploads/               case PDFs uploaded through the UI (a <case_id>.gold.json beside a PDF is optional)
    outputs/<case_id>/     extraction.json, medications.csv, review.html, review.json

Run with ``python -m medextract`` (or ``python run.py``) in this repo.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pymupdf
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .cost import load_pricing
from .evaluate import build_report, evaluate_case, load_gold, load_predictions
from .pdf import classify_page, describe_pdf
from .pipeline import CSV_COLUMNS, process_case, write_case_outputs, write_run_summary
from .prompts import PROMPT_VERSION
from .providers import ProviderError, create_provider
from .report import write_review_html
from .schema import CaseResult, MedicationFinding
from .synthetic import generate_all

MAX_UPLOAD_BYTES = 40 * 1024 * 1024
# Models offered in the UI (ids must exist in pricing.yaml).
UI_MODELS = [
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "note": "default - best accuracy, $4 / $20 per MTok"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "note": "faster & half the price, $2 / $10 per MTok"},
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "note": "cheapest, $0.10 / $0.50 per MTok"},
]
UI_EFFORTS = ["low", "medium", "high", "xhigh", "max"]
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_dotenv(path: str | Path = ".env") -> None:
    """Load simple KEY=VALUE lines from a local .env file into the environment (existing vars win).

    Keeps credentials out of shell history; .env is git-ignored. Values are never printed.
    """
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------------------------------------------------------------------------
# Application state
# ---------------------------------------------------------------------------
@dataclass
class AppState:
    root: Path
    cases_dir: Path
    uploads_dir: Path
    outputs_dir: Path
    static_dir: Path
    lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def default(cls, root: str | Path | None = None) -> "AppState":
        root = Path(root) if root else Path(__file__).resolve().parent.parent
        root = root.resolve()
        return cls(
            root=root,
            cases_dir=root / "cases",
            uploads_dir=root / "uploads",
            outputs_dir=root / "outputs",
            static_dir=Path(__file__).resolve().parent / "web",
        )

    # -- paths --------------------------------------------------------------
    def synthetic_pdfs(self) -> dict[str, Path]:
        if not self.cases_dir.is_dir():
            return {}
        return {p.stem: p for p in sorted(self.cases_dir.glob("*.pdf"))}

    def uploaded_pdfs(self) -> dict[str, Path]:
        if not self.uploads_dir.is_dir():
            return {}
        return {p.stem: p for p in sorted(self.uploads_dir.glob("*.pdf"))}

    def pdf_path(self, case_id: str) -> Path:
        if case_id in self.synthetic_pdfs():
            return self.synthetic_pdfs()[case_id]
        if case_id in self.uploaded_pdfs():
            return self.uploaded_pdfs()[case_id]
        raise ApiError(HTTPStatus.NOT_FOUND, f"Case not found: {case_id}")

    def source_of(self, case_id: str) -> str:
        return "synthetic" if case_id in self.synthetic_pdfs() else "uploaded"

    def case_dir(self, case_id: str) -> Path:
        return self.outputs_dir / case_id

    def gold_for(self, case_id: str) -> dict | None:
        """Gold labels live next to the case PDF as ``<case_id>.gold.json`` in the same folder."""
        try:
            pdf = self.pdf_path(case_id)
        except ApiError:
            return None
        path = pdf.with_name(f"{case_id}.gold.json")
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        return None

    def load_result(self, case_id: str) -> CaseResult | None:
        path = self.case_dir(case_id) / "extraction.json"
        if not path.is_file():
            return None
        try:
            return CaseResult.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def load_review(self, case_id: str) -> dict | None:
        path = self.case_dir(case_id) / "review.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    # -- summaries ------------------------------------------------------------
    def case_summary(self, case_id: str) -> dict:
        pdf = self.pdf_path(case_id)
        source = self.source_of(case_id)
        try:
            pages_total, scanned = describe_pdf(pdf)
        except Exception:
            pages_total, scanned = 0, []
        gold = self.gold_for(case_id)
        has_gold = gold is not None
        result = self.load_result(case_id)
        review = self.load_review(case_id)

        result_summary = None
        evaluation = None
        if result is not None:
            flagged = sum(1 for m in result.medications if m.citation_status not in ("verified", "unverifiable_scanned"))
            scanned_cites = sum(1 for m in result.medications if m.citation_status == "unverifiable_scanned")
            result_summary = {
                "provider": result.provider,
                "model": result.model,
                "generated_at": result.generated_at,
                "prompt_version": result.prompt_version,
                "medications_count": len(result.medications),
                "warnings_count": len(result.warnings),
                "flagged_citations": flagged,
                "scanned_citations": scanned_cites,
                "cost_usd": result.cost.total_usd,
                "usage": result.usage.model_dump(),
            }
            if gold is not None:
                rep = evaluate_case(result, gold)
                evaluation = {
                    "gold_count": rep["gold_count"],
                    "tp": rep["tp"], "fp": rep["fp"], "fn": rep["fn"],
                    "precision": rep["precision"], "recall": rep["recall"],
                    "record_exact_rate": rep["record_exact_rate"],
                    "end_to_end_exact_rate": rep["end_to_end_exact_rate"],
                    "distractor_hits": len(rep["distractor_hits"]),
                }

        review_summary = None
        if review is not None:
            decisions = review.get("decisions") or []
            review_summary = {
                "updated_at": review.get("updated_at"),
                "medications_count": len(review.get("medications") or []),
                "accepted": sum(1 for d in decisions if d == "accepted"),
                "flagged": sum(1 for d in decisions if d == "flagged"),
                "decided": sum(1 for d in decisions if d in ("accepted", "flagged")),
            }

        return {
            "case_id": case_id,
            "source": source,
            "pdf_name": pdf.name,
            "pages_total": pages_total,
            "scanned_pages": scanned,
            "has_gold": has_gold,
            "result": result_summary,
            "review": review_summary,
            "evaluation": evaluation,
        }

    def list_cases(self) -> list[dict]:
        syn = self.synthetic_pdfs()
        upl = self.uploaded_pdfs()
        order = list(syn) + list(upl)
        return [self.case_summary(cid) for cid in order]

    def case_detail(self, case_id: str) -> dict:
        summary = self.case_summary(case_id)
        result = self.load_result(case_id)
        return {
            "summary": summary,
            "extraction": result.model_dump() if result is not None else None,
            "review": self.load_review(case_id),
            "gold": self.gold_for(case_id),
        }

    # -- actions ----------------------------------------------------------------
    def run_case(self, case_id: str, provider_name: str, model: str | None, effort: str | None) -> dict:
        pdf = self.pdf_path(case_id)
        if provider_name == "heuristic":
            provider = create_provider("heuristic")
        elif provider_name == "anthropic":
            model = model or DEFAULT_MODEL
            effort = effort or DEFAULT_EFFORT
            if model not in {m["id"] for m in UI_MODELS}:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"Unsupported model: {model}")
            if effort not in UI_EFFORTS:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"Unsupported effort: {effort}")
            provider = create_provider("anthropic", model=model, effort=effort)
        else:
            raise ApiError(HTTPStatus.BAD_REQUEST, "provider must be 'anthropic' or 'heuristic'")

        with self.lock:
            started = time.time()
            try:
                result = process_case(pdf, provider)
            except ProviderError as exc:
                raise ApiError(HTTPStatus.BAD_GATEWAY, str(exc)) from exc
            write_case_outputs(result, self.outputs_dir)
            write_review_html(result, self.case_dir(case_id) / "review.html")
            # A fresh extraction supersedes any earlier reviewer overlay.
            stale_review = self.case_dir(case_id) / "review.json"
            if stale_review.exists():
                stale_review.unlink()
            write_run_summary(self.outputs_dir)
        elapsed = round(time.time() - started, 2)
        detail = self.case_detail(case_id)
        detail["elapsed_seconds"] = elapsed
        return detail

    def save_review(self, case_id: str, payload: dict) -> dict:
        self.pdf_path(case_id)  # 404 if unknown
        if self.load_result(case_id) is None:
            raise ApiError(HTTPStatus.CONFLICT, "Run extraction for this case before saving a review.")
        try:
            review = ReviewPayload.model_validate(payload)
        except ValidationError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Invalid review payload: {exc.errors()[0].get('msg')}") from exc
        if len(review.decisions) != len(review.medications):
            raise ApiError(HTTPStatus.BAD_REQUEST, "decisions length must match medications length")
        record = {
            "updated_at": _utcnow(),
            "notes": review.notes,
            "decisions": review.decisions,
            "medications": [m.model_dump() for m in review.medications],
        }
        with self.lock:
            case_dir = self.case_dir(case_id)
            case_dir.mkdir(parents=True, exist_ok=True)
            (case_dir / "review.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return self.case_detail(case_id)

    def delete_review(self, case_id: str) -> dict:
        self.pdf_path(case_id)
        path = self.case_dir(case_id) / "review.json"
        with self.lock:
            if path.exists():
                path.unlink()
        return self.case_detail(case_id)

    def generate_synthetic(self) -> list[dict]:
        with self.lock:
            generate_all(self.cases_dir)
        return self.list_cases()

    def upload_pdf(self, filename: str, data_base64: str) -> dict:
        clean_name = Path(filename or "").name
        if not clean_name.lower().endswith(".pdf"):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Only .pdf files can be uploaded.")
        stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", Path(clean_name).stem).strip("_")[:80]
        if not stem:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Filename has no usable characters for a case id.")
        if stem in self.synthetic_pdfs():
            raise ApiError(HTTPStatus.CONFLICT, f"'{stem}' is the id of a bundled synthetic case; rename the file.")
        try:
            raw = base64.b64decode(data_base64 or "", validate=True)
        except Exception as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, "File data is not valid base64.") from exc
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "PDF exceeds the 40 MB upload limit.")
        if not raw.startswith(b"%PDF-"):
            raise ApiError(HTTPStatus.BAD_REQUEST, "The uploaded file is not a PDF.")
        try:
            doc = pymupdf.open(stream=raw, filetype="pdf")
            page_count = len(doc)
            doc.close()
        except Exception as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, "The PDF could not be opened.") from exc
        if page_count < 1:
            raise ApiError(HTTPStatus.BAD_REQUEST, "The PDF has no pages.")
        with self.lock:
            self.uploads_dir.mkdir(parents=True, exist_ok=True)
            (self.uploads_dir / f"{stem}.pdf").write_bytes(raw)
            # Re-uploading under the same name replaces the previous result + review.
            old_dir = self.case_dir(stem)
            if old_dir.exists():
                shutil.rmtree(old_dir)
        return self.case_summary(stem)

    def delete_case(self, case_id: str) -> None:
        pdf = self.pdf_path(case_id)
        with self.lock:
            case_dir = self.case_dir(case_id)
            if case_dir.exists():
                shutil.rmtree(case_dir)
            if self.source_of(case_id) == "uploaded" and pdf.exists():
                pdf.unlink()
            write_run_summary(self.outputs_dir)

    # -- evaluation -------------------------------------------------------------
    def evaluation(self) -> dict:
        gold = load_gold(self.cases_dir, self.uploads_dir)
        preds = load_predictions(self.outputs_dir) if self.outputs_dir.is_dir() else {}
        cases: dict[str, dict] = {}
        not_run: list[str] = []
        for cid, g in gold.items():
            pred = preds.get(cid)
            if pred is None:
                not_run.append(cid)
                continue
            cases[cid] = evaluate_case(pred, g)
        if not cases:
            return {"available": False, "not_run": not_run, "gold_cases": list(gold)}
        report = build_report(cases)
        for cid in not_run:
            report["cases"].setdefault(cid, {"case_id": cid, "not_run": True})
        report["not_run"] = not_run
        report["gold_cases"] = list(gold)
        report["available"] = True
        report["generated_at"] = _utcnow()
        return report

    def meta(self) -> dict:
        pricing = load_pricing()
        return {
            "version": __version__,
            "prompt_version": PROMPT_VERSION,
            "pricing_version": pricing.version,
            "models": UI_MODELS,
            "efforts": UI_EFFORTS,
            "default_model": DEFAULT_MODEL,
            "default_effort": DEFAULT_EFFORT,
            "has_anthropic_credentials": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")),
            "anthropic_base_url_set": bool(os.environ.get("ANTHROPIC_BASE_URL")),
            "workspace": str(self.root),
            "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
        }

    def pricing(self) -> dict:
        table = load_pricing()
        rows = []
        for name, p in {**table.models, **table.offline_models}.items():
            rows.append({"model": name, "input": p.input, "output": p.output, "cache_write_5m": p.cache_write_5m,
                         "cache_read": p.cache_read, "offline": name in table.offline_models})
        return {"version": table.version, "models": rows}


# ---------------------------------------------------------------------------
# Request payload models
# ---------------------------------------------------------------------------
class RunPayload(BaseModel):
    provider: str = "heuristic"
    model: str | None = None
    effort: str | None = None


class ReviewPayload(BaseModel):
    medications: list[MedicationFinding]
    decisions: list[str | None] = Field(default_factory=list)
    notes: str = ""


class UploadPayload(BaseModel):
    filename: str
    data_base64: str


# ---------------------------------------------------------------------------
# Page rendering with evidence highlight
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"[A-Za-z0-9/.,\-]+")


def find_highlight_rects(page: "pymupdf.Page", quote: str | None) -> list[Any]:
    """Locate a (possibly multi-line / multi-cell) quote on a text page as a list of rects."""
    if not quote:
        return []
    tokens = [t.strip(".,") for t in _TOKEN_RE.findall(quote)]
    tokens = [t for t in tokens if t][:70]
    rects: list[Any] = []
    i = 0
    while i < len(tokens):
        matched = False
        for k in range(min(10, len(tokens) - i), 0, -1):
            frag = " ".join(tokens[i:i + k])
            if len(frag) < 2:
                continue
            try:
                hits = page.search_for(frag)
            except Exception:
                hits = []
            if hits:
                for r in hits:
                    if not any(abs(r.x0 - o.x0) < 1 and abs(r.y0 - o.y0) < 1 for o in rects):
                        rects.append(r)
                i += k
                matched = True
                break
        if not matched:
            i += 1
    return rects


def render_page_image(pdf_path: str | Path, page_number: int, quote: str | None = None, dpi: int = 110) -> tuple[bytes, bool]:
    """Render one page to PNG; highlight the evidence quote on text-layer pages when found."""
    doc = pymupdf.open(str(pdf_path))
    try:
        if not 1 <= page_number <= len(doc):
            raise ApiError(HTTPStatus.NOT_FOUND, f"Page {page_number} does not exist in this PDF.")
        page = doc[page_number - 1]
        from .pdf import _largest_image_coverage

        is_text = classify_page(page.get_text("text") or "", _largest_image_coverage(page)) == "text"
        highlighted = False
        if quote and is_text:
            rects = find_highlight_rects(page, quote)
            for r in rects:
                try:
                    page.draw_rect(r, color=(0.86, 0.48, 0.0), fill=(1.0, 0.87, 0.2), width=1.1,
                                   fill_opacity=0.32, overlay=True)
                except TypeError:  # older PyMuPDF without fill_opacity
                    page.draw_rect(r, color=(0.86, 0.48, 0.0), width=1.4)
            highlighted = bool(rects)
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        return pix.tobytes("png"), highlighted
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Export helpers
# ---------------------------------------------------------------------------
def medications_to_csv(medications: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for med in medications:
        row = {k: med.get(k) for k in CSV_COLUMNS}
        if row.get("start_date_precision") is None:
            row["start_date_precision"] = ""
        for k, v in list(row.items()):
            if v is None:
                row[k] = ""
        writer.writerow(row)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
}


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, state: AppState):
        self.state = state
        super().__init__(addr, handler)


class Handler(BaseHTTPRequestHandler):
    server: AppServer

    # -- plumbing -------------------------------------------------------------
    def log_message(self, fmt, *args):  # quiet request logging; errors go to stderr explicitly
        return

    @property
    def state(self) -> AppState:
        return self.server.state

    def _send(self, status: int, body: bytes, content_type: str, extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json({"error": message}, status=status)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD_BYTES * 2:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body too large.")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be valid JSON.") from exc
        if not isinstance(data, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be a JSON object.")
        return data

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                self._handle_api(method, path, query)
            elif method in ("GET", "HEAD"):
                self._serve_static(path)
            else:
                self._error(HTTPStatus.METHOD_NOT_ALLOWED, "Method not allowed")
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as exc:  # noqa: BLE001 - never leak a traceback to the browser
            traceback.print_exc(file=sys.stderr)
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"Unexpected server error: {exc}")

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    # -- static -------------------------------------------------------------
    def _serve_static(self, path: str) -> None:
        static = self.state.static_dir
        if path in ("/", "/index.html"):
            file_path = static / "index.html"
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
            if "/" in rel or "\\" in rel or ".." in rel or not rel:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
            file_path = static / rel
        else:
            raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
        if not file_path.is_file():
            raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
        ctype = _CONTENT_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
        self._send(HTTPStatus.OK, file_path.read_bytes(), ctype)

    # -- api ------------------------------------------------------------------
    def _handle_api(self, method: str, path: str, query: dict) -> None:
        state = self.state

        if path == "/api/meta" and method == "GET":
            return self._json(state.meta())
        if path == "/api/pricing" and method == "GET":
            return self._json(state.pricing())
        if path == "/api/cases" and method == "GET":
            return self._json({"cases": state.list_cases()})
        if path == "/api/cases/upload" and method == "POST":
            try:
                payload = UploadPayload.model_validate(self._read_json())
            except ValidationError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"Invalid upload payload: {exc.errors()[0].get('msg')}") from exc
            summary = state.upload_pdf(payload.filename, payload.data_base64)
            return self._json({"case": summary}, status=HTTPStatus.CREATED)
        if path == "/api/synthetic/generate" and method == "POST":
            cases = state.generate_synthetic()
            return self._json({"cases": cases})
        if path == "/api/evaluation" and method == "GET":
            return self._json(state.evaluation())

        m = re.fullmatch(r"/api/cases/([^/]+)(?:/(.*))?", path)
        if not m:
            raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
        case_id, rest = m.group(1), m.group(2) or ""

        if rest == "" and method == "GET":
            return self._json(state.case_detail(case_id))
        if rest == "" and method == "DELETE":
            state.delete_case(case_id)
            return self._json({"ok": True})
        if rest == "run" and method == "POST":
            try:
                payload = RunPayload.model_validate(self._read_json())
            except ValidationError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"Invalid run payload: {exc.errors()[0].get('msg')}") from exc
            detail = state.run_case(case_id, payload.provider, payload.model, payload.effort)
            return self._json(detail)
        if rest == "review" and method == "POST":
            return self._json(state.save_review(case_id, self._read_json()))
        if rest == "review" and method == "DELETE":
            return self._json(state.delete_review(case_id))

        m_page = re.fullmatch(r"page/(\d+)\.png", rest)
        if m_page and method == "GET":
            pdf = state.pdf_path(case_id)
            quote = (query.get("quote") or [None])[0]
            png, highlighted = render_page_image(pdf, int(m_page.group(1)), quote=quote)
            return self._send(HTTPStatus.OK, png, "image/png", {"X-Quote-Highlighted": "1" if highlighted else "0"})

        if rest == "pdf" and method == "GET":
            pdf = state.pdf_path(case_id)
            return self._send(HTTPStatus.OK, pdf.read_bytes(), "application/pdf",
                              {"Content-Disposition": f'inline; filename="{pdf.name}"'})

        if rest == "download/extraction.json" and method == "GET":
            result = state.load_result(case_id)
            if result is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "Run extraction first.")
            review = state.load_review(case_id)
            dump = result.model_dump()
            final = (query.get("final") or ["0"])[0] in ("1", "true")
            if final and review is not None:
                dump["medications"] = review["medications"]
                dump["review"] = {"updated_at": review.get("updated_at"), "decisions": review.get("decisions"), "notes": review.get("notes", "")}
            body = json.dumps(dump, indent=2, ensure_ascii=False).encode("utf-8")
            return self._send(HTTPStatus.OK, body, "application/json; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="{case_id}_extraction.json"'})

        if rest == "download/medications.csv" and method == "GET":
            result = state.load_result(case_id)
            if result is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "Run extraction first.")
            review = state.load_review(case_id)
            final = (query.get("final") or ["0"])[0] in ("1", "true")
            if final and review is not None:
                meds = review["medications"]
            else:
                meds = [m.model_dump() for m in result.medications]
            body = medications_to_csv(meds).encode("utf-8")
            return self._send(HTTPStatus.OK, body, "text/csv; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="{case_id}_medications.csv"'})

        if rest == "report.html" and method == "GET":
            report_path = state.case_dir(case_id) / "review.html"
            if not report_path.is_file():
                raise ApiError(HTTPStatus.NOT_FOUND, "No report yet - run extraction first.")
            return self._send(HTTPStatus.OK, report_path.read_bytes(), "text/html; charset=utf-8")

        raise ApiError(HTTPStatus.NOT_FOUND, "Not found")


# ---------------------------------------------------------------------------
# Server factory + launcher
# ---------------------------------------------------------------------------
def create_server(state: AppState, host: str = "127.0.0.1", port: int = 8765, port_attempts: int = 20) -> AppServer:
    """Bind the app server; if the port is busy try the next few, then an ephemeral port."""
    candidates = [port] + ([port + i for i in range(1, port_attempts)] if port else []) + [0]
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return AppServer((host, candidate), Handler, state)
        except OSError as exc:
            last_error = exc
            continue
    raise OSError(f"Could not bind a port on {host}: {last_error}")


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="medextract", description="Launch the MedExtract local web UI.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default 127.0.0.1, local only)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default 8765; next free port is used if busy)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")
    args = parser.parse_args(argv)

    root = Path(os.environ.get("MEDEXTRACT_WORKSPACE", Path(__file__).resolve().parent.parent))
    load_dotenv(root / ".env")
    state = AppState.default(root)
    server = create_server(state, host=args.host, port=args.port)
    url = f"http://{args.host}:{server.server_address[1]}"
    print(f"\n  MedExtract UI  ->  {url}")
    print(f"  Workspace: {state.root}")
    print("  Press Ctrl+C to stop.\n")
    if not args.no_browser and not os.environ.get("MEDEXTRACT_NO_BROWSER"):
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
