# Database

Status: final (Phase 8). Verified against a database built by `alembic upgrade head`. This file documents the schema as implemented by the models in `backend/app/models/` and Alembic migrations `0001` to `0009` in `backend/app/db/migrations/versions/`. Design intent is in design.md section 8.

## Overview

- Engine: SQLite, file under `DATA_DIR`. Each connection sets `PRAGMA foreign_keys=ON` and `busy_timeout`; file databases also use `PRAGMA journal_mode=WAL` (`backend/app/db/session.py`).
- The schema is created only by Alembic migrations, never by `create_all`. One migration per change.
- Primary keys are text identifiers (`id`), except `document_chunks.id`, which is an integer `AUTOINCREMENT` key.
- Timestamps are stored as text (the `UTCDateTime` type) and are UTC.
- JSON columns hold JSON text. For columns declared with `none_as_null`, an absent value is SQL `NULL`, not JSON `null`.
- The FTS5 table `chunks_fts` and its triggers for `document_chunks` are created by migration `0008_chunks_fts` (see FTS5 keyword index).

## Migrations

| Revision | Content |
|---|---|
| `0001_baseline` | Empty baseline |
| `0002_documents` | `documents` |
| `0003_jobs_audit` | `processing_jobs`, `audit_log`, partial unique index `ux_jobs_active` |
| `0004_ocr_results` | `ocr_results` |
| `0005_extraction_validation` | `extraction_records`, `validation_results` |
| `0006_review_chunks` | `review_records`, `document_chunks` |
| `0007_job_start_stages` | Widens the `processing_jobs.start_stage` CHECK to every pipeline stage |
| `0008_chunks_fts` | FTS5 table `chunks_fts` and the triggers `document_chunks_ai`, `document_chunks_ad`, `document_chunks_au` |
| `0009_chat` | `chat_conversations`, `chat_messages`, `chat_citations` |

## ERD

```mermaid
erDiagram
    documents ||--o{ ocr_results : "document_id"
    documents ||--o{ extraction_records : "document_id"
    documents ||--o{ validation_results : "document_id"
    documents ||--o{ review_records : "document_id"
    documents ||--o{ document_chunks : "document_id"
    documents ||--o{ processing_jobs : "document_id"
    documents ||--o{ audit_log : "document_id"
    documents ||--o{ chat_citations : "document_id"
    chat_conversations ||--o{ chat_messages : "conversation_id"
    chat_messages ||--o{ chat_citations : "message_id"
```

Every child table references its parent with `ON DELETE CASCADE`. `audit_log.job_id` is a plain column, not a foreign key.

## Blueprint tables

### documents

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `original_filename` | text | no | |
| `file_path` | text | no | Relative to `DATA_DIR` (see below) |
| `file_hash` | text | no | Unique |
| `mime_type` | text | no | |
| `file_size` | integer | no | `> 0` |
| `page_count` | integer | yes | |
| `status` | text | no | Default `PENDING` |
| `document_type` | text | yes | |
| `classification_confidence` | real | yes | 0 to 1 |
| `failed_stage` | text | yes | |
| `last_error` | text | yes | |
| `review_reason` | text | yes | |
| `escalated` | integer | no | Default 0; 0 or 1 |
| `index_status` | text | no | Default `not_indexed` |
| `uploaded_at` | text (UTC) | no | |
| `updated_at` | text (UTC) | no | |

Allowed values:

