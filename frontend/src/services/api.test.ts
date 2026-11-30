import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  API_TOKEN_KEY,
  chat,
  getChatHistory,
  deleteDocument,
  extractDocument,
  fetchBlob,
  fetchPageImage,
  getDashboardStats,
  getDocument,
  getHealth,
  getJob,
  getReviewQueue,
  getChunks,
  search,
  http,
  submitReview,
  validateDocument,
  listDocumentJobs,
  listDocuments,
  retryDocument,
  triggerOcr,
  uploadDocument,
} from './api'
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

describe('document, job and stats calls', () => {
  const ACCEPTED = { job_id: 'j1', status: 'PENDING', job_status: 'queued' }

  it('uses the right method and path per call', async () => {
    useAdapter(respond(200, []))
    await listDocuments()
    await getDocument('d1')
    await getDocument('d1', { includeBoxes: true })
    await deleteDocument('d1')
    await getJob('j1')
    await listDocumentJobs('d1')
    await getDashboardStats()
    const calls = seen.map((c) => [c.method, c.url])
    expect(calls).toEqual([
      ['get', '/api/documents'],
      ['get', '/api/documents/d1'],
      ['get', '/api/documents/d1'],
      ['delete', '/api/documents/d1'],
      ['get', '/api/jobs/j1'],
      ['get', '/api/documents/d1/jobs'],
      ['get', '/api/dashboard/stats'],
    ])
    expect(seen[1].params).toBeUndefined()
    expect(seen[2].params).toEqual({ include_boxes: true })
  })

  it('uploads multipart and returns the 202 body for ocr and retry', async () => {
    useAdapter(respond(201, { id: 'd1', duplicate: false }))
    await expect(uploadDocument(new File(['x'], 'a.pdf'))).resolves.toMatchObject({ id: 'd1' })
    expect(seen[0].method).toBe('post')
    expect(seen[0].url).toBe('/api/documents/upload')
    expect(seen[0].data).toBeInstanceOf(FormData)

    useAdapter(respond(202, ACCEPTED))
    await expect(triggerOcr('d1')).resolves.toEqual(ACCEPTED)
    await expect(retryDocument('d1')).resolves.toEqual(ACCEPTED)
    expect(seen.slice(1).map((c) => [c.method, c.url])).toEqual([
      ['post', '/api/documents/d1/ocr'],
      ['post', '/api/documents/d1/retry'],
    ])
  })

  it('maps 409 for retry and delete, and 429 for upload', async () => {
    useAdapter(respond(409, { error: { code: 'CONFLICT', message: 'Status is COMPLETED' } }))
    expect(await retryDocument('d1').catch((e) => e)).toMatchObject({ status: 409, message: 'Status is COMPLETED' })
    expect(await deleteDocument('d1').catch((e) => e)).toMatchObject({ status: 409 })

    useAdapter(respond(429, { error: { code: 'QUEUE_FULL', message: 'Queue full (MAX_QUEUED_JOBS=5)' } }))
    expect(await uploadDocument(new File(['x'], 'a.pdf')).catch((e) => e)).toMatchObject({
      code: 'QUEUE_FULL',
      status: 429,
    })
  })

  it('fetchPageImage sends the bearer header, adds variant only when requested, returns an object URL', async () => {
    sessionStorage.setItem(API_TOKEN_KEY, 'tok')
    useAdapter(respond(200, new Blob(['img'])))
    ;(URL as unknown as { createObjectURL: unknown }).createObjectURL = vi.fn(() => 'blob:page')
    await expect(fetchPageImage('d1', 2)).resolves.toBe('blob:page')
    await fetchPageImage('d1', 2, { variant: 'ocr' })
    expect(seen[0].url).toBe('/api/documents/d1/pages/2/image')
    expect(seen[1].url).toBe('/api/documents/d1/pages/2/image?variant=ocr')
    expect(seen[0].headers.get('Authorization')).toBe('Bearer tok')
    expect(seen[0].responseType).toBe('blob')
  })
})

