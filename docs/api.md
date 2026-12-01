# DocuMind AI API (final, Phase 8)

This file documents all 19 endpoints implemented in `backend/app/api/routes_*.py` (checked against the routes registered by the app). Interactive docs are served at `http://127.0.0.1:8000/docs`, and the schema at `/openapi.json`.

Base URL in the examples: `http://127.0.0.1:8000`. Run them in PowerShell. Use `curl.exe` (not the `curl` alias) for multipart uploads and `Invoke-RestMethod` for JSON.

## Authentication

- If `API_AUTH_TOKEN` is empty, no authentication is enforced.
- If `API_AUTH_TOKEN` is set (required when `REMOTE_MODE=true`), every endpoint except `GET /api/health` needs the header `Authorization: Bearer <token>`. The rule applies to every client address; there is no loopback exemption, and forwarded headers are ignored.
- A missing, malformed or wrong token gives `401 AUTH_REQUIRED` with the header `WWW-Authenticate: Bearer`. The three cases are indistinguishable.

```powershell
$h = @{ Authorization = "Bearer $env:DOCUMIND_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:8000/api/documents
curl.exe -H "Authorization: Bearer $env:DOCUMIND_TOKEN" http://127.0.0.1:8000/api/documents
```

## Error envelope

Every error response, including unhandled exceptions, has this shape:

```json
{ "error": { "code": "QUEUE_FULL", "message": "...", "fields": { "variant": "..." } } }
```

`fields` appears only for validation errors (field name to message). Unhandled errors return `INTERNAL_ERROR` with a fixed message and no stack trace or file path.

| Code | HTTP | Meaning |
|---|---|---|
| `VALIDATION_ERROR` | 422 | Invalid field or parameter. Also used for 405 and other 4xx without a specific code. |
| `NOT_FOUND` | 404 | Document, job, page or chat conversation not found. |
| `UNSUPPORTED_FILE_TYPE` | 400 | Not a PDF, JPEG or PNG (extension and content are both checked). |
| `EMPTY_FILE` | 400 | The upload is empty or the `file` part is missing. |
| `FILE_TOO_LARGE` | 413 | Larger than `MAX_UPLOAD_MB`. |
| `PDF_TOO_MANY_PAGES` | 422 | More than `MAX_PDF_PAGES` pages. |
| `PDF_ENCRYPTED` | 422 | Password-protected PDF. |
| `PDF_CORRUPT` | 422 | Corrupt PDF or unreadable page count. |
| `QUEUE_FULL` | 429 | `MAX_QUEUED_JOBS` jobs are already queued. |
| `INSUFFICIENT_RESOURCES` | 503 | Free disk or total RAM is below `MIN_FREE_DISK_GB` or `MIN_TOTAL_RAM_GB`. |
| `CONFLICT` | 409 | The document status does not allow the operation. The message names the current status. |
| `DOCUMENT_NOT_ELIGIBLE` | 422 | Document not eligible for the operation. `POST /extract` uses it when the effective document type is not `invoice`, `receipt` or `contract`. `POST /validate` uses it when the stored type is `unclassified` or NULL. |
| `AUTH_REQUIRED` | 401 | Bearer token missing or wrong. |
| `DELETE_PARTIAL_FAILURE` | 500 | Part of a delete failed. The document is kept; repeat the delete. |
| `UPSTREAM_UNAVAILABLE`, `LLM_UNAVAILABLE` | 502 | Upstream or model unavailable. `POST /api/chat` returns `LLM_UNAVAILABLE` when Ollama fails or exceeds `CHAT_TIMEOUT_S`. |
| `SEARCH_UNAVAILABLE` | 503 | The vector store or the embedder failed or timed out during semantic or hybrid search (`POST /api/search`). Keyword mode never returns it. |
| `INTERNAL_ERROR` | 500 | Unexpected error. |

The upload gates run in this order, before any byte is read: resources (503), then queue (429), then file validation (400, 413, 422).

## Health

`GET /api/health` (public, no token). Always returns 200 with the state of each dependency. Each probe has a timeout of `HEALTH_PROBE_TIMEOUT_S`, and the whole call is capped at 5 s.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

```json
{ "status": "degraded",
  "services": { "backend": "available", "database": "available", "ollama": "unavailable", "vector_store": "unavailable" } }
```