- `status`: `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `NEEDS_REVIEW`, `APPROVED`.
- `document_type`: `invoice`, `receipt`, `contract`, `unclassified`.
- `failed_stage`: `preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`.
- `review_reason`: `low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`.
- `index_status`: `not_indexed`, `indexed`, `failed`. See index_status below.

Constraints and indexes:

- `ck_documents_failed_consistency`: when `status = 'FAILED'`, `failed_stage` and `last_error` are set and `review_reason` is NULL.
- `ck_documents_needs_review_consistency`: when `status = 'NEEDS_REVIEW'`, `review_reason` is set and `failed_stage` and `last_error` are NULL.
- Other CHECK constraints cover `file_size`, each enumerated value above, `classification_confidence` and `escalated`.
- `ux_documents_file_hash` (unique), `ix_documents_status`, `ix_documents_uploaded_at`.

### ocr_results

One row per document page.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK to `documents.id`, cascade |
| `extracted_text` | text | no | Default empty string |
| `page_number` | integer | no | `>= 1`, no upper bound (`MAX_PDF_PAGES` is enforced at upload) |
| `ocr_engine` | text | no | |
| `processing_time_ms` | integer | yes | |
| `bounding_boxes` | JSON | yes | `[{box, text, confidence}]` |
| `status` | text | no | `completed` or `failed` |
| `error_details` | text | yes | |
| `created_at` | text (UTC) | no | |

Constraints: unique `(document_id, page_number)` (`uq_ocr_results_document_page`), index `ix_ocr_results_document_id`.

### extraction_records

One row per extraction attempt. Rows are never updated.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK, cascade |
| `document_type` | text | no | |
| `extracted_json` | JSON | yes | NULL when the output was not a JSON object (`raw_output` is kept then) |
| `raw_output` | text | yes | |
| `extraction_model` | text | no | |
| `extraction_status` | text | no | `succeeded`, `invalid`, `failed` |
| `error_details` | text | yes | |
| `field_confidence` | JSON | yes | |
| `created_at` | text (UTC) | no | |

Index: `ix_extraction_records_document_id_created_at` on `(document_id, created_at)`.

Phase 3 writes (`backend/app/services/extraction_service.py`):

| `extraction_status` | `extracted_json` | `raw_output` | `error_details` | Document result |
|---|---|---|---|---|
| `succeeded` | Lenient JSON that also passes the Strict schema | Model reply | NULL, or the truncation note (OI-24) | Continues to validation. |
| `invalid` | Lenient JSON that fails the Strict schema | Model reply | Strict problems, plus the truncation note if any | `NEEDS_REVIEW`, `review_reason=extraction_invalid`. |
| `failed`, unparsable | NULL | Last model reply | "The model output is not a JSON object" | `NEEDS_REVIEW`, `review_reason=extraction_invalid`. |
| `failed`, model unavailable on every attempt | NULL | NULL | The error text (at most 2,000 characters) | `FAILED`, `failed_stage='extraction'`, `last_error` set. |

`document_type` on the record is the type used for that attempt. `extraction_model` is `OLLAMA_MODEL`. `DATA_DIR/extracted/<document_id>.json` exists only for `succeeded`. A retry or `POST /extract` adds a new row; `GET /api/documents/{id}` returns the latest by `created_at`. `field_confidence` is not written in Phase 3.

`documents.classification_confidence` is set by the classification stage (rounded to two decimals) and is NULL for `unclassified` documents and after a reviewer type override. `NEEDS_REVIEW` with `low_confidence` means it is below 0.80 (`CONFIDENCE_THRESHOLD`).

### validation_results

Holds the latest validation run only: a run replaces the document's rows in one savepoint. Writers: `POST /validate`, the `validation` pipeline stage and a review submission (which re-runs the Validator on the reviewed data). Rule names are `required_fields`, `date_validity`, `numeric_validity`, `duplicate` and `total_consistency` (invoice only); a rule that cannot run is stored under its function name with a "cannot run" detail. A passing rule has `details = ''`. No row is created when `POST /validate` returns 409.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK, cascade |
| `validation_rule` | text | no | |
| `result` | text | no | `pass` or `fail` |
| `details` | text | no | Length at most 1000 |
| `created_at` | text (UTC) | no | |

Index: `ix_validation_results_document_id_validation_rule` on `(document_id, validation_rule)`.

### review_records

Many rows per document (review history). Rows are added by `POST /review` and never updated.

Field rules:

- `reviewer_status` is `approved` or `corrected` (the request value).
- `corrected_json` is the submitted object, or NULL when the review sent none. It is the first choice for validation input (latest non-null by `reviewed_at`; see OI-53 in `docs/decisions.md`). `extraction_records.extracted_json` is never changed by a review.
- `document_type_override` is set only when the document was `unclassified` or had a NULL type. The same transaction writes the type to `documents.document_type` and sets `classification_confidence` to NULL.
- `acknowledgements` is a list of `{rule, reason}`, empty when none. Only non-data rules can be acknowledged (today `duplicate`), the rule must be failing at that moment, and `reason` is not blank.
- A review that leaves no unacknowledged failing rule moves the document to `APPROVED` after the commit; otherwise the row is kept and the document stays `NEEDS_REVIEW`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK, cascade |
| `reviewer_status` | text | no | `approved` or `corrected` |
| `corrected_json` | JSON | yes | NULL for an approval without edits |
| `document_type_override` | text | yes | `invoice`, `receipt` or `contract` |
| `acknowledgements` | JSON | yes | `[{rule, reason}]` |
| `reviewer_id` | text | yes | |
| `reviewed_at` | text (UTC) | no | |

Index: `ix_review_records_document_id`.

### document_chunks

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | integer | no | Primary key, `AUTOINCREMENT` (stable rowid for `chunks_fts`) |
| `document_id` | text | no | FK, cascade |
| `page_number` | integer | no | `>= 1` |
| `chunk_text` | text | no | Length at least 1; `CHUNK_MAX_CHARS` is enforced by the chunker, not the schema |
| `chunk_index` | integer | no | `>= 0` |
| `created_at` | text (UTC) | no | |

Constraints: unique `(document_id, chunk_index)`, index `ix_document_chunks_document_id`.

Notes (Phase 5):

- Chunks are written by the Indexer (`backend/app/services/indexing_service.py`). One transaction deletes the document's old rows and inserts the new ones, so the set is replaced atomically.
- `chunk_index` is document-wide: it starts at 0 and grows by 1 across all pages in page order. A chunk never spans two pages. `chunk_text` is at most `CHUNK_MAX_CHARS` characters (default 500).
- `id` is the rowid that `chunks_fts` uses, and `AUTOINCREMENT` means it is never reused.
- A Retry at indexing keeps the stored rows and ids and does not rewrite them.
- Re-running OCR deletes the document's chunks (and vectors) first.
- `GET /api/documents/{id}/chunks` returns these rows ordered by `chunk_index`.

### FTS5 keyword index (`chunks_fts`)

Created by migration `0008_chunks_fts`. It is an external-content FTS5 virtual table:

```sql
CREATE VIRTUAL TABLE chunks_fts USING fts5(
  chunk_text, content='document_chunks', content_rowid='id', tokenize='unicode61');