describe('extractDocument', () => {
  const ACCEPTED = { job_id: 'j2', status: 'PROCESSING', job_status: 'queued' }

  it('returns the 202 body and sends no body without an override', async () => {
    useAdapter(respond(202, ACCEPTED))
    await expect(extractDocument('d1')).resolves.toEqual(ACCEPTED)
    expect(seen[0].method).toBe('post')
    expect(seen[0].url).toBe('/api/documents/d1/extract')
    expect(seen[0].data).toBeUndefined()
  })

  it('sends document_type in the request body when supplied', async () => {
    useAdapter(respond(202, ACCEPTED))
    await extractDocument('d1', { documentType: 'receipt' })
    expect(JSON.parse(seen[0].data as string)).toEqual({ document_type: 'receipt' })
  })

  it('maps 409 and 422 to ApiError', async () => {
    useAdapter(respond(409, { error: { code: 'CONFLICT', message: 'Status is COMPLETED' } }))
    expect(await extractDocument('d1', { documentType: 'invoice' }).catch((e) => e)).toMatchObject({
      code: 'CONFLICT',
      status: 409,
      message: 'Status is COMPLETED',
    })

    useAdapter(respond(422, { error: { code: 'DOCUMENT_NOT_ELIGIBLE', message: 'Not extractable' } }))
    expect(await extractDocument('d1').catch((e) => e)).toMatchObject({
      code: 'DOCUMENT_NOT_ELIGIBLE',
      status: 422,
    })
  })
})

describe('review and validation calls', () => {
  it('validateDocument posts to /validate and returns the results', async () => {
    const results = [{ validation_rule: 'duplicate', result: 'fail', details: 'dup' }]
    useAdapter(respond(200, results))
    await expect(validateDocument('d1')).resolves.toEqual(results)
    expect(seen[0].method).toBe('post')
    expect(seen[0].url).toBe('/api/documents/d1/validate')
  })

  it('validateDocument surfaces 409 "no extraction available"', async () => {
    useAdapter(respond(409, { error: { code: 'CONFLICT', message: 'no extraction available' } }))
    expect(await validateDocument('d1').catch((e) => e)).toMatchObject({
      code: 'CONFLICT',
      status: 409,
      message: 'no extraction available',
    })
  })

  it('submitReview posts the override and acknowledgements as the body', async () => {
    useAdapter(respond(200, { id: 'r1', reviewer_status: 'corrected', remaining_failures: [] }))
    const body = {
      reviewer_status: 'corrected' as const,
      corrected_json: { total: 5 },
      document_type: 'invoice' as const,
      acknowledgements: [{ rule: 'duplicate', reason: 'resubmitted' }],
    }
    await expect(submitReview('d1', body)).resolves.toMatchObject({ id: 'r1' })
    expect(seen[0].method).toBe('post')
    expect(seen[0].url).toBe('/api/documents/d1/review')
    expect(JSON.parse(seen[0].data as string)).toEqual(body)
  })

  it('submitReview maps 422 fields and the 409 current-status message', async () => {
    useAdapter(
      respond(422, { error: { code: 'VALIDATION_ERROR', message: 'Bad', fields: { total: 'must be a number' } } }),
    )
    const err = await submitReview('d1', { reviewer_status: 'corrected' }).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 422, fields: { total: 'must be a number' } })

    useAdapter(respond(409, { error: { code: 'CONFLICT', message: 'Document status is APPROVED' } }))
    expect(await submitReview('d1', { reviewer_status: 'approved' }).catch((e) => e)).toMatchObject({
      status: 409,
      message: 'Document status is APPROVED',
    })
  })

  it('getReviewQueue requests /api/review-queue with the page', async () => {
    useAdapter(respond(200, []))
    await expect(getReviewQueue(3)).resolves.toEqual([])
    expect(seen[0].method).toBe('get')
    expect(seen[0].url).toBe('/api/review-queue')
    expect(seen[0].params).toEqual({ page: 3 })
    await getReviewQueue()
    expect(seen[1].params).toEqual({ page: 1 })
  })
})

