"""VeriTiga API — 3-way matching (PO / GRN / Invoice) service.

Milestone D-02: PostgreSQL-backed endpoints, idempotent benchmark auto-seed,
raw upload support for the AI-1 extractor, and upsertable HITL decisions.
Milestone AI-1 (D-03/D-04): ``/run`` extracts documents through
``extractor.extract_bundle_documents`` (structured fast path or OpenCode LLM),
runs the deterministic engine with the paid-invoice history, and invokes the
agent only when the engine requests agentic reasoning.
"""

import base64
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal

from langfuse import get_client, observe, propagate_attributes

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile

from database import connect_db, get_db, init_db
from seed import load_benchmark_bundles, seed_benchmark_bundles, seed_bundle
from services import agent, deterministic, extractor, llm_client, pdf_generator

load_dotenv()

logger = logging.getLogger(__name__)

SERVICE_NAME = "veritiga-api"
API_VERSION = "0.2.0"
DOC_TYPES = ("PO", "GRN", "INVOICE")
DECIDED_STATUSES = ("APPROVED_VOUCHER", "DISPUTED", "REJECTED")
ACTION_TO_STATUS = {
    "APPROVE_VOUCHER": "APPROVED_VOUCHER",
    "HOLD_AND_DISPUTE": "DISPUTED",
    "REJECT_DUPLICATE": "REJECTED",
}
UNKNOWN_VENDOR_NAME = "Unknown Vendor"

_raw_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
if not _raw_origins:
    # Local dev default; production sets ALLOWED_ORIGINS explicitly
    # (render.yaml uses "*" for the public, auth-free competition demo).
    _raw_origins = "http://localhost:5173,http://127.0.0.1:5173"
if _raw_origins == "*":
    ALLOWED_ORIGINS = ["*"]
else:
    ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]


# --------------------------------------------------------------------------- #
# Pydantic models
# --------------------------------------------------------------------------- #

class ServiceStatus(BaseModel):
    service: str
    status: str
    version: str


class HealthResponse(BaseModel):
    status: Literal["healthy", "unhealthy"]
    database: Literal["connected", "disconnected"]


class BundleSummary(BaseModel):
    id: str
    vendor_id: str | None = None
    vendor_name: str
    po_number: str | None = None
    grn_number: str | None = None
    invoice_number: str | None = None
    status: str
    po_total_idr: int
    invoice_total_idr: int
    financial_variance_idr: int
    payable_amount_idr: int
    created_at: datetime
    updated_at: datetime


class BundleCreateResponse(BundleSummary):
    docs_stored: int


class LineComparison(BaseModel):
    line_no: int
    item_po: str | None = None
    item_grn: str | None = None
    item_inv: str | None = None
    qty_po: float | None = None
    qty_grn: float | None = None
    qty_inv: float | None = None
    uom_po: str | None = None
    uom_grn: str | None = None
    uom_inv: str | None = None
    unit_price_po: int | None = None
    unit_price_inv: int | None = None
    variance_idr: int = 0
    flag_type: str | None = None
    agent_normalization_note: str | None = None


class AgentTrace(BaseModel):
    step_no: int
    tool_name: str
    tool_input: dict[str, Any]
    tool_output: dict[str, Any]
    reasoning: str
    created_at: datetime


class HitlDecision(BaseModel):
    action: Literal["APPROVE_VOUCHER", "HOLD_AND_DISPUTE", "REJECT_DUPLICATE"]
    reviewer_name: str
    reviewer_note: str | None = None
    final_dispute_text: str | None = None
    generated_pdf_url: str | None = None
    decided_at: datetime


class ExtractedItemOut(BaseModel):
    line_no: int
    item_name: str = ""
    qty: float = 0.0
    uom: str = ""
    unit_price_idr: int = 0


class ExtractedDocOut(BaseModel):
    doc_number: str = ""
    vendor_name: str = ""
    notes: str | None = None
    total_idr: int = 0
    confidence_score: float = 1.0
    items: list[ExtractedItemOut] = []


class BundleDetail(BundleSummary):
    dispute_draft: str | None = None
    line_comparisons: list[LineComparison] = []
    agent_traces: list[AgentTrace] = []
    hitl_decision: HitlDecision | None = None
    extracted_docs: dict[str, ExtractedDocOut | None] | None = None