```

The text is stored once, in `document_chunks`. `chunks_fts` holds only the index and reads the text back through `document_chunks.id`. Triggers keep the two in step:

| Trigger | Fires | Action |
|---|---|---|
| `document_chunks_ai` | After INSERT | Adds the new row to `chunks_fts`. |
| `document_chunks_ad` | After DELETE (including a cascade from `documents`) | Sends the FTS `'delete'` command for the old row. |
| `document_chunks_au` | After UPDATE | Deletes the old entry, then adds the new one. |

The upgrade first checks that SQLite was built with FTS5 and raises a clear error if not. It ends with a `'rebuild'` so that chunks that already exist are indexed. The downgrade drops the three triggers and the table. Application code never writes to `chunks_fts` directly.

Search uses `bm25(chunks_fts)` (negative, lower is better) joined to `document_chunks` on the rowid. User text is turned into quoted tokens joined with `OR` before it reaches `MATCH`, so it cannot inject FTS syntax (see `docs/architecture.md` section 8).

### index_status

`documents.index_status` is the state of the vector side only. The chunks and the FTS rows exist as soon as the SQLite transaction commits.

| Value | Meaning | Set when |
|---|---|---|
| `not_indexed` | Default. No completed indexing. | Upload, and after OCR is re-run (the downstream reset). |
| `indexed` | Chunks, FTS rows and vectors are all written. | Last step of indexing, after the vector upsert succeeded. |
| `failed` | Embedding or the vector write failed, or the OCR text was empty. Committed chunks are kept. | The Indexer, on those failures. |

Effect on search: keyword search ignores `index_status` completely. Semantic and hybrid search leave out the vectors of documents that are `failed`, and hybrid still returns their keyword hits. A failure before the SQLite commit does not change `index_status`; the previous value stays.

## Chat tables (Phase 6)

Created by migration `0009_chat`; models in `backend/app/models/chat.py`, access through `backend/app/repositories/chat_repo.py`. Written only by `POST /api/chat` after a successful answer, in one transaction, so a failed request leaves no rows. Read by `GET /api/chat/history`.

### chat_conversations

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `created_at` | text (UTC) | no | |

### chat_messages

Each question creates a `user` row and its answer an `assistant` row.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `conversation_id` | text | no | FK to `chat_conversations.id`, cascade |
| `role` | text | no | `user` or `assistant` (`ck_chat_messages_role`) |
| `content` | text | no | |
| `created_at` | text (UTC) | no | |

Index: `ix_chat_messages_conversation_id_created_at` on `(conversation_id, created_at)`.

### chat_citations

Only `assistant` messages have citations. A refusal has none.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `message_id` | text | no | FK to `chat_messages.id`, cascade |
| `document_id` | text | no | FK to `documents.id`, cascade |
| `original_filename` | text | no | Copied at answer time |
| `page_number` | integer | no | `>= 1` (`ck_chat_citations_page_number`) |

Indexes: `ix_chat_citations_message_id`, `ix_chat_citations_document_id`.

Deleting a document removes its `chat_citations` rows through the cascade. The messages stay and show with fewer (or no) citations. Deleting a conversation removes its messages and their citations.

## Additions to the Blueprint

### processing_jobs

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK, cascade |
| `job_type` | text | no | Default and only value `pipeline` |
| `start_stage` | text | no | Any pipeline stage (`preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`; widened by `0007`). Upload and `POST /ocr` start at `preprocessing`, `POST /extract` at `extraction`, `POST /retry` at the document's `failed_stage`. The API exposes `error_details` as `error`. |
| `current_stage` | text | yes | |
| `status` | text | no | Default `queued`; `queued`, `running`, `succeeded`, `failed` |
| `stage_progress` | JSON | no | Default `{}` |
| `attempt` | integer | no | Default 0; `>= 0` |
| `error_details` | text | yes | |
| `created_at` | text (UTC) | no | |
| `started_at`, `heartbeat_at`, `deadline_at`, `finished_at` | text (UTC) | yes | |

Indexes: `ix_processing_jobs_document_id` on `(document_id, created_at)`, `ix_processing_jobs_status`, and the partial unique index `ux_jobs_active` on `(document_id) WHERE status IN ('queued','running')`. The last one allows at most one active job per document. The migration creates it with explicit SQL, and the model declares it with `sqlite_where`.

### audit_log

Written by `StatusTransitionService` through `audit_log_repo`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | text | no | Primary key |
| `document_id` | text | no | FK, cascade |
| `job_id` | text | yes | No foreign key |
| `previous_state` | text | no | |
| `new_state` | text | no | |
| `actor` | text | no | |
| `reason` | text | no | |
| `review_reason` | text | yes | |
| `failed_stage` | text | yes | |
| `details` | JSON | yes | |
| `created_at` | text (UTC) | no | |

Index: `ix_audit_log_document_id` on `(document_id, created_at)`.

Phase 7 behaviour: every accepted status transition writes exactly one row, in the same transaction as the status change. A rejected transition writes nothing. `previous_state` and `new_state` are document statuses; the agent run, the startup sweep, the watchdog and the routes use their own `actor`. A transition to `FAILED` carries `failed_stage`, and a transition to `NEEDS_REVIEW` carries `review_reason`. A reviewer type override adds a row with `details.event = "document_type_override"`, which is not a status transition. Rows are removed only with their document (cascade).

`processing_jobs.stage_progress` holds one entry per stage: `{status, attempts, started_at, finished_at, error, pages_done, pages_total}`, with `status` one of `pending`, `running`, `succeeded`, `failed`, `skipped`. `attempts` counts executions of the stage under the retry policy (`docs/architecture.md` section 10). Every progress write refreshes `heartbeat_at`, which the watchdog reads. A Retry job stores the failed stage as `start_stage`; stages before it have no entry because the agent treats them as completed.

`documents.escalated` is set to 1 together with `review_reason` on every transition to `NEEDS_REVIEW` (the end-of-run decision or `POST /validate`). Approval keeps both. A transition to `PROCESSING` (Retry, `POST /ocr`, `POST /extract`) resets `escalated` to 0 and clears `review_reason`, `failed_stage` and `last_error`; the audit row of that transition keeps the cleared values. The API and UI only read `escalated`; the status logic does not depend on it.

### New `documents` columns

Beyond the original Blueprint columns, `documents` carries: `failed_stage`, `last_error`, `review_reason`, `escalated`, `index_status`, `classification_confidence`, `page_count` and `updated_at`. The two consistency constraints above tie `status` to `failed_stage`, `last_error` and `review_reason`.

## Relative file_path

`documents.file_path` is stored relative to `DATA_DIR`, never absolute, so the data directory can be moved. Code resolves it against the configured `DATA_DIR` at use time. Derived files (page images, extracted output) live in sibling directories under `DATA_DIR` and are located by `document_id`.

## Cascade and deletion order

Deleting a `documents` row cascades to all seven child tables (`ocr_results`, `extraction_records`, `validation_results`, `review_records`, `document_chunks`, `processing_jobs`, `audit_log`) and to `chat_citations`, because foreign keys are enforced on every connection.

The delete flow (design 8, document deletion) runs in this order:

1. Return 404 if the document does not exist, and 409 if its status is `PROCESSING` (nothing is modified).
2. Delete the document's vector points. On failure, record the failed part and stop before touching files or the database.
3. Delete the document's files under `uploads/`, `processed/` and `extracted/`. On failure, record the failed part.
4. Delete the `documents` row in one transaction. The cascade removes every child row.

A failure in any part is reported as `DELETE_PARTIAL_FAILURE` (500), naming each part that failed.

Re-running preprocessing replaces `ocr_results` and clears the document's downstream data (extraction records, validation results, chunks and vectors, with `index_status` reset to `not_indexed`). It keeps `review_records`.
