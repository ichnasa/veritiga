# VeriTiga API Contract

REST API for VeriTiga — 3-way matching of Purchase Orders (PO), Goods Received Notes (GRN), and vendor invoices with human-in-the-loop (HITL) approval.

## Conventions

| Item | Value |s
| --- | --- |
| Base URL (Render) | `https://veritiga-api.onrender.com` |
| Base URL (local) | `http://localhost:8000` |
| Authentication | **None** — the API is open (no login required) |
| Request bodies | JSON (`Content-Type: application/json`) except `POST /api/bundles` upload mode (multipart/form-data) |
| Money | IDR amounts are **integers** (`BIGINT`), e.g. `13600000` |
| Quantities | Numbers with up to 2 decimals, serialized as JSON numbers, e.g. `120.0` |
| Timestamps | ISO 8601, UTC, e.g. `2027-01-01T17:00:01.093285Z` |
| Errors | `{"detail": "<message>"}` with HTTP status `404` / `409` / `415` / `422` / `503` |

Interactive OpenAPI docs are served at `/docs`.

## Benchmark Auto-Seed

At startup the service seeds the 12 benchmark bundles (`BND-01` .. `BND-12`) from `backend/data/three_way_match_benchmark_12_bundles.json`:

- `bundles` rows use `ON CONFLICT (id) DO NOTHING` — restarting never duplicates or overwrites.
- PO/GRN/INVOICE payloads are inserted into `extracted_docs` only when the bundle has zero documents.
- Bundles marked `"historical_paid": true` seed as `APPROVED_VOUCHER` (paid history used by the duplicate checks — `BND-07` and `BND-12`); all others seed as `UPLOADED`.

A missing benchmark file logs a warning and the service still boots.

## Bundle Status Lifecycle

```
UPLOADED ──run──> PROCESSING ──┬──> WAITING_HITL ──decision──> APPROVED_VOUCHER | DISPUTED | REJECTED
                               └──> BLOCKED_DUPLICATE ──decision──> REJECTED
```

| Status | Meaning |
| --- | --- |
| `UPLOADED` | Bundle created; documents stored, not yet processed. |
| `PROCESSING` | Pipeline running (transient). |
| `WAITING_HITL` | Matching finished; waiting for a human decision. |
| `BLOCKED_DUPLICATE` | Invoice number matches an **already paid** invoice (deterministic block, no agent traces). |
| `APPROVED_VOUCHER` | Reviewer approved the payment voucher (also the seeded status of paid history records). |
| `DISPUTED` | Reviewer held the payment and sent the dispute. |
| `REJECTED` | Reviewer rejected the bundle (duplicate invoice). |

Rules:

- A bundle may be re-run while `UPLOADED`, `PROCESSING`, `WAITING_HITL`, or `BLOCKED_DUPLICATE`; comparisons and traces are recomputed from scratch.
- Once decided, re-running returns `409` until the bundle is reset via sample mode (`POST /api/bundles` with `sample_bundle_id`), which sets the status back to `UPLOADED`.
- Decisions are **upserts**: recording a new decision on a decided bundle overwrites the previous one and updates the status.

## Extraction Pipeline (AI-1: D-03)

`POST /api/bundles/{id}/run` extracts each document via `extractor.extract_bundle_documents`:

- **Structured JSON fast path** — seeded benchmark documents and uploads that decode as JSON are normalized (aliases `item`→`item_name`, `unit_price`→`unit_price_idr`; missing `line_total_idr`/`total_idr` computed) and validated with the strict Pydantic `ExtractedDocument` schema. No LLM call.
- **Raw upload path** — PDFs and images (stored in `extracted_docs` as in-memory base64/text wrappers, never on disk) are sent to the configured OpenAI-compatible LLM API (`LLM_BASE_URL` + `/chat/completions`, model `LLM_MODEL`) as multimodal `file`/`image_url` parts with a strict JSON-schema instruction. The reply is parsed and validated; **one retry** is made with the validation error appended. Failures surface as `422`.

Each extracted document carries a `confidence_score` (1.0 for the fast path; LLM-reported otherwise) persisted to `extracted_docs.confidence_score`.

## Deterministic Engine (AI-1: D-04)

`run_deterministic_check` executes, in order, pure-Python checks (no LLM):

