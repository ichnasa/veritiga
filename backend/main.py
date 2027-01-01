"""VeriTiga API — 3-way matching (PO / GRN / Invoice) service.

Milestone D-01: deployment skeleton with working persistence and the full
pipeline wiring (extractor → deterministic matching → agent → HITL decision).
AI-1 replaces the extractor/deterministic stubs, AI-2 the agent stub, and BE
the PDF generator.
"""

import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, ValidationError

from database import connect_db, get_db, init_db
from services import agent, deterministic, extractor, pdf_generator

load_dotenv()

SERVICE_NAME = "veritiga-api"
API_VERSION = "0.1.0"
DATA_DIR = Path(__file__).resolve().parent / "data"
DOC_TYPES = ("PO", "GRN", "INVOICE")
DECIDED_STATUSES = ("APPROVED_VOUCHER", "DISPUTED", "REJECTED")
ACTION_TO_STATUS = {
    "APPROVE_VOUCHER": "APPROVED_VOUCHER",
    "HOLD_AND_DISPUTE": "DISPUTED",
    "REJECT_DUPLICATE": "REJECTED",
}

DEFAULT_PRICE_TOLERANCE_PCT = float(os.environ.get("DEFAULT_PRICE_TOLERANCE_PCT", "1.0"))
DEFAULT_QTY_TOLERANCE_PCT = float(os.environ.get("DEFAULT_QTY_TOLERANCE_PCT", "0.0"))
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]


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


class BundleDetail(BundleSummary):
    dispute_draft: str | None = None
    line_comparisons: list[LineComparison] = []
    agent_traces: list[AgentTrace] = []
    hitl_decision: HitlDecision | None = None


class RunResponse(BaseModel):
    bundle_id: str
    status: str
    lines_total: int
    lines_flagged: int
    po_total_idr: int
    invoice_total_idr: int
    financial_variance_idr: int
    payable_amount_idr: int


class DocItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int | None = None
    item: str | None = None
    qty: float | None = None
    uom: str | None = None
    unit_price: int | None = None


class DocPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_number: str | None = None
    vendor_name: str | None = None
    vendor_id: str | None = None
    items: list[DocItem]


class SamplePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: str | None = None
    vendor_name: str
    po_number: str | None = None
    grn_number: str | None = None
    invoice_number: str | None = None
    po: DocPayload
    grn: DocPayload
    invoice: DocPayload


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
    yield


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
    allow_methods=["*"],
    allow_headers=["*"],
)


