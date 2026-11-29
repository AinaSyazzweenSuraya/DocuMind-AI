import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { ApiError } from '../services/types'
import { useAsync } from './useAsync'

afterEach(cleanup)

describe('useAsync', () => {
  it('clears isLoading when the call settles', async () => {
    const { result } = renderHook(() => useAsync(() => Promise.resolve(1)))
    expect(result.current.isLoading).toBe(true)
    await waitFor(() => expect(result.current.isLoading).toBe(false))
    expect(result.current.data).toBe(1)
    expect(result.current.error).toBeNull()
  })

  it('keeps previous data when a refetch fails', async () => {
    const fn = vi.fn().mockResolvedValueOnce('first').mockRejectedValueOnce(new Error('boom'))
    const { result } = renderHook(() => useAsync(fn))
    await waitFor(() => expect(result.current.data).toBe('first'))
    await act(async () => {
      await result.current.refetch()
    })
    expect(result.current.data).toBe('first')
    expect(result.current.error?.message).toBe('boom')
    expect(result.current.isLoading).toBe(false)
  })

  it('ignores results of stale calls', async () => {
    let resolveFirst!: (v: string) => void
    const fn = vi
      .fn()
      .mockImplementationOnce(() => new Promise<string>((r) => (resolveFirst = r)))
      .mockResolvedValueOnce('second')
    const { result } = renderHook(() => useAsync(fn))
    await act(async () => {
      await result.current.refetch()
    })
    await act(async () => {
      resolveFirst('first')
    })
    expect(result.current.data).toBe('second')
  })
})

describe('ErrorBanner and LoadingSpinner', () => {
  it('shows an ApiError message and retry calls onRetry', () => {
    const onRetry = vi.fn()
    render(<ErrorBanner error={new ApiError('conflict', 'Document is PROCESSING', 409)} onRetry={onRetry} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Document is PROCESSING')
    fireEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('retry wired to refetch re-runs the call', async () => {
    const fn = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(new Error('down'))
      .mockResolvedValueOnce('ok')
    function Probe() {
      const { data, isLoading, error, refetch } = useAsync(fn)
      if (isLoading) return <LoadingSpinner />
      if (error) return <ErrorBanner error={error} onRetry={() => void refetch()} />
      return <p>{data}</p>
    }
    render(<Probe />)
    expect(screen.getByRole('status')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: /retry/i }))
    expect(await screen.findByText('ok')).toBeInTheDocument()
    expect(screen.queryByRole('status')).toBeNull()
    expect(fn).toHaveBeenCalledTimes(2)
  })
})
