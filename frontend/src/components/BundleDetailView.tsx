import { useCallback, useEffect, useState } from "react"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import {
  API_BASE_URL,
  getPdfUrl,
  fetchBundleDetail,
  runVerification,
  submitDecision,
  toErrorMessage,
  type BundleDetail,
  type DecisionAction,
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

interface BundleDetailViewProps {
  bundleId: string
  onBack: () => void
}

export function BundleDetailView({ bundleId, onBack }: BundleDetailViewProps) {
  const [detail, setDetail] = useState<BundleDetail | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [deciding, setDeciding] = useState(false)
  const [decisionError, setDecisionError] = useState<string | null>(null)
  const [reviewerName, setReviewerName] = useState("Staf AP")
  const [reviewerNote, setReviewerNote] = useState("")
  const [finalDisputeText, setFinalDisputeText] = useState("")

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
    void load()
  }, [load])

  async function handleRun() {
    setRunning(true)
    setLoadError(null)
    try {
      await runVerification(bundleId)
      await load()
    } catch (err) {
      setLoadError(toErrorMessage(err))
    } finally {
      setRunning(false)
    }
  }

  async function handleDecision(action: DecisionAction) {
    setDeciding(true)
    setDecisionError(null)
    try {
      await submitDecision(bundleId, {
        action,
        reviewer_name: reviewerName,
        reviewer_note: reviewerNote || undefined,
        final_dispute_text:
          action === "HOLD_AND_DISPUTE"
            ? finalDisputeText || undefined
            : undefined,
      })
      await load()
    } catch (err) {
      setDecisionError(toErrorMessage(err))
    } finally {
      setDeciding(false)
    }
  }

  if (loadError && !detail) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-10">
        <Button variant="outline" size="sm" onClick={onBack}>
          Kembali
        </Button>
        <p className="mt-6 text-sm">{loadError}</p>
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
  const pdfHref = decision?.generated_pdf_url
    ? `${API_BASE_URL}${decision.generated_pdf_url}`
    : getPdfUrl(bundleId)

  return (
    <main className="mx-auto max-w-6xl px-6 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-foreground pb-4">
        <div className="flex items-center gap-4">
          <Button variant="outline" size="sm" onClick={onBack}>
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

      <Tabs defaultValue="perbandingan" className="mt-8">
        <TabsList>
          <TabsTrigger value="perbandingan">Perbandingan 3-Way</TabsTrigger>
          <TabsTrigger value="jejak">Jejak Agen (Agent Traces)</TabsTrigger>
          <TabsTrigger value="hitl">Keputusan HITL & Output</TabsTrigger>
        </TabsList>

        <TabsContent value="perbandingan" className="pt-6">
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
                <TableHead>Catatan Normalisasi Agen</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {detail.line_comparisons.length === 0 ? (
                <TableRow>
                  <TableCell
                    colSpan={8}
                    className="py-8 text-center text-sm text-muted-foreground"
                  >
                    Belum ada perbandingan. Jalankan verifikasi terlebih dahulu.
                  </TableCell>
                </TableRow>
              ) : (
                detail.line_comparisons.map((line) => (
                  <TableRow key={line.line_no}>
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
                    <TableCell className="text-xs">
                      {line.agent_normalization_note ?? "—"}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </TabsContent>

        <TabsContent value="jejak" className="pt-6">
          {detail.agent_traces.length === 0 ? (
            <p className="py-6 text-sm text-muted-foreground">
              Tidak ada eskalasi agen AI (diselesaikan mesin deterministik).
            </p>
          ) : (
            <Accordion type="multiple">
              {detail.agent_traces.map((trace) => (
                <AccordionItem
                  key={trace.step_no}
                  value={`langkah-${trace.step_no}`}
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
                <p className="text-sm">{decisionError}</p>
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
                    rel="noreferrer"
                  >
                    Unduh PDF
                  </a>
                </div>
              ) : null}
            </div>
          )}
        </TabsContent>
      </Tabs>

      {loadError && detail ? (
        <p className="mt-6 text-sm">{loadError}</p>
      ) : null}
    </main>
  )
}
