import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ErrorBanner } from '../components/ErrorBanner'
import { JobStatusPanel } from '../components/JobStatusPanel'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { OcrPageViewer } from '../components/OcrPageViewer'
import { DocumentTypeSelector } from '../components/review/DocumentTypeSelector'
import { useAsync } from '../hooks/useAsync'
import { usePolling } from '../hooks/usePolling'
import { extractDocument, listDocumentJobs, retryDocument, triggerOcr, validateDocument } from '../services/api'
import type { ExtractionRecord, ValidationResultRecord } from '../services/types'

interface ReviewInfo {
  reviewer_status?: string
  corrected_json?: Record<string, unknown> | null
  document_type_override?: string | null
  acknowledgements?: { rule: string; reason: string }[] | null
  reviewed_at?: string
}

function ValidationSection({ results }: { results: ValidationResultRecord[] }) {
  return (
    <section data-testid="validation-info" className="space-y-1">
      <h2 className="text-lg font-semibold">Validation</h2>
      {results.length === 0 ? (
        <p data-testid="validation-empty" className="text-sm text-gray-600">
          No validation results yet.
        </p>
      ) : (
        <ul data-testid="validation-results" className="text-sm">
          {results.map((r) => (
            <li key={r.validation_rule} data-testid={`validation-${r.validation_rule}`}>
              <span className={r.result === 'pass' ? 'text-green-700' : 'text-red-700'}>{r.result}</span>{' '}
              <span className="font-medium">{r.validation_rule}</span>
              {r.details ? `: ${r.details}` : ''}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function ReviewSection({ review }: { review: ReviewInfo | null }) {
  if (!review) {
    return (
      <section data-testid="review-record">
        <h2 className="text-lg font-semibold">Review</h2>
        <p data-testid="review-empty" className="text-sm text-gray-600">
          Not reviewed yet.
        </p>
      </section>
    )
  }
  const acks = review.acknowledgements ?? []
  return (
    <section data-testid="review-record" className="space-y-1">
      <h2 className="text-lg font-semibold">Review</h2>
      <p>
        Reviewer status: <span data-testid="review-status">{review.reviewer_status}</span>
      </p>
      {review.reviewed_at && (
        <p>
          Reviewed at: <span data-testid="review-reviewed-at">{review.reviewed_at}</span>
        </p>
      )}
      {review.document_type_override && (
        <p>
          Document type override: <span data-testid="review-type-override">{review.document_type_override}</span>
        </p>
      )}
      {acks.length > 0 && (
        <ul data-testid="review-acknowledgements" className="text-sm">
          {acks.map((a) => (
            <li key={a.rule}>
              Acknowledged {a.rule}: {a.reason}
            </li>
          ))}
        </ul>
      )}
      {review.corrected_json && (
        <pre data-testid="review-corrected-json" className="overflow-auto rounded border bg-gray-50 p-2 text-sm">
          {JSON.stringify(review.corrected_json, null, 2)}
        </pre>
      )}
    </section>
  )
}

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
  const [searchParams] = useSearchParams()
  const pageParam = searchParams.get('page')
  const parsedPage = pageParam !== null && /^\d+$/.test(pageParam) ? Number(pageParam) : NaN
  const selectedPage = Number.isInteger(parsedPage) && parsedPage >= 1 ? parsedPage : null
  const { document: doc, error, resume } = usePolling(id)
  const [actionError, setActionError] = useState<string | null>(null)
  const status = doc?.status
  const updatedAt = doc?.updated_at

  const jobsState = useAsync(() => (id ? listDocumentJobs(id) : Promise.resolve([])), [id, status, updatedAt])
  const [busy, setBusy] = useState(false)
  const [validated, setValidated] = useState<ValidationResultRecord[] | null>(null)

  useEffect(() => {
    setActionError(null)
    setValidated(null)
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

  const runValidate = async () => {
    if (!id) return
    setBusy(true)
    setActionError(null)
    try {
      setValidated(await validateDocument(id))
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
        <button
          type="button"
          disabled={busy}
          onClick={() => void runValidate()}
          className="rounded border px-3 py-1 hover:bg-gray-100"
        >
          Validate
        </button>
      </div>
      {actionError && (
        <p role="alert" data-testid="action-error" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-red-800">
          {actionError}
        </p>
      )}
      <DocumentTypeSelector
        documentId={doc.id}
        status={doc.status}
        reviewReason={doc.review_reason}
        onExtractionStarted={resume}
      />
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
      {!doc.extraction && (
        <p data-testid="no-extraction" className="text-sm text-gray-600">
          No extraction available. Run Extract before validating.
        </p>
      )}
      <ValidationSection results={validated ?? (doc.validation_results as ValidationResultRecord[] | undefined) ?? []} />
      <ReviewSection review={(doc.review as ReviewInfo | null | undefined) ?? null} />
      {doc.status === 'NEEDS_REVIEW' && (
        <Link to="/review" data-testid="review-center-link" className="text-blue-700 underline">
          Open the Review Center
        </Link>
      )}
      <OcrPageViewer documentId={doc.id} pages={doc.ocr_results ?? []} selectedPage={selectedPage} />
    </div>
  )
}