1. **Exact duplicate invoice** — `invoice.doc_number` matches an invoice in the paid history (`bundles` with status `APPROVED_VOUCHER`) → `BLOCKED_DUPLICATE`, anomaly `DUPLICATE_INVOICE`, no agent escalation.
2. **Potential near-duplicate** — the PO number matches a paid bundle whose invoice number differs → anomaly `POTENTIAL_NEAR_DUPLICATE`, agent escalation.
3. **Invoice arithmetic validation** — `sum(qty × unit_price)` vs the printed `total_idr`; a gap above Rp1 records anomaly `ARITHMETIC_ERROR` and adds the difference to `financial_variance_idr`.
4. **Line-by-line 3-way match** (see flag table below), pairing by `line_no`, comparing strings after `.strip().lower()`.

Totals: `po_total_idr` / `invoice_total_idr` from the documents, `financial_variance_idr` = arithmetic gap + Σ line variances, `payable_amount_idr = max(0, invoice_total_idr − financial_variance_idr)`.

The agentic module (`services/agent.py`, AI-2: D-05/D-06) runs **only** when the engine sets `requires_agentic_reasoning` (near-duplicate, missing line, or any flagged line). It exposes three deterministic tools to the OpenCode LLM via function calling — `normalize_uom` (UoM conversion; all IDR arithmetic happens in the tool, never in LLM text), `check_paid_po_history` (exact / revision-pattern / shared-PO duplicate detection), and `draft_dispute` (formal Indonesian dispute letter) — with a hard cap of **5 tool iterations**. Without OpenCode credentials the same tool sequence runs from a deterministic local planner, so the pipeline stays functional. Every tool execution is recorded to `agent_traces` (`step_no`, `tool_name`, `tool_input`, `tool_output`, `reasoning`).

## Sample Case BND-09 — CV Keramik Indah

All response examples below come from this bundle (values verified against a live run):

| Line | Item | PO | GRN | Invoice | Flag | Variance |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Keramik 40x40 Putih (1 Dus = 6 keping) | 50 Dus @ 60,000 | **280 keping** | 50 Dus @ 60,000 | `UOM_AND_QTY_SHORTAGE` (deterministic `UOM_MISMATCH`, agent-normalized) | Rp200,000 (= (50 − 280/6) × 60,000) |

- PO total `3,000,000` · Invoice total `3,000,000` · Financial variance `200,000` (GRN 280 keping = 46.6667 Dus, shortage 3.3333 Dus) · Payable `2,800,000`.
- The agent extracts the conversion factor from the item description (`1 Dus = 6 keping`) via `normalize_uom`; the reasoning and the conversion are recorded in `agent_traces` and `line_comparisons.agent_normalization_note`.

## Document Formats

**Structured documents** (benchmark samples, and any parsed JSON with an `items` list) flow through normalization without a LLM:

```json
{
  "doc_number": "PO-2026-0912",
  "vendor_name": "CV Keramik Indah",
  "items": [
    { "line_no": 1, "item": "Keramik 40x40 Putih (1 Dus = 6 keping)", "qty": 50, "uom": "Dus", "unit_price": 60000 }
  ]
}
```

**Raw uploads** are stored exactly as received (in memory, never on disk) for the extractor. Text-decodable files without NUL bytes are kept as UTF-8 text; anything else (PDF/image bytes, NUL-bearing payloads) is stored base64:

```json
{
  "filename": "invoice.pdf",
  "content_type": "application/pdf",
  "encoding": "base64",
  "content": "JVBERi0xLjQK..."
}
```

**Benchmark dataset**: a JSON array of 12 bundle objects — `{id, vendor_id, vendor_name, po_number, grn_number, invoice_number, historical_paid?, po, grn, invoice}` where `po`/`grn`/`invoice` are structured documents.

---

## 1. GET /

Service status.

**Response `200`**

```json
{
  "service": "veritiga-api",
  "status": "ok",
  "version": "0.2.0"
}
```

## 2. GET /health

Liveness/readiness probe (used by the Render health check). Executes `SELECT 1` on PostgreSQL.

**Response `200`**

```json
{
  "status": "healthy",
  "database": "connected"
}
```

**Response `503`** (database unreachable)

```json
{
  "status": "unhealthy",
  "database": "disconnected"
}
```

## 3. GET /api/bundles

Summary list of all bundles, ordered by `created_at DESC, id ASC`.

**Response `200`** — JSON array of bundle summaries:

