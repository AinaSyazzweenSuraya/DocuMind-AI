import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Dashboard from './Dashboard'
import { getDashboardStats, getHealth } from '../services/api'
import { ApiError } from '../services/types'

vi.mock('../services/api', () => ({ getHealth: vi.fn(), getDashboardStats: vi.fn() }))

const mocked = vi.mocked(getHealth)
const mockedStats = vi.mocked(getDashboardStats)
const zeroStatus = { PENDING: 0, PROCESSING: 0, COMPLETED: 0, FAILED: 0, NEEDS_REVIEW: 0, APPROVED: 0 }

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

describe('Dashboard', () => {
  it('shows healthy status with all services available', async () => {
    mocked.mockResolvedValue({
      status: 'healthy',
      services: { backend: 'available', database: 'available', ollama: 'available', vector_store: 'available' },
    })
    render(<Dashboard />)
    expect(screen.getAllByRole('status')[0]).toBeInTheDocument()
    expect(await screen.findByTestId('overall-status')).toHaveTextContent('Healthy')
    expect(screen.getAllByText('Available')).toHaveLength(4)
  })

  it('shows degraded status with unavailable services', async () => {
    mocked.mockResolvedValue({
      status: 'degraded',
      services: { backend: 'available', database: 'available', ollama: 'unavailable', vector_store: 'available' },
    })
    render(<Dashboard />)
    expect(await screen.findByTestId('overall-status')).toHaveTextContent('Degraded')
    expect(screen.getByTestId('service-Ollama')).toHaveTextContent('Unavailable')
    expect(screen.getByTestId('service-Backend')).toHaveTextContent('Available')
  })

  it('shows an error banner and retries', async () => {
    mocked.mockRejectedValueOnce(new ApiError('NETWORK', 'Cannot reach server', 0))
    mocked.mockResolvedValueOnce({
      status: 'healthy',
      services: { backend: 'available', database: 'available', ollama: 'available', vector_store: 'available' },
    })
    render(<Dashboard />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach server')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByTestId('overall-status')).toHaveTextContent('Healthy'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(mocked).toHaveBeenCalledTimes(2)
  })

  it('shows an empty-state message when there are no documents', async () => {
    mocked.mockResolvedValue({ status: 'healthy', services: { backend: 'available', database: 'available', ollama: 'available', vector_store: 'available' } })
    mockedStats.mockResolvedValue({ by_status: zeroStatus, by_type: {}, awaiting_review: 0 })
    render(<Dashboard />)
    expect(await screen.findByTestId('empty-state')).toHaveTextContent('No documents yet')
  })

  it('shows counts with 0 for empty categories', async () => {
    mocked.mockResolvedValue({ status: 'healthy', services: { backend: 'available', database: 'available', ollama: 'available', vector_store: 'available' } })
    mockedStats.mockResolvedValue({
      by_status: { ...zeroStatus, COMPLETED: 3, NEEDS_REVIEW: 2 },
      by_type: { invoice: 4 },
      awaiting_review: 2,
    })
    render(<Dashboard />)
    expect(await screen.findByTestId('count-total')).toHaveTextContent('5')
    expect(screen.getByTestId('count-status-COMPLETED')).toHaveTextContent('3')
    expect(screen.getByTestId('count-status-FAILED')).toHaveTextContent('0')
    expect(screen.getByTestId('count-awaiting_review')).toHaveTextContent('2')
    expect(screen.getByTestId('count-type-invoice')).toHaveTextContent('4')
    expect(screen.getByTestId('count-type-contract')).toHaveTextContent('0')
    expect(screen.queryByTestId('empty-state')).toBeNull()
  })
})
