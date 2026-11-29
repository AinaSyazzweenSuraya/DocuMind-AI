import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Documents from './Documents'
import { deleteDocument, listDocuments, uploadDocument } from '../services/api'
import { ApiError } from '../services/types'
import type { DocumentRecord, DocumentStatus } from '../services/types'

vi.mock('../services/api', () => ({
  listDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
}))

const mList = vi.mocked(listDocuments)
const mUpload = vi.mocked(uploadDocument)
const mDelete = vi.mocked(deleteDocument)

function doc(id: string, status: DocumentStatus = 'COMPLETED'): DocumentRecord {
  return {
    id,
    original_filename: `${id}.pdf`,
    mime_type: 'application/pdf',
    file_size: 2048,
    status,
    document_type: null,
    classification_confidence: null,
    failed_stage: null,
    last_error: null,
    review_reason: null,
    escalated: false,
    index_status: 'not_indexed',
    uploaded_at: '2024-01-01T00:00:00Z',
    updated_at: '2024-01-01T00:00:00Z',
  }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/documents']}>
      <Routes>
        <Route path="/documents" element={<Documents />} />
        <Route path="/documents/:id" element={<h1>Details page</h1>} />
      </Routes>
    </MemoryRouter>,
  )
}

function pick(name: string) {
  const file = new File(['x'], name, { type: 'application/pdf' })
  fireEvent.change(screen.getByTestId('file-input'), { target: { files: [file] } })
}

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
  vi.useRealTimers()
})

describe('Documents page', () => {
  it('uploads a file and refreshes the list', async () => {
    mList.mockResolvedValueOnce([]).mockResolvedValueOnce([doc('a')])
    mUpload.mockResolvedValue({ ...doc('a'), duplicate: false })
    renderPage()
    await screen.findByTestId('empty-state')
    pick('a.pdf')
    expect(await screen.findByTestId('upload-notice')).toHaveTextContent('uploaded')
    expect(await screen.findByTestId('row-a')).toBeInTheDocument()
    expect(mUpload).toHaveBeenCalledTimes(1)
  })

  it('shows a duplicate notice', async () => {
    mList.mockResolvedValue([doc('a')])
    mUpload.mockResolvedValue({ ...doc('a'), duplicate: true })
    renderPage()
    await screen.findByTestId('row-a')
    pick('a.pdf')
    expect(await screen.findByTestId('upload-notice')).toHaveTextContent('already uploaded')
  })

  it('hints about an unexpected extension but still sends the file', async () => {
    mList.mockResolvedValue([])
    mUpload.mockRejectedValue(new ApiError('UNSUPPORTED_FILE_TYPE', 'Only PDF, JPG, JPEG, PNG.', 400))
    renderPage()
    await screen.findByTestId('empty-state')
    pick('notes.txt')
    expect(await screen.findByTestId('extension-hint')).toBeInTheDocument()
    expect(await screen.findByTestId('upload-error')).toHaveTextContent('Unsupported file type')
  })

  const cases: [string, number, string, string][] = [
    ['FILE_TOO_LARGE', 413, 'File exceeds 25 MB limit.', 'too large'],
    ['PDF_TOO_MANY_PAGES', 422, 'The PDF has 150 pages; the limit is 100.', '150 pages; the limit is 100'],
    ['PDF_ENCRYPTED', 422, 'Encrypted.', 'password-protected'],
    ['PDF_CORRUPT', 422, 'Bad xref.', 'corrupt'],
    ['INSUFFICIENT_RESOURCES', 503, 'Low disk.', 'enough resources'],
    ['QUEUE_FULL', 429, 'full', 'MAX_QUEUED_JOBS'],
  ]
  it.each(cases)('shows the message for %s', async (code, status, message, expected) => {
    mList.mockResolvedValue([])
    mUpload.mockRejectedValue(new ApiError(code, message, status))
    renderPage()
    await screen.findByTestId('empty-state')
    pick('a.pdf')
    const alert = await screen.findByTestId('upload-error')
    expect(alert).toHaveTextContent(expected)
    if (code === 'QUEUE_FULL') expect(alert).toHaveTextContent('retry later')
  })

  it('confirms before deleting', async () => {
    mList.mockResolvedValueOnce([doc('a')]).mockResolvedValueOnce([])
    mDelete.mockResolvedValue(undefined)
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Delete a.pdf' }))
    expect(mDelete).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }))
    await waitFor(() => expect(mDelete).toHaveBeenCalledWith('a'))
    expect(await screen.findByTestId('empty-state')).toBeInTheDocument()
  })

  it('cancel leaves the document alone', async () => {
    mList.mockResolvedValue([doc('a')])
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Delete a.pdf' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(mDelete).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows a clear message for a 409 on delete', async () => {
    mList.mockResolvedValue([doc('a', 'PROCESSING')])
    mDelete.mockRejectedValue(new ApiError('CONFLICT', 'conflict', 409))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Delete a.pdf' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }))
    expect(await screen.findByTestId('delete-error')).toHaveTextContent('being processed')
  })

  it('shows an error banner and retries', async () => {
    mList.mockRejectedValueOnce(new ApiError('NETWORK_ERROR', 'Could not reach the server.', 0))
    mList.mockResolvedValueOnce([doc('a')])
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server.')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('row-a')).toBeInTheDocument()
  })

  it('renders a badge for every status', async () => {
    const statuses: DocumentStatus[] = ['PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'NEEDS_REVIEW', 'APPROVED']
    mList.mockResolvedValue(statuses.map((s) => doc(s.toLowerCase(), s)))
    renderPage()
    for (const s of statuses) expect(await screen.findByTestId(`status-${s}`)).toBeInTheDocument()
  })

  it('navigates to the details page on click', async () => {
    mList.mockResolvedValue([doc('a')])
    renderPage()
    fireEvent.click(await screen.findByRole('link', { name: 'a.pdf' }))
    expect(await screen.findByText('Details page')).toBeInTheDocument()
  })

  it('polls only while a document is PENDING or PROCESSING', async () => {
    vi.useFakeTimers()
    mList.mockResolvedValueOnce([doc('a', 'PROCESSING')]).mockResolvedValue([doc('a', 'COMPLETED')])
    renderPage()
    await act(async () => {})
    expect(mList).toHaveBeenCalledTimes(1)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(mList).toHaveBeenCalledTimes(2)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000)
    })
    expect(mList).toHaveBeenCalledTimes(2)
  })
})