`status` is `healthy` only when all four services are `available`. The Ollama probe (since Phase 3) calls `GET /api/tags` on `OLLAMA_BASE_URL` and reports `available` only on HTTP 200, within `HEALTH_PROBE_TIMEOUT_S`. The vector store probe calls the shared vector store's `health()` (embedded Qdrant or the server at `QDRANT_URL`) and reports `available` when it answers within the timeout.

The example above shows Ollama and the vector store as `unavailable`; with both running, `status` is `healthy`.

## Documents

Statuses: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `NEEDS_REVIEW`, `APPROVED`. Types: `invoice`, `receipt`, `contract`, `unclassified`.

### Upload: `POST /api/documents/upload`

Multipart form with one `file` part (PDF, JPEG or PNG).

```powershell
curl.exe -F "file=@sample.pdf" http://127.0.0.1:8000/api/documents/upload
```

| Status | When |
|---|---|
| 201 | New document stored, status `PENDING`, preprocessing job queued. |
| 200 | Duplicate (same SHA-256). The existing document is returned and no job is queued. |
| 400 | `UNSUPPORTED_FILE_TYPE`, `EMPTY_FILE` |
| 413 | `FILE_TOO_LARGE` |
| 422 | `PDF_TOO_MANY_PAGES`, `PDF_ENCRYPTED`, `PDF_CORRUPT` |
| 429 | `QUEUE_FULL` |
| 503 | `INSUFFICIENT_RESOURCES` |

201 body (`DocumentRecord` plus `duplicate`):

```json
{ "id": "…", "original_filename": "sample.pdf", "mime_type": "application/pdf", "file_size": 12345,
  "page_count": 2, "status": "PENDING", "document_type": null, "classification_confidence": null,
  "failed_stage": null, "last_error": null, "review_reason": null, "escalated": false,
  "index_status": "not_indexed", "uploaded_at": "…", "updated_at": "…", "duplicate": false }
```

429 and 503 bodies:

```json
{ "error": { "code": "QUEUE_FULL", "message": "The processing queue is full (MAX_QUEUED_JOBS reached). Please retry later." } }
{ "error": { "code": "INSUFFICIENT_RESOURCES", "message": "Insufficient system resources." } }
```

The 503 message can be more specific than the default text. Match on `code`, not on `message`.

### List: `GET /api/documents`

Returns a JSON array of `DocumentRecord`, newest upload first.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/documents | Format-Table id, original_filename, status
```

### Detail: `GET /api/documents/{document_id}`

Query parameter `include_boxes` (default `false`). When `true`, each entry of `ocr_results` gains `bounding_boxes`. 404 `NOT_FOUND` for an unknown id.

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/documents/$id?include_boxes=true"
```

The body is a `DocumentRecord` plus:

- `jobs`: list of job records (see Jobs), newest first.
- `ocr_results`: per page `{page_number, status ("completed"|"failed"), text, confidence, error, ocr_engine, processing_time_ms}`. `confidence` is currently `null`.
- `extraction`: latest extraction record or `null`.
- `validation_results`: list of `{validation_rule, result, details}`.
- `review`: latest review record or `null`.

### Delete: `DELETE /api/documents/{document_id}`

Removes vectors, files, then the database row, in that order.

| Status | When |
|---|---|
| 204 | Deleted, no body. |
| 404 | `NOT_FOUND` |
| 409 | `CONFLICT`: the document is `PROCESSING`. |
| 500 | `DELETE_PARTIAL_FAILURE`: the document is kept. Repeat the request. |

```powershell
Invoke-RestMethod -Method Delete "http://127.0.0.1:8000/api/documents/$id"
```

### OCR: `POST /api/documents/{document_id}/ocr`

Re-runs the pipeline from preprocessing. The status moves to `PROCESSING` and one job is queued, in one transaction.

