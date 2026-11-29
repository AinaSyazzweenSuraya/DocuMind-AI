import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API_TOKEN_KEY, fetchBlob, getHealth, http } from './api'
import { ApiError } from './types'

type Handler = (config: InternalAxiosRequestConfig) => Promise<AxiosResponse>
let seen: InternalAxiosRequestConfig[] = []

function respond(status: number, data: unknown): Handler {
  return async (config) => {
    const res = { data, status, statusText: '', headers: {}, config } as AxiosResponse
    if (status >= 400) {
      throw new AxiosError('failed', 'ERR_BAD_REQUEST', config, null, res)
    }
    return res
  }
}

function useAdapter(handler: Handler) {
  http.defaults.adapter = async (config) => {
    seen.push(config)
    return handler(config)
  }
}

const HEALTH = {
  status: 'healthy',
  services: { backend: 'available', database: 'available', ollama: 'available', vector_store: 'available' },
}

beforeEach(() => {
  seen = []
  sessionStorage.clear()
})
afterEach(() => {
  vi.restoreAllMocks()
})

describe('api service', () => {
  it('returns data on success and calls /api/health', async () => {
    useAdapter(respond(200, HEALTH))
    await expect(getHealth()).resolves.toEqual(HEALTH)
    expect(seen[0].url).toBe('/api/health')
    expect(seen[0].method).toBe('get')
  })

  it('maps the backend error envelope to ApiError', async () => {
    useAdapter(
      respond(422, { error: { code: 'VALIDATION_ERROR', message: 'Bad input', fields: { total: 'required' } } }),
    )
    const err = await getHealth().catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({
      code: 'VALIDATION_ERROR',
      message: 'Bad input',
      status: 422,
      fields: { total: 'required' },
    })
  })

  it('maps a non-envelope HTTP error to HTTP_ERROR', async () => {
    useAdapter(respond(502, '<html>bad gateway</html>'))
    const err = await getHealth().catch((e) => e)
    expect(err).toMatchObject({ code: 'HTTP_ERROR', status: 502 })
  })

  it('maps timeouts and network errors without retrying', async () => {
    useAdapter(async (config) => {
      throw new AxiosError('timeout', 'ECONNABORTED', config)
    })
    expect(await getHealth().catch((e) => e)).toMatchObject({ code: 'TIMEOUT', status: 0 })
    expect(seen).toHaveLength(1)

    useAdapter(async (config) => {
      throw new AxiosError('Network Error', 'ERR_NETWORK', config)
    })
    expect(await getHealth().catch((e) => e)).toMatchObject({ code: 'NETWORK_ERROR', status: 0 })
  })

  it('uses the default timeout and honours a per-call override', async () => {
    useAdapter(respond(200, HEALTH))
    await getHealth()
    await getHealth({ timeoutMs: 70000 })
    expect(seen[0].timeout).toBe(30000)
    expect(seen[1].timeout).toBe(70000)
  })

  it('sends the bearer token only when one is stored', async () => {
    useAdapter(respond(200, HEALTH))
    await getHealth()
    expect(seen[0].headers.get('Authorization')).toBeFalsy()

    sessionStorage.setItem(API_TOKEN_KEY, 'secret-token')
    await getHealth()
    expect(seen[1].headers.get('Authorization')).toBe('Bearer secret-token')
  })

  it('fetchBlob returns an object URL and sends the token', async () => {
    sessionStorage.setItem(API_TOKEN_KEY, 'tok')
    const blob = new Blob(['img'])
    useAdapter(respond(200, blob))
    const create = vi.fn(() => 'blob:mock-url')
    ;(URL as unknown as { createObjectURL: unknown }).createObjectURL = create
    await expect(fetchBlob('/api/documents/1/pages/1/image')).resolves.toBe('blob:mock-url')
    expect(create).toHaveBeenCalledWith(blob)
    expect(seen[0].responseType).toBe('blob')
    expect(seen[0].headers.get('Authorization')).toBe('Bearer tok')
  })

  it('fetchBlob maps a JSON error envelope delivered as a Blob', async () => {
    const body = new Blob([JSON.stringify({ error: { code: 'NOT_FOUND', message: 'No page' } })])
    useAdapter(respond(404, body))
    expect(await fetchBlob('/x').catch((e) => e)).toMatchObject({ code: 'NOT_FOUND', status: 404 })
  })
})
