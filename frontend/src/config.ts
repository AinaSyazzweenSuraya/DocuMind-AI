export const DEFAULT_POLL_INTERVAL_MS = 2000
export const DEFAULT_REQUEST_TIMEOUT_MS = 30000
/** CHAT_TIMEOUT_S (60) + 10 s */
export const DEFAULT_CHAT_TIMEOUT_MS = 70000

function positiveInt(name: string, raw: unknown, fallback: number): number {
  if (raw === undefined) return fallback
  const text = String(raw).trim()
  const value = Number(text)
  if (text === '' || !Number.isFinite(value) || value <= 0) {
    console.warn(`${name} has an invalid value "${String(raw)}"; using default ${fallback}`)
    return fallback
  }
  return value
}

export function getPollIntervalMs(): number {
  return positiveInt('VITE_POLL_INTERVAL_MS', import.meta.env.VITE_POLL_INTERVAL_MS, DEFAULT_POLL_INTERVAL_MS)
}

export function getRequestTimeoutMs(): number {
  return positiveInt('VITE_REQUEST_TIMEOUT_MS', import.meta.env.VITE_REQUEST_TIMEOUT_MS, DEFAULT_REQUEST_TIMEOUT_MS)
}

export function getChatTimeoutMs(): number {
  return positiveInt('VITE_CHAT_TIMEOUT_MS', import.meta.env.VITE_CHAT_TIMEOUT_MS, DEFAULT_CHAT_TIMEOUT_MS)
}

export function getApiBaseUrl(): string {
  const raw = import.meta.env.VITE_API_BASE_URL
  return typeof raw === 'string' ? raw : ''
}