| Status | When |
|---|---|
| 202 | `{"job_id": "…", "status": "PROCESSING", "job_status": "queued"}` |
| 404 | `NOT_FOUND` |
| 409 | `CONFLICT`: the current status cannot move to `PROCESSING` (for example, already `PROCESSING`), or the document already has an active job. |

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/documents/$id/ocr"
```

### Extract: `POST /api/documents/{document_id}/extract`

Runs extraction again from the stored OCR text, using a one-job pipeline that starts at the `extraction` stage. Classification and OCR are not repeated. The status moves to `PROCESSING` and one job is queued, in one transaction. The job is enqueued only after the commit.

The body is optional. An empty body, `null` or `{}` means no override. To override the type, send `{"document_type": "invoice" | "receipt" | "contract"}`.

Checks run in this order, and a failed check changes nothing:

| Order | Status | Code | When |
|---|---|---|---|
| 1 | 404 | `NOT_FOUND` | Unknown document id. |
| 2 | 422 | `VALIDATION_ERROR` | The body is not valid JSON, is not a JSON object, or `document_type` is not one of `invoice`, `receipt`, `contract` (including `unclassified`). The `fields` entry names `body` or `document_type`. |
| 3 | 409 | `CONFLICT` | An override is given and the status is not `NEEDS_REVIEW`. An override is accepted only from `NEEDS_REVIEW`. |
| 4 | 422 | `DOCUMENT_NOT_ELIGIBLE` | The effective type (the override, else the stored type) is not `invoice`, `receipt` or `contract`, for example an `unclassified` or not yet classified document without an override. |
| 5 | 409 | `CONFLICT` | The status cannot move to `PROCESSING` (for example, already `PROCESSING`), or the document already has an active job. |
| 6 | 202 | | Accepted. |

On 202 with an override, the same transaction writes an audit entry (`event: document_type_override`, with `previous_type`, `new_type` and `source: reviewer override`), stores the new `document_type` and sets `classification_confidence` to `null`. Without an override the stored type is kept. Statuses that can start extraction: `NEEDS_REVIEW`, `FAILED`, `COMPLETED`, `APPROVED`. `FAILED` clears `failed_stage` and `last_error`; `NEEDS_REVIEW` clears `review_reason`.

202 body (the same shape as `/ocr` and `/retry`):

```json
{ "job_id": "…", "status": "PROCESSING", "job_status": "queued" }
```

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/documents/$id/extract"
Invoke-RestMethod -Method Post -ContentType "application/json" -Body '{"document_type":"receipt"}' "http://127.0.0.1:8000/api/documents/$id/extract"
```

#### Extraction result and document status

Each attempt stores one `extraction` record (`GET /api/documents/{id}` returns the latest). `extraction_status` has three values:

| `extraction_status` | Meaning | Document outcome |
|---|---|---|
| `succeeded` | The output is a JSON object and passes the type's Strict schema. `extracted_json` is stored and also written to `DATA_DIR/extracted/<document_id>.json`. | Continues to validation. `COMPLETED`, or `NEEDS_REVIEW` with `validation_failed`. |
| `invalid` | The output is a JSON object but fails the Strict schema. `extracted_json` keeps the lenient data. | `NEEDS_REVIEW` with `review_reason=extraction_invalid`. A result, not an error. |
| `failed` | Two attempts (one repair re-prompt) produced no JSON object. `extracted_json` is `null`, `raw_output` is kept. | `NEEDS_REVIEW` with `review_reason=extraction_invalid`. A result, not an error. |

Separately, a technical failure (Ollama unreachable, timeout, HTTP error) is retried up to `STAGE_MAX_RETRIES` times. If every attempt fails, a `failed` record with the error text is stored and the document becomes `FAILED` with `failed_stage=extraction` and `last_error` set. `POST /retry` then resumes at extraction. `NEEDS_REVIEW` never carries `failed_stage` or `last_error`; `FAILED` never carries `review_reason`.

When the OCR text is longer than the model context allows, it is truncated and the note "OCR text truncated from N to M characters to fit the model context" is appended to the extraction record's `error_details` (limitation OI-24, see `docs/decisions.md`).

### Retry: `POST /api/documents/{document_id}/retry`

Resumes a `FAILED` document at its recorded `failed_stage`. Earlier stages are not run again. It is not subject to the queue limit.

