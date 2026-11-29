import { useCallback, useEffect, useRef, useState } from 'react'
import type { DependencyList } from 'react'

export interface AsyncState<T> {
  data: T | undefined
  isLoading: boolean
  error: Error | null
  refetch: () => Promise<void>
}

/**
 * Runs `fn` on mount and whenever `deps` change; `refetch` runs it again.
 * - A failed call sets `error` and keeps the previous `data` (Req 12.5).
 * - `isLoading` is cleared in the same update that settles the call, which is
 *   within the 500 ms limit (Req 12.6).
 * - Results of superseded calls and calls finishing after unmount are ignored.
 */
export function useAsync<T>(fn: () => Promise<T>, deps: DependencyList = []): AsyncState<T> {
  const [data, setData] = useState<T | undefined>(undefined)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)

  const fnRef = useRef(fn)
  fnRef.current = fn
  const callId = useRef(0)
  const mounted = useRef(true)

  const run = useCallback(async () => {
    const id = ++callId.current
    setIsLoading(true)
    try {
      const result = await fnRef.current()
      if (!mounted.current || id !== callId.current) return
      setData(result)
      setError(null)
    } catch (e) {
      if (!mounted.current || id !== callId.current) return
      setError(e instanceof Error ? e : new Error(String(e)))
    } finally {
      if (mounted.current && id === callId.current) setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    void run()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, ...deps])

  return { data, isLoading, error, refetch: run }
}