class RunResponse(BaseModel):
    bundle_id: str
    status: str
    lines_total: int
    lines_flagged: int
    po_total_idr: int
    invoice_total_idr: int
    financial_variance_idr: int
    payable_amount_idr: int


class SampleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_bundle_id: str


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["APPROVE_VOUCHER", "HOLD_AND_DISPUTE", "REJECT_DUPLICATE"]
    reviewer_name: str = "Staf AP"
    reviewer_note: str | None = None
    final_dispute_text: str | None = None


class DecisionResponse(BaseModel):
    bundle_id: str
    action: str
    status: str
    generated_pdf_url: str
    decided_at: datetime


# --------------------------------------------------------------------------- #
# Application setup
# --------------------------------------------------------------------------- #

@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    seed_benchmark_bundles()
    yield
    try:
        # Flush pending Langfuse telemetry before exit; observability must
        # never break shutdown.
        get_client().flush()
    except Exception:
        pass


app = FastAPI(
    title="VeriTiga API",
    description="3-way matching (PO / GRN / Invoice) for accounts payable "
                "with human-in-the-loop approval.",
    version=API_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["*"],
)


def _require_bundle(db: Connection, bundle_id: str) -> dict:
    row = db.execute("SELECT * FROM bundles WHERE id = %s", (bundle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Bundle '{bundle_id}' not found.")
    return row


def _new_user_bundle_id(db: Connection) -> str:
    """Generate a unique upload-mode id (BND-USR-<6-char-hex>)."""
    while True:
        bundle_id = f"BND-USR-{uuid.uuid4().hex[:6]}"
        if not db.execute("SELECT 1 FROM bundles WHERE id = %s", (bundle_id,)).fetchone():
            return bundle_id


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #

@app.get("/", response_model=ServiceStatus)
def service_status():
    return ServiceStatus(service=SERVICE_NAME, status="ok", version=API_VERSION)


@app.get("/health", response_model=HealthResponse)
def health():
    try:
        with connect_db() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        return JSONResponse(
            status_code=503, content={"status": "unhealthy", "database": "disconnected"}
        )
    return HealthResponse(status="healthy", database="connected")


@app.get("/api/bundles", response_model=list[BundleSummary])
def list_bundles(db: Connection = Depends(get_db)):
    rows = db.execute(
        "SELECT * FROM bundles ORDER BY created_at DESC, id ASC"
    ).fetchall()
    return [BundleSummary(**row) for row in rows]


@app.post("/api/bundles", response_model=BundleCreateResponse, status_code=201)
async def create_bundle(request: Request, db: Connection = Depends(get_db)):
    """Create a bundle in one of two modes.

    - JSON body ``{"sample_bundle_id": "BND-09"}`` — benchmark sample mode:
      resets the bundle to ``UPLOADED`` (or inserts it if missing).
    - ``multipart/form-data`` with ``po_file``, ``grn_file``, ``invoice_file``
      — upload mode: files are read into memory (never written to disk) and
      stored raw (text or base64) for the AI-1 extractor.
    """
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        return await _create_from_sample(request, db)
    if content_type.startswith("multipart/form-data"):
        return await _create_from_uploads(request, db)
    raise HTTPException(
        status_code=415,
        detail="Unsupported Content-Type. Use application/json (sample mode) "
               "or multipart/form-data (upload mode).",
    )


async def _create_from_sample(request: Request, db: Connection) -> BundleCreateResponse:
    try:
        body = await request.json()
    except json.JSONDecodeError:
        raise HTTPException(status_code=422, detail="Request body is not valid JSON.")
    try:
        req = SampleCreateRequest.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid request body: {exc}")

    bundles = load_benchmark_bundles()
    if bundles is None:
        raise HTTPException(
            status_code=404,
            detail="Benchmark data file is not deployed "
                   "(backend/data/three_way_match_benchmark_12_bundles.json).",
        )
    sample = next((b for b in bundles if b.get("id") == req.sample_bundle_id), None)
    if sample is None:
        raise HTTPException(
            status_code=404,
            detail=f"Sample bundle '{req.sample_bundle_id}' not found in the benchmark dataset.",
        )

    existing = db.execute("SELECT 1 FROM bundles WHERE id = %s", (req.sample_bundle_id,)).fetchone()
    if existing is None:
        seed_bundle(db, sample, status="UPLOADED")
        docs_stored = len(DOC_TYPES)
    else:
        db.execute(
            "UPDATE bundles SET status = 'UPLOADED', updated_at = NOW() WHERE id = %s",
            (req.sample_bundle_id,),
        )
        # Refresh the benchmark documents so the sample always reflects the
        # current dataset (fixtures evolve; paid history stays untouched —
        # sample mode only ever applies to benchmark bundles).
        db.execute(
            "DELETE FROM extracted_docs WHERE bundle_id = %s", (req.sample_bundle_id,)
        )
        seed_bundle(db, sample, status="UPLOADED")
        docs_stored = len(DOC_TYPES)

    row = db.execute("SELECT * FROM bundles WHERE id = %s", (req.sample_bundle_id,)).fetchone()
    return BundleCreateResponse(**row, docs_stored=docs_stored)


async def _create_from_uploads(request: Request, db: Connection) -> BundleCreateResponse:
    form = await request.form()

    uploads: dict[str, dict] = {}
    for field, doc_type in (("po_file", "PO"), ("grn_file", "GRN"), ("invoice_file", "INVOICE")):
        upload = form.get(field)
        if not isinstance(upload, StarletteUploadFile):
            raise HTTPException(
                status_code=422,
                detail="Upload all three files (po_file, grn_file, invoice_file) "
                       "or use JSON sample mode.",
            )
        raw = await upload.read()  # in memory only; never written to disk
        decoded = None
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = None
        if decoded is not None and "\x00" not in decoded:
            # PostgreSQL JSONB cannot store U+0000, so NUL-bearing payloads
            # (common in PDFs) fall back to base64 like any other binary.
            content, encoding = decoded, "text"
        else:
            content, encoding = base64.b64encode(raw).decode("ascii"), "base64"
        uploads[doc_type] = {
            "filename": upload.filename,
            "content_type": upload.content_type or "application/octet-stream",
            "encoding": encoding,
            "content": content,
        }

    # Best-effort metadata from text JSON documents; raw PDFs/images stay
    # opaque until the AI-1 extractor (D-03) reads them.
    parsed: dict[str, dict] = {}
    for doc_type, wrapper in uploads.items():
        if wrapper["encoding"] == "text":
            try:
                candidate = json.loads(wrapper["content"])
            except json.JSONDecodeError:
                continue
            if isinstance(candidate, dict):
                parsed[doc_type] = candidate

    po_doc, grn_doc, inv_doc = parsed.get("PO"), parsed.get("GRN"), parsed.get("INVOICE")
    vendor_name = next(
        (doc["vendor_name"] for doc in (po_doc, inv_doc, grn_doc) if doc and doc.get("vendor_name")),
        UNKNOWN_VENDOR_NAME,
    )

    bundle_id = _new_user_bundle_id(db)
    db.execute(
        "INSERT INTO bundles (id, vendor_id, vendor_name, po_number, grn_number, invoice_number) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (
            bundle_id,
            (po_doc or inv_doc or {}).get("vendor_id"),
            vendor_name,
            (po_doc or {}).get("doc_number"),
            (grn_doc or {}).get("doc_number"),
            (inv_doc or {}).get("doc_number"),
        ),
    )
    for doc_type in DOC_TYPES:
        db.execute(
            "INSERT INTO extracted_docs (bundle_id, doc_type, raw_json) VALUES (%s, %s, %s)",
            (bundle_id, doc_type, Jsonb(uploads[doc_type])),
        )

    row = db.execute("SELECT * FROM bundles WHERE id = %s", (bundle_id,)).fetchone()
    return BundleCreateResponse(**row, docs_stored=len(DOC_TYPES))


@observe(name="veritiga-3way-match")
def run_verification_pipeline(
    docs: dict, paid_history: list[dict], bundle_id: str
) -> dict:
    """Deterministic check, then agentic escalation when the engine asks.

    Langfuse telemetry only: the trace is tagged by execution path
    (``path:deterministic`` vs ``path:agentic``). PostgreSQL writes stay in
    the endpoint, unchanged.
    """
    result = deterministic.run_deterministic_check(
        docs["PO"], docs["GRN"], docs["INVOICE"], paid_history
    )
    if result["requires_agentic_reasoning"]:
        with propagate_attributes(
            session_id=bundle_id, tags=["path:agentic", "veritiga"]
        ):
            agent_result = agent.run_agentic_investigation(
                docs["PO"], docs["GRN"], docs["INVOICE"], result, paid_history,
                bundle_id,
            )
        return {
            "line_rows": agent_result["line_comparisons"],
            "final_status": agent_result["recommended_status"],
            "dispute_draft": agent_result["dispute_draft"],
            "trace_rows": agent_result["agent_traces"],
            "totals": agent_result,
        }
    with propagate_attributes(
        session_id=bundle_id, tags=["path:deterministic", "veritiga"]
    ):
        pass
    return {
        "line_rows": result["line_comparisons"],
        "final_status": result["recommended_status"],
        "dispute_draft": None,
        "trace_rows": [],
        "totals": result,
    }


@app.post("/api/bundles/{bundle_id}/run", response_model=RunResponse)
def run_bundle(bundle_id: str, db: Connection = Depends(get_db)):
    """Run the pipeline: extract → deterministic check → agent → persist.

    Documents are extracted via ``extractor.extract_bundle_documents``
    (structured JSON fast path; raw PDFs/images go to the OpenCode API).
    The deterministic engine consumes the paid-invoice history for duplicate
    checks. The agent runs only when the engine requests agentic reasoning.
    Re-runs are idempotent: derived rows are deleted and recomputed. Decided
    bundles refuse to re-run (409) until reset via sample mode.
    """
    bundle = _require_bundle(db, bundle_id)
    if bundle["status"] in DECIDED_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"Bundle '{bundle_id}' is already decided ({bundle['status']}). "
                   "Reset it via sample mode to re-run.",
        )
    db.execute(
        "UPDATE bundles SET status = 'PROCESSING', updated_at = NOW() WHERE id = %s",
        (bundle_id,),
    )

    doc_rows = db.execute(
        "SELECT doc_type, raw_json FROM extracted_docs WHERE bundle_id = %s", (bundle_id,)
    ).fetchall()
    raw_docs = {row["doc_type"]: row["raw_json"] for row in doc_rows}
    missing = [dt for dt in DOC_TYPES if dt not in raw_docs]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Bundle '{bundle_id}' is missing extracted documents: {', '.join(missing)}.",
        )

    extraction_handler = llm_client.get_langfuse_handler(bundle_id, "path:extraction")
    try:
        # Session scope so raw-upload LLM generations carry session.id even
        # before the pipeline path tag is known (fast path skips the LLM).
        with propagate_attributes(session_id=bundle_id):
            docs = extractor.extract_bundle_documents(
                raw_docs["PO"], raw_docs["GRN"], raw_docs["INVOICE"],
                handler=extraction_handler,
            )
    except extractor.ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    for doc_type in DOC_TYPES:
        db.execute(
            "UPDATE extracted_docs SET confidence_score = %s "
            "WHERE bundle_id = %s AND doc_type = %s",
            (docs[doc_type]["confidence_score"], bundle_id, doc_type),
        )

    paid_history = [
        dict(row)
        for row in db.execute(
            "SELECT id AS bundle_id, po_number, invoice_number, vendor_name FROM bundles "
            "WHERE status = 'APPROVED_VOUCHER' AND id <> %s",
            (bundle_id,),
        ).fetchall()
    ]
    # Benchmark documents carry no vendor_name; the bundle row does.
    for doc in docs.values():
        if not doc.get("vendor_name"):
            doc["vendor_name"] = bundle["vendor_name"]

    pipeline = run_verification_pipeline(docs, paid_history, bundle_id)
    line_rows = pipeline["line_rows"]
    final_status = pipeline["final_status"]
    dispute_draft = pipeline["dispute_draft"]
    trace_rows = pipeline["trace_rows"]
    totals = pipeline["totals"]

    db.execute("DELETE FROM line_comparisons WHERE bundle_id = %s", (bundle_id,))
    db.execute("DELETE FROM agent_traces WHERE bundle_id = %s", (bundle_id,))

    for line in line_rows:
        db.execute(
            "INSERT INTO line_comparisons (bundle_id, line_no, item_po, item_grn, item_inv, "
            "qty_po, qty_grn, qty_inv, uom_po, uom_grn, uom_inv, unit_price_po, unit_price_inv, "
            "variance_idr, flag_type, agent_normalization_note) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (bundle_id, line["line_no"], line["item_po"], line["item_grn"], line["item_inv"],
             line["qty_po"], line["qty_grn"], line["qty_inv"], line["uom_po"], line["uom_grn"],
             line["uom_inv"], line["unit_price_po"], line["unit_price_inv"], line["variance_idr"],
             line["flag_type"], line.get("agent_normalization_note")),
        )
    for trace in trace_rows:
        db.execute(
            "INSERT INTO agent_traces (bundle_id, step_no, tool_name, tool_input, tool_output, "
            "reasoning) VALUES (%s, %s, %s, %s, %s, %s)",
            (bundle_id, trace["step_no"], trace["tool_name"], Jsonb(trace["tool_input"]),
             Jsonb(trace["tool_output"]), trace["reasoning"]),
        )

    db.execute(
        "UPDATE bundles SET status = %s, po_total_idr = %s, invoice_total_idr = %s, "
        "financial_variance_idr = %s, payable_amount_idr = %s, dispute_draft = %s, "
        "updated_at = NOW() WHERE id = %s",
        (final_status, totals["po_total_idr"], totals["invoice_total_idr"],
         totals["financial_variance_idr"], totals["payable_amount_idr"],
         dispute_draft, bundle_id),
    )

    lines_flagged = sum(
        1
        for line in line_rows
        if line["flag_type"] not in (None, deterministic.FLAG_CLEAN)
    )
    return RunResponse(
        bundle_id=bundle_id,
        status=final_status,
        lines_total=len(line_rows),
        lines_flagged=lines_flagged,
        po_total_idr=totals["po_total_idr"],
        invoice_total_idr=totals["invoice_total_idr"],
        financial_variance_idr=totals["financial_variance_idr"],
        payable_amount_idr=totals["payable_amount_idr"],
    )