| Status | When |
|---|---|
| 202 | `{"job_id": "…", "status": "PROCESSING", "job_status": "queued"}` |
| 404 | `NOT_FOUND` |
| 409 | `CONFLICT`. The message names the current status, for example "Cannot retry: the document status is COMPLETED, only FAILED documents can be retried." Also returned when no failed stage is recorded or another request won the race. |

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/documents/$id/retry"
```

#### Retry at indexing

When `failed_stage` is `indexing`, the retry job starts at the `indexing` stage. It does not run OCR again. The indexer reuses the chunks already stored in `document_chunks` (rows and ids are untouched). It chunks the stored OCR text only when no chunks are stored. It then embeds the chunks again, deletes the document's vectors, upserts one point per chunk and sets `index_status=indexed`. Classification, extraction and validation then run, because indexing comes before them. See `docs/architecture.md` section 8.

### Validate: `POST /api/documents/{document_id}/validate`

Runs the rule-based validator synchronously and returns the stored results. No body. Checks run in this order and a failed check changes nothing:

| Order | Status | Code | When |
|---|---|---|---|
| 1 | 404 | `NOT_FOUND` | Unknown document id. |
| 2 | 422 | `DOCUMENT_NOT_ELIGIBLE` | The stored `document_type` is `unclassified` or NULL (only `invoice`, `receipt` and `contract` can be validated). |
| 3 | 409 | `CONFLICT` | No input exists. The message is "no extraction available"; no `validation_results` row is created. |
| 4 | 200 | | A JSON array of `{validation_rule, result ("pass"|"fail"), details}`, one entry per rule. `details` is an empty string for a pass. |

Input precedence (`select_validation_input`): the `corrected_json` of the latest review record whose `corrected_json` is not NULL (by `reviewed_at`), otherwise the `extracted_json` of the latest extraction record whose `extracted_json` is not NULL. `extraction_status` is ignored, so an `invalid` extraction with stored lenient JSON is validated like any other. Known risk OI-53: an older review beats a newer re-extraction (see `docs/decisions.md`).

Each run replaces the document's `validation_results` rows. If a rule fails and the status can move to `NEEDS_REVIEW` (from `COMPLETED` or `PROCESSING`), `decide_escalation` runs and the document moves to `NEEDS_REVIEW` with `review_reason=validation_failed`. Otherwise the status stays as it is, for example `APPROVED` or `NEEDS_REVIEW`. The validator itself never writes the status.

Rules per type (see `docs/architecture.md` section 7 for the details):

| Type | Rules, in order |
|---|---|
| `invoice` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate`, `total_consistency` |
| `receipt` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate` |
| `contract` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate` |

```powershell
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/documents/$id/validate"
```

### Review: `POST /api/documents/{document_id}/review`

Submits a reviewer decision for a `NEEDS_REVIEW` document. Checks run in this order, and a failed check changes nothing:

| Order | Status | Code | When |
|---|---|---|---|
| 1 | 404 | `NOT_FOUND` | Unknown document id. |
| 2 | 409 | `CONFLICT` | The status is not `NEEDS_REVIEW`. The message names the status: "Cannot review: the document status is COMPLETED, only NEEDS_REVIEW documents can be reviewed." This check comes before any body validation. |
| 3 | 422 | `VALIDATION_ERROR` | The body is not valid JSON or not an object, a field is invalid, the type override is not allowed, the effective data fails the Strict schema, or an acknowledgement is invalid. `error.fields` maps each field to its message (for example `document_type`, `corrected_json.total_amount`, `acknowledgements[0].rule`). |
| 4 | 200 | | Review saved. |

Request body:

```json
{
  "reviewer_status": "approved",
  "corrected_json": { "...": "..." },
  "document_type": "invoice",
  "acknowledgements": [ { "rule": "duplicate", "reason": "Same invoice re-issued on purpose" } ]
}
```

- `reviewer_status` (required): `approved` or `corrected`.
- `corrected_json` (optional object): the reviewed data. Without it, the latest `extracted_json` is used; if there is none, 422 with `fields.corrected_json`.
- `document_type` (optional; `document_type_override` is accepted as an alias): `invoice`, `receipt` or `contract`. Allowed only when the stored type is `unclassified` or NULL, and then it is required. For an unclassified document `corrected_json` is also required. Any other use gives 422 with `fields.document_type`.
- `acknowledgements` (optional list of `{rule, reason}`): `reason` must not be blank. Only non-data rules can be acknowledged, and today that is `duplicate` only. Acknowledging a rule that is not failing, or a data rule (`required_fields`, `date_validity`, `numeric_validity`, `total_consistency`), gives 422 with `fields["acknowledgements[i].rule"]`.

Processing: the effective data must pass the Strict schema (422 otherwise). The Validator then re-runs on it. In one transaction the service adds a `review_records` row, replaces the `validation_results` rows and, for an override, sets `documents.document_type` and clears `classification_confidence`. After the commit, if no failing rule remains unacknowledged, the document moves to `APPROVED` (reason `review <reviewer_status>`). Otherwise it stays `NEEDS_REVIEW`. `extraction_records.extracted_json` is never modified; corrections live only in `review_records.corrected_json`. After an override the vector store type is updated best effort and nothing is re-indexed.

