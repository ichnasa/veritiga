# VeriTiga API Contract

REST API for VeriTiga — 3-way matching of Purchase Orders (PO), Goods Received Notes (GRN), and vendor invoices with human-in-the-loop (HITL) approval.

## Conventions

| Item | Value |
| --- | --- |
| Base URL (Render) | `https://veritiga-api.onrender.com` |
| Base URL (local) | `http://localhost:8000` |
| Authentication | **None** — the API is open (no login required) |
| Request bodies | JSON (`Content-Type: application/json`) except `POST /api/bundles` (multipart/form-data) |
| Money | IDR amounts are **integers** (`BIGINT`), e.g. `13600000` |
| Quantities | Numbers with up to 2 decimals (`NUMERIC(12,2)`), serialized as JSON numbers, e.g. `120.0` |
| Timestamps | ISO 8601, UTC, e.g. `2027-01-01T17:00:01.093285Z` |
| Errors | `{"detail": "<message>"}` with HTTP status `404` / `409` / `422` / `503` |

Interactive OpenAPI docs are served at `/docs`.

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
| `BLOCKED_DUPLICATE` | Invoice number already exists on another bundle; the only accepted decision is `REJECT_DUPLICATE`. |
| `APPROVED_VOUCHER` | Reviewer approved the payment voucher. |
| `DISPUTED` | Reviewer held the payment and sent the dispute. |
| `REJECTED` | Reviewer rejected the bundle (duplicate invoice). |

A bundle may be re-run while it is `UPLOADED`, `PROCESSING`, `WAITING_HITL`, or `BLOCKED_DUPLICATE`; derived rows (comparisons, traces) are recomputed from scratch. Once a decision is recorded, re-running and re-deciding both return `409`.

## Sample Case BND-09 — CV Keramik Indah

All response examples below come from this bundle (values verified against a live run):

| Line | Item | PO | GRN | Invoice | Flag |
| --- | --- | --- | --- | --- | --- |
| 1 | Granito 60x60 Ice | 120 DUS @ 85,000 | **118 DUS** | 120 DUS @ 85,000 | `QTY_MISMATCH` (GRN short 2 DUS = 1.67% > 0.0% tolerance) |
| 2 | Homogeneous Tile 40x40 Grey | 80 BOX @ 42,500 | 80 BOX | 80 BOX @ **44,500** | `PRICE_MISMATCH` (+4.71% > 1.0% tolerance, variance Rp160.000) |

- PO total `13,600,000` · Invoice total `13,760,000` · Financial variance `+160,000` · Payable `13,430,000` (= 118×85,000 + 80×42,500).

## Document JSON Format

Uploaded files and benchmark samples use this format (strict: unknown keys are rejected with `422`).

