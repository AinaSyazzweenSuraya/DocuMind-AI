import { Loader2, UploadCloud } from 'lucide-react'
import { useRef, useState } from 'react'
import type { DragEvent } from 'react'

export const ACCEPTED_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png']

export function hasAcceptedExtension(name: string): boolean {
  const lower = name.toLowerCase()
  return ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext))
}

export interface UploadDropzoneProps {
  onFile: (file: File) => void
  disabled?: boolean
  uploading?: boolean
  /** Shown when the picked file has an extension the client does not expect (the server still validates). */
  onHint?: (message: string | null) => void
}

export function UploadDropzone({ onFile, disabled = false, uploading = false, onHint }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)

  const handle = (file: File | undefined) => {
    if (!file) return
    onHint?.(
      hasAcceptedExtension(file.name)
        ? null
        : 'This file does not look like a PDF, JPG, JPEG or PNG. The server will check it and may reject it.',
    )
    onFile(file)
  }

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setDragging(false)
    if (disabled) return
    handle(e.dataTransfer?.files?.[0])
  }

  return (
    <div
      data-testid="dropzone"
      onDragOver={(e) => {
        e.preventDefault()
        if (!disabled) setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={`flex flex-col items-center gap-2 rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors ${
        dragging ? 'border-blue-500 bg-blue-50' : 'border-gray-300 bg-white'
      } ${disabled ? 'opacity-60' : ''}`}
    >
      {uploading ? (
        <Loader2 aria-hidden="true" className="h-8 w-8 animate-spin text-blue-600" />
      ) : (
        <UploadCloud aria-hidden="true" className="h-8 w-8 text-gray-400" />
      )}
      <p className="text-sm text-gray-700">{uploading ? 'Uploading…' : 'Drag a document here, or'}</p>
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className="rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-blue-300"
      >
        Choose file
      </button>
      <p className="text-xs text-gray-500">Accepted: PDF, JPG, JPEG, PNG</p>
      <input
        ref={inputRef}
        data-testid="file-input"
        type="file"
        accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
        aria-label="Upload document"
        className="hidden"
        disabled={disabled}
        onChange={(e) => {
          handle(e.target.files?.[0])
          e.target.value = ''
        }}
      />
    </div>
  )
}