```json
[
  {
    "id": "BND-12",
    "vendor_id": "VND-011",
    "vendor_name": "CV Teknik Mandiri",
    "po_number": "PO-2026-1111",
    "grn_number": "GRN-2025-1212",
    "invoice_number": "INV/2026/0919",
    "status": "APPROVED_VOUCHER",
    "po_total_idr": 0,
    "invoice_total_idr": 0,
    "financial_variance_idr": 0,
    "payable_amount_idr": 0,
    "created_at": "2027-01-02T09:00:00.000000Z",
    "updated_at": "2027-01-02T09:00:00.000000Z"
  },
  {
    "id": "BND-09",
    "vendor_id": "VND-014",
    "vendor_name": "CV Keramik Indah",
    "po_number": "PO-2026-0912",
    "grn_number": "GRN-2026-0588",
    "invoice_number": "INV/2026/0721",
    "status": "DISPUTED",
    "po_total_idr": 3000000,
    "invoice_total_idr": 3000000,
    "financial_variance_idr": 200000,
    "payable_amount_idr": 2800000,
    "created_at": "2027-01-01T17:00:01.093285Z",
    "updated_at": "2027-01-01T17:00:01.195114Z"
  }
]
```

## 4. POST /api/bundles

Create (or reset) a bundle. Exactly one of two modes, selected by `Content-Type`.

**Mode A — benchmark sample** (`Content-Type: application/json`):

```bash
curl -X POST http://localhost:8000/api/bundles \
  -H "Content-Type: application/json" \
  -d '{"sample_bundle_id": "BND-09"}'
```

- `sample_bundle_id` must exist in the benchmark dataset (else `404`).
- If the bundle exists, its status is **reset to `UPLOADED`** (`docs_stored: 0`); if missing, it is inserted with its documents (`docs_stored: 3`).

**Mode B — three uploaded documents** (`Content-Type: multipart/form-data`):

```bash
curl -X POST http://localhost:8000/api/bundles \
  -F po_file=@po.pdf -F grn_file=@grn.pdf -F invoice_file=@invoice.pdf
```

| Field | Type | Required |
| --- | --- | --- |
| `po_file` | file | all three required |
| `grn_file` | file |  |
| `invoice_file` | file |  |

- Files are read into memory (`await file.read()`), never written to disk, and stored raw in `extracted_docs` (text or base64, see Document Formats) for the extractor.
- The bundle id is generated as `BND-USR-<6-char-hex>`.
- Metadata is derived best-effort when a file decodes as JSON (`vendor_name`, doc numbers); otherwise `vendor_name` falls back to `"Unknown Vendor"`.

**Response `201`** (sample mode, BND-09 reset)

```json
{
  "id": "BND-09",
  "vendor_id": "VND-014",
  "vendor_name": "CV Keramik Indah",
  "po_number": "PO-2026-0912",
  "grn_number": "GRN-2026-0588",
  "invoice_number": "INV/2026/0721",
  "status": "UPLOADED",
  "po_total_idr": 0,
  "invoice_total_idr": 0,
  "financial_variance_idr": 0,
  "payable_amount_idr": 0,
  "created_at": "2027-01-01T17:00:01.093285Z",
  "updated_at": "2027-01-02T08:30:00.000000Z",
  "docs_stored": 0
}
```

**Errors**

| Status | Condition |
| --- | --- |
| `404` | `sample_bundle_id` not in the benchmark dataset, or the benchmark file is not deployed. |
| `415` | Content-Type is neither `application/json` nor `multipart/form-data`. |
| `422` | Malformed JSON body; missing form file; body fails schema validation. |

```json
{ "detail": "Upload all three files (po_file, grn_file, invoice_file) or use JSON sample mode." }
```

## 5. POST /api/bundles/{bundle_id}/run

Run the pipeline. No request body.

1. Extract the three documents (`extractor.extract_bundle_documents`): structured JSON fast path, or the OpenCode LLM for raw PDFs/images (updates `extracted_docs.confidence_score`).
2. Deterministic checks (`services/deterministic.py`) against the paid-invoice history (`bundles` with status `APPROVED_VOUCHER`): exact duplicate → `BLOCKED_DUPLICATE` without agent traces; near-duplicate / flagged lines → agent escalation.
3. The agentic module (`services/agent.py`) runs only when the engine requests agentic reasoning; it may normalize UoM lines, check paid history, and drafts the dispute letter, recording every tool call as a trace.
4. `line_comparisons` and `agent_traces` for the bundle are deleted and re-inserted (idempotent re-runs).

