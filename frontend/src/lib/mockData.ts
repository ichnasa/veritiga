/**
 * Local demo dataset used when the backend is unreachable.
 *
 * Records mirror the live API contract (docs/api-contract.md), including
 * `extracted_docs`, `line_comparisons`, `agent_traces`, and `dispute_draft`:
 * - BND-01 — clean bundle (no agent escalation)
 * - BND-09 — UoM mismatch, agent-normalized (1 Dus = 6 keping)
 * - BND-11 — near-duplicate of the paid BND-12 (human review)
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
      flag_type: "CLEAN",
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
      flag_type: "CLEAN",
      agent_normalization_note: null,
    },
  ],
  agent_traces: [],
  hitl_decision: null,
  extracted_docs: {
    PO: {
      doc_number: "PO-2026-0101",
      vendor_name: "PT Sinar Abadi Sejahtera",
      notes: null,
      total_idr: 18200000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik Lantai 40x40 Putih", qty: 200, uom: "BOX", unit_price_idr: 52000 },
        { line_no: 2, item_name: "Keramik Lantai 40x40 Abu", qty: 150, uom: "BOX", unit_price_idr: 52000 },
      ],
    },
    GRN: {
      doc_number: "GRN-2026-0101",
      vendor_name: "PT Sinar Abadi Sejahtera",
      notes: null,
      total_idr: 0,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik Lantai 40x40 Putih", qty: 200, uom: "BOX", unit_price_idr: 0 },
        { line_no: 2, item_name: "Keramik Lantai 40x40 Abu", qty: 150, uom: "BOX", unit_price_idr: 0 },
      ],
    },
    INVOICE: {
      doc_number: "INV/2026/0101",
      vendor_name: "PT Sinar Abadi Sejahtera",
      notes: null,
      total_idr: 18200000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik Lantai 40x40 Putih", qty: 200, uom: "BOX", unit_price_idr: 52000 },
        { line_no: 2, item_name: "Keramik Lantai 40x40 Abu", qty: 150, uom: "BOX", unit_price_idr: 52000 },
      ],
    },
  },
}

const bnd09DisputeDraft = [
  "Kepada Yth.",
  "CV Keramik Indah",
  "",
  "Perihal: Sengketa Tagihan Invoice INV/2026/0721",
  "",
  "Dengan hormat,",
  "",
  "Berdasarkan hasil pencocokan tiga arah (3-way match) atas dokumen berikut:",
  "- Purchase Order: PO-2026-0912",
  "- Goods Received Note: GRN-2026-0588",
  "- Invoice: INV/2026/0721",
  "",
  "kami menemukan ketidaksesuaian dengan rincian berikut:",
  "Baris 1 (Keramik 40x40 Putih (1 Dus = 6 keping)): satuan berbeda Dus vs keping — GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000.",
  "",
  "Total selisih nilai tagihan: Rp200.000",
  "Nilai yang kami usulkan untuk dibayarkan: Rp2.800.000",
  "",
  "Sehubungan dengan hal di atas, kami menahan pembayaran atas invoice tersebut sampai menerima koreksi tagihan atau konfirmasi tertulis dari pihak Anda. Mohon kirimkan revisi invoice apabila terdapat kesalahan penagihan.",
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
  po_total_idr: 3000000,
  invoice_total_idr: 3000000,
  financial_variance_idr: 200000,
  payable_amount_idr: 2800000,
  created_at: iso(1),
  updated_at: iso(5),
  dispute_draft: bnd09DisputeDraft,
  line_comparisons: [
    {
      line_no: 1,
      item_po: "Keramik 40x40 Putih (1 Dus = 6 keping)",
      item_grn: "Keramik 40x40 Putih",
      item_inv: "Keramik 40x40 Putih (1 Dus = 6 keping)",
      qty_po: 50,
      qty_grn: 280,
      qty_inv: 50,
      uom_po: "Dus",
      uom_grn: "keping",
      uom_inv: "Dus",
      unit_price_po: 60000,
      unit_price_inv: 60000,
      variance_idr: 200000,
      flag_type: "UOM_AND_QTY_SHORTAGE",
      agent_normalization_note:
        "GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000",
    },
  ],
  agent_traces: [
    {
      step_no: 1,
      tool_name: "normalize_uom",
      tool_input: {
        qty_po: 50.0,
        uom_po: "Dus",
        qty_grn: 280.0,
        uom_grn: "keping",
        qty_inv: 50.0,
        uom_inv: "Dus",
        unit_price_po: 60000,
        conversion_factor: 6.0,
      },
      tool_output: {
        converted_grn_qty: 46.6667,
        shortage_in_po_uom: 3.3333,
        variance_idr: 200000,
        normalization_note:
          "GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000",
      },
      reasoning:
        "Baris 1: satuan Dus vs keping; faktor konversi 6 dari deskripsi — GRN setara 46.6667 Dus, kekurangan 3.3333, selisih Rp200.000.",
      created_at: iso(5),
    },
    {
      step_no: 2,
      tool_name: "draft_dispute",
      tool_input: {
        vendor_name: "CV Keramik Indah",
        po_number: "PO-2026-0912",
        grn_number: "GRN-2026-0588",
        invoice_number: "INV/2026/0721",
        variance_idr: 200000,
        payable_amount_idr: 2800000,
        reason_summary:
          "Baris 1 (Keramik 40x40 Putih (1 Dus = 6 keping)): satuan berbeda Dus vs keping — GRN 280 keping / 6 = 46.6667 Dus; kekurangan 3.3333 Dus terhadap invoice 50 Dus → selisih Rp200.000.",
      },
      tool_output: { dispute_draft: bnd09DisputeDraft },
      reasoning:
        "Menyusun draf komplain kepada CV Keramik Indah: selisih Rp200.000, usulan bayar Rp2.800.000.",
      created_at: iso(5),
    },
  ],
  hitl_decision: null,
  extracted_docs: {
    PO: {
      doc_number: "PO-2026-0912",
      vendor_name: "CV Keramik Indah",
      notes: null,
      total_idr: 3000000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik 40x40 Putih (1 Dus = 6 keping)", qty: 50, uom: "Dus", unit_price_idr: 60000 },
      ],
    },
    GRN: {
      doc_number: "GRN-2026-0588",
      vendor_name: "CV Keramik Indah",
      notes: null,
      total_idr: 0,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik 40x40 Putih", qty: 280, uom: "keping", unit_price_idr: 0 },
      ],
    },
    INVOICE: {
      doc_number: "INV/2026/0721",
      vendor_name: "CV Keramik Indah",
      notes: null,
      total_idr: 3000000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Keramik 40x40 Putih (1 Dus = 6 keping)", qty: 50, uom: "Dus", unit_price_idr: 60000 },
      ],
    },
  },
}

const bnd11: BundleDetail = {
  id: "BND-11",
  vendor_id: "VND-011",
  vendor_name: "CV Teknik Mandiri",
  po_number: "PO-2026-1111",
  grn_number: "GRN-2026-1111",
  invoice_number: "INV/2026/0910",
  status: "WAITING_HITL",
  po_total_idr: 12500000,
  invoice_total_idr: 12500000,
  financial_variance_idr: 0,
  payable_amount_idr: 12500000,
  created_at: iso(2),
  updated_at: iso(6),
  dispute_draft: [
    "Kepada Yth.",
    "CV Teknik Mandiri",
    "",
    "Perihal: Sengketa Tagihan Invoice INV/2026/0910",
    "",
    "Dengan hormat,",
    "",
    "Berdasarkan hasil pencocokan tiga arah (3-way match) atas dokumen berikut:",
    "- Purchase Order: PO-2026-1111",
    "- Goods Received Note: GRN-2026-1111",
    "- Invoice: INV/2026/0910",
    "",
    "kami menemukan ketidaksesuaian dengan rincian berikut:",
    "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda.",
    "",
    "Total selisih nilai tagihan: Rp0",
    "Nilai yang kami usulkan untuk dibayarkan: Rp12.500.000",
    "",
    "Sehubungan dengan hal di atas, kami menahan pembayaran atas invoice tersebut sampai menerima koreksi tagihan atau konfirmasi tertulis dari pihak Anda. Mohon kirimkan revisi invoice apabila terdapat kesalahan penagihan.",
    "",
    "Hormat kami,",
    "Tim Accounts Payable",
  ].join("\n"),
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
      flag_type: "NEAR_DUPLICATE",
      agent_normalization_note:
        "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda.",
    },
  ],
  agent_traces: [
    {
      step_no: 1,
      tool_name: "check_paid_po_history",
      tool_input: {
        po_number: "PO-2026-1111",
        invoice_number: "INV/2026/0910",
        vendor_name: "CV Teknik Mandiri",
        paid_history: [
          {
            bundle_id: "BND-12",
            po_number: "PO-2026-1111",
            invoice_number: "INV/2026/0919",
            vendor_name: "CV Teknik Mandiri",
          },
        ],
      },
      tool_output: {
        is_duplicate: false,
        matched_bundle_id: "BND-12",
        matched_invoice_number: "INV/2026/0919",
        reason:
          "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda.",
      },
      reasoning:
        "Anomali POTENTIAL_NEAR_DUPLICATE: memeriksa riwayat pembayaran — PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda.",
      created_at: iso(6),
    },
    {
      step_no: 2,
      tool_name: "draft_dispute",
      tool_input: {
        vendor_name: "CV Teknik Mandiri",
        po_number: "PO-2026-1111",
        grn_number: "GRN-2026-1111",
        invoice_number: "INV/2026/0910",
        variance_idr: 0,
        payable_amount_idr: 12500000,
        reason_summary:
          "PO PO-2026-1111 sudah pernah dibayar dengan faktur INV/2026/0919 (bundel BND-12); faktur saat ini berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda.",
      },
      tool_output: {
        dispute_draft:
          "Kepada Yth.\nCV Teknik Mandiri\n\nPerihal: Sengketa Tagihan Invoice INV/2026/0910\n\n…",
      },
      reasoning:
        "Menyusun draf komplain kepada CV Teknik Mandiri: selisih Rp0, usulan bayar Rp12.500.000.",
      created_at: iso(6),
    },
  ],
  hitl_decision: null,
  extracted_docs: {
    PO: {
      doc_number: "PO-2026-1111",
      vendor_name: "CV Teknik Mandiri",
      notes: null,
      total_idr: 12500000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Pompa Air 1HP Shimizu", qty: 10, uom: "UNIT", unit_price_idr: 1250000 },
      ],
    },
    GRN: {
      doc_number: "GRN-2026-1111",
      vendor_name: "CV Teknik Mandiri",
      notes: null,
      total_idr: 0,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Pompa Air 1HP Shimizu", qty: 10, uom: "UNIT", unit_price_idr: 0 },
      ],
    },
    INVOICE: {
      doc_number: "INV/2026/0910",
      vendor_name: "CV Teknik Mandiri",
      notes: null,
      total_idr: 12500000,
      confidence_score: 1.0,
      items: [
        { line_no: 1, item_name: "Pompa Air 1HP Shimizu", qty: 10, uom: "UNIT", unit_price_idr: 1250000 },
      ],
    },
  },
}

/** Status each bundle reaches when "Jalankan Verifikasi" is clicked. */
const runOutcomes: Record<string, BundleDetail["status"]> = {
  "BND-01": "WAITING_HITL",
  "BND-09": "WAITING_HITL",
  "BND-11": "WAITING_HITL",
}

const bundles: BundleDetail[] = [bnd01, bnd09, bnd11]

function toSummary(detail: BundleDetail): BundleSummary {
  const {
    dispute_draft: _disputeDraft,
    line_comparisons: _lines,
    agent_traces: _traces,
    hitl_decision: _decision,
    extracted_docs: _docs,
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
      (l) => l.flag_type !== null && l.flag_type !== "CLEAN"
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
