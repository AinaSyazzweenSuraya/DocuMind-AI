import { FileText, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { DocumentRecord } from '../../services/types'
import { EscalatedBadge, ReviewReasonText } from './EscalatedBadge'
import { StatusBadge } from './StatusBadge'

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatDate(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString()
}

export interface DocumentTableProps {
  documents: DocumentRecord[]
  onDelete: (doc: DocumentRecord) => void
}

export function DocumentTable({ documents, onDelete }: DocumentTableProps) {
  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-gray-200 text-sm">
        <thead className="bg-gray-50 text-left text-xs font-semibold uppercase tracking-wide text-gray-500">
          <tr>
            <th scope="col" className="px-4 py-3">Name</th>
            <th scope="col" className="px-4 py-3">Type</th>
            <th scope="col" className="px-4 py-3">Status</th>
            <th scope="col" className="px-4 py-3">Size</th>
            <th scope="col" className="px-4 py-3">Uploaded</th>
            <th scope="col" className="px-4 py-3 text-right">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {documents.map((doc) => (
            <tr key={doc.id} data-testid={`row-${doc.id}`} className="hover:bg-gray-50">
              <td className="px-4 py-3">
                <Link
                  to={`/documents/${encodeURIComponent(doc.id)}`}
                  className="flex items-center gap-2 font-medium text-blue-700 hover:underline"
                >
                  <FileText aria-hidden="true" className="h-4 w-4 shrink-0 text-gray-400" />
                  {doc.original_filename}
                </Link>
              </td>
              <td className="px-4 py-3 text-gray-600">{doc.document_type ?? '—'}</td>
              <td className="px-4 py-3">
                <StatusBadge status={doc.status} />
                <EscalatedBadge escalated={doc.escalated} />
                {doc.review_reason && (
                  <div className="mt-1">
                    <ReviewReasonText reason={doc.review_reason} />
                  </div>
                )}
              </td>
              <td className="px-4 py-3 text-gray-600">{formatSize(doc.file_size)}</td>
              <td className="px-4 py-3 text-gray-600">{formatDate(doc.uploaded_at)}</td>
              <td className="px-4 py-3 text-right">
                <button
                  type="button"
                  aria-label={`Delete ${doc.original_filename}`}
                  onClick={() => onDelete(doc)}
                  className="rounded p-1.5 text-gray-500 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 aria-hidden="true" className="h-4 w-4" />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
