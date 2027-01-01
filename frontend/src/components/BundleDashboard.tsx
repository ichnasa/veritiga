import { useEffect, useState } from "react"

import { CreateBundleDialog } from "@/components/CreateBundleDialog"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { formatIDR } from "@/lib/format"
import type { BundleSummary } from "@/lib/api"
import type { CreateIntent } from "@/App"

const SLOW_THRESHOLD_MS = 3_000

interface BundleDashboardProps {
  bundles: BundleSummary[]
  loading: boolean
  error: string | null
  onOpen: (bundleId: string) => void
  onCreated: (bundleId: string) => void
  autoCreate: CreateIntent | null
  onCreateConsumed: () => void
  onRetryLoad: () => void
}

export function BundleDashboard({
  bundles,
  loading,
  error,
  onOpen,
  onCreated,
  autoCreate,
  onCreateConsumed,
  onRetryLoad,
}: BundleDashboardProps) {
  const [slowLoad, setSlowLoad] = useState(false)

  useEffect(() => {
    if (!loading) {
      setSlowLoad(false)
      return
    }
    const timer = setTimeout(() => setSlowLoad(true), SLOW_THRESHOLD_MS)
    return () => clearTimeout(timer)
  }, [loading])

  const menungguHitl = bundles.filter((b) => b.status === "WAITING_HITL").length
  const totalSelisih = bundles.reduce(
    (sum, b) => sum + b.financial_variance_idr,
    0
  )
  const totalLayakBayar = bundles.reduce(
    (sum, b) => sum + b.payable_amount_idr,
    0
  )

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <header className="flex items-start justify-between border-b border-foreground pb-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">VeriTiga</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            3-Way Matching PO / GRN / Invoice
          </p>
        </div>
        <CreateBundleDialog
          onCreated={onCreated}
          forceOpen={autoCreate !== null}
          initialTab={autoCreate === "upload" ? "unggah" : "sampel"}
          onForceClosed={onCreateConsumed}
        />
      </header>

      <section className="mt-8 grid grid-cols-2 gap-y-6 border-b border-border pb-8 sm:grid-cols-4">
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Total Bundel</p>
          <p className="font-mono text-lg tabular-nums">{bundles.length}</p>
        </div>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Menunggu HITL</p>
          <p className="font-mono text-lg tabular-nums">{menungguHitl}</p>
        </div>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Total Selisih IDR</p>
          <p className="font-mono text-lg tabular-nums">
            {formatIDR(totalSelisih)}
          </p>
        </div>
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">Total Layak Bayar IDR</p>
          <p className="font-mono text-lg tabular-nums">
            {formatIDR(totalLayakBayar)}
          </p>
        </div>
      </section>

      {error ? (
        <div className="mt-8 space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
          <p>{error}</p>
          <Button variant="outline" size="sm" onClick={onRetryLoad}>
            Coba Lagi
          </Button>
        </div>
      ) : loading ? (
        <div className="mt-8 space-y-2">
          <p className="text-sm text-muted-foreground">Memuat daftar bundel…</p>
          {slowLoad ? (
            <p className="text-sm">
              Menghubungkan ke server / menjalankan verifikasi... (hingga 60
              detik pada cold start)
            </p>
          ) : null}
        </div>
      ) : (
        <div className="mt-8">
          <Table>
            <TableHeader>
              <TableRow className="border-foreground">
                <TableHead>ID Bundel</TableHead>
                <TableHead>Vendor</TableHead>
                <TableHead>No. Invoice</TableHead>
                <TableHead className="text-right">Total Invoice</TableHead>
                <TableHead className="text-right">Selisih</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right">Aksi</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {bundles.length === 0 ? (
                <TableRow>
                  <TableCell
                    colSpan={7}
                    className="py-8 text-center text-sm text-muted-foreground"
                  >
                    Belum ada bundel.
                  </TableCell>
                </TableRow>
              ) : (
                bundles.map((bundle) => (
                  <TableRow key={bundle.id}>
                    <TableCell className="font-mono text-xs">
                      {bundle.id}
                    </TableCell>
                    <TableCell className="text-sm">
                      {bundle.vendor_name}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {bundle.invoice_number ?? "—"}
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {formatIDR(bundle.invoice_total_idr)}
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {formatIDR(bundle.financial_variance_idr)}
                    </TableCell>
                    <TableCell className="font-mono text-xs uppercase">
                      {bundle.status}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => onOpen(bundle.id)}
                      >
                        Buka
                      </Button>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </div>
      )}
    </main>
  )
}
