import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DocumentDetails from './DocumentDetails'
import { extractDocument, fetchPageImage, getDocument, listDocumentJobs, retryDocument, triggerOcr, validateDocument } from '../services/api'
import { ApiError, type DocumentDetail } from '../services/types'

vi.mock('../services/api', () => ({
  getDocument: vi.fn(),
  listDocumentJobs: vi.fn(),
  retryDocument: vi.fn(),
  triggerOcr: vi.fn(),
  extractDocument: vi.fn(),
  fetchPageImage: vi.fn(),
  validateDocument: vi.fn(),
}))

const base: DocumentDetail = {
  id: 'd1',
  original_filename: 'a.pdf',
  mime_type: 'application/pdf',
  file_size: 1,
  status: 'COMPLETED',
  document_type: null,
  classification_confidence: null,
  failed_stage: null,
  last_error: null,
  review_reason: null,
  escalated: false,
  index_status: 'not_indexed',
  uploaded_at: 't',
  updated_at: 't',
  ocr_results: [],
}

function doc(over: Partial<DocumentDetail>): DocumentDetail {
  return { ...base, ...over }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/documents/d1']}>
      <Routes>
        <Route path="/documents/:id" element={<DocumentDetails />} />
      </Routes>
    </MemoryRouter>,
  )
}

let revoke: ReturnType<typeof vi.fn>

