import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getDocument } from '../services/api'
import type { DocumentDetail, DocumentStatus } from '../services/types'
import { usePolling } from './usePolling'

vi.mock('../services/api', () => ({ getDocument: vi.fn() }))

const mocked = vi.mocked(getDocument)

function doc(status: DocumentStatus): DocumentDetail {
  return { id: 'd1', status, jobs: [] } as unknown as DocumentDetail
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubEnv('VITE_POLL_INTERVAL_MS', undefined as unknown as string)
  mocked.mockReset()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllEnvs()
})

describe('usePolling', () => {
  it('uses the default 2000 ms interval', async () => {
    mocked.mockResolvedValue(doc('PROCESSING'))
    renderHook(() => usePolling('d1'))
    await advance(0)
    expect(mocked).toHaveBeenCalledTimes(1)
    await advance(1999)
    expect(mocked).toHaveBeenCalledTimes(1)
    await advance(1)
    expect(mocked).toHaveBeenCalledTimes(2)
  })

  it('uses an overridden interval', async () => {
    vi.stubEnv('VITE_POLL_INTERVAL_MS', '500')
    mocked.mockResolvedValue(doc('PROCESSING'))
    renderHook(() => usePolling('d1'))
    await advance(0)
    await advance(500)
    expect(mocked).toHaveBeenCalledTimes(2)
  })

  it.each(['PENDING', 'PROCESSING'] as const)('keeps polling for %s and exposes jobs', async (status) => {
    mocked.mockResolvedValue(doc(status))
    const { result } = renderHook(() => usePolling('d1'))
    await advance(0)
    await advance(6000)
    expect(mocked).toHaveBeenCalledTimes(4)
    expect(result.current.document?.jobs).toEqual([])
  })

  it.each(['COMPLETED', 'FAILED', 'NEEDS_REVIEW', 'APPROVED'] as const)('stops for %s', async (status) => {
    mocked.mockResolvedValue(doc(status))
    const { result } = renderHook(() => usePolling('d1'))
    await advance(0)
    await advance(10000)
    expect(mocked).toHaveBeenCalledTimes(1)
    expect(result.current.document?.status).toBe(status)
  })

  it('stops on unmount', async () => {
    mocked.mockResolvedValue(doc('PROCESSING'))
    const { unmount } = renderHook(() => usePolling('d1'))
    await advance(0)
    unmount()
    await advance(10000)
    expect(mocked).toHaveBeenCalledTimes(1)
  })

  it('continues after one failed poll', async () => {
    mocked.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(doc('PROCESSING'))
    const { result } = renderHook(() => usePolling('d1'))
    await advance(0)
    expect(result.current.error?.message).toBe('boom')
    await advance(2000)
    expect(mocked).toHaveBeenCalledTimes(2)
    expect(result.current.error).toBeNull()
    expect(result.current.document?.status).toBe('PROCESSING')
  })

  it('resume restarts polling after a terminal status', async () => {
    mocked.mockResolvedValueOnce(doc('FAILED')).mockResolvedValue(doc('PROCESSING'))
    const { result } = renderHook(() => usePolling('d1'))
    await advance(0)
    await advance(4000)
    expect(mocked).toHaveBeenCalledTimes(1)
    act(() => result.current.resume())
    await advance(0)
    await advance(2000)
    expect(mocked).toHaveBeenCalledTimes(3)
  })
})
