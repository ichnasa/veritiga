import { useCallback, useEffect, useRef, useState } from "react"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import {
  ApiError,
  getPdfUrl,
  fetchBundleDetail,
  runVerification,
  submitDecision,
  toErrorMessage,
  type BundleDetail,
  type DecisionAction,
  type ExtractedDoc,
  type LineComparison,
} from "@/lib/api"
import { formatDateTime, formatIDR } from "@/lib/format"

const DECIDABLE_STATUSES: Partial<Record<BundleDetail["status"], true>> = {
  WAITING_HITL: true,
  BLOCKED_DUPLICATE: true,
  APPROVED_VOUCHER: true,
  DISPUTED: true,
  REJECTED: true,
}

const ACTIONS: DecisionAction[] = [
  "APPROVE_VOUCHER",
  "HOLD_AND_DISPUTE",
  "REJECT_DUPLICATE",
]

const ACTION_LABELS: Record<DecisionAction, string> = {
  APPROVE_VOUCHER: "Setujui Voucher (APPROVE_VOUCHER)",
  HOLD_AND_DISPUTE: "Tahan & Komplain (HOLD_AND_DISPUTE)",
  REJECT_DUPLICATE: "Tolak Duplikat (REJECT_DUPLICATE)",
}

type WorkspaceTab = "comparison" | "traces" | "hitl"

type Anomaly =
  | { kind: "line"; line_no: number; flag_type: string }
  | { kind: "duplicate" }

interface BundleDetailViewProps {
  bundleId: string
  onBack: (intent?: "upload" | "sample") => void
  onOpenBundle: (bundleId: string) => void
}

/** Tool whose trace explains a flagged line (Trace-to-Source navigation). */
function relatedTraceTool(line: LineComparison): string {
  const flag = line.flag_type ?? ""
  if (flag.startsWith("UOM")) {
    return "normalize_uom"
  }
  if (flag === "NEAR_DUPLICATE") {
    return "check_paid_po_history"
  }
  return "draft_dispute"
}

