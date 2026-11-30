import { useState } from 'react'
import { extractDocument } from '../../services/api'
import type { DocumentStatus, ExtractableDocumentType, ReviewReason } from '../../services/types'

const TYPES: readonly ExtractableDocumentType[] = ['invoice', 'receipt', 'contract']
const ELIGIBLE_REASONS: readonly ReviewReason[] = ['low_confidence', 'unclassified', 'empty_text']

export interface DocumentTypeSelectorProps {
  documentId: string
  status: DocumentStatus
  reviewReason: ReviewReason | null
  /** Called after the 202 so the caller can resume polling (usePolling.resume). */
  onExtractionStarted?: () => void
}

export function DocumentTypeSelector({ documentId, status, reviewReason, onExtractionStarted }: DocumentTypeSelectorProps) {
  const [type, setType] = useState<ExtractableDocumentType>('invoice')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (status !== 'NEEDS_REVIEW' || !reviewReason || !ELIGIBLE_REASONS.includes(reviewReason)) return null

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      await extractDocument(documentId, { documentType: type })
      onExtractionStarted?.()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section data-testid="document-type-selector" className="space-y-2">
      <label className="flex items-center gap-2">
        <span>Document type</span>
        <select
          aria-label="Document type"
          value={type}
          disabled={busy}
          onChange={(e) => setType(e.target.value as ExtractableDocumentType)}
          className="rounded border px-2 py-1"
        >
          {TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={busy}
          onClick={() => void submit()}
          className="rounded border px-3 py-1 hover:bg-gray-100"
        >
          Extract as this type
        </button>
      </label>
      {error && (
        <p role="alert" data-testid="type-selector-error" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-red-800">
          {error}
        </p>
      )}
    </section>
  )
}
