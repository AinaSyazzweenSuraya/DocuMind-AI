import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DocumentRecord, ReviewReason } from '../../services/types'
import { DocumentTable } from './DocumentTable'
import { REVIEW_REASON_LABELS } from './EscalatedBadge'

const REASONS: ReviewReason[] = [
  'low_confidence',
  'unclassified',
  'empty_text',
  'extraction_invalid',
  'validation_failed',
]

afterEach(cleanup)

function rec(over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id: 'd1',
    original_filename: 'a.pdf',
    document_type: null,
    status: 'COMPLETED',
    file_size: 10,
    uploaded_at: '2024-01-01T00:00:00Z',
    review_reason: null,
    escalated: false,
    ...over,
  } as DocumentRecord
}

function renderTable(d: DocumentRecord) {
  return render(
    <MemoryRouter>
      <DocumentTable documents={[d]} onDelete={vi.fn()} />
    </MemoryRouter>,
  )
}

describe('escalated badge and review reason in the Documents list', () => {
  it('shows no badge when not escalated', () => {
    renderTable(rec())
    expect(screen.queryByTestId('escalated-badge')).toBeNull()
  })

  it('shows the badge when escalated', () => {
    renderTable(rec({ status: 'NEEDS_REVIEW', escalated: true, review_reason: 'low_confidence' }))
    expect(screen.getByTestId('escalated-badge')).toBeTruthy()
  })

  it.each(REASONS)('shows the reason text for %s without error styling', (reason) => {
    renderTable(rec({ status: 'NEEDS_REVIEW', escalated: true, review_reason: reason }))
    const text = screen.getByTestId('review-reason-text')
    expect(text.textContent).toBe(REVIEW_REASON_LABELS[reason])
    const badge = screen.getByTestId('escalated-badge')
    for (const el of [text, badge]) {
      expect(el.className).not.toMatch(/red|rose/)
      expect(el.getAttribute('role')).toBeNull()
    }
  })
})