@app.get("/api/bundles/{bundle_id}", response_model=BundleDetail)
def get_bundle(bundle_id: str, db: Connection = Depends(get_db)):
    bundle = _require_bundle(db, bundle_id)
    lines = db.execute(
        "SELECT * FROM line_comparisons WHERE bundle_id = %s ORDER BY line_no ASC",
        (bundle_id,),
    ).fetchall()
    traces = db.execute(
        "SELECT step_no, tool_name, tool_input, tool_output, reasoning, created_at "
        "FROM agent_traces WHERE bundle_id = %s ORDER BY step_no ASC",
        (bundle_id,),
    ).fetchall()
    decision = db.execute(
        "SELECT action, reviewer_name, reviewer_note, final_dispute_text, generated_pdf_url, "
        "decided_at FROM hitl_decisions WHERE bundle_id = %s",
        (bundle_id,),
    ).fetchone()
    doc_rows = db.execute(
        "SELECT doc_type, raw_json FROM extracted_docs WHERE bundle_id = %s",
        (bundle_id,),
    ).fetchall()
    return BundleDetail(
        **bundle,
        line_comparisons=[LineComparison(**line) for line in lines],
        agent_traces=[AgentTrace(**trace) for trace in traces],
        hitl_decision=HitlDecision(**decision) if decision else None,
        extracted_docs=_normalized_extracted_docs(doc_rows),
    )


