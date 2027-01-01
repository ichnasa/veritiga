import { useCallback, useEffect, useState } from "react"

import { BundleDashboard } from "@/components/BundleDashboard"
import { BundleDetailView } from "@/components/BundleDetailView"
import { fetchBundles, toErrorMessage, type BundleSummary } from "@/lib/api"

/** Which create-dialog tab a detail-view error recovery asked for. */
export type CreateIntent = "upload" | "sample"

export default function App() {
  const [bundles, setBundles] = useState<BundleSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [createIntent, setCreateIntent] = useState<CreateIntent | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setListError(null)
    try {
      setBundles(await fetchBundles())
    } catch (err) {
      setListError(toErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const handleCreated = useCallback(
    (bundleId: string) => {
      void refresh()
      setSelectedId(bundleId)
    },
    [refresh]
  )

  const handleBack = useCallback(
    (intent?: CreateIntent) => {
      setSelectedId(null)
      if (intent) {
        setCreateIntent(intent)
      }
      void refresh()
    },
    [refresh]
  )

  return (
    <div className="min-h-screen bg-background text-foreground">
      {selectedId ? (
        <BundleDetailView
          bundleId={selectedId}
          onBack={handleBack}
          onOpenBundle={setSelectedId}
        />
      ) : (
        <BundleDashboard
          bundles={bundles}
          loading={loading}
          error={listError}
          onOpen={setSelectedId}
          onCreated={handleCreated}
          autoCreate={createIntent}
          onCreateConsumed={() => setCreateIntent(null)}
          onRetryLoad={() => void refresh()}
        />
      )}
    </div>
  )
}
