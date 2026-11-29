import { useCallback, useEffect, useState } from 'react'
import { getPollIntervalMs } from '../config'
import { getDocument } from '../services/api'
import type { DocumentDetail, DocumentStatus } from '../services/types'

const ACTIVE_STATUSES: readonly DocumentStatus[] = ['PENDING', 'PROCESSING']

export function isActiveStatus(status: DocumentStatus): boolean {
  return ACTIVE_STATUSES.includes(status)
}

export interface UsePollingResult {
  /** Latest document (with its `jobs`), or null before the first successful poll. */
  document: DocumentDetail | null
  /** Error from the most recent poll, cleared by the next successful poll. */
  error: Error | null
  /** Starts polling again after Retry or an extract/OCR trigger. */
  resume: () => void
}

/**
 * Polls getDocument every getPollIntervalMs() while the status is PENDING or
 * PROCESSING; stops for any other status and on unmount. A failed poll does
 * not stop polling.
 */
export function usePolling(documentId: string | null | undefined): UsePollingResult {
  const [document, setDocument] = useState<DocumentDetail | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [runKey, setRunKey] = useState(0)

  const resume = useCallback(() => setRunKey((k) => k + 1), [])

  useEffect(() => {
    if (!documentId) return undefined
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    const poll = async () => {
      let keepGoing = true
      try {
        const doc = await getDocument(documentId)
        if (cancelled) return
        setDocument(doc)
        setError(null)
        keepGoing = isActiveStatus(doc.status)
      } catch (e) {
        if (cancelled) return
        setError(e instanceof Error ? e : new Error(String(e)))
      }
      if (keepGoing && !cancelled) timer = setTimeout(poll, getPollIntervalMs())
    }

    void poll()
    return () => {
      cancelled = true
      if (timer !== undefined) clearTimeout(timer)
    }
  }, [documentId, runKey])

  return { document, error, resume }
}
