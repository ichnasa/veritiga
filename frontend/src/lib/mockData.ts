/**
 * Local demo dataset used when the backend is unreachable.
 *
 * Three benchmark bundles cover the main UI states:
 * - BND-01: clean 3-way match (no agent traces) — engine-only resolution.
 * - BND-09: quantity + price mismatch with agent traces and a dispute draft.
 * - BND-11: near-duplicate of a paid invoice — blocked by the agent.
 *
 * Values follow docs/api-contract.md (BND-09 is the documented sample case).
 */

import type {
  BundleDetail,
  BundleSummary,
  CreateBundleResponse,
  DecisionAction,
  DecisionPayload,
  DecisionResponse,
  RunSummary,
} from "@/lib/api"

const iso = (minutes: number) =>
  new Date(Date.UTC(2027, 0, 2, 3, 0, 0) + minutes * 60_000).toISOString()

const bnd01: BundleDetail = {
  id: "BND-01",
  vendor_id: "VND-001",
  vendor_name: "PT Sinar Abadi Sejahtera",
  po_number: "PO-2026-0101",
  grn_number: "GRN-2026-0101",
  invoice_number: "INV/2026/0101",
  status: "WAITING_HITL",
  po_total_idr: 18200000,
  invoice_total_idr: 18200000,
  financial_variance_idr: 0,
  payable_amount_idr: 18200000,
  created_at: iso(0),
  updated_at: iso(4),
  dispute_draft: null,
  line_comparisons: [
    {
      line_no: 1,
      item_po: "Keramik Lantai 40x40 Putih",
      item_grn: "Keramik Lantai 40x40 Putih",
      item_inv: "Keramik Lantai 40x40 Putih",
      qty_po: 200,
      qty_grn: 200,
      qty_inv: 200,
      uom_po: "BOX",
      uom_grn: "BOX",
      uom_inv: "BOX",
      unit_price_po: 52000,
      unit_price_inv: 52000,
      variance_idr: 0,
      flag_type: "MATCH",
      agent_normalization_note: null,
    },
    {
      line_no: 2,
      item_po: "Keramik Lantai 40x40 Abu",
      item_grn: "Keramik Lantai 40x40 Abu",
      item_inv: "Keramik Lantai 40x40 Abu",
      qty_po: 150,
      qty_grn: 150,
      qty_inv: 150,
      uom_po: "BOX",
      uom_grn: "BOX",
      uom_inv: "BOX",
      unit_price_po: 52000,
      unit_price_inv: 52000,
      variance_idr: 0,
      flag_type: "MATCH",
      agent_normalization_note: null,
    },
  ],
  agent_traces: [],
  hitl_decision: null,
}

const bnd09DisputeDraft = [
  "Kepada Yth. CV Keramik Indah,",
  "",
  "Dengan ini kami sampaikan hasil pencocokan tiga arah (3-way match) atas dokumen berikut:",
  "- Purchase Order: PO-2026-0912",
  "- Goods Received Note: GRN-2026-0588",
  "- Invoice: INV/2026/0721",
  "",
  "Ditemukan ketidaksesuaian pada item berikut:",
  "- Baris 1 (Granito 60x60 Ice): jumlah tidak sesuai (PO: 120 DUS, GRN: 118, Invoice: 120)",
  "- Baris 2 (Homogeneous Tile 40x40 Grey): harga satuan tidak sesuai (PO: Rp42.500, Invoice: Rp44.500, selisih: Rp160.000)",
  "",
  "Nilai sesuai PO: Rp13.600.000; total invoice: Rp13.760.000; selisih: Rp160.000.",
  "",
  "Sebagaimana ketentuan PO, mohon koreksi tagihan atau konfirmasi atas selisih di atas. Setelah koreksi diterima, kami akan memproses pembayaran sesuai jumlah barang yang diterima dan harga yang disepakati (indikasi nilai bayar: Rp13.430.000).",
  "",
  "Hormat kami,",
  "Tim Accounts Payable",
].join("\n")

