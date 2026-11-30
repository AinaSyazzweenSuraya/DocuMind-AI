export type ServiceState = 'available' | 'unavailable'

export interface HealthStatus {
  status: 'healthy' | 'degraded'
  services: {
    backend: ServiceState
    database: ServiceState
    ollama: ServiceState
    vector_store: ServiceState
  }
}

export type DocumentStatus = 'PENDING' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | 'NEEDS_REVIEW' | 'APPROVED'
export type DocumentType = 'invoice' | 'receipt' | 'contract' | 'unclassified'
export type FailedStage =
  | 'preprocessing'
  | 'ocr'
  | 'indexing'
  | 'classification'
  | 'extraction'
  | 'validation'
export type ReviewReason =
  | 'low_confidence'
  | 'unclassified'
  | 'empty_text'
  | 'extraction_invalid'
  | 'validation_failed'
export type IndexStatus = 'not_indexed' | 'indexed' | 'failed'

export interface DocumentRecord {
  id: string
  original_filename: string
  mime_type: string
  file_size: number
  page_count?: number | null
  status: DocumentStatus
  document_type: DocumentType | null
  classification_confidence: number | null
  failed_stage: FailedStage | null
  last_error: string | null
  review_reason: ReviewReason | null
  escalated: boolean
  index_status: IndexStatus
  uploaded_at: string
  updated_at: string
}

export interface UploadResult extends DocumentRecord {
  duplicate: boolean
}

export interface OcrPageRecord {
  page_number: number
  status?: 'completed' | 'failed'
  text?: string | null
  confidence?: number | null
  error?: string | null
  bounding_boxes?: unknown
  [key: string]: unknown
}

export type JobState = 'queued' | 'running' | 'succeeded' | 'failed'

export interface JobStatus {
  id?: string
  job_id?: string
  document_id?: string
  status: string
  current_stage?: string | null
  stage_progress?: unknown
  error?: string | null
  [key: string]: unknown
}

export interface JobAccepted {
  job_id: string
  status: DocumentStatus
  job_status: 'queued'
}

/** Types a reviewer may assert when extracting (excludes 'unclassified'). */
export type ExtractableDocumentType = 'invoice' | 'receipt' | 'contract'

export type ExtractionStatus = 'succeeded' | 'invalid' | 'failed'

export interface ExtractionRecord {
  id: string
  document_type: DocumentType | string
  extracted_json: Record<string, unknown> | null
  raw_output: string | null
  extraction_model: string | null
  extraction_status: ExtractionStatus
  error_details: string | null
  field_confidence: Record<string, number> | null
  created_at: string
}

/** Document record plus sub-records; fields beyond the record are loosely typed until later tasks. */
export interface DocumentDetail extends DocumentRecord {
  jobs?: JobStatus[]
  ocr_results?: OcrPageRecord[]
  extraction?: ExtractionRecord | null
  [key: string]: unknown
}

export interface DashboardStats {
  by_status: Record<DocumentStatus, number>
  by_type: Record<string, number>
  awaiting_review: number
  total?: number
}

/** Error raised by every failed call in services/api.ts. status 0 means no HTTP response. */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly fields?: Record<string, string>

  constructor(code: string, message: string, status: number, fields?: Record<string, string>) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.fields = fields
  }
}

export interface ValidationResultRecord {
  validation_rule: string
  result: 'pass' | 'fail'
  details: string
}

export interface ReviewAcknowledgement {
  rule: string
  reason: string
}

/** Body of POST /api/documents/{id}/review. document_type is the override (unclassified documents only). */
export interface ReviewSubmission {
  reviewer_status: 'approved' | 'corrected'
  corrected_json?: Record<string, unknown> | null
  document_type?: ExtractableDocumentType | null
  acknowledgements?: ReviewAcknowledgement[]
}

/** Review record plus the validation results that still fail after the review. */
export interface ReviewResponse {
  id?: string
  reviewer_status?: string
  corrected_json?: Record<string, unknown> | null
  document_type_override?: string | null
  acknowledgements?: ReviewAcknowledgement[] | null
  reviewed_at?: string
  status?: DocumentStatus
  remaining_failures?: ValidationResultRecord[]
  [key: string]: unknown
}

export const REVIEW_QUEUE_PAGE_SIZE = 50

export type SearchMode = 'keyword' | 'semantic' | 'hybrid'

/** Body of POST /api/chat. `question` is 1-2000 characters. */
export interface ChatRequest {
  question: string
  conversation_id?: string
}

export interface Citation {
  document_id: string
  original_filename: string
  page_number: number
}

export interface ChatResponse {
  answer: string
  citations: Citation[]
  conversation_id?: string
}

/** One stored message of GET /api/chat/history. */
export interface ChatHistoryMessage {
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  created_at?: string
}

export interface ChatConversation {
  conversation_id: string
  created_at?: string
  messages: ChatHistoryMessage[]
}

/** Body of POST /api/search. */
export interface SearchRequest {
  query: string
  mode: SearchMode
}

export interface SearchResult {
  document_id: string
  original_filename?: string
  page_number: number
  chunk_index: number
  chunk_text: string
  score: number
}

/** One row of GET /api/documents/{id}/chunks. */
export interface ChunkRecord {
  id?: number
  document_id?: string
  page_number: number
  chunk_index: number
  chunk_text: string
  [key: string]: unknown
}