```bash
curl -X POST http://localhost:8000/api/bundles/BND-09/run
```

**Response `200`** (BND-09: UoM mismatch escalated to the agent → waiting for a human)

```json
{
  "bundle_id": "BND-09",
  "status": "WAITING_HITL",
  "lines_total": 1,
  "lines_flagged": 1,
  "po_total_idr": 3000000,
  "invoice_total_idr": 3000000,
  "financial_variance_idr": 200000,
  "payable_amount_idr": 2800000
}
```

When the invoice matches an already paid invoice, the response instead carries `"status": "BLOCKED_DUPLICATE"` with no agent traces and no dispute draft. A bundle sharing a PO number with a paid invoice under a different invoice number (e.g. `BND-11`) returns `WAITING_HITL` with the agent's near-duplicate traces. A clean bundle with no flags returns `"status": "WAITING_HITL"`, `lines_flagged: 0`, and no agent traces. Raw documents that fail extraction (LLM not configured or two invalid replies) return `422`.

**Errors** — `404` unknown bundle · `409` bundle already decided (reset via sample mode first) · `422` missing documents or extraction failure.

## 6. GET /api/bundles/{bundle_id}

Full bundle: metadata, line comparisons (`line_no ASC`), agent traces (`step_no ASC`), dispute draft, the HITL decision (if any), and the normalized source documents (`extracted_docs`, for trace-to-source evidence; raw upload wrappers that still need LLM extraction come back as `null` per doc type).

```bash
curl http://localhost:8000/api/bundles/BND-09
```

**Response `200`** (BND-09 after `run`, before the decision)

```json
{
  "id": "BND-09",
  "vendor_id": "VND-014",
  "vendor_name": "CV Keramik Indah",
  "po_number": "PO-2026-0912",
  "grn_number": "GRN-2026-0588",
  "invoice_number": "INV/2026/0721",
  "status": "WAITING_HITL",
  "po_total_idr": 3000000,
  "invoice_total_idr": 3000000,
  "financial_variance_idr": 200000,
  "payable_amount_idr": 2800000,
  "created_at": "2027-01-01T17:00:01.093285Z",
  "updated_at": "2027-01-01T17:00:01.137886Z",
  "dispute_draft": "Kepada Yth.\nCV Keramik Indah\n\nPerihal: Sengketa Tagihan Invoice INV/2026/0721\n\n… (formal letter; Baris 1: satuan berbeda Dus vs keping — GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus; Total selisih Rp200.000, usulan bayar Rp2.800.000)",
  "line_comparisons": [
    {
      "line_no": 1,
      "item_po": "Keramik 40x40 Putih (1 Dus = 6 keping)",
      "item_grn": "Keramik 40x40 Putih",
      "item_inv": "Keramik 40x40 Putih (1 Dus = 6 keping)",
      "qty_po": 50.0,
      "qty_grn": 280.0,
      "qty_inv": 50.0,
      "uom_po": "Dus",
      "uom_grn": "keping",
      "uom_inv": "Dus",
      "unit_price_po": 60000,
      "unit_price_inv": 60000,
      "variance_idr": 200000,
      "flag_type": "UOM_AND_QTY_SHORTAGE",
      "agent_normalization_note": "GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000"
    }
  ],
  "agent_traces": [
    {
      "step_no": 1,
      "tool_name": "normalize_uom",
      "tool_input": {
        "qty_po": 50.0,
        "uom_po": "Dus",
        "qty_grn": 280.0,
        "uom_grn": "keping",
        "qty_inv": 50.0,
        "uom_inv": "Dus",
        "unit_price_po": 60000,
        "conversion_factor": 6.0
      },
      "tool_output": {
        "converted_grn_qty": 46.6667,
        "shortage_in_po_uom": 3.3333,
        "variance_idr": 200000,
        "normalization_note": "GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000"
      },
      "reasoning": "Baris 1: satuan Dus vs keping; faktor konversi 6 dari deskripsi — GRN setara 46.6667 Dus, kekurangan 3.3333, selisih Rp200.000.",
      "created_at": "2027-01-02T00:00:00.000000Z"
    },
    {
      "step_no": 2,
      "tool_name": "draft_dispute",
      "tool_input": {
        "vendor_name": "CV Keramik Indah",
        "po_number": "PO-2026-0912",
        "grn_number": "GRN-2026-0588",
        "invoice_number": "INV/2026/0721",
        "variance_idr": 200000,
        "payable_amount_idr": 2800000,
        "reason_summary": "Baris 1 (Keramik 40x40 Putih (1 Dus = 6 keping)): satuan berbeda Dus vs keping — GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000."
      },
      "tool_output": {
        "dispute_draft": "Kepada Yth.\nCV Keramik Indah\n\nPerihal: Sengketa Tagihan Invoice INV/2026/0721\n\n… (full formal letter with totals Rp200.000 / Rp2.800.000)"
      },
      "reasoning": "Menyusun draf komplain kepada CV Keramik Indah: selisih Rp200.000, usulan bayar Rp2.800.000.",
      "created_at": "2027-01-02T00:00:00.000000Z"
    }
  ],
  "extracted_docs": {
    "PO": {
      "doc_number": "PO-2026-0912",
      "vendor_name": "CV Keramik Indah",
      "notes": null,
      "total_idr": 3000000,
      "confidence_score": 1.0,
      "items": [
        {
          "line_no": 1,
          "item_name": "Keramik 40x40 Putih (1 Dus = 6 keping)",
          "qty": 50.0,
          "uom": "Dus",
          "unit_price_idr": 60000
        }
      ]
    },
    "GRN": {
      "doc_number": "GRN-2026-0588",
      "vendor_name": "CV Keramik Indah",
      "notes": null,
      "total_idr": 0,
      "confidence_score": 1.0,
      "items": [
        {
          "line_no": 1,
          "item_name": "Keramik 40x40 Putih",
          "qty": 280.0,
          "uom": "keping",
          "unit_price_idr": 0
        }
      ]
    },
    "INVOICE": {
      "doc_number": "INV/2026/0721",
      "vendor_name": "CV Keramik Indah",
      "notes": null,
      "total_idr": 3000000,
      "confidence_score": 1.0,
      "items": [
        {
          "line_no": 1,
          "item_name": "Keramik 40x40 Putih (1 Dus = 6 keping)",
          "qty": 50.0,
          "uom": "Dus",
          "unit_price_idr": 60000
        }
      ]
    }
  },
  "hitl_decision": null
}
```