200 body: the review record (`id`, `reviewer_status`, `corrected_json`, `document_type_override`, `acknowledgements`, `reviewer_id`, `reviewed_at`) plus:

```json
{ "status": "APPROVED",
  "remaining_failures": [ { "validation_rule": "duplicate", "result": "fail", "details": "an earlier uploaded document has the same key" } ] }
```

`status` is `APPROVED` or `NEEDS_REVIEW`. `remaining_failures` lists failing rules that were not acknowledged; it is empty on approval.

```powershell
Invoke-RestMethod -Method Post -ContentType "application/json" -Body '{"reviewer_status":"approved"}' "http://127.0.0.1:8000/api/documents/$id/review"
```

### Review queue: `GET /api/review-queue`

Returns a plain JSON array of `DocumentRecord` (no wrapper object) for documents in `NEEDS_REVIEW`, oldest upload first (by `uploaded_at`, then `id`). Page size is fixed at 50. Query parameter `page` is 1-based and defaults to 1; a page past the end returns `[]`. A `page` that is not an integer or is below 1 gives 422 `VALIDATION_ERROR` with `fields.page`.

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/review-queue?page=1"
```

### Page image: `GET /api/documents/{document_id}/pages/{page}/image`

Returns `image/png`. `page` is 1-based. `variant` is `display` (default) or `ocr`.

| Status | When |
|---|---|
| 200 | PNG file. |
| 404 | Unknown document, page out of range, or the image was not produced yet. |
| 422 | `VALIDATION_ERROR` with `fields.variant`, when `variant` is neither `display` nor `ocr`. |

```powershell
curl.exe -o page1.png "http://127.0.0.1:8000/api/documents/$id/pages/1/image"
curl.exe -o page1_ocr.png "http://127.0.0.1:8000/api/documents/$id/pages/1/image?variant=ocr"
```

## Search and chunks

### Search: `POST /api/search`

JSON body:

```json
{ "query": "invoice number", "mode": "hybrid" }
```

- `query` (required): 1 to 1,000 characters, not blank.
- `mode` (required): `keyword`, `semantic` or `hybrid`.

200 returns a plain JSON array (no wrapper object) of at most 10 results, best first. An empty array means no match (for example, a query with no word characters in keyword mode).

```json
[ { "document_id": "…", "original_filename": "sample.pdf", "page_number": 1, "chunk_index": 0,
    "chunk_text": "Invoice number INV-1001 …", "score": 0.873 } ]
```

`score` is in 0 to 1 and is comparable only within one response. Ties are ordered by `document_id`, then `chunk_index`. The scoring is described in `docs/architecture.md` section 8.

| Status | Code | When |
|---|---|---|
| 200 | | Array of results, possibly empty. |
| 422 | `VALIDATION_ERROR` | `query` missing, empty, blank or longer than 1,000 characters, or `mode` missing or not one of the three values. `error.fields` maps the field name to its message. |
| 503 | `SEARCH_UNAVAILABLE` | Semantic or hybrid search: the embedder or the vector store failed or exceeded `VECTOR_TIMEOUT_S`. No partial results are returned. |

422 body (the field key can be `query` or `mode`):

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "...", "fields": { "query": "..." } } }
```

503 body:

```json
{ "error": { "code": "SEARCH_UNAVAILABLE", "message": "The vector store is unavailable." } }
```

Keyword mode reads SQLite only (`document_chunks` and `chunks_fts`). It does not use `index_status`, the vector store or the embedding model, so it keeps working when they are down or when a document's `index_status` is `failed`. Semantic and hybrid modes leave out the vectors of documents whose `index_status` is `failed`. Hybrid mode still returns the keyword hits of those documents, with a semantic score of 0.

```powershell
Invoke-RestMethod -Method Post -ContentType "application/json" -Body '{"query":"total amount","mode":"keyword"}' http://127.0.0.1:8000/api/search
```

### Chunks: `GET /api/documents/{document_id}/chunks`

Returns a plain JSON array of the document's chunks in `chunk_index` order (empty when the document is not indexed). 404 `NOT_FOUND` for an unknown document.

```json
[ { "id": 12, "document_id": "…", "page_number": 1, "chunk_index": 0, "chunk_text": "…" } ]
```

