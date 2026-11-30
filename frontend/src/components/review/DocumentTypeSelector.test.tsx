import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DocumentTypeSelector } from './DocumentTypeSelector'
import DocumentDetails from '../../pages/DocumentDetails'
import { extractDocument, fetchPageImage, getDocument, listDocumentJobs } from '../../services/api'
import { ApiError, type DocumentDetail, type ReviewReason } from '../../services/types'

vi.mock('../../services/api', () => ({
  getDocument: vi.fn(),
  listDocumentJobs: vi.fn(),
  retryDocument: vi.fn(),
  triggerOcr: vi.fn(),
  extractDocument: vi.fn(),
  fetchPageImage: vi.fn(),
}))

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

const ACCEPTED = { job_id: 'j', status: 'PROCESSING', job_status: 'queued' } as const

describe('DocumentTypeSelector', () => {
  it.each(['low_confidence', 'unclassified', 'empty_text'] as ReviewReason[])('is shown for %s', (reason) => {
    render(<DocumentTypeSelector documentId="d1" status="NEEDS_REVIEW" reviewReason={reason} />)
    expect(screen.getByRole('button', { name: 'Extract as this type' })).toBeEnabled()
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['invoice', 'receipt', 'contract'])
  })

  it.each(['extraction_invalid', 'validation_failed'] as ReviewReason[])('is hidden for %s', (reason) => {
    render(<DocumentTypeSelector documentId="d1" status="NEEDS_REVIEW" reviewReason={reason} />)
    expect(screen.queryByTestId('document-type-selector')).toBeNull()
  })

  it('is hidden when the status is not NEEDS_REVIEW', () => {
    render(<DocumentTypeSelector documentId="d1" status="COMPLETED" reviewReason="low_confidence" />)
    expect(screen.queryByTestId('document-type-selector')).toBeNull()
  })

  it('sends the chosen type and notifies after the 202, without error styling', async () => {
    vi.mocked(extractDocument).mockResolvedValue(ACCEPTED)
    const started = vi.fn()
    render(
      <DocumentTypeSelector documentId="d1" status="NEEDS_REVIEW" reviewReason="low_confidence" onExtractionStarted={started} />,
    )
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.change(screen.getByLabelText('Document type'), { target: { value: 'contract' } })
    fireEvent.click(screen.getByRole('button', { name: 'Extract as this type' }))
    await waitFor(() => expect(started).toHaveBeenCalledTimes(1))
    expect(extractDocument).toHaveBeenCalledWith('d1', { documentType: 'contract' })
  })

  it.each([
    [409, 'CONFLICT', 'Document is not NEEDS_REVIEW'],
    [422, 'DOCUMENT_NOT_ELIGIBLE', 'Not extractable as receipt'],
  ])('shows the backend message for %i', async (status, code, message) => {
    vi.mocked(extractDocument).mockRejectedValue(new ApiError(code, message, status))
    const started = vi.fn()
    render(<DocumentTypeSelector documentId="d1" status="NEEDS_REVIEW" reviewReason="empty_text" onExtractionStarted={started} />)
    fireEvent.click(screen.getByRole('button', { name: 'Extract as this type' }))
    expect(await screen.findByTestId('type-selector-error')).toHaveTextContent(message)
    expect(started).not.toHaveBeenCalled()
  })
})

describe('DocumentTypeSelector in DocumentDetails', () => {
  it('starts polling again after the 202', async () => {
    const review = {
      id: 'd1',
      original_filename: 'a.pdf',
      mime_type: 'application/pdf',
      file_size: 1,
      status: 'NEEDS_REVIEW',
      document_type: null,
      classification_confidence: null,
      failed_stage: null,
      last_error: null,
      review_reason: 'unclassified',
      escalated: false,
      index_status: 'not_indexed',
      uploaded_at: 't',
      updated_at: 't',
      ocr_results: [],
    } as DocumentDetail
    vi.mocked(getDocument).mockResolvedValue(review)
    vi.mocked(listDocumentJobs).mockResolvedValue([])
    vi.mocked(fetchPageImage).mockResolvedValue('blob:x')
    vi.mocked(extractDocument).mockResolvedValue(ACCEPTED)
    render(
      <MemoryRouter initialEntries={['/documents/d1']}>
        <Routes>
          <Route path="/documents/:id" element={<DocumentDetails />} />
        </Routes>
      </MemoryRouter>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Extract as this type' }))
    await waitFor(() => expect(extractDocument).toHaveBeenCalledWith('d1', { documentType: 'invoice' }))
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2))
  })
})
