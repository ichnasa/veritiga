# VeriTiga API Contract

REST API for VeriTiga — 3-way matching of Purchase Orders (PO), Goods Received Notes (GRN), and vendor invoices with human-in-the-loop (HITL) approval.

## Conventions

| Item | Value |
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
- **Raw upload path** — PDFs and images (stored in `extracted_docs` as in-memory base64/text wrappers, never on disk) are sent to the OpenCode API (`OPENCODE_BASE_URL` + `/chat/completions`, model `OPENCODE_MODEL`) as multimodal `file`/`image_url` parts with a strict JSON-schema instruction. The reply is parsed and validated; **one retry** is made with the validation error appended. Failures surface as `422`.

Each extracted document carries a `confidence_score` (1.0 for the fast path; LLM-reported otherwise) persisted to `extracted_docs.confidence_score`.

## Deterministic Engine (AI-1: D-04)

`run_deterministic_check` executes, in order, pure-Python checks (no LLM):

1. **Exact duplicate invoice** — `invoice.doc_number` matches an invoice in the paid history (`bundles` with status `APPROVED_VOUCHER`) → `BLOCKED_DUPLICATE`, anomaly `DUPLICATE_INVOICE`, no agent escalation.
2. **Potential near-duplicate** — the PO number matches a paid bundle whose invoice number differs → anomaly `POTENTIAL_NEAR_DUPLICATE`, agent escalation.
3. **Invoice arithmetic validation** — `sum(qty × unit_price)` vs the printed `total_idr`; a gap above Rp1 records anomaly `ARITHMETIC_ERROR` and adds the difference to `financial_variance_idr`.
4. **Line-by-line 3-way match** (see flag table below), pairing by `line_no`, comparing strings after `.strip().lower()`.

Totals: `po_total_idr` / `invoice_total_idr` from the documents, `financial_variance_idr` = arithmetic gap + Σ line variances, `payable_amount_idr = max(0, invoice_total_idr − financial_variance_idr)`.

The agent (`services/agent.py`, AI-2) runs **only** when the engine sets `requires_agentic_reasoning` (near-duplicate, missing line, or any flagged line); it records traces to `agent_traces` and drafts the dispute letter.

## Sample Case BND-09 — CV Keramik Indah

All response examples below come from this bundle (values verified against a live run):

| Line | Item | PO | GRN | Invoice | Flag | Variance |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Granito 60x60 Ice | 120 DUS @ 85,000 | **118 DUS** | 120 DUS @ 85,000 | `QTY_VARIANCE` | Rp170,000 (= (120−118) × 85,000) |
| 2 | Homogeneous Tile 40x40 Grey | 80 BOX @ 42,500 | 80 BOX | 80 BOX @ **44,500** | `PRICE_VARIANCE` | Rp160,000 (= (44,500−42,500) × 80) |

- PO total `13,600,000` · Invoice total `13,760,000` · Financial variance `330,000` (4.71% price delta > 1.0% tolerance; 1.67% qty delta > 0.0% tolerance) · Payable `13,430,000`.

## Document Formats

**Structured documents** (benchmark samples, and any parsed JSON with an `items` list) flow through normalization without a LLM:

```json
{
  "doc_number": "PO-2026-0912",
  "vendor_name": "CV Keramik Indah",
  "items": [
    { "line_no": 1, "item": "Granito 60x60 Ice", "qty": 120, "uom": "DUS", "unit_price": 85000 }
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
    "po_total_idr": 13600000,
    "invoice_total_idr": 13760000,
    "financial_variance_idr": 330000,
    "payable_amount_idr": 13430000,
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
3. The agent (`services/agent.py`) runs only when the engine requests agentic reasoning; it records traces and drafts the dispute letter.
4. `line_comparisons` and `agent_traces` for the bundle are deleted and re-inserted (idempotent re-runs).

```bash
curl -X POST http://localhost:8000/api/bundles/BND-09/run
```

**Response `200`** (BND-09: quantity and price variance → waiting for a human)

```json
{
  "bundle_id": "BND-09",
  "status": "WAITING_HITL",
  "lines_total": 2,
  "lines_flagged": 2,
  "po_total_idr": 13600000,
  "invoice_total_idr": 13760000,
  "financial_variance_idr": 330000,
  "payable_amount_idr": 13430000
}
```

When the invoice matches an already paid invoice, the response instead carries `"status": "BLOCKED_DUPLICATE"` with no agent traces and no dispute draft. A bundle sharing a PO number with a paid invoice under a different invoice number (e.g. `BND-11`) returns `WAITING_HITL` with the agent's near-duplicate traces. A clean bundle with no flags returns `"status": "WAITING_HITL"`, `lines_flagged: 0`, and no agent traces. Raw documents that fail extraction (LLM not configured or two invalid replies) return `422`.

**Errors** — `404` unknown bundle · `409` bundle already decided (reset via sample mode first) · `422` missing documents or extraction failure.

## 6. GET /api/bundles/{bundle_id}

Full bundle: metadata, line comparisons (`line_no ASC`), agent traces (`step_no ASC`), dispute draft, and the HITL decision (if any).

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
  "po_total_idr": 13600000,
  "invoice_total_idr": 13760000,
  "financial_variance_idr": 330000,
  "payable_amount_idr": 13430000,
  "created_at": "2027-01-01T17:00:01.093285Z",
  "updated_at": "2027-01-01T17:00:01.137886Z",
  "dispute_draft": "Kepada Yth. CV Keramik Indah,\n\nDengan ini kami sampaikan hasil pencocokan tiga arah (3-way match) atas dokumen berikut:\n- Purchase Order: PO-2026-0912\n- Goods Received Note: GRN-2026-0588\n- Invoice: INV/2026/0721\n\nDitemukan ketidaksesuaian pada item berikut:\n- Baris 1 (Granito 60x60 Ice): jumlah diterima kurang dari tagihan (PO: 120 DUS, GRN: 118, Invoice: 120, selisih nilai: Rp170.000)\n- Baris 2 (Homogeneous Tile 40x40 Grey): harga satuan tidak sesuai (PO: Rp42.500, Invoice: Rp44.500, selisih nilai: Rp160.000)\n\nNilai sesuai PO: Rp13.600.000; total invoice: Rp13.760.000; selisih: Rp330.000.\n\nSebagaimana ketentuan PO, mohon koreksi tagihan atau konfirmasi atas selisih di atas. Setelah koreksi diterima, kami akan memproses pembayaran sesuai jumlah barang yang diterima dan harga yang disepakati (indikasi nilai bayar: Rp13.430.000).\n\nHormat kami,\nTim Accounts Payable",
  "line_comparisons": [
    {
      "line_no": 1,
      "item_po": "Granito 60x60 Ice",
      "item_grn": "Granito 60x60 Ice",
      "item_inv": "Granito 60x60 Ice",
      "qty_po": 120.0,
      "qty_grn": 118.0,
      "qty_inv": 120.0,
      "uom_po": "DUS",
      "uom_grn": "DUS",
      "uom_inv": "DUS",
      "unit_price_po": 85000,
      "unit_price_inv": 85000,
      "variance_idr": 170000,
      "flag_type": "QTY_VARIANCE",
      "agent_normalization_note": null
    },
    {
      "line_no": 2,
      "item_po": "Homogeneous Tile 40x40 Grey",
      "item_grn": "Homogeneous Tile 40x40 Grey",
      "item_inv": "Homogeneous Tile 40x40 Grey",
      "qty_po": 80.0,
      "qty_grn": 80.0,
      "qty_inv": 80.0,
      "uom_po": "BOX",
      "uom_grn": "BOX",
      "uom_inv": "BOX",
      "unit_price_po": 42500,
      "unit_price_inv": 44500,
      "variance_idr": 160000,
      "flag_type": "PRICE_VARIANCE",
      "agent_normalization_note": null
    }
  ],
  "agent_traces": [
    {
      "step_no": 1,
      "tool_name": "compare_three_way",
      "tool_input": {
        "bundle_id": "BND-09",
        "lines_total": 2
      },
      "tool_output": {
        "lines_flagged": 2,
        "anomalies": []
      },
      "reasoning": "Reviewed the deterministic line-by-line comparison and its anomalies.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 2,
      "tool_name": "compute_totals",
      "tool_input": { "bundle_id": "BND-09" },
      "tool_output": {
        "po_total_idr": 13600000,
        "invoice_total_idr": 13760000,
        "payable_amount_idr": 13430000,
        "financial_variance_idr": 330000
      },
      "reasoning": "Aggregated PO total, invoice total, financial variance, and payable amount.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 3,
      "tool_name": "check_duplicate_invoice",
      "tool_input": { "bundle_id": "BND-09", "invoice_number": "INV/2026/0721" },
      "tool_output": { "near_duplicate": false, "duplicate_invoice": false },
      "reasoning": "Checked the invoice against paid history.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 4,
      "tool_name": "recommend_decision",
      "tool_input": { "bundle_id": "BND-09" },
      "tool_output": { "recommended_action": "HOLD_AND_DISPUTE" },
      "reasoning": "No duplicate billing detected; the bundle is routed to a human reviewer with a dispute draft.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 5,
      "tool_name": "draft_dispute",
      "tool_input": { "bundle_id": "BND-09", "flagged_lines": [1, 2] },
      "tool_output": { "dispute_draft_chars": 858 },
      "reasoning": "Drafted a dispute letter for 2 flagged line(s) using the deterministic template (OpenCode LLM not configured).",
      "created_at": "2027-01-01T17:00:01.137886Z"
    }
  ],
  "hitl_decision": null
}
```

For a near-duplicate bundle (`BND-11`), trace 3 reports `{"near_duplicate": true, "duplicate_invoice": false}` and the agent recommends `REJECT_DUPLICATE`:

```json
{
  "step_no": 4,
  "tool_name": "recommend_decision",
  "tool_input": { "bundle_id": "BND-11" },
  "tool_output": { "recommended_action": "REJECT_DUPLICATE" },
  "reasoning": "The same PO number was already paid under a different invoice — flagging as a potential duplicate billing for the human reviewer."
}
```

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
| `UOM_MISMATCH` | Units of measure differ across documents; variance forced to 0 (no cross-unit subtraction). |
| `ITEM_NAME_MISMATCH` | Item descriptions differ after trim/lowercase. |
| `MISSING_LINE` | Line absent from one of the three documents. |

Bundle-level anomalies (not line flags): `DUPLICATE_INVOICE` (exact paid-invoice match → `BLOCKED_DUPLICATE`), `POTENTIAL_NEAR_DUPLICATE` (same PO number, different paid invoice), `ARITHMETIC_ERROR` (invoice total ≠ Σ line totals), `MISSING_LINE`.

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