def _normalized_extracted_docs(doc_rows) -> dict[str, ExtractedDocOut | None]:
    """Structured source documents for the FE evidence modal.

    Normalizes via the extractor fast path only (no LLM); raw upload
    wrappers map to ``None``.
    """
    docs: dict[str, ExtractedDocOut | None] = {"PO": None, "GRN": None, "INVOICE": None}
    for row in doc_rows:
        doc_type, raw = row["doc_type"], row["raw_json"]
        if not isinstance(raw, dict) or "content" in raw and "encoding" in raw:
            continue
        try:
            normalized = extractor.extract_document(doc_type, raw)
        except extractor.ExtractionError:
            continue
        docs[doc_type] = ExtractedDocOut(
            doc_number=normalized["doc_number"],
            vendor_name=normalized["vendor_name"],
            notes=normalized.get("notes"),
            total_idr=normalized.get("total_idr") or 0,
            confidence_score=normalized.get("confidence_score") or 1.0,
            items=[
                ExtractedItemOut(
                    line_no=item["line_no"],
                    item_name=item.get("item_name", ""),
                    qty=item.get("qty", 0.0),
                    uom=item.get("uom", ""),
                    unit_price_idr=item.get("unit_price_idr", 0),
                )
                for item in normalized.get("items", [])
            ],
        )
    return docs