beforeEach(() => {
  revoke = vi.fn()
  URL.revokeObjectURL = revoke as unknown as typeof URL.revokeObjectURL
  vi.mocked(listDocumentJobs).mockResolvedValue([{ id: 'j1', status: 'succeeded' }])
  vi.mocked(fetchPageImage).mockResolvedValue('blob:img1')
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

describe('DocumentDetails', () => {
  it('shows pages in ascending order, failed indicator, and image via fetchPageImage', async () => {
    vi.mocked(getDocument).mockResolvedValue(
      doc({
        ocr_results: [
          { page_number: 3, status: 'completed', text: 'third' },
          { page_number: 1, status: 'completed', text: 'first' },
          { page_number: 2, status: 'failed', text: null, error: 'engine crashed' },
        ],
      }),
    )
    renderPage()
    await screen.findByTestId('ocr-page-1')
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['Page 1', 'Page 2', 'Page 3'])
    expect(screen.getByTestId('ocr-failed-2')).toHaveTextContent('engine crashed')
    await waitFor(() => expect(fetchPageImage).toHaveBeenCalledWith('d1', 1, { variant: 'display' }))
    const img = await screen.findByAltText('Page 1 (display image)')
    expect(img).toHaveAttribute('src', 'blob:img1')
  })

  it('toggles to the OCR variant and revokes object URLs on unmount', async () => {
    vi.mocked(getDocument).mockResolvedValue(
      doc({ ocr_results: [{ page_number: 1, status: 'completed', text: 'x' }] }),
    )
    vi.mocked(fetchPageImage).mockResolvedValueOnce('blob:a').mockResolvedValueOnce('blob:b')
    const { unmount } = renderPage()
    await screen.findByAltText('Page 1 (display image)')
    fireEvent.click(screen.getByRole('button', { name: 'Show OCR image' }))
    await screen.findByAltText('Page 1 (ocr image)')
    expect(fetchPageImage).toHaveBeenLastCalledWith('d1', 1, { variant: 'ocr' })
    expect(revoke).toHaveBeenCalledWith('blob:a')
    unmount()
    expect(revoke).toHaveBeenCalledWith('blob:b')
  })

  it('shows failed_stage and last_error for FAILED, with a Retry control', async () => {
    vi.mocked(getDocument).mockResolvedValue(
      doc({ status: 'FAILED', failed_stage: 'ocr', last_error: 'boom' }),
    )
    renderPage()
    const info = await screen.findByTestId('failure-info')
    expect(info).toHaveTextContent('ocr')
    expect(info).toHaveTextContent('boom')
    expect(await screen.findByTestId('job-status')).toHaveTextContent('succeeded')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('shows review_reason as information for NEEDS_REVIEW and no Retry', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({ status: 'NEEDS_REVIEW', review_reason: 'low_confidence' }))
    renderPage()
    const info = await screen.findByTestId('review-info')
    expect(info).toHaveTextContent('low_confidence')
    expect(info.className).not.toMatch(/red/)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
  })

  it('Retry calls retryDocument then resumes polling', async () => {
    vi.mocked(getDocument)
      .mockResolvedValueOnce(doc({ status: 'FAILED', failed_stage: 'ocr', last_error: 'e' }))
      .mockResolvedValue(doc({ status: 'COMPLETED' }))
    vi.mocked(retryDocument).mockResolvedValue({ job_id: 'j2', status: 'PROCESSING', job_status: 'queued' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(retryDocument).toHaveBeenCalledWith('d1'))
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull())
  })

  it('shows the 409 message from Retry', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({ status: 'FAILED', failed_stage: 'ocr', last_error: 'e' }))
    vi.mocked(retryDocument).mockRejectedValue(new ApiError('CONFLICT', 'Already processing', 409))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('action-error')).toHaveTextContent('Already processing')
  })

  it('Run OCR again calls triggerOcr, resumes polling, and shows 409 message', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({}))
    vi.mocked(triggerOcr).mockResolvedValueOnce({ job_id: 'j3', status: 'PROCESSING', job_status: 'queued' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Run OCR again' }))
    await waitFor(() => expect(triggerOcr).toHaveBeenCalledWith('d1'))
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2))
    vi.mocked(triggerOcr).mockRejectedValueOnce(new ApiError('CONFLICT', 'Busy now', 409))
    fireEvent.click(screen.getByRole('button', { name: 'Run OCR again' }))
    expect(await screen.findByTestId('action-error')).toHaveTextContent('Busy now')
  })

  it('stops polling on a terminal status', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      vi.mocked(getDocument).mockResolvedValue(doc({ status: 'COMPLETED' }))
      renderPage()
      await screen.findByTestId('document-status')
      await vi.advanceTimersByTimeAsync(6000)
      expect(getDocument).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows type, confidence and succeeded extraction as stored (partial values, no error)', async () => {
    vi.mocked(getDocument).mockResolvedValue(
      doc({
        document_type: 'invoice',
        classification_confidence: 0.92,
        extraction: {
          id: 'e1',
          document_type: 'invoice',
          extracted_json: { total: '12.5', vendor: null },
          raw_output: null,
          extraction_model: 'm',
          extraction_status: 'succeeded',
          error_details: null,
          field_confidence: { total: 0.8 },
        } as never,
      }),
    )
    renderPage()
    expect(await screen.findByTestId('document-type')).toHaveTextContent('invoice')
    expect(screen.getByTestId('classification-confidence')).toHaveTextContent('92%')
    expect(screen.getByTestId('extraction-status')).toHaveTextContent('succeeded')
    expect(screen.getByTestId('extracted-json')).toHaveTextContent('"total": "12.5"')
    expect(screen.getByTestId('extracted-json')).toHaveTextContent('"vendor": null')
    expect(screen.queryByTestId('raw-output')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows invalid extraction with collapsible raw output and failed extraction error', async () => {
    const ext = {
      id: 'e1',
      document_type: 'invoice',
      extracted_json: null,
      raw_output: 'not json',
      extraction_model: 'm',
      extraction_status: 'invalid',
      error_details: 'bad schema',
      field_confidence: null,
    }
    vi.mocked(getDocument).mockResolvedValue(doc({ extraction: ext as never }))
    renderPage()
    expect(await screen.findByTestId('extraction-status')).toHaveTextContent('invalid')
    expect(screen.getByTestId('extraction-error')).toHaveTextContent('bad schema')
    const raw = screen.getByTestId('raw-output')
    expect(raw.tagName).toBe('DETAILS')
    expect(raw).not.toHaveAttribute('open')
    expect(raw).toHaveTextContent('not json')
    cleanup()
    vi.mocked(getDocument).mockResolvedValue(
      doc({ extraction: { ...ext, extraction_status: 'failed', raw_output: null, error_details: 'LLM down' } as never }),
    )
    renderPage()
    await waitFor(() => expect(screen.getByTestId('extraction-status')).toHaveTextContent('failed'))
    expect(screen.getByTestId('extraction-error')).toHaveTextContent('LLM down')
    expect(screen.queryByTestId('raw-output')).toBeNull()
  })

  it('Extract calls extractDocument, resumes polling, disables while PROCESSING, shows 409/422 message', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({}))
    vi.mocked(extractDocument).mockResolvedValueOnce({ job_id: 'j4', status: 'PROCESSING', job_status: 'queued' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Extract' }))
    await waitFor(() => expect(extractDocument).toHaveBeenCalledWith('d1'))
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2))
    vi.mocked(extractDocument).mockRejectedValueOnce(new ApiError('CONFLICT', 'Wrong status', 409))
    fireEvent.click(screen.getByRole('button', { name: 'Extract' }))
    expect(await screen.findByTestId('action-error')).toHaveTextContent('Wrong status')
  })

  it('disables Extract while the document is PROCESSING', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({ status: 'PROCESSING' }))
    renderPage()
    expect(await screen.findByRole('button', { name: 'Extract' })).toBeDisabled()
  })

  it('shows an error banner with retry when loading fails', async () => {
    vi.mocked(getDocument).mockRejectedValueOnce(new ApiError('NETWORK_ERROR', 'Could not reach the server.', 0))
    vi.mocked(getDocument).mockResolvedValue(doc({}))
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach')
    fireEvent.click(screen.getByRole('button', { name: /retry/i }))
    await screen.findByTestId('document-status')
  })})

