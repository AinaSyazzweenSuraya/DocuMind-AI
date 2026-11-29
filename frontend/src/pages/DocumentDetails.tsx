import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ErrorBanner } from '../components/ErrorBanner'
import { JobStatusPanel } from '../components/JobStatusPanel'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { OcrPageViewer } from '../components/OcrPageViewer'
import { useAsync } from '../hooks/useAsync'
import { usePolling } from '../hooks/usePolling'
import { listDocumentJobs, retryDocument, triggerOcr } from '../services/api'

export default function DocumentDetails() {
  const { id } = useParams<{ id: string }>()
  const { document: doc, error, resume } = usePolling(id)
  const [actionError, setActionError] = useState<string | null>(null)
  const status = doc?.status
  const updatedAt = doc?.updated_at

  const jobsState = useAsync(() => (id ? listDocumentJobs(id) : Promise.resolve([])), [id, status, updatedAt])
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setActionError(null)
  }, [id])

  const run = async (fn: (docId: string) => Promise<unknown>) => {
    if (!id) return
    setBusy(true)
    setActionError(null)
    try {
      await fn(id)
      resume()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  if (!doc) {
    if (error) return <ErrorBanner error={error} onRetry={resume} />
    return <LoadingSpinner label="Loading document" />
  }

  const jobs = jobsState.data ?? doc.jobs ?? []

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">{doc.original_filename}</h1>
      {error && <ErrorBanner error={error} onRetry={resume} />}
      <JobStatusPanel document={doc} jobs={jobs} />
      <div className="flex gap-2">
        {doc.status === 'FAILED' && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void run(retryDocument)}
            className="rounded border px-3 py-1 hover:bg-gray-100"
          >
            Retry
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => void run(triggerOcr)}
          className="rounded border px-3 py-1 hover:bg-gray-100"
        >
          Run OCR again
        </button>
      </div>
      {actionError && (
        <p role="alert" data-testid="action-error" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-red-800">
          {actionError}
        </p>
      )}
      <OcrPageViewer documentId={doc.id} pages={doc.ocr_results ?? []} />
    </div>
  )
}
