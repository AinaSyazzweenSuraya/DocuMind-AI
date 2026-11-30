import axios, { AxiosError, type AxiosRequestConfig } from 'axios'
import { getApiBaseUrl, getChatTimeoutMs, getRequestTimeoutMs } from '../config'
import {
  ApiError,
  type ChatConversation,
  type ChatRequest,
  type ChatResponse,
  type DashboardStats,
  type DocumentDetail,
  type DocumentRecord,
  type ChunkRecord,
  type ExtractableDocumentType,
  type SearchRequest,
  type SearchResult,
  type HealthStatus,
  type JobAccepted,
  type JobStatus,
  type ReviewResponse,
  type ReviewSubmission,
  type UploadResult,
  type ValidationResultRecord,
} from './types'

export const API_TOKEN_KEY = 'documind.apiToken'

export interface RequestOptions {
  /** Overrides the default request timeout for this call (ms). */
  timeoutMs?: number
}

export const AUTH_REQUIRED_EVENT = 'documind:auth-required'

/** Reads the bearer token (sessionStorage only). */
export function getApiToken(): string | null {
  return readToken()
}

/** Stores the bearer token in sessionStorage only; an empty token clears it. */
export function setApiToken(token: string): void {
  const value = token.trim()
  if (!value) return clearApiToken()
  try {
    sessionStorage.setItem(API_TOKEN_KEY, value)
  } catch {
    /* storage unavailable */
  }
}

export function clearApiToken(): void {
  try {
    sessionStorage.removeItem(API_TOKEN_KEY)
  } catch {
    /* storage unavailable */
  }
}

function readToken(): string | null {
  try {
    const token = sessionStorage.getItem(API_TOKEN_KEY)
    return token ? token : null
  } catch {
    return null
  }
}

/** Axios instance; no retry is configured anywhere. */
export const http = axios.create({
  baseURL: getApiBaseUrl(),
  timeout: getRequestTimeoutMs(),
})

http.interceptors.request.use((config) => {
  const token = readToken()
  if (token) config.headers.set('Authorization', `Bearer ${token}`)
  return config
})

async function readBody(data: unknown): Promise<unknown> {
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      return JSON.parse(await data.text())
    } catch {
      return undefined
    }
  }
  return data
}

export async function toApiError(err: unknown): Promise<ApiError> {
  if (err instanceof ApiError) return err
  if (axios.isAxiosError(err)) {
    const e = err as AxiosError
    if (!e.response) {
      if (e.code === 'ECONNABORTED' || e.code === 'ETIMEDOUT') {
        return new ApiError('TIMEOUT', 'The request timed out.', 0)
      }
      return new ApiError('NETWORK_ERROR', 'Could not reach the server.', 0)
    }
    const status = e.response.status
    const body = (await readBody(e.response.data)) as
      | { error?: { code?: unknown; message?: unknown; fields?: unknown } }
      | undefined
    const env = body && typeof body === 'object' ? body.error : undefined
    if (env && typeof env === 'object' && typeof env.code === 'string') {
      const fields =
        env.fields && typeof env.fields === 'object' ? (env.fields as Record<string, string>) : undefined
      return new ApiError(
        env.code,
        typeof env.message === 'string' ? env.message : `Request failed with status ${status}.`,
        status,
        fields,
      )
    }
    return new ApiError('HTTP_ERROR', `Request failed with status ${status}.`, status)
  }
  return new ApiError('UNKNOWN_ERROR', err instanceof Error ? err.message : 'Unknown error.', 0)
}

export async function apiRequest<T>(config: AxiosRequestConfig, options: RequestOptions = {}): Promise<T> {
  try {
    const res = await http.request<T>({
      ...config,
      ...(options.timeoutMs !== undefined ? { timeout: options.timeoutMs } : {}),
    })
    return res.data
  } catch (err) {
    const apiError = await toApiError(err)
    if (apiError.code === 'AUTH_REQUIRED' || apiError.status === 401) {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT))
    }
    throw apiError
  }
}

/** Fetches a protected binary resource (with the bearer token) and returns an object URL. */
export async function fetchBlob(path: string, options: RequestOptions = {}): Promise<string> {
  const blob = await apiRequest<Blob>({ method: 'GET', url: path, responseType: 'blob' }, options)
  return URL.createObjectURL(blob)
}

export function getHealth(options: RequestOptions = {}): Promise<HealthStatus> {
  return apiRequest<HealthStatus>({ method: 'GET', url: '/api/health' }, options)
}

const docUrl = (id: string, suffix = '') => `/api/documents/${encodeURIComponent(id)}${suffix}`

export function uploadDocument(file: File, options: RequestOptions = {}): Promise<UploadResult> {
  const form = new FormData()
  form.append('file', file)
  return apiRequest<UploadResult>({ method: 'POST', url: '/api/documents/upload', data: form }, options)
}

export function listDocuments(options: RequestOptions = {}): Promise<DocumentRecord[]> {
  return apiRequest<DocumentRecord[]>({ method: 'GET', url: '/api/documents' }, options)
}