`id` is the integer key of `document_chunks`. `chunk_index` is counted over the whole document, starting at 0.

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/documents/$id/chunks"
```

### `index_status` on a document

`DocumentRecord.index_status` is `not_indexed`, `indexed` or `failed`. `indexed` is set only after the vectors are written. `failed` means the OCR text was empty, or embedding or the vector write failed (the chunks stay and keyword search keeps working). Re-running OCR resets it to `not_indexed`.

## Chat

### Ask: `POST /api/chat`

Synchronous. The answer is generated by the local model from the five best chunks of a hybrid search on the current question, and is returned within `CHAT_TIMEOUT_S` (default 60 s). Prior messages of the conversation are not used as evidence.

JSON body:

```json
{ "question": "What is the total of invoice INV-1001?", "conversation_id": null }
```

- `question` (required): 1 to 2,000 characters, not blank.
- `conversation_id` (optional): continue an existing conversation. Omitted or `null` starts a new one.

200 body:

```json
{ "answer": "The total is 110.00.",
  "citations": [ { "document_id": "…", "original_filename": "sample.pdf", "page_number": 1 } ],
  "conversation_id": "…" }
```

Citations are unique by `(document_id, page_number)`, at most 5, in the order the model first cited them. When the search finds no chunk, or the model cites no valid chunk, `answer` is exactly `The documents do not contain the answer.` and `citations` is `[]`. This is a normal 200 response, and it is stored in the history.

| Status | Code | When |
|---|---|---|
| 200 | | Answer (or the refusal text) stored with its citations. |
| 404 | `NOT_FOUND` | `conversation_id` does not exist. |
| 422 | `VALIDATION_ERROR` | `question` missing, empty, blank or longer than 2,000 characters. `error.fields.question` names the problem. |
| 502 | `LLM_UNAVAILABLE` | Ollama is unreachable, returned an error, timed out (`CHAT_TIMEOUT_S`) or gave an unparsable reply after one repair re-prompt. |
| 503 | `SEARCH_UNAVAILABLE` | The embedder or the vector store failed or timed out during the retrieval. |

On any error nothing is stored: no conversation is created and an existing one is unchanged. Questions and answers are not logged. The frontend waits `VITE_CHAT_TIMEOUT_MS` (default `CHAT_TIMEOUT_S` + 10 s, so 70000 in `frontend/.env.example`) so that the backend answers first.

```powershell
Invoke-RestMethod -Method Post -ContentType "application/json" -Body '{"question":"What is the invoice total?"}' http://127.0.0.1:8000/api/chat
```

Chat uses the same single Ollama instance as extraction. Ollama may serve requests one after another, so a chat sent while a document is being classified or extracted can wait and hit `CHAT_TIMEOUT_S` (502). See `docs/architecture.md` section 9.

### History: `GET /api/chat/history`

Query parameter `conversation_id` (optional). Without it, every conversation is returned, oldest first. With it, the array holds that one conversation, or 404 `NOT_FOUND` if it is unknown.

```json
[ { "conversation_id": "…", "created_at": "…",
    "messages": [
      { "role": "user", "content": "What is the invoice total?", "citations": [], "created_at": "…" },
      { "role": "assistant", "content": "The total is 110.00.",
        "citations": [ { "document_id": "…", "original_filename": "sample.pdf", "page_number": 1 } ],
        "created_at": "…" } ] } ]
```

`messages` are in chronological order; `role` is `user` or `assistant`. Citations of a deleted document disappear with it.

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/chat/history?conversation_id=$cid"
```

## Jobs

Job record (`JobRecord`):

```json
{ "id": "…", "job_id": "…", "document_id": "…", "job_type": "…", "start_stage": "preprocessing",
  "current_stage": "ocr", "status": "running", "stage_progress": { "ocr": { "status": "running", "attempts": 1, "pages_done": 1, "pages_total": 2 } },
  "attempt": 1, "error": null, "created_at": "…", "started_at": "…", "heartbeat_at": "…", "deadline_at": "…", "finished_at": null }
```

`status` values: `queued`, `running`, `succeeded`, `failed`. `job_id` equals `id`. `error` is set when the job failed. Stages: `preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`.

