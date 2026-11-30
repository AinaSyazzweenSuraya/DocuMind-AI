import type { ReviewReason } from '../../services/types'

/** Display copy for the five review reasons. A review reason is information, never an error. */
export const REVIEW_REASON_LABELS: Record<ReviewReason, string> = {
  low_confidence: 'Low classification confidence',
  unclassified: 'Document type not recognized',
  empty_text: 'No text found in the document',
  extraction_invalid: 'Extraction result was not valid',
  validation_failed: 'Validation rules failed',
}

export function reviewReasonLabel(reason: ReviewReason | string): string {
  return REVIEW_REASON_LABELS[reason as ReviewReason] ?? reason
}

/** Neutral/informational badge; renders only when `escalated` is true. */
export function EscalatedBadge({ escalated }: { escalated: boolean }) {
  if (!escalated) return null
  return (
    <span
      data-testid="escalated-badge"
      className="ml-2 inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 text-xs font-semibold text-sky-800 ring-1 ring-inset ring-sky-300"
    >
      Escalated
    </span>
  )
}

/** Review reason shown as plain information text. */
export function ReviewReasonText({ reason }: { reason: ReviewReason | null }) {
  if (!reason) return null
  return (
    <span data-testid="review-reason-text" data-reason={reason} className="text-xs text-slate-600">
      {reviewReasonLabel(reason)}
    </span>
  )
}