For a near-duplicate bundle (`BND-11`, PO shared with the paid `BND-12`), the agent first queries paid history and then drafts — the line is flagged `NEAR_DUPLICATE` and the bundle stays `WAITING_HITL` for human review:

```json
[
  {
    "step_no": 1,
    "tool_name": "check_paid_po_history",
    "tool_input": {
      "po_number": "PO-2026-1111",
      "invoice_number": "INV/2026/0910",
      "vendor_name": "CV Teknik Mandiri",
      "paid_history": [
        { "bundle_id": "BND-12", "po_number": "PO-2026-1111", "invoice_number": "INV/2026/0919", "vendor_name": "CV Teknik Mandiri" }
      ]
    },
    "tool_output": {
      "is_duplicate": false,
      "matched_bundle_id": "BND-12",
      "matched_invoice_number": "INV/2026/0919",
      "reason": "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda."
    },
    "reasoning": "Anomali POTENTIAL_NEAR_DUPLICATE: memeriksa riwayat pembayaran — PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda."
  },
  {
    "step_no": 2,
    "tool_name": "draft_dispute",
    "tool_input": { "vendor_name": "CV Teknik Mandiri", "po_number": "PO-2026-1111", "grn_number": "GRN-2026-1111", "invoice_number": "INV/2026/0910", "variance_idr": 0, "payable_amount_idr": 12500000, "reason_summary": "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda." },
    "tool_output": { "dispute_draft": "Kepada Yth.\nCV Teknik Mandiri\n\n…" }
  }
]
```

Invoice numbers that are a paid number plus a revision suffix (e.g. `INV-101` → `INV-101-REV`) make `check_paid_po_history` return `is_duplicate: true` and the bundle ends `BLOCKED_DUPLICATE` without a dispute draft.

After a decision is recorded, `hitl_decision` is populated:

```json
{
  "action": "HOLD_AND_DISPUTE",
  "reviewer_name": "Dewi Lestari",
  "reviewer_note": "Qty kurang 2 DUS; harga naik tanpa PO revisi.",
  "final_dispute_text": "Kepada Yth. CV Keramik Indah, … (falls back to dispute_draft when omitted)",
  "generated_pdf_url": "/api/bundles/BND-09/pdf",
  "decided_at": "2027-01-01T17:00:01.195114Z"
}
```

