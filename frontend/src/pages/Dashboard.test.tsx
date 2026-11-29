import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Dashboard from './Dashboard'
import { getHealth } from '../services/api'
import { ApiError } from '../services/types'

vi.mock('../services/api', () => ({ getHealth: vi.fn() }))

const mocked = vi.mocked(getHealth)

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
    expect(screen.getByRole('status')).toBeInTheDocument()
    expect(await screen.findByTestId('overall-status')).toHaveTextContent('Healthy')
    expect(screen.getAllByText('Available')).toHaveLength(4)
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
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
})