describe('search and chunks calls', () => {
  beforeEach(() => {
    seen = []
  })

  it('search posts {query, mode} to /api/search and returns results', async () => {
    const results = [{ document_id: 'd1', page_number: 1, chunk_index: 0, chunk_text: 'hi', score: 0.9 }]
    useAdapter(respond(200, results))
    await expect(search({ query: 'invoice', mode: 'hybrid' })).resolves.toEqual(results)
    expect(seen[0].method).toBe('post')
    expect(seen[0].url).toBe('/api/search')
    expect(JSON.parse(seen[0].data as string)).toEqual({ query: 'invoice', mode: 'hybrid' })
  })

  it('chat posts to /api/chat with the 70 s timeout while other calls keep 30 s', async () => {
    const reply = {
      answer: 'A',
      citations: [{ document_id: 'd1', original_filename: 'a.pdf', page_number: 2 }],
      conversation_id: 'c1',
    }
    useAdapter(respond(200, reply))
    await expect(chat({ question: 'q', conversation_id: 'c1' })).resolves.toEqual(reply)
    await getChatHistory()
    await getHealth()
    expect(seen[0].url).toBe('/api/chat')
    expect(seen[0].method).toBe('post')
    expect(JSON.parse(seen[0].data as string)).toEqual({ question: 'q', conversation_id: 'c1' })
    expect(seen[0].timeout).toBe(70000)
    expect(seen[1].url).toBe('/api/chat/history')
    expect(seen[1].timeout).toBe(30000)
    expect(seen[2].timeout).toBe(30000)
  })

  it('chat maps 422, 502 LLM_UNAVAILABLE and 503 SEARCH_UNAVAILABLE and times out as TIMEOUT', async () => {
    useAdapter(respond(422, { error: { code: 'VALIDATION_ERROR', message: 'bad', fields: { question: 'too long' } } }))
    expect(await chat({ question: '' }).catch((e) => e)).toMatchObject({ status: 422, fields: { question: 'too long' } })
    useAdapter(respond(502, { error: { code: 'LLM_UNAVAILABLE', message: 'LLM down' } }))
    expect(await chat({ question: 'x' }).catch((e) => e)).toMatchObject({ status: 502, code: 'LLM_UNAVAILABLE' })
    useAdapter(respond(503, { error: { code: 'SEARCH_UNAVAILABLE', message: 'no search' } }))
    expect(await chat({ question: 'x' }).catch((e) => e)).toMatchObject({ status: 503, code: 'SEARCH_UNAVAILABLE' })
    useAdapter(async (config) => {
      throw new AxiosError('timeout', 'ECONNABORTED', config)
    })
    expect(await chat({ question: 'x' }).catch((e) => e)).toMatchObject({ code: 'TIMEOUT' })
  })

  it('getChunks requests the document chunks path', async () => {
    useAdapter(respond(200, []))
    await expect(getChunks('d 1')).resolves.toEqual([])
    expect(seen[0].method).toBe('get')
    expect(seen[0].url).toBe('/api/documents/d%201/chunks')
  })

  it('maps 422 and 503 SEARCH_UNAVAILABLE to ApiError', async () => {
    useAdapter(
      respond(422, { error: { code: 'VALIDATION_ERROR', message: 'query empty', fields: { query: 'required' } } }),
    )
    expect(await search({ query: '', mode: 'keyword' }).catch((e) => e)).toMatchObject({
      status: 422,
      code: 'VALIDATION_ERROR',
      fields: { query: 'required' },
    })

    useAdapter(respond(503, { error: { code: 'SEARCH_UNAVAILABLE', message: 'Vector store down' } }))
    const err = await search({ query: 'x', mode: 'semantic' }).catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 503, code: 'SEARCH_UNAVAILABLE', message: 'Vector store down' })
  })
})