def _require_bundle(db: Connection, bundle_id: str) -> dict:
    row = db.execute("SELECT * FROM bundles WHERE id = %s", (bundle_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Bundle '{bundle_id}' not found.")
    return row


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
    rows = db.execute("SELECT * FROM bundles ORDER BY created_at DESC").fetchall()
    return [BundleSummary(**row) for row in rows]


@app.post("/api/bundles", response_model=BundleCreateResponse, status_code=201)
def create_bundle(
    sample_bundle_id: str | None = Form(default=None),
    po_file: UploadFile | None = File(default=None),
    grn_file: UploadFile | None = File(default=None),
    invoice_file: UploadFile | None = File(default=None),
    db: Connection = Depends(get_db),
):
    """Create a bundle from a benchmark sample or three uploaded JSON documents.

    Files are processed in memory; nothing is written to disk. Sample mode
    reuses ``sample_bundle_id`` as the bundle id; upload mode generates
    ``BND-XXXXXXXX``.
    """
    uploads = (po_file, grn_file, invoice_file)
    if sample_bundle_id and any(f is not None for f in uploads):
        raise HTTPException(
            status_code=422,
            detail="Provide either sample_bundle_id or the three document files, not both.",
        )
    if not sample_bundle_id and not all(f is not None for f in uploads):
        raise HTTPException(
            status_code=422,
            detail="Upload all three files (po_file, grn_file, invoice_file) "
                   "or pass sample_bundle_id.",
        )

    if sample_bundle_id:
        sample_path = DATA_DIR / f"{sample_bundle_id}.json"
        if not sample_path.is_file():
            raise HTTPException(
                status_code=404,
                detail=f"Sample bundle '{sample_bundle_id}' not found. Benchmark data "
                       "lives in backend/data/ (added with the AI-1 milestone).",
            )
        try:
            sample = SamplePayload.model_validate(json.loads(sample_path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Malformed sample file '{sample_path.name}': {exc}"
            )
        bundle_id = sample_bundle_id
        meta = {
            "vendor_id": sample.vendor_id,
            "vendor_name": sample.vendor_name,
            "po_number": sample.po_number,
            "grn_number": sample.grn_number,
            "invoice_number": sample.invoice_number,
        }
        docs: dict[str, DocPayload] = {"PO": sample.po, "GRN": sample.grn, "INVOICE": sample.invoice}
    else:
        if po_file is None or grn_file is None or invoice_file is None:
            raise HTTPException(status_code=422, detail="Missing uploaded document.")  # unreachable
        docs = {}
        for doc_type, upload in (("PO", po_file), ("GRN", grn_file), ("INVOICE", invoice_file)):
            try:
                parsed = json.loads(upload.file.read().decode("utf-8"))
                docs[doc_type] = DocPayload.model_validate(parsed)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HTTPException(
                    status_code=422, detail=f"{doc_type.lower()}_file is not valid JSON: {exc}"
                )
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422, detail=f"{doc_type.lower()}_file failed validation: {exc}"
                )
        po_doc, grn_doc, inv_doc = docs["PO"], docs["GRN"], docs["INVOICE"]
        vendor_name = po_doc.vendor_name or inv_doc.vendor_name or grn_doc.vendor_name
        if not vendor_name:
            raise HTTPException(
                status_code=422,
                detail="vendor_name is required: include it in po_file (or invoice_file).",
            )
        bundle_id = f"BND-{uuid.uuid4().hex[:8].upper()}"
        meta = {
            "vendor_id": po_doc.vendor_id or inv_doc.vendor_id,
            "vendor_name": vendor_name,
            "po_number": po_doc.doc_number,
            "grn_number": grn_doc.doc_number,
            "invoice_number": inv_doc.doc_number,
        }

    if db.execute("SELECT 1 FROM bundles WHERE id = %s", (bundle_id,)).fetchone():
        raise HTTPException(status_code=409, detail=f"Bundle '{bundle_id}' already exists.")

    db.execute(
        "INSERT INTO bundles (id, vendor_id, vendor_name, po_number, grn_number, invoice_number) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (bundle_id, meta["vendor_id"], meta["vendor_name"], meta["po_number"],
         meta["grn_number"], meta["invoice_number"]),
    )
    for doc_type in DOC_TYPES:
        db.execute(
            "INSERT INTO extracted_docs (bundle_id, doc_type, raw_json) VALUES (%s, %s, %s)",
            (bundle_id, doc_type, Jsonb(docs[doc_type].model_dump(mode="json"))),
        )

    row = db.execute("SELECT * FROM bundles WHERE id = %s", (bundle_id,)).fetchone()
    return BundleCreateResponse(**row, docs_stored=len(DOC_TYPES))


@app.post("/api/bundles/{bundle_id}/run", response_model=RunResponse)
def run_bundle(bundle_id: str, db: Connection = Depends(get_db)):
    """Run the pipeline: extract → deterministic compare → agent → persist."""
    bundle = _require_bundle(db, bundle_id)
    if bundle["status"] in DECIDED_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"Bundle '{bundle_id}' is already decided ({bundle['status']}).",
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

    # Re-runs recompute derived data from scratch.
    db.execute("DELETE FROM line_comparisons WHERE bundle_id = %s", (bundle_id,))
    db.execute("DELETE FROM agent_traces WHERE bundle_id = %s", (bundle_id,))
    db.execute("UPDATE bundles SET status = 'PROCESSING', updated_at = NOW() WHERE id = %s",
               (bundle_id,))

    extracted = {dt: extractor.extract_document(dt, raw_docs[dt]) for dt in DOC_TYPES}
    comparison = deterministic.compare_bundle(
        extracted["PO"], extracted["GRN"], extracted["INVOICE"],
        price_tolerance_pct=DEFAULT_PRICE_TOLERANCE_PCT,
        qty_tolerance_pct=DEFAULT_QTY_TOLERANCE_PCT,
    )

    duplicate_of = None
    if bundle["invoice_number"]:
        dup = db.execute(
            "SELECT id FROM bundles WHERE invoice_number = %s AND id <> %s",
            (bundle["invoice_number"], bundle_id),
        ).fetchone()
        duplicate_of = dup["id"] if dup else None

    agent_result = agent.run_agent(
        {
            "id": bundle_id,
            "vendor_name": bundle["vendor_name"],
            "po_number": bundle["po_number"],
            "grn_number": bundle["grn_number"],
            "invoice_number": bundle["invoice_number"],
        },
        comparison,
        duplicate_of=duplicate_of,
        opencode_configured=bool(
            os.environ.get("OPENCODE_API_KEY") and os.environ.get("OPENCODE_BASE_URL")
        ),
    )

    for line in comparison["lines"]:
        db.execute(
            "INSERT INTO line_comparisons (bundle_id, line_no, item_po, item_grn, item_inv, "
            "qty_po, qty_grn, qty_inv, uom_po, uom_grn, uom_inv, unit_price_po, unit_price_inv, "
            "variance_idr, flag_type) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (bundle_id, line["line_no"], line["item_po"], line["item_grn"], line["item_inv"],
             line["qty_po"], line["qty_grn"], line["qty_inv"], line["uom_po"], line["uom_grn"],
             line["uom_inv"], line["unit_price_po"], line["unit_price_inv"], line["variance_idr"],
             line["flag_type"]),
        )
    for trace in agent_result["traces"]:
        db.execute(
            "INSERT INTO agent_traces (bundle_id, step_no, tool_name, tool_input, tool_output, "
            "reasoning) VALUES (%s, %s, %s, %s, %s, %s)",
            (bundle_id, trace["step_no"], trace["tool_name"], Jsonb(trace["tool_input"]),
             Jsonb(trace["tool_output"]), trace["reasoning"]),
        )

    totals = comparison["totals"]
    db.execute(
        "UPDATE bundles SET status = %s, po_total_idr = %s, invoice_total_idr = %s, "
        "financial_variance_idr = %s, payable_amount_idr = %s, dispute_draft = %s, "
        "updated_at = NOW() WHERE id = %s",
        (agent_result["status"], totals["po_total_idr"], totals["invoice_total_idr"],
         totals["financial_variance_idr"], totals["payable_amount_idr"],
         agent_result["dispute_draft"], bundle_id),
    )

    return RunResponse(
        bundle_id=bundle_id,
        status=agent_result["status"],
        lines_total=len(comparison["lines"]),
        lines_flagged=len(comparison["flagged_lines"]),
        po_total_idr=totals["po_total_idr"],
        invoice_total_idr=totals["invoice_total_idr"],
        financial_variance_idr=totals["financial_variance_idr"],
        payable_amount_idr=totals["payable_amount_idr"],
    )


