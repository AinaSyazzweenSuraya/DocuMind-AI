import { Link } from 'react-router-dom'
import { FileText } from 'lucide-react'
import type { Citation } from '../../services/types'

export function CitationList({ citations }: { citations: Citation[] }) {
  return (
    <ul data-testid="citations" className="space-y-1 text-sm">
      {citations.map((c) => (
        <li key={`${c.document_id}-${c.page_number}`}>
          <Link
            to={`/documents/${encodeURIComponent(c.document_id)}?page=${c.page_number}`}
            className="inline-flex items-center gap-1 text-blue-700 underline"
          >
            <FileText aria-hidden="true" className="h-4 w-4" />
            {c.original_filename}, page {c.page_number}
          </Link>
        </li>
      ))}
    </ul>
  )
}