- `GET /api/documents/{document_id}/jobs`: array of job records for the document, newest first. 404 `NOT_FOUND` for an unknown document.
- `GET /api/jobs/{job_id}`: one job record. 404 `NOT_FOUND` for an unknown job.

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/documents/$id/jobs"
Invoke-RestMethod "http://127.0.0.1:8000/api/jobs/$jobId"
```

Poll `GET /api/jobs/{job_id}` or the document `status` until it leaves `PENDING` and `PROCESSING`.

## Dashboard stats

`GET /api/dashboard/stats` returns counts. Every status and type key is always present, and documents not yet classified are counted under `none`.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/dashboard/stats
```

```json
{ "by_status": { "PENDING": 0, "PROCESSING": 1, "COMPLETED": 0, "FAILED": 0, "NEEDS_REVIEW": 0, "APPROVED": 0 },
  "by_type": { "invoice": 0, "receipt": 0, "contract": 0, "unclassified": 0, "none": 1 },
  "awaiting_review": 0 }
```

`awaiting_review` equals `by_status.NEEDS_REVIEW`.

## Settings (Req 24)

Set in `backend/.env` (template: `backend/.env.example`). An invalid or missing required value stops startup with one line per problem naming the variable.

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `EMBEDDING_MODEL`, `CORS_ALLOWED_ORIGINS` | none | Required. CORS origins must be explicit; `*` is rejected. |
| `DATA_DIR` | `./data` | Uploads, processed pages, extracted JSON. |
| `QDRANT_URL` / `QDRANT_LOCAL_PATH` | unset | Set exactly one, or startup fails. `QDRANT_LOCAL_PATH` is the native default (embedded); `QDRANT_URL` is used by the Compose stack. Empty strings count as unset. |
| `QDRANT_COLLECTION` | `documind_chunks` | |
| `MAX_UPLOAD_MB` | 25 | Larger uploads give 413. |
| `MAX_PDF_PAGES` | 100 | |
| `MIN_FREE_DISK_GB` | 5 | Upload gate. |
| `MIN_TOTAL_RAM_GB` | 8 | Upload gate (16 GB recommended). |
| `MAX_QUEUED_JOBS` | 20 | Upload gate, 429 `QUEUE_FULL`. |
| `MAX_CONCURRENT_JOBS` | 1 | Worker pool size. |
| `OCR_MAX_SIDE_PX` | 2600 | |
| `CHUNK_MAX_CHARS` | 500 | Maximum characters per chunk (`app/services/chunking.py`). |
| `CHAT_TIMEOUT_S` | 60 | Time `POST /api/chat` gives the model to answer; on expiry the response is 502 `LLM_UNAVAILABLE`. The frontend setting `VITE_CHAT_TIMEOUT_MS` should be larger (default `CHAT_TIMEOUT_S` + 10 s). |
| `CONFIDENCE_THRESHOLD` | 0.80 | Range 0 to 1. A classification confidence below it gives `NEEDS_REVIEW` with `low_confidence`. |
| `REMOTE_MODE` | false | Only `true` or `false` (case-insensitive) is accepted; `1`, `yes` and `on` are rejected. `true` requires a non-empty `API_AUTH_TOKEN`, otherwise startup fails and names the variable. |
| `OCR_PAGE_TIMEOUT_S` | 60 | Raised from 30 for CPU-only machines (D-CPU-TIMEOUTS). |
| `CLASSIFY_TIMEOUT_S` | 60 | Known limitation: defined and validated, but not used. The classification stage gets the remaining job budget (`JOB_BUDGET_S`) as its timeout, so a classification call is not limited to 60 s. |
| `EXTRACT_TIMEOUT_S` | 300 | Per LLM call. Raised from 120 for CPU-only machines (D-CPU-TIMEOUTS). |
| `INDEX_TIMEOUT_S` | 120 | |
| `JOB_BUDGET_S` | 1800 | Per-job time budget. Raised from 600 (D-CPU-TIMEOUTS). |
| `STAGE_MAX_RETRIES` | 3 | |
| `STUCK_JOB_S` | 720 | Watchdog threshold. Raised from 120 so it exceeds two `EXTRACT_TIMEOUT_S` calls (extraction plus repair), because no heartbeat is sent during an LLM call (D-CPU-TIMEOUTS). |
| `VECTOR_TIMEOUT_S` | 5 | Time the search waits for the embed and vector query (semantic and hybrid) before it answers 503. The Qdrant client itself gets this timeout only in server mode, not in embedded local mode. See `docs/architecture.md` section 8. |
| `HEALTH_PROBE_TIMEOUT_S` | 2 | |
| `VECTOR_WARMUP` | false in code, `true` in `backend/.env.example` | At startup a daemon thread embeds one dummy sentence and touches the Qdrant collection. It never blocks startup and never raises. |
| `SQLITE_BUSY_TIMEOUT_MS` | 5000 | |
| `OLLAMA_NUM_CTX` | 8192 | Context window sent to Ollama and used to size prompts (D-MODEL). |
| `OLLAMA_KEEP_ALIVE` | 30m | |
| `OLLAMA_THINK` | false | |
| `OCR_ENGINE` | paddleocr | |
| `OCR_LANG` | en | |
| `OCR_ISOLATE_PROCESS` | true | Runs OCR in a subprocess so a timeout can stop it. |
| `API_AUTH_TOKEN` | empty | Secret. Never logged or printed (error messages say "value hidden"). Empty means no authentication. When set (required with `REMOTE_MODE=true`), every endpoint except `GET /api/health` needs the bearer token. |
| `OFFLINE_MODE` | true | |
| `LOG_LEVEL` | INFO | |