@app.get("/api/bundles/{bundle_id}", response_model=BundleDetail)
def get_bundle(bundle_id: str, db: Connection = Depends(get_db)):
    bundle = _require_bundle(db, bundle_id)
    lines = db.execute(
        "SELECT * FROM line_comparisons WHERE bundle_id = %s ORDER BY line_no", (bundle_id,)
    ).fetchall()
    traces = db.execute(
        "SELECT step_no, tool_name, tool_input, tool_output, reasoning, created_at "
        "FROM agent_traces WHERE bundle_id = %s ORDER BY step_no",
        (bundle_id,),
    ).fetchall()
    decision = db.execute(
        "SELECT action, reviewer_name, reviewer_note, final_dispute_text, generated_pdf_url, "
        "decided_at FROM hitl_decisions WHERE bundle_id = %s",
        (bundle_id,),
    ).fetchone()
    return BundleDetail(
        **bundle,
        line_comparisons=[LineComparison(**line) for line in lines],
        agent_traces=[AgentTrace(**trace) for trace in traces],
        hitl_decision=HitlDecision(**decision) if decision else None,
    )


@app.post("/api/bundles/{bundle_id}/decision", response_model=DecisionResponse)
def decide_bundle(bundle_id: str, request: DecisionRequest, db: Connection = Depends(get_db)):
    """Record the human decision and return the voucher PDF URL (BE milestone)."""
    bundle = _require_bundle(db, bundle_id)
    if bundle["status"] in DECIDED_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"Bundle '{bundle_id}' already has a decision ({bundle['status']}).",
        )
    if bundle["status"] in ("UPLOADED", "PROCESSING"):
        raise HTTPException(
            status_code=409,
            detail=f"Run POST /api/bundles/{bundle_id}/run before recording a decision.",
        )
    if bundle["status"] == "BLOCKED_DUPLICATE" and request.action != "REJECT_DUPLICATE":
        raise HTTPException(
            status_code=422,
            detail="Bundle is blocked as a duplicate invoice; "
                   "the only accepted action is REJECT_DUPLICATE.",
        )

    final_dispute_text = request.final_dispute_text
    if request.action == "HOLD_AND_DISPUTE" and not final_dispute_text:
        final_dispute_text = bundle["dispute_draft"]

    new_status = ACTION_TO_STATUS[request.action]
    decided = db.execute(
        "INSERT INTO hitl_decisions (bundle_id, action, reviewer_name, reviewer_note, "
        "final_dispute_text, generated_pdf_url) VALUES (%s, %s, %s, %s, %s, %s) "
        "RETURNING decided_at",
        (bundle_id, request.action, request.reviewer_name, request.reviewer_note,
         final_dispute_text, pdf_generator.voucher_pdf_url(bundle_id)),
    ).fetchone()

    db.execute("UPDATE bundles SET status = %s, updated_at = NOW() WHERE id = %s",
               (new_status, bundle_id))

    return DecisionResponse(
        bundle_id=bundle_id,
        action=request.action,
        status=new_status,
        generated_pdf_url=pdf_generator.voucher_pdf_url(bundle_id),
        decided_at=decided["decided_at"],
    )
