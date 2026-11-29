import type { DocumentStatus } from '../../services/types'

const STYLES: Record<DocumentStatus, { label: string; className: string }> = {
  PENDING: { label: 'Pending', className: 'bg-gray-100 text-gray-700 ring-gray-300' },
  PROCESSING: { label: 'Processing', className: 'bg-blue-100 text-blue-800 ring-blue-300' },
  COMPLETED: { label: 'Completed', className: 'bg-green-100 text-green-800 ring-green-300' },
  FAILED: { label: 'Failed', className: 'bg-red-100 text-red-800 ring-red-300' },
  NEEDS_REVIEW: { label: 'Needs review', className: 'bg-amber-100 text-amber-800 ring-amber-300' },
  APPROVED: { label: 'Approved', className: 'bg-emerald-100 text-emerald-800 ring-emerald-300' },
}

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const style = STYLES[status] ?? { label: status, className: 'bg-gray-100 text-gray-700 ring-gray-300' }
  return (
    <span
      data-testid={`status-${status}`}
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${style.className}`}
    >
      {style.label}
    </span>
  )
}
