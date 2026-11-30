import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ErrorBanner } from '../components/ErrorBanner'
import { JobStatusPanel } from '../components/JobStatusPanel'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { OcrPageViewer } from '../components/OcrPageViewer'
import { useAsync } from '../hooks/useAsync'
import { usePolling } from '../hooks/usePolling'
import { extractDocument, listDocumentJobs, retryDocument, triggerOcr } from '../services/api'
import type { ExtractionRecord } from '../services/types'

const STATUS_STYLE: Record<string, string> = {
  succeeded: 'bg-green-100 text-green-800',
  invalid: 'bg-yellow-100 text-yellow-800',
  failed: 'bg-red-100 text-red-800',
}

function ExtractionSection({ extraction }: { extraction: ExtractionRecord | null }) {
  if (!extraction) return null
  const confidence = extraction.field_confidence
  const fields = extraction.extracted_json
  return (
    <section data-testid="extraction-info" className="space-y-2">
      <h2 className="text-lg font-semibold">
        Extraction{' '}
        <span
          data-testid="extraction-status"
          className={`rounded px-2 py-0.5 text-sm ${STATUS_STYLE[extraction.extraction_status] ?? ''}`}
        >
          {extraction.extraction_status}
        </span>
      </h2>
      {extraction.error_details && (
        <p data-testid="extraction-error" className="text-sm text-gray-700">
          {extraction.error_details}
        </p>
      )}
      {fields && (
        <>
          <pre data-testid="extracted-json" className="overflow-auto rounded border bg-gray-50 p-2 text-sm">
            {JSON.stringify(fields, null, 2)}
          </pre>
          {confidence && Object.keys(confidence).length > 0 && (
            <ul data-testid="field-confidence" className="text-sm text-gray-700">
              {Object.entries(confidence).map(([k, v]) => (
                <li key={k}>
                  {k}: {Math.round(v * 100)}%
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {extraction.extraction_status === 'invalid' && extraction.raw_output && (
        <details data-testid="raw-output">
          <summary className="cursor-pointer">Raw model output</summary>
          <pre className="overflow-auto rounded border bg-gray-50 p-2 text-sm">{extraction.raw_output}</pre>
        </details>
      )}
    </section>
  )
}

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
        <button
          type="button"
          disabled={busy || doc.status === 'PROCESSING'}
          onClick={() => void run(extractDocument)}
          className="rounded border px-3 py-1 hover:bg-gray-100"
        >
          Extract
        </button>
      </div>
      {actionError && (
        <p role="alert" data-testid="action-error" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-red-800">
          {actionError}
        </p>
      )}
      <section data-testid="classification-info" className="space-y-1">
        <p>
          Document type: <span data-testid="document-type">{doc.document_type ?? 'unclassified'}</span>
        </p>
        <p>
          Classification confidence:{' '}
          <span data-testid="classification-confidence">
            {typeof doc.classification_confidence === 'number'
              ? `${Math.round(doc.classification_confidence * 100)}%`
              : 'n/a'}
          </span>
        </p>
      </section>
      <ExtractionSection extraction={doc.extraction ?? null} />
      <OcrPageViewer documentId={doc.id} pages={doc.ocr_results ?? []} />
    </div>
  )
}