```json
{
  "doc_number": "PO-2026-0912",
  "vendor_id": "VND-014",
  "vendor_name": "CV Keramik Indah",
  "items": [
    { "line_no": 1, "item": "Granito 60x60 Ice", "qty": 120, "uom": "DUS", "unit_price": 85000 },
    { "line_no": 2, "item": "Homogeneous Tile 40x40 Grey", "qty": 80, "uom": "BOX", "unit_price": 42500 }
  ]
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `doc_number` | string | Document number (PO / GRN / invoice number). |
| `vendor_id`, `vendor_name` | string | Optional on each file; `vendor_name` is required on at least one of `po_file` / `invoice_file`. |
| `items[].line_no` | integer | Optional — defaults to 1-based position. |
| `items[].item` | string | Item description. |
| `items[].qty` | number | Quantity. |
| `items[].uom` | string | Unit of measure. |
| `items[].unit_price` | integer | Unit price in IDR (PO and invoice documents). |

Benchmark samples in `backend/data/` wrap the three documents as `{vendor_id, vendor_name, po_number, grn_number, invoice_number, po, grn, invoice}`. Sample data ships with the AI-1 milestone; until then `sample_bundle_id` returns `404` and upload mode is the way to create bundles.

---

## 1. GET /

Service status.

**Response `200`**

```json
{
  "service": "veritiga-api",
  "status": "ok",
  "version": "0.1.0"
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

Summary list of all bundles, newest first.

**Response `200`** — JSON array of bundle summaries:

```json
[
  {
    "id": "BND-0F076FBC",
    "vendor_id": "VND-014",
    "vendor_name": "CV Keramik Indah",
    "po_number": "PO-2026-0912",
    "grn_number": "GRN-2026-0588",
    "invoice_number": "INV/2026/0799",
    "status": "UPLOADED",
    "po_total_idr": 0,
    "invoice_total_idr": 0,
    "financial_variance_idr": 0,
    "payable_amount_idr": 0,
    "created_at": "2027-01-01T17:00:01.492231Z",
    "updated_at": "2027-01-01T17:00:01.492231Z"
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
    "financial_variance_idr": 160000,
    "payable_amount_idr": 13430000,
    "created_at": "2027-01-01T17:00:01.093285Z",
    "updated_at": "2027-01-01T17:00:01.195114Z"
  }
]
```

## 4. POST /api/bundles

Create a bundle. Exactly one of two modes:

**Mode A — benchmark sample** (multipart form field):

```bash
curl -X POST http://localhost:8000/api/bundles -F sample_bundle_id=BND-09
```

The bundle id equals `sample_bundle_id`.

**Mode B — three uploaded documents** (multipart form files, processed fully in memory):

```bash
curl -X POST http://localhost:8000/api/bundles \
  -F po_file=@po.json -F grn_file=@grn.json -F invoice_file=@invoice.json
```

| Field | Type | Required |
| --- | --- | --- |
| `sample_bundle_id` | text | exactly one mode: this field **or** all three files |
| `po_file` | file (JSON) |  |
| `grn_file` | file (JSON) |  |
| `invoice_file` | file (JSON) |  |

The bundle id is generated as `BND-XXXXXXXX`. Metadata is derived from the documents: `vendor_name` from PO (fallback invoice, GRN), `po_number` / `grn_number` / `invoice_number` from each document's `doc_number`.

**Response `201`** (sample mode, BND-09)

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
  "updated_at": "2027-01-01T17:00:01.093285Z",
  "docs_stored": 3
}
```

**Errors**

| Status | Condition |
| --- | --- |
| `404` | `sample_bundle_id` not found in `backend/data/`. |
| `409` | Bundle id already exists. |
| `422` | Both modes given; files missing; a file is not valid JSON; a file fails schema validation; `vendor_name` absent. |

```json
{ "detail": "Upload all three files (po_file, grn_file, invoice_file) or pass sample_bundle_id." }
```

## 5. POST /api/bundles/{bundle_id}/run

Run the pipeline: extraction (`services/extractor.py`) → deterministic 3-way matching (`services/deterministic.py`) → agent review, traces, and dispute draft (`services/agent.py`). Persists `line_comparisons`, `agent_traces`, and the bundle totals/status. No request body.

```bash
curl -X POST http://localhost:8000/api/bundles/BND-09/run
```

**Response `200`** (BND-09: quantity and price mismatch → waiting for a human)

```json
{
  "bundle_id": "BND-09",
  "status": "WAITING_HITL",
  "lines_total": 2,
  "lines_flagged": 2,
  "po_total_idr": 13600000,
  "invoice_total_idr": 13760000,
  "financial_variance_idr": 160000,
  "payable_amount_idr": 13430000
}
```

When the invoice number matches another bundle, the response instead carries `"status": "BLOCKED_DUPLICATE"` and no dispute draft is stored:

```json
{
  "bundle_id": "BND-63443B53",
  "status": "BLOCKED_DUPLICATE",
  "lines_total": 2,
  "lines_flagged": 1,
  "po_total_idr": 13600000,
  "invoice_total_idr": 13600000,
  "financial_variance_idr": 0,
  "payable_amount_idr": 13430000
}
```

**Errors** — `404` unknown bundle · `409` bundle already decided.

## 6. GET /api/bundles/{bundle_id}

Full bundle: metadata, line comparisons, agent traces, dispute draft, and the HITL decision (if any).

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
  "financial_variance_idr": 160000,
  "payable_amount_idr": 13430000,
  "created_at": "2027-01-01T17:00:01.093285Z",
  "updated_at": "2027-01-01T17:00:01.137886Z",
  "dispute_draft": "Kepada Yth. CV Keramik Indah,\n\nDengan ini kami sampaikan hasil pencocokan tiga arah (3-way match) atas dokumen berikut:\n- Purchase Order: PO-2026-0912\n- Goods Received Note: GRN-2026-0588\n- Invoice: INV/2026/0721\n\nDitemukan ketidaksesuaian pada item berikut:\n- Baris 1 (Granito 60x60 Ice): jumlah tidak sesuai (PO: 120 DUS, GRN: 118, Invoice: 120)\n- Baris 2 (Homogeneous Tile 40x40 Grey): harga satuan tidak sesuai (PO: Rp42.500, Invoice: Rp44.500, selisih: Rp160.000)\n\nNilai sesuai PO: Rp13.600.000; total invoice: Rp13.760.000; selisih: Rp160.000.\n\nSebagaimana ketentuan PO, mohon koreksi tagihan atau konfirmasi atas selisih di atas. Setelah koreksi diterima, kami akan memproses pembayaran sesuai jumlah barang yang diterima dan harga yang disepakati (indikasi nilai bayar: Rp13.430.000).\n\nHormat kami,\nTim Accounts Payable",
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
      "variance_idr": 0,
      "flag_type": "QTY_MISMATCH",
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
      "flag_type": "PRICE_MISMATCH",
      "agent_normalization_note": null
    }
  ],
  "agent_traces": [
    {
      "step_no": 1,
      "tool_name": "compare_three_way",
      "tool_input": {
        "bundle_id": "BND-09",
        "qty_tolerance_pct": 0.0,
        "price_tolerance_pct": 1.0
      },
      "tool_output": {
        "lines_total": 2,
        "lines_flagged": 2
      },
      "reasoning": "Matched PO, GRN, and invoice lines by line number and applied the price and quantity tolerances.",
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
        "financial_variance_idr": 160000
      },
      "reasoning": "Aggregated line amounts into PO total, invoice total, financial variance, and payable amount.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 3,
      "tool_name": "check_duplicate_invoice",
      "tool_input": { "bundle_id": "BND-09", "invoice_number": "INV/2026/0721" },
      "tool_output": { "duplicate_of": null },
      "reasoning": "Checked the invoice number against all other bundles. No duplicate found.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 4,
      "tool_name": "recommend_decision",
      "tool_input": { "bundle_id": "BND-09" },
      "tool_output": { "recommended_action": "HOLD_AND_DISPUTE" },
      "reasoning": "No duplicate invoice found; the bundle is routed to a human reviewer with a dispute draft.",
      "created_at": "2027-01-01T17:00:01.137886Z"
    },
    {
      "step_no": 5,
      "tool_name": "draft_dispute",
      "tool_input": { "bundle_id": "BND-09", "flagged_lines": [1, 2] },
      "tool_output": { "dispute_draft_chars": 827 },
      "reasoning": "Drafted a dispute letter for 2 flagged line(s) using the deterministic template (OpenCode LLM not configured).",
      "created_at": "2027-01-01T17:00:01.137886Z"
    }
  ],
  "hitl_decision": null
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
| `MATCH` | Line agrees across PO / GRN / invoice within tolerances. |
| `QTY_MISMATCH` | GRN or invoice quantity deviates from PO by more than `DEFAULT_QTY_TOLERANCE_PCT`. |
| `PRICE_MISMATCH` | Invoice unit price deviates from PO by more than `DEFAULT_PRICE_TOLERANCE_PCT`. |
| `UOM_MISMATCH` | Units of measure differ across documents. |
| `ITEM_MISMATCH` | Item descriptions differ across documents. |
| `MISSING_IN_PO` / `MISSING_IN_GRN` / `MISSING_IN_INVOICE` | Line absent from one document. |

## 7. POST /api/bundles/{bundle_id}/decision

Record the human decision. Requires the bundle to have been run (status `WAITING_HITL` or `BLOCKED_DUPLICATE`).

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
| `final_dispute_text` | string | Required for `HOLD_AND_DISPUTE` in practice; when omitted it falls back to the bundle's `dispute_draft`. |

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
| `409` | Bundle not run yet, or a decision already exists. |
| `422` | Unknown `action`; or `APPROVE_VOUCHER`/`HOLD_AND_DISPUTE` on a `BLOCKED_DUPLICATE` bundle (only `REJECT_DUPLICATE` is accepted). |

```json
{ "detail": "Bundle is blocked as a duplicate invoice; the only accepted action is REJECT_DUPLICATE." }
```
