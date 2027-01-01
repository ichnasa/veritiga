/**
 * VeriTiga API client.
 *
 * The backend base URL comes from `VITE_API_URL`. Render's `hostport`
 * environment sync produces bare `host:port` values (e.g.
 * `veritiga-api.onrender.com:10000`), so both full URLs and hostport
 * strings are normalized to a browser-reachable origin; empty values
 * default to the local dev server.
 *
 * The offline demo dataset (`mockData.ts`) is used ONLY when
 * `VITE_USE_MOCK === "true"`. Real API failures surface as a typed
 * `ApiError` (HTTP `status` + backend `detail`); requests time out after
 * 60 seconds so Render Free Tier cold starts do not fail prematurely.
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
    return "http://127.0.0.1:8000"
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

export class ApiError extends Error {
  /** HTTP status code; undefined for network/timeout failures. */
  status?: number
  /** Backend `detail` message (FastAPI JSON error body). */
  detail?: string
  /** True for connection failures and aborted timeouts. */
  isNetwork: boolean

  constructor(
    message: string,
    options: { status?: number; detail?: string; isNetwork?: boolean } = {}
  ) {
    super(message)
    this.name = "ApiError"
    this.status = options.status
    this.detail = options.detail
    this.isNetwork = options.isNetwork ?? false
  }
}

export function toErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.detail || error.message
  }
  if (error instanceof Error && error.message) {
    return error.message
  }
  return "Terjadi kesalahan tak terduga."
}

const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true"
const REQUEST_TIMEOUT_MS = 60_000

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError(
        "Waktu tunggu 60 detik tercapai — server mungkin sedang cold start.",
        { isNetwork: true }
      )
    }
    throw new ApiError("Tidak dapat menghubungi server.", { isNetwork: true })
  } finally {
    clearTimeout(timer)
  }
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    let detail: string | undefined
    try {
      const body: unknown = await response.json()
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        detail = body.detail
        message = body.detail
      }
    } catch {
      // Body was not JSON — keep the status text.
    }
    throw new ApiError(message, { status: response.status, detail })
  }
  return (await response.json()) as T
}

async function mockAware<T>(live: () => Promise<T>, mock: () => T): Promise<T> {
  if (USE_MOCK) {
    return mock()
  }
  return live()
}

export async function fetchBundles(): Promise<BundleSummary[]> {
  return mockAware(
    () => request<BundleSummary[]>("/api/bundles"),
    () => summaries()
  )
}

export async function fetchBundleDetail(
  bundleId: string
): Promise<BundleDetail> {
  return mockAware(
    () => request<BundleDetail>(`/api/bundles/${encodeURIComponent(bundleId)}`),
    () => detail(bundleId)
  )
}

export async function createBundleFromSample(
  sampleBundleId: string
): Promise<CreateBundleResponse> {
  return mockAware(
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
  return mockAware(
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
  return mockAware(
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
  return mockAware(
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