const bnd09: BundleDetail = {
  id: "BND-09",
  vendor_id: "VND-014",
  vendor_name: "CV Keramik Indah",
  po_number: "PO-2026-0912",
  grn_number: "GRN-2026-0588",
  invoice_number: "INV/2026/0721",
  status: "WAITING_HITL",
  po_total_idr: 13600000,
  invoice_total_idr: 13760000,
  financial_variance_idr: 160000,
  payable_amount_idr: 13430000,
  created_at: iso(1),
  updated_at: iso(5),
  dispute_draft: bnd09DisputeDraft,
  line_comparisons: [
    {
      line_no: 1,
      item_po: "Granito 60x60 Ice",
      item_grn: "Granito 60x60 Ice",
      item_inv: "Granito 60x60 Ice",
      qty_po: 120,
      qty_grn: 118,
      qty_inv: 120,
      uom_po: "DUS",
      uom_grn: "DUS",
      uom_inv: "DUS",
      unit_price_po: 85000,
      unit_price_inv: 85000,
      variance_idr: 0,
      flag_type: "QTY_MISMATCH",
      agent_normalization_note: null,
    },
    {
      line_no: 2,
      item_po: "Homogeneous Tile 40x40 Grey",
      item_grn: "Homogeneous Tile 40x40 Grey",
      item_inv: "Homogeneous Tile 40x40 Grey",
      qty_po: 80,
      qty_grn: 80,
      qty_inv: 80,
      uom_po: "BOX",
      uom_grn: "BOX",
      uom_inv: "BOX",
      unit_price_po: 42500,
      unit_price_inv: 44500,
      variance_idr: 160000,
      flag_type: "PRICE_MISMATCH",
      agent_normalization_note: null,
    },
  ],
  agent_traces: [
    {
      step_no: 1,
      tool_name: "compare_three_way",
      tool_input: {
        bundle_id: "BND-09",
        qty_tolerance_pct: 0,
        price_tolerance_pct: 1,
      },
      tool_output: { lines_total: 2, lines_flagged: 2 },
      reasoning:
        "Matched PO, GRN, and invoice lines by line number and applied the price and quantity tolerances.",
      created_at: iso(5),
    },
    {
      step_no: 2,
      tool_name: "compute_totals",
      tool_input: { bundle_id: "BND-09" },
      tool_output: {
        po_total_idr: 13600000,
        invoice_total_idr: 13760000,
        payable_amount_idr: 13430000,
        financial_variance_idr: 160000,
      },
      reasoning:
        "Aggregated line amounts into PO total, invoice total, financial variance, and payable amount.",
      created_at: iso(5),
    },
    {
      step_no: 3,
      tool_name: "check_duplicate_invoice",
      tool_input: { bundle_id: "BND-09", invoice_number: "INV/2026/0721" },
      tool_output: { duplicate_of: null },
      reasoning:
        "Checked the invoice number against all other bundles. No duplicate found.",
      created_at: iso(5),
    },
    {
      step_no: 4,
      tool_name: "recommend_decision",
      tool_input: { bundle_id: "BND-09" },
      tool_output: { recommended_action: "HOLD_AND_DISPUTE" },
      reasoning:
        "No duplicate invoice found; the bundle is routed to a human reviewer with a dispute draft.",
      created_at: iso(5),
    },
    {
      step_no: 5,
      tool_name: "draft_dispute",
      tool_input: { bundle_id: "BND-09", flagged_lines: [1, 2] },
      tool_output: { dispute_draft_chars: 827 },
      reasoning:
        "Drafted a dispute letter for 2 flagged line(s) using the deterministic template (OpenCode LLM not configured).",
      created_at: iso(5),
    },
  ],
  hitl_decision: null,
}

const bnd11: BundleDetail = {
  id: "BND-11",
  vendor_id: "VND-011",
  vendor_name: "CV Teknik Mandiri",
  po_number: "PO-2026-1111",
  grn_number: "GRN-2026-1111",
  invoice_number: "INV/2026/0910",
  status: "BLOCKED_DUPLICATE",
  po_total_idr: 12500000,
  invoice_total_idr: 12500000,
  financial_variance_idr: 0,
  payable_amount_idr: 12500000,
  created_at: iso(2),
  updated_at: iso(6),
  dispute_draft: null,
  line_comparisons: [
    {
      line_no: 1,
      item_po: "Pompa Air 1HP Shimizu",
      item_grn: "Pompa Air 1HP Shimizu",
      item_inv: "Pompa Air 1HP Shimizu",
      qty_po: 10,
      qty_grn: 10,
      qty_inv: 10,
      uom_po: "UNIT",
      uom_grn: "UNIT",
      uom_inv: "UNIT",
      unit_price_po: 1250000,
      unit_price_inv: 1250000,
      variance_idr: 0,
      flag_type: "MATCH",
      agent_normalization_note: null,
    },
  ],
  agent_traces: [
    {
      step_no: 1,
      tool_name: "compare_three_way",
      tool_input: { bundle_id: "BND-11", qty_tolerance_pct: 0, price_tolerance_pct: 1 },
      tool_output: { lines_total: 1, lines_flagged: 0 },
      reasoning:
        "Matched PO, GRN, and invoice lines by line number; all lines agree within tolerances.",
      created_at: iso(6),
    },
    {
      step_no: 2,
      tool_name: "compute_totals",
      tool_input: { bundle_id: "BND-11" },
      tool_output: {
        po_total_idr: 12500000,
        invoice_total_idr: 12500000,
        payable_amount_idr: 12500000,
        financial_variance_idr: 0,
      },
      reasoning: "Aggregated line amounts; no financial variance detected.",
      created_at: iso(6),
    },
    {
      step_no: 3,
      tool_name: "check_duplicate_invoice",
      tool_input: { bundle_id: "BND-11", invoice_number: "INV/2026/0910" },
      tool_output: { duplicate_of: null },
      reasoning:
        "The exact invoice number is not used by any other bundle; an exact duplicate was ruled out.",
      created_at: iso(6),
    },
    {
      step_no: 4,
      tool_name: "query_paid_history",
      tool_input: {
        bundle_id: "BND-11",
        vendor_name: "CV Teknik Mandiri",
        invoice_number: "INV/2026/0910",
      },
      tool_output: {
        matches: [
          {
            po_number: "PO-2025-1212",
            invoice_number: "INV/2026/0919",
            amount_idr: 12500000,
            decided_at: iso(0),
          },
        ],
      },
      reasoning:
        "Queried paid invoice history: the same vendor billed the same item and amount under PO-2025-1212 (paid record INV/2026/0919) — a near-duplicate payment risk.",
      created_at: iso(6),
    },
    {
      step_no: 5,
      tool_name: "recommend_decision",
      tool_input: { bundle_id: "BND-11" },
      tool_output: { recommended_action: "REJECT_DUPLICATE" },
      reasoning:
        "Near-duplicate of an already paid invoice; the bundle is blocked for a human reviewer.",
      created_at: iso(6),
    },
  ],
  hitl_decision: null,
}

