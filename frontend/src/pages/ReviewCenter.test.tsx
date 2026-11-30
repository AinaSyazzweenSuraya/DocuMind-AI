import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReviewCenter from './ReviewCenter'
import { fetchPageImage, getDocument, getReviewQueue, submitReview, validateDocument } from '../services/api'
import { ApiError, type DocumentDetail, type DocumentRecord } from '../services/types'

vi.mock('../services/api', () => ({
  getReviewQueue: vi.fn(),
  getDocument: vi.fn(),
  submitReview: vi.fn(),
  fetchPageImage: vi.fn(),
  validateDocument: vi.fn(),
  extractDocument: vi.fn(),
}))

function rec(id: string, over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id,
    original_filename: `${id}.pdf`,
    mime_type: 'application/pdf',
    file_size: 1,
    status: 'NEEDS_REVIEW',
    document_type: 'invoice',
    classification_confidence: 0.9,
    failed_stage: null,
    last_error: null,
    review_reason: 'validation_failed',
    escalated: false,
    index_status: 'not_indexed',
    uploaded_at: '2024-01-01',
    updated_at: '2024-01-01',
    ...over,
  }
}

function detail(id: string): DocumentDetail {
  return {
    ...rec(id),
    page_count: 1,
    extraction: {
      id: 'x1',
      document_type: 'invoice',
      extracted_json: { vendor_name: 'Acme', total_amount: '10' },
      raw_output: null,
      extraction_model: 'm',
      extraction_status: 'succeeded',
      error_details: null,
      field_confidence: null,
      created_at: 't',
    },
  }
}

beforeEach(() => {
  URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL
  vi.mocked(fetchPageImage).mockResolvedValue('blob:page1')
  vi.mocked(validateDocument).mockResolvedValue([
    { validation_rule: 'totals', result: 'fail', details: 'sum mismatch' },
  ])
  vi.mocked(getDocument).mockImplementation(async (id: string) => detail(id))
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

async function open(id: string) {
  const items = await screen.findAllByTestId('queue-item')
  fireEvent.click(items.find((i) => i.textContent?.includes(`${id}.pdf`))!)
  await screen.findByTestId('review-panel')
}

describe('ReviewCenter', () => {
  it('shows the reason text for each review reason in the queue, not styled as an error', async () => {
    const reasons = ['low_confidence', 'unclassified', 'empty_text', 'extraction_invalid', 'validation_failed'] as const
    vi.mocked(getReviewQueue).mockResolvedValue(
      reasons.map((r, i) => rec(`r${i}`, { review_reason: r, escalated: true })),
    )
    render(<ReviewCenter />)
    const items = await screen.findAllByTestId('queue-item')
    expect(items).toHaveLength(5)
    items.forEach((item, i) => {
      const t = within(item).getByTestId('review-reason-text')
      expect(t.getAttribute('data-reason')).toBe(reasons[i])
      expect(t.textContent).toBeTruthy()
      expect(within(item).getByTestId('escalated-badge').className).not.toMatch(/red/)
    })
  })

  it('lists the queue in the returned order with an escalated badge', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a', { escalated: true }), rec('b')])
    render(<ReviewCenter />)
    const items = await screen.findAllByTestId('queue-item')
    expect(items.map((i) => i.textContent)).toEqual([
      expect.stringContaining('a.pdf'),
      expect.stringContaining('b.pdf'),
    ])
    expect(within(items[0]).getByTestId('escalated-badge')).toBeTruthy()
    expect(within(items[1]).queryByTestId('escalated-badge')).toBeNull()
    expect(getReviewQueue).toHaveBeenCalledWith(1)
  })

  it('pages the queue: Next is enabled only for a full page', async () => {
    const full = Array.from({ length: 50 }, (_, i) => rec(`d${i}`))
    vi.mocked(getReviewQueue).mockResolvedValue(full)
    render(<ReviewCenter />)
    await screen.findAllByTestId('queue-item')
    const next = screen.getByRole('button', { name: 'Next' })
    expect((next as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(next)
    await waitFor(() => expect(getReviewQueue).toHaveBeenCalledWith(2))
  })

  it('shows the empty state', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([])
    render(<ReviewCenter />)
    expect(await screen.findByTestId('empty-queue')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows image, fields, failures and reason side by side; image comes from fetchPageImage', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a')])
    render(<ReviewCenter />)
    await open('a')
    const img = await screen.findByRole('img')
    expect(img.getAttribute('src')).toBe('blob:page1')
    expect(fetchPageImage).toHaveBeenCalledWith('a', 1)
    expect((screen.getByLabelText(/vendor_name/) as HTMLInputElement).value).toBe('Acme')
    expect(await screen.findByText(/sum mismatch/)).toBeTruthy()
    expect(screen.getByTestId('review-reason').textContent).toBe('validation_failed')
  })

  it('approves and shows remaining failures, then refreshes queue and document', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a')])
    vi.mocked(submitReview).mockResolvedValue({
      status: 'NEEDS_REVIEW',
      remaining_failures: [{ validation_rule: 'totals', result: 'fail', details: 'still bad' }],
    })
    render(<ReviewCenter />)
    await open('a')
    await screen.findByText(/sum mismatch/)
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(submitReview).toHaveBeenCalled())
    expect(vi.mocked(submitReview).mock.calls[0][1]).toMatchObject({ reviewer_status: 'approved' })
    expect(await screen.findByText(/still bad/)).toBeTruthy()
    expect(screen.getByTestId('review-result').textContent).toContain('1 validation failure')
    await waitFor(() => expect(getReviewQueue).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(2))
  })

  it('sends corrected_json when saving corrections', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a')])
    vi.mocked(submitReview).mockResolvedValue({ status: 'APPROVED', remaining_failures: [] })
    render(<ReviewCenter />)
    await open('a')
    fireEvent.change(screen.getByLabelText(/vendor_name/), { target: { value: 'Beta' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save corrections' }))
    await waitFor(() => expect(submitReview).toHaveBeenCalled())
    const body = vi.mocked(submitReview).mock.calls[0][1]
    expect(body.reviewer_status).toBe('corrected')
    expect(body.corrected_json).toMatchObject({ vendor_name: 'Beta' })
  })

  it('shows the 409 message naming the status', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a')])
    vi.mocked(submitReview).mockRejectedValue(new ApiError('CONFLICT', 'Document status is APPROVED, not NEEDS_REVIEW.', 409))
    render(<ReviewCenter />)
    await open('a')
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect((await screen.findByTestId('review-error')).textContent).toContain('APPROVED')
  })

  it('shows 422 field errors beside the field', async () => {
    vi.mocked(getReviewQueue).mockResolvedValue([rec('a')])
    vi.mocked(submitReview).mockRejectedValue(
      new ApiError('VALIDATION_ERROR', 'Invalid.', 422, { total_amount: 'must be a number' }),
    )
    render(<ReviewCenter />)
    await open('a')
    fireEvent.change(screen.getByLabelText(/total_amount/), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save corrections' }))
    expect(await screen.findByText('must be a number')).toBeTruthy()
  })
})