export function BundleDetailView({
  bundleId,
  onBack,
  onOpenBundle,
}: BundleDetailViewProps) {
  const [detail, setDetail] = useState<BundleDetail | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [runError, setRunError] = useState<ApiError | null>(null)
  const [slowRun, setSlowRun] = useState(false)
  const lastActionRef = useRef<DecisionAction>("APPROVE_VOUCHER")
  const [running, setRunning] = useState(false)
  const [deciding, setDeciding] = useState(false)
  const [decisionError, setDecisionError] = useState<string | null>(null)
  const [reviewerName, setReviewerName] = useState("Staf AP")
  const [reviewerNote, setReviewerNote] = useState("")
  const [finalDisputeText, setFinalDisputeText] = useState("")

  const [activeTab, setActiveTab] = useState<WorkspaceTab>("comparison")
  const [openTraceStep, setOpenTraceStep] = useState<string | undefined>(undefined)
  const [highlightedLineNo, setHighlightedLineNo] = useState<number | null>(null)
  const [sourceModalLineNo, setSourceModalLineNo] = useState<number | null>(null)

  const load = useCallback(async () => {
    setLoadError(null)
    try {
      const loaded = await fetchBundleDetail(bundleId)
      setDetail(loaded)
      setFinalDisputeText(
        loaded.hitl_decision?.final_dispute_text ?? loaded.dispute_draft ?? ""
      )
    } catch (err) {
      setDetail(null)
      setLoadError(toErrorMessage(err))
    }
  }, [bundleId])

  useEffect(() => {
    setDetail(null)
    setDecisionError(null)
    setActiveTab("comparison")
    setOpenTraceStep(undefined)
    setHighlightedLineNo(null)
    setSourceModalLineNo(null)
    void load()
  }, [load])

  useEffect(() => {
    if (!running) {
      setSlowRun(false)
      return
    }
    const timer = setTimeout(() => setSlowRun(true), 3_000)
    return () => clearTimeout(timer)
  }, [running])

  async function handleRun() {
    setRunning(true)
    setLoadError(null)
    setRunError(null)
    try {
      await runVerification(bundleId)
      await load()
    } catch (err) {
      setRunError(
        err instanceof ApiError ? err : new ApiError(toErrorMessage(err))
      )
    } finally {
      setRunning(false)
    }
  }

  async function handleDecision(action: DecisionAction) {
    lastActionRef.current = action
    setDeciding(true)
    setDecisionError(null)
    try {
      const saved = await submitDecision(bundleId, {
        action,
        reviewer_name: reviewerName,
        reviewer_note: reviewerNote || undefined,
        final_dispute_text:
          action === "HOLD_AND_DISPUTE"
            ? finalDisputeText || undefined
            : undefined,
      })
      // Update local state immediately from the recorded decision — no
      // refetch round trip before the reviewer sees the result.
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              status: saved.status,
              hitl_decision: {
                action: saved.action,
                reviewer_name: reviewerName,
                reviewer_note: reviewerNote || null,
                final_dispute_text:
                  action === "HOLD_AND_DISPUTE" ? finalDisputeText : null,
                generated_pdf_url: saved.generated_pdf_url,
                decided_at: saved.decided_at,
              },
            }
          : prev
      )
    } catch (err) {
      setDecisionError(toErrorMessage(err))
    } finally {
      setDeciding(false)
    }
  }

  if (loadError && !detail) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-10">
        <Button variant="outline" size="sm" onClick={() => onBack()}>
          Kembali
        </Button>
        <div className="mt-6 space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
          <p>{loadError}</p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void load()}
          >
            Coba Lagi
          </Button>
        </div>
      </main>
    )
  }

  if (!detail) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-10">
        <p className="text-sm text-muted-foreground">Memuat detail bundel…</p>
      </main>
    )
  }

  const decision = detail.hitl_decision
  const hitlUnlocked = DECIDABLE_STATUSES[detail.status] === true
  const pdfHref = getPdfUrl(bundleId)

  const anomalies: Anomaly[] = detail.line_comparisons
    .filter(
      (line) => line.flag_type !== null && line.flag_type !== "CLEAN"
    )
    .map((line) => ({
      kind: "line" as const,
      line_no: line.line_no,
      flag_type: line.flag_type as string,
    }))
  if (detail.status === "BLOCKED_DUPLICATE") {
    anomalies.push({ kind: "duplicate" })
  }

  const findTrace = (toolName: string) =>
    detail.agent_traces.find((trace) => trace.tool_name === toolName)

  function focusLine(lineNo: number) {
    setActiveTab("comparison")
    setHighlightedLineNo(lineNo)
    requestAnimationFrame(() => {
      document
        .getElementById(`line-row-${lineNo}`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" })
    })
  }

  function openTraceFor(toolName: string) {
    setActiveTab("traces")
    const trace = findTrace(toolName)
    setOpenTraceStep(trace ? String(trace.step_no) : undefined)
  }

  function handleAnomaly(anomaly: Anomaly) {
    if (anomaly.kind === "line") {
      focusLine(anomaly.line_no)
      return
    }
    const trace = findTrace("check_paid_po_history")
    setActiveTab("traces")
    setOpenTraceStep(trace ? String(trace.step_no) : undefined)
  }

  function handleRowTrace(line: LineComparison) {
    openTraceFor(relatedTraceTool(line))
  }

  const matchedHistoricalBundle = detail.agent_traces
    .map((trace) => {
      const output = trace.tool_output as { matched_bundle_id?: unknown }
      return typeof output?.matched_bundle_id === "string"
        ? output.matched_bundle_id
        : null
    })
    .find((id): id is string => id !== null)

  const anomalyStrip = (anomalies.length > 0) ? (
    <div className="border border-black bg-[#F7F7F7] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm">
          Terdeteksi {anomalies.length} Anomali:
        </span>
        {anomalies.map((anomaly) => (
          <Button
            key={anomaly.kind === "line" ? `line-${anomaly.line_no}` : "duplicate"}
            variant="outline"
            size="sm"
            onClick={() => handleAnomaly(anomaly)}
          >
            {anomaly.kind === "line"
              ? `Baris #${anomaly.line_no} · ${anomaly.flag_type} ->`
              : "Duplikat · Cek Riwayat ->"}
          </Button>
        ))}
      </div>
    </div>
  ) : null

  const sourceDocs: Array<{ label: string; doc: ExtractedDoc | null | undefined }> = [
    { label: "PO", doc: detail.extracted_docs?.PO },
    { label: "GRN", doc: detail.extracted_docs?.GRN },
    { label: "INVOICE", doc: detail.extracted_docs?.INVOICE },
  ]
  const sourceLine = sourceModalLineNo

  return (
    <main className="mx-auto max-w-6xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-foreground pb-4">
        <div className="flex items-center gap-4">
          <Button variant="outline" size="sm" onClick={() => onBack()}>
            Kembali
          </Button>
          <div>
            <p className="font-mono text-sm">{detail.id}</p>
            <p className="text-sm text-muted-foreground">
              {detail.vendor_name}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-4">
          <span className="font-mono text-xs uppercase">{detail.status}</span>
          <Button size="sm" onClick={handleRun} disabled={running}>
            {running ? "Menjalankan…" : "Jalankan Verifikasi"}
          </Button>
        </div>
      </header>

      <section className="mt-6 grid grid-cols-1 gap-6 border-b border-border pb-6 sm:grid-cols-3">
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Total Invoice</p>
          <p className="font-mono text-lg tabular-nums">
            {formatIDR(detail.invoice_total_idr)}
          </p>
        </div>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Selisih Finansial</p>
          <p className="font-mono text-lg tabular-nums">
            {formatIDR(detail.financial_variance_idr)}
          </p>
        </div>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Nilai Layak Bayar</p>
          <p className="font-mono text-lg tabular-nums">
            {formatIDR(detail.payable_amount_idr)}
          </p>
        </div>
      </section>

      {running && slowRun ? (
        <p className="mt-4 text-sm">
          Menghubungkan ke server / menjalankan verifikasi... (hingga 60 detik
          pada cold start)
        </p>
      ) : null}

      {runError ? (
        <div className="mt-4 space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
          <p>{toErrorMessage(runError)}</p>
          <div className="flex flex-wrap gap-2">
            {runError.status === 422 ? (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onBack("upload")}
                >
                  Unggah Ulang Dokumen
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onBack("sample")}
                >
                  Gunakan Sampel Benchmark
                </Button>
              </>
            ) : runError.isNetwork ? (
              <Button
                variant="outline"
                size="sm"
                disabled={running}
                onClick={() => void handleRun()}
              >
                Coba Lagi
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {anomalyStrip ? <div className="mt-6">{anomalyStrip}</div> : null}

      <Tabs
        value={activeTab}
        onValueChange={(value) => setActiveTab(value as WorkspaceTab)}
        className="mt-6"
      >
        <TabsList>
          <TabsTrigger value="comparison">Perbandingan 3-Way</TabsTrigger>
          <TabsTrigger value="traces">Jejak Agen (Agent Traces)</TabsTrigger>
          <TabsTrigger value="hitl">Keputusan HITL & Output</TabsTrigger>
        </TabsList>

        <TabsContent value="comparison" className="pt-6">
          <Table>
            <TableHeader>
              <TableRow className="border-foreground">
                <TableHead>Item</TableHead>
                <TableHead className="text-right">Qty PO / UoM</TableHead>
                <TableHead className="text-right">Qty GRN / UoM</TableHead>
                <TableHead className="text-right">Qty INV / UoM</TableHead>
                <TableHead className="text-right">Harga PO vs INV</TableHead>
                <TableHead className="text-right">Selisih (IDR)</TableHead>
                <TableHead>Flag</TableHead>
                <TableHead>Catatan Agen</TableHead>
                <TableHead className="text-right">Aksi</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {detail.line_comparisons.length === 0 ? (
                <TableRow>
                  <TableCell
                    colSpan={9}
                    className="py-8 text-center text-sm text-muted-foreground"
                  >
                    Belum ada perbandingan. Jalankan verifikasi terlebih dahulu.
                  </TableCell>
                </TableRow>
              ) : (
                detail.line_comparisons.map((line) => {
                  const flagged =
                    line.flag_type !== null && line.flag_type !== "CLEAN"
                  const highlighted = highlightedLineNo === line.line_no
                  return (
                    <TableRow
                      key={line.line_no}
                      id={`line-row-${line.line_no}`}
                      className={
                        highlighted
                          ? "bg-[#F7F7F7] outline outline-2 outline-black"
                          : undefined
                      }
                    >
                      <TableCell className="text-sm">
                        {line.item_po ?? "—"}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {line.qty_po ?? "—"} {line.uom_po ?? ""}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {line.qty_grn ?? "—"} {line.uom_grn ?? ""}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {line.qty_inv ?? "—"} {line.uom_inv ?? ""}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {line.unit_price_po != null
                          ? formatIDR(line.unit_price_po)
                          : "—"}
                        {" → "}
                        {line.unit_price_inv != null
                          ? formatIDR(line.unit_price_inv)
                          : "—"}
                      </TableCell>
                      <TableCell className="text-right font-mono text-xs tabular-nums">
                        {formatIDR(line.variance_idr)}
                      </TableCell>
                      <TableCell className="font-mono text-xs uppercase">
                        {line.flag_type ?? "—"}
                      </TableCell>
                      <TableCell className="max-w-56 text-xs">
                        {line.agent_normalization_note ?? "—"}
                      </TableCell>
                      <TableCell className="text-right">
                        {flagged ? (
                          <div className="flex justify-end gap-2">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleRowTrace(line)}
                            >
                              Jejak Agen
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setSourceModalLineNo(line.line_no)}
                            >
                              Lihat Sumber
                            </Button>
                          </div>
                        ) : (
                          "—"
                        )}
                      </TableCell>
                    </TableRow>
                  )
                })
              )}
            </TableBody>
          </Table>
        </TabsContent>

        <TabsContent value="traces" className="pt-6">
          {detail.agent_traces.length === 0 ? (
            <p className="py-6 text-sm text-muted-foreground">
              Tidak ada eskalasi agen AI (diselesaikan mesin deterministik).
            </p>
          ) : (
            <Accordion
              type="single"
              collapsible
              value={openTraceStep}
              onValueChange={(value) => setOpenTraceStep(value || undefined)}
            >
              {detail.agent_traces.map((trace) => (
                <AccordionItem
                  key={trace.step_no}
                  value={String(trace.step_no)}
                >
                  <AccordionTrigger>
                    <span className="flex flex-col items-start gap-1 pr-4">
                      <span className="font-mono text-xs">
                        Langkah {trace.step_no} — {trace.tool_name}
                      </span>
                      <span className="text-left text-xs font-normal text-muted-foreground">
                        {trace.reasoning}
                      </span>
                    </span>
                  </AccordionTrigger>
                  <AccordionContent className="space-y-4">
                    <div className="space-y-1">
                      <p className="text-xs text-muted-foreground uppercase">
                        tool_input
                      </p>
                      <pre className="overflow-x-auto border border-border bg-muted p-3 font-mono text-xs">
                        {JSON.stringify(trace.tool_input, null, 2)}
                      </pre>
                    </div>
                    <div className="space-y-1">
                      <p className="text-xs text-muted-foreground uppercase">
                        tool_output
                      </p>
                      <pre className="overflow-x-auto border border-border bg-muted p-3 font-mono text-xs">
                        {JSON.stringify(trace.tool_output, null, 2)}
                      </pre>
                    </div>
                  </AccordionContent>
                </AccordionItem>
              ))}
            </Accordion>
          )}
        </TabsContent>

        <TabsContent value="hitl" className="pt-6">
          {!hitlUnlocked ? (
            <p className="py-6 text-sm text-muted-foreground">
              Keputusan HITL terkunci. Jalankan verifikasi terlebih dahulu.
            </p>
          ) : (
            <div className="max-w-xl space-y-4">
              {anomalyStrip ? <div>{anomalyStrip}</div> : null}

              <label className="block space-y-2">
                <span className="text-sm text-muted-foreground">
                  Nama Reviewer (reviewer_name)
                </span>
                <Input
                  value={reviewerName}
                  onChange={(event) => setReviewerName(event.target.value)}
                />
              </label>
              <label className="block space-y-2">
                <span className="text-sm text-muted-foreground">
                  Catatan Reviewer (reviewer_note)
                </span>
                <Textarea
                  rows={2}
                  value={reviewerNote}
                  onChange={(event) => setReviewerNote(event.target.value)}
                />
              </label>
              <label className="block space-y-2">
                <span className="text-sm text-muted-foreground">
                  Teks Komplain Final (final_dispute_text)
                </span>
                <Textarea
                  rows={8}
                  value={finalDisputeText}
                  onChange={(event) => setFinalDisputeText(event.target.value)}
                />
              </label>

              <div className="flex flex-wrap gap-3">
                {ACTIONS.map((action) => (
                  <Button
                    key={action}
                    variant={action === "APPROVE_VOUCHER" ? "default" : "outline"}
                    size="sm"
                    disabled={deciding}
                    onClick={() => void handleDecision(action)}
                  >
                    {ACTION_LABELS[action]}
                  </Button>
                ))}
              </div>

              {decisionError ? (
                <div className="space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
                  <p>{decisionError}</p>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={deciding}
                    onClick={() => void handleDecision(lastActionRef.current)}
                  >
                    Coba Lagi
                  </Button>
                </div>
              ) : null}

              {decision ? (
                <div className="space-y-1 border-t border-border pt-4 text-sm">
                  <p className="font-mono text-xs uppercase">
                    Keputusan tersimpan: {decision.action}
                  </p>
                  <p className="text-muted-foreground">
                    Diputuskan oleh {decision.reviewer_name} —{" "}
                    {formatDateTime(decision.decided_at)}
                  </p>
                  <a
                    className="underline"
                    href={pdfHref}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Unduh PDF
                  </a>
                </div>
              ) : null}
            </div>
          )}
        </TabsContent>
      </Tabs>

      <Dialog
        open={sourceLine !== null}
        onOpenChange={(open) => {
          if (!open) {
            setSourceModalLineNo(null)
          }
        }}
      >
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>
              Bukti Dokumen Sumber{sourceLine !== null ? ` — Baris #${sourceLine}` : ""}
            </DialogTitle>
            <DialogDescription>
              Kutipan PO, GRN, dan Invoice untuk baris yang ditandai.
            </DialogDescription>
          </DialogHeader>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {sourceDocs.map(({ label, doc }) => (
              <div key={label} className="border border-border p-3">
                <p className="font-mono text-xs uppercase">{label}</p>
                {doc ? (
                  <div className="mt-2 space-y-1 text-xs">
                    <p className="font-mono">{doc.doc_number}</p>
                    <p className="text-muted-foreground">{doc.vendor_name}</p>
                    {doc.notes ? (
                      <p className="text-muted-foreground">{doc.notes}</p>
                    ) : null}
                    {(() => {
                      const item = doc.items.find(
                        (entry) => entry.line_no === sourceLine
                      )
                      if (!item) {
                        return (
                          <p className="pt-2 text-muted-foreground">
                            Baris tidak ditemukan pada dokumen ini.
                          </p>
                        )
                      }
                      return (
                        <div className="mt-2 space-y-1 border-t border-border pt-2">
                          <p className="text-sm">{item.item_name}</p>
                          <p className="font-mono tabular-nums">
                            {item.qty} {item.uom}
                          </p>
                          <p className="font-mono tabular-nums">
                            {item.unit_price_idr > 0
                              ? formatIDR(item.unit_price_idr)
                              : "—"}
                          </p>
                        </div>
                      )
                    })()}
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Dokumen mentah — belum terekstrak menjadi JSON terstruktur.
                  </p>
                )}
              </div>
            ))}
          </div>

          {matchedHistoricalBundle ? (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setSourceModalLineNo(null)
                onOpenBundle(matchedHistoricalBundle)
              }}
            >
              Buka Bundel Historis ({matchedHistoricalBundle})
            </Button>
          ) : null}
        </DialogContent>
      </Dialog>

      {loadError && detail ? (
        <div className="mt-6 space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
          <p>{loadError}</p>
          <Button variant="outline" size="sm" onClick={() => void load()}>
            Coba Lagi
          </Button>
        </div>
      ) : null}
    </main>
  )
}
