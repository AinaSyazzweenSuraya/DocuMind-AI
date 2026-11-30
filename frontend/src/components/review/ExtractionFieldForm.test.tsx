import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ReviewAcknowledgement } from '../../services/types'
import ExtractionFieldForm from './ExtractionFieldForm'
import ValidationIssueList from './ValidationIssueList'

afterEach(cleanup)

describe('ExtractionFieldForm', () => {
  it('edits fields, keeps unknown keys and shows field errors incl. line items', () => {
    const onChange = vi.fn()
    render(
      <ExtractionFieldForm
        documentType="invoice"
        extraction={{ field_confidence: { vendor_name: 0.42 } }}
        value={{ vendor_name: 'Acme', extra_key: 7, line_items: [{ description: 'x', amount: '1' }] }}
        onChange={onChange}
        errors={{ invoice_number: 'required', 'line_items.0.amount': 'not a number' }}
      />,
    )
    expect(screen.getByText('required')).toBeTruthy()
    expect(screen.getByText('not a number')).toBeTruthy()
    expect(screen.getByTestId('confidence-vendor_name').textContent).toContain('42%')
    fireEvent.change(screen.getByLabelText(/vendor_name/), { target: { value: 'Beta' } })
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ vendor_name: 'Beta', extra_key: 7 }),
    )
  })

  it('shows the override select only for unclassified documents', () => {
    const { rerender } = render(
      <ExtractionFieldForm documentType="unclassified" value={{}} onChange={() => {}} />,
    )
    expect(screen.getByLabelText('Document type')).toBeTruthy()
    rerender(<ExtractionFieldForm documentType="contract" value={{}} onChange={() => {}} />)
    expect(screen.queryByLabelText('Document type')).toBeNull()
    expect(screen.getByLabelText(/parties/)).toBeTruthy()
  })
})

describe('ValidationIssueList', () => {
  const results = [
    { validation_rule: 'duplicate', result: 'fail' as const, details: 'dup of x' },
    { validation_rule: 'total_mismatch', result: 'fail' as const, details: 'bad total' },
  ]
  function Harness({ errors }: { errors?: Record<string, string> }) {
    const [acks, setAcks] = useState<ReviewAcknowledgement[]>([])
    return (
      <ValidationIssueList
        results={results}
        acknowledgements={acks}
        onAcknowledgementsChange={setAcks}
        errors={errors}
      />
    )
  }

  it('offers acknowledgement only for non-data failures and shows its error', () => {
    render(<Harness errors={{ 'acknowledgements.duplicate': 'reason required' }} />)
    expect(screen.getAllByRole('checkbox')).toHaveLength(1)
    fireEvent.click(screen.getByLabelText(/Acknowledge duplicate/))
    fireEvent.change(screen.getByLabelText(/Reason for duplicate/), { target: { value: 'ok' } })
    expect((screen.getByLabelText(/Reason for duplicate/) as HTMLInputElement).value).toBe('ok')
    expect(screen.getByText('reason required')).toBeTruthy()
  })
})