/**
 * VeriTiga API client with an offline demo fallback.
 *
 * The backend base URL comes from `VITE_API_URL`. Render's `hostport`
 * environment sync produces bare `host:port` values (e.g.
 * `veritiga-api.onrender.com:10000`), so both full URLs and hostport
 * strings are normalized to a browser-reachable origin.
 *
 * When the backend is unreachable (network-level failure), the client
 * switches to the local mock dataset (see `mockData.ts`) so the UI stays
 * usable in local development without a running backend.
 */

import {
  createSample,
  decide,
  detail,
  run,
  summaries,
} from "@/lib/mockData"

export type BundleStatus =
  | "UPLOADED"
  | "PROCESSING"
  | "WAITING_HITL"
  | "BLOCKED_DUPLICATE"
  | "APPROVED_VOUCHER"
  | "DISPUTED"
  | "REJECTED"

export type DecisionAction =
  | "APPROVE_VOUCHER"
  | "HOLD_AND_DISPUTE"
  | "REJECT_DUPLICATE"

export interface BundleSummary {
  id: string
  vendor_id: string | null
  vendor_name: string
  po_number: string | null
  grn_number: string | null
  invoice_number: string | null
  status: BundleStatus
  po_total_idr: number
  invoice_total_idr: number
  financial_variance_idr: number
  payable_amount_idr: number
  created_at: string
  updated_at: string
}

export interface LineComparison {
  line_no: number
  item_po: string | null
  item_grn: string | null
  item_inv: string | null
  qty_po: number | null
  qty_grn: number | null
  qty_inv: number | null
  uom_po: string | null
  uom_grn: string | null
  uom_inv: string | null
  unit_price_po: number | null
  unit_price_inv: number | null
  variance_idr: number
  flag_type: string | null
  agent_normalization_note: string | null
}

export interface AgentTrace {
  step_no: number
  tool_name: string
  tool_input: Record<string, unknown>
  tool_output: Record<string, unknown>
  reasoning: string
  created_at: string
}

export interface HitlDecision {
  action: DecisionAction
  reviewer_name: string
  reviewer_note: string | null
  final_dispute_text: string | null
  generated_pdf_url: string | null
  decided_at: string
}

export interface ExtractedItem {
  line_no: number
  item_name: string
  qty: number
  uom: string
  unit_price_idr: number
}

export interface ExtractedDoc {
  doc_number: string
  vendor_name: string
  notes: string | null
  total_idr: number
  confidence_score: number
  items: ExtractedItem[]
}

export interface BundleDetail extends BundleSummary {
  dispute_draft: string | null
  line_comparisons: LineComparison[]
  agent_traces: AgentTrace[]
  hitl_decision: HitlDecision | null
  extracted_docs?: {
    PO: ExtractedDoc | null
    GRN: ExtractedDoc | null
    INVOICE: ExtractedDoc | null
  }
}

export interface CreateBundleResponse extends BundleSummary {
  docs_stored: number
}

export interface RunSummary {
  bundle_id: string
  status: BundleStatus
  lines_total: number
  lines_flagged: number
  po_total_idr: number
  invoice_total_idr: number
  financial_variance_idr: number
  payable_amount_idr: number
}

export interface DecisionPayload {
  action: DecisionAction
  reviewer_name: string
  reviewer_note?: string
  final_dispute_text?: string
}

export interface DecisionResponse {
  bundle_id: string
  action: DecisionAction
  status: BundleStatus
  generated_pdf_url: string
  decided_at: string
}

function normalizeBaseUrl(raw: string | undefined): string {
  if (!raw) {
    return "http://localhost:8000"
  }
  let value = raw.trim().replace(/\/+$/, "")
  if (!/^https?:\/\//i.test(value)) {
    value = `https://${value}`
  }
  // Render `hostport` values carry the internal bind port, which browsers
  // cannot reach; the public URL serves HTTPS on the default port.
  value = value.replace(/:10000(?=\/|$)/i, "")
  return value
}

export const API_BASE_URL = normalizeBaseUrl(
  import.meta.env.VITE_API_URL as string | undefined
)

export function getPdfUrl(bundleId: string): string {
  return `${API_BASE_URL}/api/bundles/${encodeURIComponent(bundleId)}/pdf`
}

export function toErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message) {
    return error.message
  }
  return "Terjadi kesalahan tak terduga."
}

let usingMockData = false
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, init)
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    try {
      const body: unknown = await response.json()
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        message = body.detail
      }
    } catch {
      // Body was not JSON — keep the status text.
    }
    throw new Error(message)
  }
  return (await response.json()) as T
}

async function withMockFallback<T>(
  live: () => Promise<T>,
  mock: () => T
): Promise<T> {
  if (usingMockData) {
    return mock()
  }
  try {
    return await live()
  } catch (error) {
    if (error instanceof TypeError) {
      // Network-level failure (offline / DNS / CORS) — switch to demo mode.
      usingMockData = true
      return mock()
    }
    throw error
  }
}

export async function fetchBundles(): Promise<BundleSummary[]> {
  return withMockFallback(
    () => request<BundleSummary[]>("/api/bundles"),
    () => summaries()
  )
}

export async function fetchBundleDetail(
  bundleId: string
): Promise<BundleDetail> {
  return withMockFallback(
    () => request<BundleDetail>(`/api/bundles/${encodeURIComponent(bundleId)}`),
    () => detail(bundleId)
  )
}

export async function createBundleFromSample(
  sampleBundleId: string
): Promise<CreateBundleResponse> {
  return withMockFallback(
    () =>
      request<CreateBundleResponse>("/api/bundles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sample_bundle_id: sampleBundleId }),
      }),
    () => createSample(sampleBundleId)
  )
}

export async function createBundleFromFiles(
  poFile: File,
  grnFile: File,
  invoiceFile: File
): Promise<CreateBundleResponse> {
  const form = new FormData()
  form.append("po_file", poFile)
  form.append("grn_file", grnFile)
  form.append("invoice_file", invoiceFile)
  return withMockFallback(
    () =>
      request<CreateBundleResponse>("/api/bundles", {
        method: "POST",
        body: form,
      }),
    () => {
      throw new Error(
        "Unggah dokumen membutuhkan backend yang aktif (tidak tersedia dalam mode demo)."
      )
    }
  )
}

export async function runVerification(
  bundleId: string
): Promise<RunSummary> {
  return withMockFallback(
    () =>
      request<RunSummary>(`/api/bundles/${encodeURIComponent(bundleId)}/run`, {
        method: "POST",
      }),
    () => run(bundleId)
  )
}

export async function submitDecision(
  bundleId: string,
  payload: DecisionPayload
): Promise<DecisionResponse> {
  return withMockFallback(
    () =>
      request<DecisionResponse>(
        `/api/bundles/${encodeURIComponent(bundleId)}/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      ),
    () => decide(bundleId, payload)
  )
}
