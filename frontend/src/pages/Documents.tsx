import { AlertTriangle, Info } from 'lucide-react'
import { useEffect, useState } from 'react'
import { DocumentTable } from '../components/documents/DocumentTable'
import { SearchPanel } from '../components/documents/SearchPanel'
import { UploadDropzone } from '../components/documents/UploadDropzone'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { getPollIntervalMs } from '../config'
import { useAsync } from '../hooks/useAsync'
import { deleteDocument, listDocuments, uploadDocument } from '../services/api'
import { ApiError } from '../services/types'
import type { DocumentRecord } from '../services/types'

/** Clear message for each upload rejection; the server text carries the limits and counts. */
export function describeUploadError(err: unknown): string {
  if (!(err instanceof ApiError)) return err instanceof Error ? err.message : 'Upload failed.'
  const server = err.message
  switch (err.code) {
    case 'UNSUPPORTED_FILE_TYPE':
      return `Unsupported file type. Upload a PDF, JPG, JPEG or PNG file. ${server}`
    case 'EMPTY_FILE':
      return `The file is empty. ${server}`
    case 'FILE_TOO_LARGE':
      return `The file is too large. ${server}`
    case 'PDF_TOO_MANY_PAGES':
      return `The PDF has too many pages. ${server}`
    case 'PDF_ENCRYPTED':
      return `The PDF is password-protected. Remove the password and upload it again. ${server}`
    case 'PDF_CORRUPT':
      return `The PDF is corrupt or unreadable. ${server}`
    case 'INSUFFICIENT_RESOURCES':
      return `The system does not have enough resources to accept this file. ${server}`
    case 'QUEUE_FULL':
      return `The processing queue is full (MAX_QUEUED_JOBS reached). Please retry later.`
    default:
      if (err.status === 413) return `The file is too large. ${server}`
      if (err.status === 429) return `The processing queue is full (MAX_QUEUED_JOBS reached). Please retry later.`
      return server
  }
}

export function describeDeleteError(err: unknown): string {
  if (err instanceof ApiError && err.status === 409) {
    return 'This document is being processed and cannot be deleted yet. Try again when processing finishes.'
  }
  return err instanceof Error ? err.message : 'Delete failed.'
}

const isActive = (d: DocumentRecord) => d.status === 'PENDING' || d.status === 'PROCESSING'

export default function Documents() {
  const { data, isLoading, error, refetch } = useAsync(listDocuments)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [hint, setHint] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = useState<DocumentRecord | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const hasActive = !!data && data.some(isActive)

  useEffect(() => {
    if (!hasActive) return undefined
    const timer = setTimeout(() => void refetch(), getPollIntervalMs())
    return () => clearTimeout(timer)
    // data identity changes after every completed fetch, which re-arms the timer
  }, [hasActive, data, error, refetch])

  const onFile = async (file: File) => {
    setUploading(true)
    setUploadError(null)
    setNotice(null)
    try {
      const result = await uploadDocument(file)
      setNotice(
        result.duplicate
          ? `"${result.original_filename}" was already uploaded. No new processing was started.`
          : `"${result.original_filename}" uploaded. Processing will start shortly.`,
      )
      await refetch()
    } catch (e) {
      setUploadError(describeUploadError(e))
    } finally {
      setUploading(false)
    }
  }

  const confirmDelete = async () => {
    if (!pendingDelete) return
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteDocument(pendingDelete.id)
      setPendingDelete(null)
      await refetch()
    } catch (e) {
      setDeleteError(describeDeleteError(e))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Documents</h1>
        <p className="text-gray-600">Upload documents and track their processing.</p>
      </header>

      <UploadDropzone onFile={(f) => void onFile(f)} uploading={uploading} disabled={uploading} onHint={setHint} />

      {hint && (
        <p data-testid="extension-hint" className="flex items-center gap-2 text-sm text-amber-700">
          <Info aria-hidden="true" className="h-4 w-4" />
          {hint}
        </p>
      )}
      {notice && (
        <p
          data-testid="upload-notice"
          role="status"
          className="flex items-center gap-2 rounded border border-blue-200 bg-blue-50 px-4 py-2 text-blue-800"
        >
          <Info aria-hidden="true" className="h-4 w-4 shrink-0" />
          {notice}
        </p>
      )}
      {uploadError && (
        <p
          data-testid="upload-error"
          role="alert"
          className="flex items-center gap-2 rounded border border-red-300 bg-red-50 px-4 py-2 text-red-800"
        >
          <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
          {uploadError}
        </p>
      )}

      <SearchPanel />

      {error && <ErrorBanner error={error} onRetry={() => void refetch()} />}
      {isLoading && !data && <LoadingSpinner label="Loading documents" />}
      {data && data.length === 0 && !error && (
        <p data-testid="empty-state" className="rounded border border-dashed border-gray-300 p-4 text-gray-600">
          No documents yet. Upload one to get started.
        </p>
      )}
      {data && data.length > 0 && <DocumentTable documents={data} onDelete={(d) => {
        setDeleteError(null)
        setPendingDelete(d)
      }} />}

      {pendingDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-title"
            className="w-full max-w-md space-y-4 rounded-lg bg-white p-6 shadow-xl"
          >
            <h2 id="delete-title" className="text-lg font-semibold">
              Delete document?
            </h2>
            <p className="text-sm text-gray-600">
              "{pendingDelete.original_filename}" and its extracted data will be permanently deleted.
            </p>
            {deleteError && (
              <p
                data-testid="delete-error"
                role="alert"
                className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
              >
                {deleteError}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingDelete(null)}
                className="rounded border border-gray-300 px-4 py-2 text-sm hover:bg-gray-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={() => void confirmDelete()}
                className="rounded bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:bg-red-300"
              >
                Confirm delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