/** Status each bundle reaches when "Jalankan Verifikasi" is clicked. */
const runOutcomes: Record<string, BundleDetail["status"]> = {
  "BND-01": "WAITING_HITL",
  "BND-09": "WAITING_HITL",
  "BND-11": "BLOCKED_DUPLICATE",
}

const bundles: BundleDetail[] = [bnd01, bnd09, bnd11]

function toSummary(detail: BundleDetail): BundleSummary {
  const {
    dispute_draft: _disputeDraft,
    line_comparisons: _lines,
    agent_traces: _traces,
    hitl_decision: _decision,
    ...summary
  } = detail
  return summary
}

function findBundle(bundleId: string): BundleDetail {
  const bundle = bundles.find((b) => b.id === bundleId)
  if (!bundle) {
    throw new Error(
      `Bundel '${bundleId}' tidak ditemukan dalam mode demo (tersedia: ${bundles
        .map((b) => b.id)
        .join(", ")}).`
    )
  }
  return bundle
}

export function summaries(): BundleSummary[] {
  return bundles.map(toSummary)
}

export function detail(bundleId: string): BundleDetail {
  return structuredClone(findBundle(bundleId))
}

export function createSample(sampleBundleId: string): CreateBundleResponse {
  const bundle = findBundle(sampleBundleId)
  bundle.status = "UPLOADED"
  bundle.hitl_decision = null
  bundle.updated_at = iso(7)
  return { ...toSummary(bundle), docs_stored: 0 }
}

export function run(bundleId: string): RunSummary {
  const bundle = findBundle(bundleId)
  if (bundle.hitl_decision) {
    throw new Error(
      `Bundel '${bundleId}' sudah memiliki keputusan (${bundle.status}). Muat ulang sampel untuk menjalankan ulang.`
    )
  }
  const outcome = runOutcomes[bundleId] ?? "WAITING_HITL"
  bundle.status = outcome
  bundle.updated_at = iso(7)
  return {
    bundle_id: bundleId,
    status: outcome,
    lines_total: bundle.line_comparisons.length,
    lines_flagged: bundle.line_comparisons.filter(
      (l) => l.flag_type !== null && l.flag_type !== "MATCH"
    ).length,
    po_total_idr: bundle.po_total_idr,
    invoice_total_idr: bundle.invoice_total_idr,
    financial_variance_idr: bundle.financial_variance_idr,
    payable_amount_idr: bundle.payable_amount_idr,
  }
}

const actionToStatus: Record<DecisionAction, BundleDetail["status"]> = {
  APPROVE_VOUCHER: "APPROVED_VOUCHER",
  HOLD_AND_DISPUTE: "DISPUTED",
  REJECT_DUPLICATE: "REJECTED",
}

export function decide(
  bundleId: string,
  payload: DecisionPayload
): DecisionResponse {
  const bundle = findBundle(bundleId)
  const decidedAt = iso(8)
  const generatedPdfUrl = `/api/bundles/${bundleId}/pdf`
  bundle.status = actionToStatus[payload.action]
  bundle.updated_at = decidedAt
  bundle.hitl_decision = {
    action: payload.action,
    reviewer_name: payload.reviewer_name,
    reviewer_note: payload.reviewer_note ?? null,
    final_dispute_text: payload.final_dispute_text ?? bundle.dispute_draft,
    generated_pdf_url: generatedPdfUrl,
    decided_at: decidedAt,
  }
  return {
    bundle_id: bundleId,
    action: payload.action,
    status: bundle.status,
    generated_pdf_url: generatedPdfUrl,
    decided_at: decidedAt,
  }
}