describe('DocumentDetails validation and review', () => {
  it('renders validation results and the latest review', async () => {
    vi.mocked(getDocument).mockResolvedValue(
      doc({
        status: 'NEEDS_REVIEW',
        validation_results: [
          { validation_rule: 'totals', result: 'fail', details: 'sum mismatch' },
          { validation_rule: 'dates', result: 'pass', details: '' },
        ],
        review: {
          reviewer_status: 'corrected',
          corrected_json: { total: 5 },
          document_type_override: 'invoice',
          acknowledgements: [{ rule: 'duplicate', reason: 'resend' }],
          reviewed_at: '2024-01-01',
        },
      }),
    )
    renderPage()
    expect(await screen.findByTestId('validation-totals')).toHaveTextContent('sum mismatch')
    expect(screen.getByTestId('validation-dates')).toHaveTextContent('pass')
    expect(screen.getByTestId('review-status')).toHaveTextContent('corrected')
    expect(screen.getByTestId('review-type-override')).toHaveTextContent('invoice')
    expect(screen.getByTestId('review-acknowledgements')).toHaveTextContent('resend')
    expect(screen.getByTestId('review-center-link')).toHaveAttribute('href', '/review')
  })

  it('shows empty states without a review and no extraction message', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({}))
    renderPage()
    expect(await screen.findByTestId('review-empty')).toBeInTheDocument()
    expect(screen.getByTestId('validation-empty')).toBeInTheDocument()
    expect(screen.getByTestId('no-extraction')).toBeInTheDocument()
    expect(screen.queryByTestId('review-center-link')).toBeNull()
  })

  it('Validate shows results, and a 409 message on conflict', async () => {
    vi.mocked(getDocument).mockResolvedValue(doc({}))
    vi.mocked(validateDocument).mockRejectedValueOnce(new ApiError('CONFLICT', 'no extraction available', 409))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Validate' }))
    expect(await screen.findByTestId('action-error')).toHaveTextContent('no extraction available')

    vi.mocked(validateDocument).mockResolvedValueOnce([{ validation_rule: 'totals', result: 'pass', details: 'ok' }])
    fireEvent.click(screen.getByRole('button', { name: 'Validate' }))
    expect(await screen.findByTestId('validation-totals')).toHaveTextContent('ok')
  })
})