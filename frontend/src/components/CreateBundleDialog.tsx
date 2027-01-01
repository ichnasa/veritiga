import { useEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  ApiError,
  createBundleFromFiles,
  createBundleFromSample,
  toErrorMessage,
} from "@/lib/api"

const SAMPLE_IDS = Array.from(
  { length: 12 },
  (_, i) => `BND-${String(i + 1).padStart(2, "0")}`
)

const FILE_ACCEPT = ".pdf,.png,.jpg,.json"

interface FileState {
  po?: File
  grn?: File
  invoice?: File
}

interface CreateBundleDialogProps {
  onCreated: (bundleId: string) => void
  /** Open the dialog on a specific tab once (error-recovery intent). */
  forceOpen?: boolean
  initialTab?: "sampel" | "unggah"
  onForceClosed?: () => void
}

export function CreateBundleDialog({
  onCreated,
  forceOpen = false,
  initialTab = "sampel",
  onForceClosed,
}: CreateBundleDialogProps) {
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<"sampel" | "unggah">(initialTab)
  const [sampleId, setSampleId] = useState("BND-01")
  const [files, setFiles] = useState<FileState>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const retryRef = useRef<(() => Promise<void>) | null>(null)

  useEffect(() => {
    if (forceOpen) {
      setTab(initialTab)
      setError(null)
      setOpen(true)
    }
  }, [forceOpen, initialTab])

  const closeAndReset = () => {
    setOpen(false)
    setFiles({})
    setError(null)
    onForceClosed?.()
  }

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next) {
      setFiles({})
      setError(null)
      onForceClosed?.()
    }
  }

  async function handleSample() {
    retryRef.current = handleSample
    setBusy(true)
    setError(null)
    try {
      const created = await createBundleFromSample(sampleId)
      closeAndReset()
      onCreated(created.id)
    } catch (err) {
      setError(err instanceof ApiError ? err : null)
      if (!(err instanceof ApiError)) {
        setError(new ApiError(toErrorMessage(err)))
      }
    } finally {
      setBusy(false)
    }
  }

  async function handleUpload() {
    if (!files.po || !files.grn || !files.invoice) {
      return
    }
    retryRef.current = handleUpload
    setBusy(true)
    setError(null)
    try {
      const created = await createBundleFromFiles(
        files.po,
        files.grn,
        files.invoice
      )
      closeAndReset()
      onCreated(created.id)
    } catch (err) {
      setError(err instanceof ApiError ? err : null)
      if (!(err instanceof ApiError)) {
        setError(new ApiError(toErrorMessage(err)))
      }
    } finally {
      setBusy(false)
    }
  }

  const fileInputClass =
    "w-full cursor-pointer border border-input bg-background px-3 py-2 text-sm file:mr-3 file:cursor-pointer file:border-0 file:bg-transparent file:p-0 file:text-sm file:font-medium"

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button>Tambah Bundel</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Tambah Bundel</DialogTitle>
          <DialogDescription>
            Pilih sampel benchmark atau unggah tiga dokumen (PO, GRN, Invoice).
          </DialogDescription>
        </DialogHeader>

        <Tabs value={tab} onValueChange={(value) => setTab(value as "sampel" | "unggah")}>
          <TabsList>
            <TabsTrigger value="sampel">Pilih Sampel Benchmark</TabsTrigger>
            <TabsTrigger value="unggah">Unggah 3 Dokumen</TabsTrigger>
          </TabsList>

          <TabsContent value="sampel" className="space-y-4 pt-4">
            <label className="block space-y-2">
              <span className="text-sm text-muted-foreground">
                ID Sampel (sample_bundle_id)
              </span>
              <select
                value={sampleId}
                onChange={(event) => setSampleId(event.target.value)}
                className="w-full border border-input bg-background px-3 py-2 font-mono text-sm"
              >
                {SAMPLE_IDS.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
            </label>
            <Button onClick={handleSample} disabled={busy}>
              {busy ? "Memuat…" : "Muat Sampel"}
            </Button>
          </TabsContent>

          <TabsContent value="unggah" className="space-y-4 pt-4">
            <label className="block space-y-1">
              <span className="text-sm text-muted-foreground">
                Dokumen PO (po_file)
              </span>
              <input
                type="file"
                accept={FILE_ACCEPT}
                className={fileInputClass}
                onChange={(event) =>
                  setFiles((prev) => ({ ...prev, po: event.target.files?.[0] }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-sm text-muted-foreground">
                Dokumen GRN (grn_file)
              </span>
              <input
                type="file"
                accept={FILE_ACCEPT}
                className={fileInputClass}
                onChange={(event) =>
                  setFiles((prev) => ({ ...prev, grn: event.target.files?.[0] }))
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-sm text-muted-foreground">
                Dokumen Invoice (invoice_file)
              </span>
              <input
                type="file"
                accept={FILE_ACCEPT}
                className={fileInputClass}
                onChange={(event) =>
                  setFiles((prev) => ({
                    ...prev,
                    invoice: event.target.files?.[0],
                  }))
                }
              />
            </label>
            <Button
              onClick={handleUpload}
              disabled={busy || !files.po || !files.grn || !files.invoice}
            >
              {busy ? "Mengunggah…" : "Unggah Bundel"}
            </Button>
          </TabsContent>
        </Tabs>

        {error ? (
          <div className="space-y-3 border border-black bg-[#F7F7F7] p-3 text-sm">
            <p>{toErrorMessage(error)}</p>
            <div className="flex flex-wrap gap-2">
              {error.status === 422 ? (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setFiles({})
                      setError(null)
                      setTab("unggah")
                    }}
                  >
                    Unggah Ulang Dokumen
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setError(null)
                      setTab("sampel")
                    }}
                  >
                    Gunakan Sampel Benchmark
                  </Button>
                </>
              ) : error.isNetwork ? (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => {
                    const retry = retryRef.current
                    if (retry) {
                      void retry()
                    }
                  }}
                >
                  Coba Lagi
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
