import { useEffect, useRef, useState } from 'react'
import { fetchPageImage } from '../services/api'
import type { OcrPageRecord } from '../services/types'

type Variant = 'display' | 'ocr'

function PageImage({ documentId, page }: { documentId: string; page: number }) {
  const [variant, setVariant] = useState<Variant>('display')
  const [url, setUrl] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let cancelled = false
    let created: string | null = null
    setUrl(null)
    setFailed(false)
    fetchPageImage(documentId, page, { variant })
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u)
          return
        }
        created = u
        setUrl(u)
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
      if (created) URL.revokeObjectURL(created)
    }
  }, [documentId, page, variant])

  return (
    <div className="space-y-2">
      <button
        type="button"
        onClick={() => setVariant(variant === 'display' ? 'ocr' : 'display')}
        className="rounded border px-2 py-1 text-sm hover:bg-gray-100"
      >
        {variant === 'display' ? 'Show OCR image' : 'Show readable image'}
      </button>
      {url ? (
        <img src={url} alt={`Page ${page} (${variant} image)`} className="max-h-96 border" />
      ) : failed ? (
        <p className="text-sm text-gray-600">Page image unavailable.</p>
      ) : (
        <p className="text-sm text-gray-600">Loading image…</p>
      )}
    </div>
  )
}

function PageSection({ selected, ...props }: { selected: boolean } & React.ComponentProps<'section'>) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView?.({ block: 'start' })
  }, [selected])
  return <section ref={ref} {...props} />
}

export function OcrPageViewer({
  documentId,
  pages,
  selectedPage,
}: {
  documentId: string
  pages: OcrPageRecord[]
  selectedPage?: number | null
}) {
  const sorted = [...pages].sort((a, b) => a.page_number - b.page_number)
  if (sorted.length === 0) return <p className="text-gray-600">No OCR results yet.</p>
  return (
    <div className="space-y-4">
      {sorted.map((p) => {
        const isFailed = p.status === 'failed'
        const selected = selectedPage === p.page_number
        return (
          <PageSection
            key={p.page_number}
            selected={selected}
            data-testid={`ocr-page-${p.page_number}`}
            data-selected={selected ? 'true' : undefined}
            aria-current={selected ? 'page' : undefined}
            className={`space-y-2 rounded border p-3 ${selected ? 'border-blue-600 bg-blue-50 ring-2 ring-blue-400' : ''}`}
          >
            <h3 className="font-semibold">Page {p.page_number}</h3>
            {isFailed ? (
              <p data-testid={`ocr-failed-${p.page_number}`} className="text-red-700">
                OCR failed{p.error ? `: ${p.error}` : ''}
              </p>
            ) : (
              <pre className="whitespace-pre-wrap text-sm">{p.text ?? ''}</pre>
            )}
            <PageImage documentId={documentId} page={p.page_number} />
          </PageSection>
        )
      })}
    </div>
  )
}