@app.post("/api/bundles/{bundle_id}/decision", response_model=DecisionResponse)
def decide_bundle(bundle_id: str, request: DecisionRequest, db: Connection = Depends(get_db)):
    """Record (or overwrite) the human decision — upsert on hitl_decisions."""
    _require_bundle(db, bundle_id)

    final_dispute_text = request.final_dispute_text
    if request.action == "HOLD_AND_DISPUTE" and not final_dispute_text:
        row = db.execute("SELECT dispute_draft FROM bundles WHERE id = %s", (bundle_id,)).fetchone()
        final_dispute_text = row["dispute_draft"]

    new_status = ACTION_TO_STATUS[request.action]
    decided = db.execute(
        "INSERT INTO hitl_decisions (bundle_id, action, reviewer_name, reviewer_note, "
        "final_dispute_text, generated_pdf_url) VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (bundle_id) DO UPDATE SET action = EXCLUDED.action, "
        "reviewer_name = EXCLUDED.reviewer_name, reviewer_note = EXCLUDED.reviewer_note, "
        "final_dispute_text = EXCLUDED.final_dispute_text, "
        "generated_pdf_url = EXCLUDED.generated_pdf_url, decided_at = NOW() "
        "RETURNING decided_at",
        (bundle_id, request.action, request.reviewer_name, request.reviewer_note,
         final_dispute_text, pdf_generator.voucher_pdf_url(bundle_id)),
    ).fetchone()

    db.execute(
        "UPDATE bundles SET status = %s, updated_at = NOW() WHERE id = %s",
        (new_status, bundle_id),
    )

    return DecisionResponse(
        bundle_id=bundle_id,
        action=request.action,
        status=new_status,
        generated_pdf_url=pdf_generator.voucher_pdf_url(bundle_id),
        decided_at=decided["decided_at"],
    )


