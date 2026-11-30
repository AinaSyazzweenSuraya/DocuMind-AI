import { useCallback, useEffect, useRef, useState } from 'react'
import ExtractionFieldForm from '../components/review/ExtractionFieldForm'
import ValidationIssueList from '../components/review/ValidationIssueList'
import { DocumentTypeSelector } from '../components/review/DocumentTypeSelector'
import { usePolling } from '../hooks/usePolling'
import { fetchPageImage, getReviewQueue, submitReview, validateDocument } from '../services/api'
import {
  ApiError,
  REVIEW_QUEUE_PAGE_SIZE,
  type DocumentDetail,
  type DocumentRecord,
  type ExtractableDocumentType,
  type ReviewAcknowledgement,
  type ReviewResponse,
  type ValidationResultRecord,
} from '../services/types'

type Json = Record<string, unknown>

function errMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function EscalatedBadge() {
  return (
    <span
      data-testid="escalated-badge"
      className="ml-2 rounded-full bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-700"
    >
      Escalated
    </span>
  )
}

function PageImage({ documentId, page }: { documentId: string; page: number }) {
  const [src, setSrc] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let cancelled = false
    let url: string | null = null
    setSrc(null)
    setError(null)
    fetchPageImage(documentId, page)
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u)
          return
        }
        url = u
        setSrc(u)
      })
      .catch((e) => {
        if (!cancelled) setError(errMessage(e))
      })
    return () => {
      cancelled = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [documentId, page])
  if (error) {
    return (
      <p role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
        Could not load the page image: {error}
      </p>
    )
  }
  if (!src) return <p className="text-sm text-slate-500">Loading page image…</p>
  return <img src={src} alt={`Page ${page} of the document`} className="max-h-[75vh] w-full object-contain" />
}

interface ReviewPanelProps {
  document: DocumentDetail
  onSubmitted: () => void
}

