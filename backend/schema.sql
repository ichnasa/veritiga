-- VeriTiga PostgreSQL schema.
-- Idempotent: safe to execute on every application startup (CREATE TABLE IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS bundles (
    id                      TEXT PRIMARY KEY,
    vendor_id               TEXT,
    vendor_name             TEXT NOT NULL,
    po_number               TEXT,
    grn_number              TEXT,
    invoice_number          TEXT,
    status                  TEXT NOT NULL DEFAULT 'UPLOADED'
                            CHECK (status IN ('UPLOADED', 'PROCESSING', 'WAITING_HITL',
                                              'BLOCKED_DUPLICATE', 'APPROVED_VOUCHER',
                                              'DISPUTED', 'REJECTED')),
    po_total_idr            BIGINT NOT NULL DEFAULT 0,
    invoice_total_idr       BIGINT NOT NULL DEFAULT 0,
    financial_variance_idr  BIGINT NOT NULL DEFAULT 0,
    payable_amount_idr      BIGINT NOT NULL DEFAULT 0,
    dispute_draft           TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS extracted_docs (
    id               SERIAL PRIMARY KEY,
    bundle_id        TEXT NOT NULL REFERENCES bundles (id) ON DELETE CASCADE,
    doc_type         TEXT NOT NULL CHECK (doc_type IN ('PO', 'GRN', 'INVOICE')),
    raw_json         JSONB NOT NULL,
    confidence_score NUMERIC(4, 3) DEFAULT 1.000,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS line_comparisons (
    id                       SERIAL PRIMARY KEY,
    bundle_id                TEXT NOT NULL REFERENCES bundles (id) ON DELETE CASCADE,
    line_no                  INTEGER NOT NULL,
    item_po                  TEXT,
    item_grn                 TEXT,
    item_inv                 TEXT,
    qty_po                   NUMERIC(12, 2),
    qty_grn                  NUMERIC(12, 2),
    qty_inv                  NUMERIC(12, 2),
    uom_po                   TEXT,
    uom_grn                  TEXT,
    uom_inv                  TEXT,
    unit_price_po            BIGINT,
    unit_price_inv           BIGINT,
    variance_idr             BIGINT DEFAULT 0,
    flag_type                TEXT,
    agent_normalization_note TEXT
);

CREATE TABLE IF NOT EXISTS agent_traces (
    id          SERIAL PRIMARY KEY,
    bundle_id   TEXT NOT NULL REFERENCES bundles (id) ON DELETE CASCADE,
    step_no     INTEGER NOT NULL,
    tool_name   TEXT NOT NULL,
    tool_input  JSONB NOT NULL,
    tool_output JSONB NOT NULL,
    reasoning   TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS hitl_decisions (
    id                 SERIAL PRIMARY KEY,
    bundle_id          TEXT NOT NULL UNIQUE REFERENCES bundles (id) ON DELETE CASCADE,
    action             TEXT NOT NULL CHECK (action IN ('APPROVE_VOUCHER', 'HOLD_AND_DISPUTE',
                                                       'REJECT_DUPLICATE')),
    reviewer_name      TEXT DEFAULT 'Staf AP',
    reviewer_note      TEXT,
    final_dispute_text TEXT,
    generated_pdf_url  TEXT,
    decided_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