export function getDocument(
  id: string,
  opts: { includeBoxes?: boolean } = {},
  options: RequestOptions = {},
): Promise<DocumentDetail> {
  return apiRequest<DocumentDetail>(
    { method: 'GET', url: docUrl(id), ...(opts.includeBoxes ? { params: { include_boxes: true } } : {}) },
    options,
  )
}

/** A 409 (document is PROCESSING) is surfaced as an ApiError. */
export function deleteDocument(id: string, options: RequestOptions = {}): Promise<void> {
  return apiRequest<void>({ method: 'DELETE', url: docUrl(id) }, options)
}

export function triggerOcr(id: string, options: RequestOptions = {}): Promise<JobAccepted> {
  return apiRequest<JobAccepted>({ method: 'POST', url: docUrl(id, '/ocr') }, options)
}

export function retryDocument(id: string, options: RequestOptions = {}): Promise<JobAccepted> {
  return apiRequest<JobAccepted>({ method: 'POST', url: docUrl(id, '/retry') }, options)
}

/**
 * Starts extraction (202). The override is sent only when supplied and is valid only from NEEDS_REVIEW;
 * 409 (wrong status) and 422 (invalid type / not eligible) surface as ApiError.
 */
export function extractDocument(
  id: string,
  opts: { documentType?: ExtractableDocumentType } = {},
  options: RequestOptions = {},
): Promise<JobAccepted> {
  return apiRequest<JobAccepted>(
    {
      method: 'POST',
      url: docUrl(id, '/extract'),
      ...(opts.documentType ? { data: { document_type: opts.documentType } } : {}),
    },
    options,
  )
}

export function getJob(jobId: string, options: RequestOptions = {}): Promise<JobStatus> {
  return apiRequest<JobStatus>({ method: 'GET', url: `/api/jobs/${encodeURIComponent(jobId)}` }, options)
}

export function listDocumentJobs(id: string, options: RequestOptions = {}): Promise<JobStatus[]> {
  return apiRequest<JobStatus[]>({ method: 'GET', url: docUrl(id, '/jobs') }, options)
}

export function getDashboardStats(options: RequestOptions = {}): Promise<DashboardStats> {
  return apiRequest<DashboardStats>({ method: 'GET', url: '/api/dashboard/stats' }, options)
}

/** Display image by default; variant 'ocr' adds ?variant=ocr. Returns an object URL (caller revokes it). */
export function fetchPageImage(
  id: string,
  page: number,
  opts: { variant?: 'display' | 'ocr' } = {},
  options: RequestOptions = {},
): Promise<string> {
  const query = opts.variant ? `?variant=${opts.variant}` : ''
  return fetchBlob(docUrl(id, `/pages/${page}/image${query}`), options)
}

/** Runs validation synchronously. 409 ("no extraction available") surfaces as ApiError. */
export function validateDocument(id: string, options: RequestOptions = {}): Promise<ValidationResultRecord[]> {
  return apiRequest<ValidationResultRecord[]>({ method: 'POST', url: docUrl(id, '/validate') }, options)
}

/**
 * Submits a review. 409 (status is not NEEDS_REVIEW; the message names the current status) and
 * 422 (per-field errors in ApiError.fields, bad acknowledgements) surface as ApiError.
 */
export function submitReview(
  id: string,
  body: ReviewSubmission,
  options: RequestOptions = {},
): Promise<ReviewResponse> {
  return apiRequest<ReviewResponse>({ method: 'POST', url: docUrl(id, '/review'), data: body }, options)
}

/** NEEDS_REVIEW documents, oldest first, 50 per page. `page` is 1-based and sent as ?page=. */
export function getReviewQueue(page = 1, options: RequestOptions = {}): Promise<DocumentRecord[]> {
  return apiRequest<DocumentRecord[]>({ method: 'GET', url: '/api/review-queue', params: { page } }, options)
}

/** POST /api/search. 422 (VALIDATION_ERROR) and 503 (SEARCH_UNAVAILABLE) surface as ApiError. */
export function search(body: SearchRequest, options: RequestOptions = {}): Promise<SearchResult[]> {
  return apiRequest<SearchResult[]>({ method: 'POST', url: '/api/search', data: body }, options)
}

/**
 * POST /api/chat. Uses the chat timeout (VITE_CHAT_TIMEOUT_MS, default 70 s) unless overridden.
 * 422 (VALIDATION_ERROR), 502 (LLM_UNAVAILABLE) and 503 (SEARCH_UNAVAILABLE) surface as ApiError.
 */
export function chat(body: ChatRequest, options: RequestOptions = {}): Promise<ChatResponse> {
  return apiRequest<ChatResponse>(
    { method: 'POST', url: '/api/chat', data: body },
    { timeoutMs: getChatTimeoutMs(), ...options },
  )
}

/** GET /api/chat/history. */
export function getChatHistory(options: RequestOptions = {}): Promise<ChatConversation[]> {
  return apiRequest<ChatConversation[]>({ method: 'GET', url: '/api/chat/history' }, options)
}

/** GET /api/documents/{id}/chunks; 404 surfaces as ApiError. */
export function getChunks(id: string, options: RequestOptions = {}): Promise<ChunkRecord[]> {
  return apiRequest<ChunkRecord[]>({ method: 'GET', url: docUrl(id, '/chunks') }, options)
}