**Errors** — `404` unknown bundle.

### Line flags

| Flag | Meaning |
| --- | --- |
| `CLEAN` | Line agrees across PO / GRN / invoice within tolerances. |
| `QTY_VARIANCE` | `qty_inv` exceeds `qty_grn` beyond `DEFAULT_QTY_TOLERANCE_PCT`; variance = `(qty_inv − qty_grn) × unit_price_po`. |
| `PRICE_VARIANCE` | Invoice unit price exceeds PO by more than `DEFAULT_PRICE_TOLERANCE_PCT`; variance = `(unit_price_inv − unit_price_po) × qty_inv`. |
| `UOM_MISMATCH` | Units of measure differ across documents; variance forced to 0 (no cross-unit subtraction). Agent escalation. |
| `ITEM_NAME_MISMATCH` | Item descriptions differ after trim/lowercase. |
| `MISSING_LINE` | Line absent from one of the three documents. |
| `UOM_AND_QTY_SHORTAGE` | Agent flag: the UoM was normalized via `normalize_uom` and the converted GRN quantity falls short of the invoice; `variance_idr = shortage_in_po_uom × unit_price_po`, with the conversion recorded in `agent_normalization_note`. |
| `NEAR_DUPLICATE` | Agent flag: `check_paid_po_history` matched a paid bundle (shared PO or revision-pattern invoice) on a previously clean line; the reason is stored in `agent_normalization_note`. |

Bundle-level anomalies (not line flags): `DUPLICATE_INVOICE` (exact paid-invoice match → `BLOCKED_DUPLICATE`), `POTENTIAL_NEAR_DUPLICATE` (same PO number, different paid invoice), `ARITHMETIC_ERROR` (invoice total ≠ Σ line totals), `MISSING_LINE`.

**UoM normalization example (BND-04)** — PO/Invoice bill `100 BOX` of *Cat Tembok 25kg Interior (1 Box = 4 pcs)* at Rp185.000/BOX; the GRN records `100 pcs`. The agent extracts factor 4, converts `100 pcs / 4 = 25 BOX`, and finds a 75 BOX shortage:

```json
{
  "line_no": 1,
  "flag_type": "UOM_AND_QTY_SHORTAGE",
  "variance_idr": 13875000,
  "agent_normalization_note": "GRN 100 pcs / 4 = 25 BOX; kekurangan 75 BOX terhadap invoice 100 BOX → selisih Rp13.875.000"
}
```

Bundle totals after the agent: `financial_variance_idr: 13.875.000`, `payable_amount_idr: 4.625.000`.

## 7. POST /api/bundles/{bundle_id}/decision

Record the human decision — an **upsert**: re-deciding a bundle overwrites the previous decision and updates the status.

```bash
curl -X POST http://localhost:8000/api/bundles/BND-09/decision \
  -H "Content-Type: application/json" \
  -d '{
    "action": "HOLD_AND_DISPUTE",
    "reviewer_name": "Dewi Lestari",
    "reviewer_note": "Qty kurang 2 DUS; harga naik tanpa PO revisi."
  }'
```

| Field | Type | Notes |
| --- | --- | --- |
| `action` | `APPROVE_VOUCHER` \| `HOLD_AND_DISPUTE` \| `REJECT_DUPLICATE` | Required. Maps the bundle to `APPROVED_VOUCHER` / `DISPUTED` / `REJECTED`. |
| `reviewer_name` | string | Defaults to `"Staf AP"`. |
| `reviewer_note` | string | Optional reviewer comment. |
| `final_dispute_text` | string | For `HOLD_AND_DISPUTE`; when omitted it falls back to the bundle's `dispute_draft`. |

**Response `200`**

```json
{
  "bundle_id": "BND-09",
  "action": "HOLD_AND_DISPUTE",
  "status": "DISPUTED",
  "generated_pdf_url": "/api/bundles/BND-09/pdf",
  "decided_at": "2027-01-01T17:00:01.195114Z"
}
```

`generated_pdf_url` points at the voucher PDF endpoint delivered by the BE milestone (`services/pdf_generator.py` is a stub in this release).

**Errors**

| Status | Condition |
| --- | --- |
| `404` | Unknown bundle. |
| `422` | Unknown `action` or extra body fields. |

```json
{ "detail": "Input should be 'APPROVE_VOUCHER', 'HOLD_AND_DISPUTE' or 'REJECT_DUPLICATE'" }
```