## Escalation and audit (Phase 7)

`DocumentRecord` (upload, list, detail and review-queue responses) carries two escalation fields:

| Field | Meaning |
|---|---|
| `escalated` | `true` once the workflow decision (or `POST /validate`) moved the document to `NEEDS_REVIEW`. It stays `true` through `APPROVED` and is reset to `false` when the document goes back to `PROCESSING`. |
| `review_reason` | One of `empty_text`, `unclassified`, `low_confidence`, `extraction_invalid`, `validation_failed`, or `null`. Set with `escalated` on `NEEDS_REVIEW`, kept on `APPROVED`, `null` on `COMPLETED`, `FAILED` and `PROCESSING`. |

An escalation is a result, not an error: a `NEEDS_REVIEW` document has no `failed_stage` or `last_error`, and each escalation has exactly one reason (`docs/architecture.md` sections 6 and 10). The frontend shows an informational "Escalated" badge and the reason text in the Documents list and the Review Center.

Audit behaviour: the API has no audit endpoint. Every accepted status transition triggered by an endpoint or a job (upload claim, `/ocr`, `/extract`, `/retry`, `/review`, `/validate`, the end-of-run decision, a technical failure) writes one `audit_log` row in the same transaction, with `failed_stage` or `review_reason` where relevant. A request rejected with 404, 409 or 422 changes nothing and writes no row. See `docs/database.md`.

Retry (`POST /api/documents/{id}/retry`) resumes at `failed_stage`: stages before it are treated as completed, and every stage from it on runs again in pipeline order, followed by the escalation decision. A retried run can therefore end in `COMPLETED` or `NEEDS_REVIEW` with any of the five review reasons.

## Phase 2 recovery scenarios

| Situation | What happens | What to do |
|---|---|---|
| Backend stopped or crashed while a document was `PROCESSING` | At the next startup the sweep fails the running job with "Interrupted by backend restart" and moves the document to `FAILED` with `failed_stage` set. Queued jobs of `PENDING` documents are queued again. | `POST /api/documents/{id}/retry`. |
| A stage fails (OCR error or timeout, preprocessing error) | The document becomes `FAILED`, with `failed_stage` and `last_error`. | Fix the cause, then `POST /api/documents/{id}/retry`. It resumes at the failed stage. |
| A job stops reporting progress for more than `STUCK_JOB_S` | The watchdog fails the job and the document. A worker thread that never returns keeps its pool slot until restart. | Retry; restart the backend if the slot stays blocked. |
| Queue full | Upload returns 429 `QUEUE_FULL`. | Wait for jobs to finish, then upload again. Retry is not blocked by the queue limit. |
| Low disk or RAM | Upload returns 503 `INSUFFICIENT_RESOURCES`. | Free disk or memory, or lower the `MIN_*` settings. |
| Delete returns 409 | The document is `PROCESSING`. | Wait for the job to end, then delete again. |
| Delete returns 500 `DELETE_PARTIAL_FAILURE` | Some parts could not be removed and the row was kept. | Repeat the delete. |
| Encrypted or corrupt PDF | Upload returns 422 and nothing is stored. | Upload an unprotected, readable copy. |
| Retry returns 409 | The message names the current status. Only `FAILED` documents can be retried. | Check the status with `GET /api/documents/{id}`. |
