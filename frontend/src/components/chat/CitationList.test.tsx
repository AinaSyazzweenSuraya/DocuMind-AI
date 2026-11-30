import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CitationList } from './CitationList'
import DocumentDetails from '../../pages/DocumentDetails'
import { fetchPageImage, getDocument, listDocumentJobs } from '../../services/api'
import type { DocumentDetail } from '../../services/types'

vi.mock('../../services/api', () => ({
  getDocument: vi.fn(),
  listDocumentJobs: vi.fn(),
  retryDocument: vi.fn(),
  triggerOcr: vi.fn(),
  extractDocument: vi.fn(),
  fetchPageImage: vi.fn(),
  validateDocument: vi.fn(),
}))

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

const detail = {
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
  index_status: 'indexed',
  uploaded_at: 't',
  updated_at: 't',
  ocr_results: [
    { page_number: 1, status: 'completed', text: 'first' },
    { page_number: 2, status: 'completed', text: 'second' },
  ],
} as unknown as DocumentDetail

beforeEach(() => {
  URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL
  vi.mocked(getDocument).mockResolvedValue(detail)
  vi.mocked(listDocumentJobs).mockResolvedValue([])
  vi.mocked(fetchPageImage).mockResolvedValue('blob:img')
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

describe('CitationList', () => {
  it('labels citations and navigates to the cited page, which is highlighted', async () => {
    render(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route
            path="/chat"
            element={<CitationList citations={[{ document_id: 'd1', original_filename: 'a.pdf', page_number: 2 }] as never} />}
          />
          <Route path="/documents/:id" element={<DocumentDetails />} />
        </Routes>
        <Where />
      </MemoryRouter>,
    )
    const link = screen.getByText('a.pdf, page 2').closest('a')!
    expect(link.getAttribute('href')).toBe('/documents/d1?page=2')
    fireEvent.click(link)
    expect(screen.getByTestId('where').textContent).toBe('/documents/d1?page=2')
    await waitFor(() => expect(screen.getByTestId('ocr-page-2').getAttribute('data-selected')).toBe('true'))
    expect(screen.getByTestId('ocr-page-1').getAttribute('data-selected')).toBeNull()
    await waitFor(() => expect(fetchPageImage).toHaveBeenCalledWith('d1', 2, expect.anything()))
    await waitFor(() => expect(screen.getByAltText(/Page 2/)).toBeTruthy())
  })
})