function ReviewPanel({ document: doc, onSubmitted }: ReviewPanelProps) {
  const extraction = doc.extraction ?? null
  const initial = (extraction?.extracted_json ?? {}) as Json
  const [value, setValue] = useState<Json>(initial)
  const [dirty, setDirty] = useState(false)
  const [overrideType, setOverrideType] = useState<ExtractableDocumentType | ''>('')
  const [acks, setAcks] = useState<ReviewAcknowledgement[]>([])
  const [failures, setFailures] = useState<ValidationResultRecord[]>([])
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [result, setResult] = useState<ReviewResponse | null>(null)

  const extractionId = extraction?.id
  const seenExtractionId = useRef(extractionId)
  useEffect(() => {
    if (seenExtractionId.current === extractionId) return
    seenExtractionId.current = extractionId
    setValue((extraction?.extracted_json ?? {}) as Json)
    setDirty(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extractionId])

  useEffect(() => {
    let cancelled = false
    validateDocument(doc.id)
      .then((r) => {
        if (!cancelled) setFailures(r)
      })
      .catch(() => {
        if (!cancelled) setFailures([])
      })
    return () => {
      cancelled = true
    }
  }, [doc.id])

  const canReview = doc.status === 'NEEDS_REVIEW'
  const pageCount = Math.max(1, doc.page_count ?? doc.ocr_results?.length ?? 1)
  const unclassified = doc.document_type === null || doc.document_type === 'unclassified'
  const shownFailures = result?.remaining_failures ?? failures

  const submit = async (kind: 'approved' | 'corrected') => {
    setBusy(true)
    setError(null)
    setFieldErrors({})
    try {
      const res = await submitReview(doc.id, {
        reviewer_status: kind,
        ...(kind === 'corrected' ? { corrected_json: value } : {}),
        ...(unclassified && overrideType ? { document_type: overrideType } : {}),
        acknowledgements: acks,
      })
      setResult(res)
      setDirty(false)
      onSubmitted()
    } catch (e) {
      setError(errMessage(e))
      if (e instanceof ApiError && e.status === 422 && e.fields) setFieldErrors(e.fields)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4" data-testid="review-panel">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-slate-900">
          {doc.original_filename}
          {doc.escalated && <EscalatedBadge />}
        </h2>
        <p className="text-sm text-slate-600">
          Status: <span className="font-medium">{doc.status}</span>
          {' · '}
          Reason: <span data-testid="review-reason" className="font-medium">{doc.review_reason ?? 'none'}</span>
        </p>
      </header>

      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-label="Source page" className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
          <div className="mb-2 flex items-center justify-between text-sm">
            <button
              type="button"
              className="rounded border border-slate-300 px-2 py-1 disabled:opacity-50"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Previous page
            </button>
            <span>
              Page {page} of {pageCount}
            </span>
            <button
              type="button"
              className="rounded border border-slate-300 px-2 py-1 disabled:opacity-50"
              disabled={page >= pageCount}
              onClick={() => setPage((p) => p + 1)}
            >
              Next page
            </button>
          </div>
          <PageImage documentId={doc.id} page={page} />
        </section>

        <section aria-label="Review" className="space-y-4 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
          {canReview && (
            <DocumentTypeSelector
              documentId={doc.id}
              status={doc.status}
              reviewReason={doc.review_reason}
              onExtractionStarted={onSubmitted}
            />
          )}
          <div>
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">Extracted fields</h3>
            <ExtractionFieldForm
              documentType={doc.document_type}
              extraction={extraction}
              value={value}
              onChange={(next) => {
                setValue(next)
                setDirty(true)
              }}
              errors={fieldErrors}
              overrideType={overrideType}
              onOverrideTypeChange={setOverrideType}
            />
          </div>
          <div>
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">Validation failures</h3>
            <ValidationIssueList
              results={shownFailures}
              acknowledgements={acks}
              onAcknowledgementsChange={setAcks}
              errors={fieldErrors}
            />
          </div>

          {error && (
            <p role="alert" data-testid="review-error" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
              {error}
            </p>
          )}
          {result && (
            <p role="status" data-testid="review-result" className="rounded border border-green-300 bg-green-50 px-3 py-2 text-sm text-green-800">
              Review submitted
              {result.status ? `; document status is now ${result.status}` : ''}.
              {result.remaining_failures && result.remaining_failures.length > 0
                ? ` ${result.remaining_failures.length} validation failure(s) remain.`
                : ''}
            </p>
          )}

          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy || !canReview}
              onClick={() => void submit('approved')}
              className="rounded bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
            >
              {busy ? 'Submitting…' : 'Approve'}
            </button>
            <button
              type="button"
              disabled={busy || !canReview || !dirty}
              onClick={() => void submit('corrected')}
              className="rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              Save corrections
            </button>
          </div>
        </section>
      </div>
    </div>
  )
}

export default function ReviewCenter() {
  const [page, setPage] = useState(1)
  const [queue, setQueue] = useState<DocumentRecord[] | null>(null)
  const [queueError, setQueueError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const loadSeq = useRef(0)

  const loadQueue = useCallback(() => {
    const seq = ++loadSeq.current
    getReviewQueue(page)
      .then((q) => {
        if (seq !== loadSeq.current) return
        setQueue(q)
        setQueueError(null)
      })
      .catch((e) => {
        if (seq !== loadSeq.current) return
        setQueueError(errMessage(e))
      })
  }, [page])

  useEffect(() => {
    setQueue(null)
    loadQueue()
  }, [loadQueue])

  const { document: selected, error: docError, resume } = usePolling(selectedId)

  const onSubmitted = () => {
    resume()
    loadQueue()
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-slate-900">Review Center</h1>
      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        <aside aria-label="Review queue" className="space-y-2">
          {queueError && (
            <div role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
              <p>{queueError}</p>
              <button type="button" className="mt-1 underline" onClick={loadQueue}>
                Retry
              </button>
            </div>
          )}
          {!queue && !queueError && <p className="text-sm text-slate-500">Loading queue…</p>}
          {queue && queue.length === 0 && (
            <p data-testid="empty-queue" className="rounded border border-dashed border-slate-300 p-4 text-sm text-slate-500">
              No documents are waiting for review.
            </p>
          )}
          {queue && queue.length > 0 && (
            <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white shadow-sm">
              {queue.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    data-testid="queue-item"
                    aria-current={d.id === selectedId ? 'true' : undefined}
                    onClick={() => setSelectedId(d.id)}
                    className={`block w-full px-3 py-2 text-left text-sm hover:bg-slate-50 ${
                      d.id === selectedId ? 'bg-blue-50' : ''
                    }`}
                  >
                    <span className="font-medium text-slate-900">{d.original_filename}</span>
                    {d.escalated && <EscalatedBadge />}
                    <span className="block text-xs text-slate-500">
                      {d.review_reason ?? 'review'} · {d.uploaded_at}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <nav aria-label="Queue pages" className="flex items-center justify-between text-sm">
            <button
              type="button"
              className="rounded border border-slate-300 px-2 py-1 disabled:opacity-50"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Previous
            </button>
            <span>Page {page}</span>
            <button
              type="button"
              className="rounded border border-slate-300 px-2 py-1 disabled:opacity-50"
              disabled={!queue || queue.length < REVIEW_QUEUE_PAGE_SIZE}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </nav>
        </aside>

        <main>
          {!selectedId && <p className="text-sm text-slate-500">Select a document from the queue to review it.</p>}
          {selectedId && docError && !selected && (
            <p role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
              {docError.message}
            </p>
          )}
          {selectedId && !selected && !docError && <p className="text-sm text-slate-500">Loading document…</p>}
          {selected && selected.id === selectedId && (
            <ReviewPanel key={selected.id} document={selected} onSubmitted={onSubmitted} />
          )}
        </main>
      </div>
    </div>
  )
}