@app.get("/api/bundles/{bundle_id}/pdf")
def bundle_decision_pdf(bundle_id: str, db: Connection = Depends(get_db)):
    """Generate the decision PDF on the fly (voucher / dispute / rejection).

    Requires a recorded HITL decision; the bytes are rendered per request
    and never touch the disk.
    """
    bundle = _require_bundle(db, bundle_id)
    decision = db.execute(
        "SELECT action, reviewer_name, reviewer_note, final_dispute_text, "
        "decided_at FROM hitl_decisions WHERE bundle_id = %s",
        (bundle_id,),
    ).fetchone()
    if decision is None:
        raise HTTPException(
            status_code=404,
            detail=f"Bundle '{bundle_id}' has no decision yet — record a HITL "
            "decision before requesting the PDF.",
        )
    lines = [
        dict(line)
        for line in db.execute(
            "SELECT line_no, item_po, item_inv, qty_inv, uom_inv, unit_price_inv, "
            "variance_idr, flag_type FROM line_comparisons WHERE bundle_id = %s "
            "ORDER BY line_no ASC",
            (bundle_id,),
        ).fetchall()
    ]
    pdf_bytes = pdf_generator.generate_bundle_pdf(
        decision["action"], dict(bundle), dict(decision), lines
    )
    filename = f"{bundle_id}-{decision['action'].lower()}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
