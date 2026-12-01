# DocuMind AI: Architecture

Status: final (Phase 8). Source: `design.md` section 1, adjusted for the approved decisions in `docs/decisions.md` and the spike results in `docs/spikes/`. Endpoints, the error envelope and the settings are in `docs/api.md`; tables are in `docs/database.md`. Deliberate departures are collected in section 12.

## 1. Phase 1 adjustments to the design

| Area | Design text | Approved Phase 1 decision |
|---|---|---|
| Qdrant | Port 6333 or local mode | Embedded local mode via `QDRANT_LOCAL_PATH` (D-26). No Qdrant server and no HTTP link. |
| Docker | Local machine / Docker, Compose | Deferred in Phase 1 (D-DOCKER-DEFER). The core app runs natively; an optional Compose stack was added in Phase 8 (section 11). D-26b was closed on 2026-11-30 (eligible for free use). |
| Frontend HTTP client | `fetch` wrapper | Axios, used only inside `frontend/src/services/api.ts` (D-AXIOS). Blobs use `responseType: 'blob'`. |
| Chunk size | `CHUNK_MAX_CHARS` 1000 | 500 (D-CHUNK-500), because all-MiniLM-L6-v2 truncates at 256 tokens. |
| Model | Qwen-family ~4B, tag open | `qwen3:4b-instruct`, `num_ctx` 8192, thinking off (D-MODEL). |
| OCR | Not fixed | PaddleOCR 3.7.0, mobile models, `enable_mkldnn=False`, process isolation on by default (D-PADDLE). |
| Embeddings | Model open | `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions (D-19). |

## 2. Component diagram

```mermaid
flowchart TB
    subgraph Client["Browser (localhost:5173 or Cloudflare Pages)"]
        FE["Frontend SPA\nReact + TS + Vite + Tailwind"]
    end

    subgraph Host["Local machine (native, no Docker)"]
        subgraph BE["Backend: FastAPI + Uvicorn (port 8000, single process)"]
            API["API Routes"]
            SVC["Services Layer"]
            REPO["Repositories (SQLAlchemy)"]
            AI["services/ai/*\n(OCR, Classify, Extract, Validate,\nEmbed, Retrieve, RAG, Agent)"]
            ST["StatusTransitionService\n(only writer of documents.status)"]
            JOBS["JobRunner: bounded worker pool"]
            QL[("Qdrant embedded local mode\nQDRANT_LOCAL_PATH\ncollection: documind_chunks")]
        end
        DB[("SQLite WAL\ndocumind.db")]
        FILES[("DATA_DIR\nuploads, processed,\nextracted, evaluation")]
        OLLAMA["Ollama (host, port 11434)\nqwen3:4b-instruct"]
    end

    FE -->|"HTTP JSON via services/api.ts\n(Axios, blob for images)"| API
    API --> SVC
    SVC --> REPO
    SVC --> AI
    SVC --> ST
    REPO --> DB
    ST --> DB
    SVC --> FILES
    AI -->|"HTTP :11434"| OLLAMA
    AI -->|"in-process"| QL
    JOBS --> SVC
    API -.->|"enqueue (202)"| JOBS
```

## 3. Pipeline flow

Indexing runs as soon as OCR text exists, independent of classification, validation or review (Req 14.1). Escalation is decided once at the end of a run by `decide_escalation`. A technical failure ends the run in FAILED with `failed_stage`; `POST /api/documents/{id}/retry` resumes there.

```mermaid
sequenceDiagram
    participant U as User (Frontend)
    participant API as FastAPI Routes
    participant Q as JobRunner (worker)
    participant PRE as Preprocessor (pypdfium2 + OpenCV)
    participant OCR as OCR Engine
    participant IDX as Indexer
    participant CLS as Classifier (Ollama)
    participant EXT as Extractor (Ollama)
    participant VAL as Validator
    participant AG as Agent decision fn
    participant ST as StatusTransitionService

    U->>API: POST /api/documents/upload
    API->>API: resource gate, stream+size limit, sniff, PDF checks, hash, store, insert row
    API->>Q: enqueue job (documents.status = PENDING)
    API-->>U: 201 {document, duplicate:false}
    Q->>ST: PENDING -> PROCESSING
    Q->>PRE: render + preprocess pages (OCR-input and display images)
    PRE->>OCR: OCR-input page images
    OCR-->>Q: ocr_results (per page completed|failed)
    Q->>IDX: chunks + FTS rows (one SQLite transaction), then embeddings, then Qdrant (index_status)
    Q->>CLS: OCR text -> type, confidence
    alt eligible type and confidence ok
        Q->>EXT: OCR text -> lenient JSON
        Q->>VAL: validate lenient data
    end
    Q->>AG: decide_escalation(snapshot) -> (escalate, review_reason)
    AG->>ST: PROCESSING -> COMPLETED, or NEEDS_REVIEW
    Note over Q,ST: technical error after retries: PROCESSING -> FAILED (failed_stage, last_error)
    loop every POLL_INTERVAL_MS (default 2 s) while PENDING or PROCESSING
        U->>API: GET /api/documents/{id}
    end
```

## 4. Communication summary

| Link | Protocol | Port | Sync/Background | Notes |
|---|---|---|---|---|
| Browser to Backend | HTTP/JSON (Axios) | 5173 to 8000 | Sync request/response | All calls through `services/api.ts` (Req 12.2). Page images are fetched as blobs. |
| Backend to Ollama | HTTP (Ollama REST) | 11434 | Sync call from a worker thread; chat from a request thread | Singleton client with warm-up. |
| Backend to Qdrant | In-process (embedded local mode) | none | Sync call from worker or request thread | Singleton client on `QDRANT_LOCAL_PATH`; `VECTOR_TIMEOUT_S` (5 s) bounds how long a search waits (Req 10.8, see section 8). Embedded mode allows one process to open the path. |
| Backend to SQLite | SQLAlchemy in-process | file | Sync | WAL, `busy_timeout` 5000 ms; one session per stage. |
| Backend to file store | Local filesystem | n/a | Sync | Paths stored relative to `DATA_DIR`. |
| JobRunner to stages | In-process calls | n/a | Background | Upload and trigger endpoints return 202 before heavy work (Req 21.3). |

OCR, classification, extraction, indexing and re-runs are asynchronous jobs: the trigger returns 202 with a job id and the frontend polls. `POST /api/chat` is synchronous with `CHAT_TIMEOUT_S`.

## 5. Hardware requirements (Req 21.1)

Measured by the Phase 1 spikes on an Intel Core i5-1335U (10 cores / 12 threads), 32 GB RAM, Windows, Python 3.11.9, CPU only.

| Requirement | Value |
|---|---|
| RAM, minimum | 8 GB total (`MIN_TOTAL_RAM_GB=8`, D-RAM) |
| RAM, recommended | 16 GB, for OCR and the local LLM together |
| CPU | Modern multi-core x86-64 CPU. No GPU required: Ollama ran 100% CPU on an integrated GPU. |
| GPU | Not required |
| Disk | About 6 GB for the software and models (venv, model files; see below), plus space for uploads. The upload gate refuses uploads below 5 GB free (D-RESOURCE-GATE). |
| Network | Needed once to download models. Offline afterwards (`HF_HUB_OFFLINE=1`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`). |

The 6 GB disk figure is a sum of the component figures below (venvs plus models, rounded up); it is not a separate measurement.

### Per-component figures

| Component | RAM | Disk | Source |
|---|---|---|---|
| PaddleOCR 3.7.0 mobile models (det 4.7 MB + en rec 7.6 MB) | about 400 MB peak RSS (medium models: about 600 MB) | models 12.3 MB; venv about 865 MB (paddlepaddle and dependencies). The medium set would add 132.7 MB. | `paddleocr.md` |
| Sentence Transformers all-MiniLM-L6-v2 (384 dim) | included in the combined 0.78 GB peak RSS below | about 90 MB | `embedding.md` |
| Combined Python environment (torch CPU 2.15.0, paddle, OpenCV, pypdfium2, qdrant-client) | 0.78 GB peak RSS on one small page; multi-page scans use more | venv size not recorded | `combined-env.md` |
| Ollama `qwen3:4b-instruct` (Q4_K_M, 4.0B) | 3.9 GB loaded at `num_ctx` 8192 | 2.5 GB | `model-tag.md` |
| Whole stack running together | about 5 GB for models; about 8 GB with FastAPI, embedded Qdrant, and OS and browser headroom | n/a | `combined-env.md` |

### Speed on the reference CPU

| Operation | Figure | Source |
|---|---|---|
| OCR, mobile models | about 3.5 s per page idle, 5.5 s under load; 20 pages about 111 s | `paddleocr.md` |
| OCR, medium models | about 60 s per page (not used) | `paddleocr.md` |
| LLM generation | about 8 tokens/s at `num_ctx` 8192 (13-token sample, rough) | `model-tag.md` |
| LLM cold load | about 11 s first call | `model-tag.md` |
| Embedding | about 200 ms per 500 to 1,000 character chunk; model load about 5 s | `embedding.md` |

## 6. Phase 3: classification and extraction

### Components

| Part | File | Role |
|---|---|---|
| Ollama client | `backend/app/services/ai/ollama_client.py` | One pooled `httpx.Client` to `OLLAMA_BASE_URL`. `generate_json` calls `/api/generate` with `format: json`, `temperature 0`, `num_ctx` from `OLLAMA_NUM_CTX` (8192), `keep_alive` and `think`. Timeouts, transport errors, non-2xx answers and malformed bodies raise `LlmUnavailable`. Prompts and replies are not logged. |
| Health probe | `OllamaClient.health` | `GET /api/tags`, true only on HTTP 200 within `HEALTH_PROBE_TIMEOUT_S`. Feeds the `ollama` entry of `GET /api/health`. |
| Warm-up | `backend/app/bootstrap/warmup.py` | At startup a daemon thread checks health, then sends a one-token generate call (120 s timeout) so the model is loaded. It never blocks startup and never raises. If it fails, the first real call loads the model. |
| Prompts | `backend/app/services/ai/prompts/` | Jinja2 templates `classify`, `extract_invoice`, `extract_receipt`, `extract_contract` (and `rag_answer`), rendered by `PromptRegistry`. Over-long OCR text is truncated to fit `num_ctx` minus a 1,024-token output budget (OI-24). |
| Classifier | `backend/app/services/ai/classify.py` | `OllamaClassifier` returns `(document_type, confidence)`. Confidence is clamped to 0.00 to 1.00. Empty text or a type outside invoice, receipt, contract gives `unclassified` with no confidence. An unparsable reply after one repair re-prompt raises `LlmUnavailable`. |
| Extractor | `backend/app/services/ai/extract.py` | `OllamaExtractor` parses the reply leniently (drops a `<think>` block and code fences, takes the first JSON object), re-prompts once if none is found, then validates. |
| Schemas | `backend/app/schemas/{invoice,receipt,contract,extraction}.py` | Per type: a Lenient model (all optional, unknown keys kept, nothing coerced) and a Strict model (`InvoiceSchema` and so on). `schema_for` and `lenient_for` look them up by type. |
| Extraction service | `backend/app/services/extraction_service.py` | Stores one `extraction_records` row per attempt. Writes `DATA_DIR/extracted/<document_id>.json` atomically, only for `succeeded`. A failed file save keeps the record and is noted on the job. `record_unavailable` stores the `failed` record after the last failed attempt. |
| Stages | `backend/app/services/stages/classification.py`, `extraction.py` | Stage bodies run by the job executor. They never set the document status. |
| Route | `POST /api/documents/{id}/extract` | See `docs/api.md`. 202, 404, 409, 422. Optional `document_type` override, accepted only from `NEEDS_REVIEW`. |

### Job and status flow

```mermaid
flowchart TD
    A["classification stage\nOllamaClassifier"] -->|"LlmUnavailable after retries"| F1["FAILED\nfailed_stage = classification"]
    A -->|"empty text, unclassified,\nor confidence < 0.80"| E["skip remaining stages\n(escalates_early)"]
    A -->|"classified, confidence >= 0.80"| B["extraction stage\nOllamaExtractor"]
    B -->|"LlmUnavailable after retries\n(failed record stored)"| F2["FAILED\nfailed_stage = extraction"]
    B -->|"succeeded"| V["validation stage"]
    B -->|"invalid or failed"| D
    V --> D["decide_escalation"]
    E --> D
    D -->|"no reason"| C["COMPLETED"]
    D -->|"one review_reason"| N["NEEDS_REVIEW"]
```

`decide_escalation(state, CONFIDENCE_THRESHOLD)` is the only place that chooses between COMPLETED and NEEDS_REVIEW. The first matching row wins:

| Order | Condition | `review_reason` |
|---|---|---|
| 1 | OCR text is empty | `empty_text` |
| 2 | Type is missing or `unclassified` | `unclassified` |
| 3 | `classification_confidence` is below `CONFIDENCE_THRESHOLD` (0.80) | `low_confidence` |
| 4 | Latest extraction status is missing, `invalid` or `failed` | `extraction_invalid` |
| 5 | A validation rule failed | `validation_failed` |

### Review reason versus error

| | NEEDS_REVIEW (review reason) | FAILED (error) |
|---|---|---|
| Cause | The model answered, but the answer is uncertain or unusable: empty text, unclassified, low confidence, invalid or unparsable extraction. | The work could not be done: Ollama unreachable, timeout, HTTP error, or a stage error, after `STAGE_MAX_RETRIES` retries. |
| Fields set | `review_reason`, `escalated=true`. `failed_stage` and `last_error` stay empty. | `failed_stage` (`classification` or `extraction` here) and `last_error`. `review_reason` stays empty. |
| Extraction record | `invalid` or `failed` status with `raw_output` and `error_details`. | A `failed` record holding the error text (extraction only). |
| Way forward | Review, or `POST /extract` (with an optional type override). | `POST /retry` resumes at `failed_stage`. |

So the extraction status `failed` on its own (no JSON after the repair re-prompt) is a review reason, while an unreachable model is the error `FAILED` with `failed_stage=extraction`. The two share the record status `failed`; the document status tells them apart.

### Lenient versus strict

- Lenient: what the model returned. All fields optional, unknown keys kept, no type coercion. Stored in `extraction_records.extracted_json` and the extracted file so a reviewer can see and fix it (D-LENIENT).
- Strict: the typed schema (`InvoiceSchema`, `ReceiptSchema`, `ContractSchema`) with required fields, `Decimal` amounts and `date` dates. The extractor checks the model output against it only to choose `succeeded` or `invalid`. It is also the gate for review approval (`NEEDS_REVIEW` to `APPROVED` needs strict-valid data).

### Time limits and truncation

Each extraction call is limited to `min(remaining job budget, EXTRACT_TIMEOUT_S)` (300 s). Known limitation: `CLASSIFY_TIMEOUT_S` (60) is defined in `Settings` but classification does not read it. The classification stage receives the remaining job budget (`JOB_BUDGET_S`, 1800) as its timeout, so a classification call is not limited to 60 s. Only `JOB_BUDGET_S` and `STUCK_JOB_S` bound it. Long text is truncated before the call. The cut is recorded in `error_details` (OI-24, `docs/decisions.md`).

## 7. Phase 4: validation and review

### Components

| Part | File | Role |
|---|---|---|
| Rules and parsers | `backend/app/services/ai/validate.py` | `RuleBasedValidator`, `parse_date`, `parse_money`, `build_duplicate_key`. Pure and deterministic; it never writes the status. |
| Duplicate lookup | `backend/app/repositories/duplicate_lookup_repo.py` | `SqlDuplicateLookup`, read-only. |
| Validation service | `backend/app/services/validation_service.py` | `select_validation_input`, `validate_document`. |
| Validation stage | `backend/app/services/stages/validation.py` | Pipeline stage after a succeeded extraction. |
| Review service | `backend/app/services/review_service.py` | `validate_submission`, `submit_review`. |
| Routes | `backend/app/api/routes_documents.py`, `routes_review.py` | `POST /validate`, `POST /review`, `GET /api/review-queue`. See `docs/api.md`. |
| UI | `frontend/src/pages/ReviewCenter.tsx` | Review Center. |

### Validation rules

Rules run in the listed order on the lenient data. A rule that raises is recorded as a fail ("cannot run: ...") and the others still run. Each `details` text is cut to 1,000 characters.

| Type | Rules |
|---|---|
| `invoice` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate`, `total_consistency` |
| `receipt` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate` |
| `contract` | `required_fields`, `date_validity`, `numeric_validity`, `duplicate` |

| Rule | Passes when | `details` on failure |
|---|---|---|
| `required_fields` | Every field that the Strict schema requires is present and not empty (None, blank string, empty list or object count as empty). | `missing or empty: a, b` |
| `date_validity` | Each present date field parses as a real calendar date. Invoice: `invoice_date`, `due_date`. Receipt: `transaction_date`. Contract: `effective_date`, `expiration_date`. Absent fields are left to `required_fields`. | `invalid date: a, b` |
| `numeric_validity` | Each present money value parses and lies in 0.00 to 999,999,999.99. Money fields: invoice `subtotal`, `tax_amount`, `total_amount`; receipt `total_amount`; contract `contract_value`; plus `amount` and `unit_price` of every row in invoice `line_items` and receipt `items`. | `invalid amount: total_amount (not a number), line_items[0].amount (out of range 0.00 to 999999999.99)` |
| `duplicate` | No earlier upload of the same type has the same normalised key (below). | `an earlier uploaded document has the same key`, or `unparseable key field: <field>` |
| `total_consistency` (invoice only) | Sum of line `amount` values plus `tax_amount` (0 if absent) equals `total_amount` within a tolerance of 0.01. Passes as not applicable when there is no `total_amount` or no line amount. | `expected 110.00, found 100.00, difference -10.00`, or `unparseable: <field>` |

`parse_date` accepts `YYYY-MM-DD` and `DD/MM/YYYY` (after trimming) and returns nothing for anything that is not a real date, such as `2024-02-30`. `parse_money` accepts a number or a string; it removes whitespace and commas, rejects booleans, NaN and infinity, and returns a `Decimal`.

Duplicate keys (text is trimmed, inner whitespace collapsed, case-folded; amounts rounded to cents; dates as ISO):

| Type | Key |
|---|---|
| `invoice` | `vendor_name`, `invoice_number`, `total_amount` |
| `receipt` | `merchant_name`, `document_number`, `total_amount` |
| `contract` | `parties` (list, order ignored), `effective_date` |

Only documents of the same type uploaded earlier count, ordered by `(uploaded_at, id)`. The later upload is therefore the one flagged, and the result does not change on unchanged data. The other document's data is its latest non-null review `corrected_json`, else its latest non-null `extracted_json`; documents without usable data or key are skipped. If a key field of the document being validated is missing or unparseable, the `duplicate` rule fails with `unparseable key field`; it does not pass.

### Validation input and the endpoint

`validation_service.select_validation_input` picks the latest non-null review `corrected_json`, else the latest non-null extraction `extracted_json`, else raises 409 "no extraction available". `POST /validate` returns 404 for an unknown document, 422 `DOCUMENT_NOT_ELIGIBLE` for an unclassified or NULL type, and 409 when there is no input. All three leave the data untouched. A run replaces the stored results, and a failing rule escalates to `NEEDS_REVIEW` only where the transition table permits it from the current status.

### Pipeline stage

The `validation` stage runs after the `extraction` stage when the latest extraction is `succeeded`. For `invalid` or `failed` extractions it returns `escalates_early` so that `decide_escalation` records `extraction_invalid`. The stage uses the same input selection, replaces the `validation_results` rows and commits, and never sets the status. The end-of-run `decide_escalation` then chooses `COMPLETED` or `NEEDS_REVIEW` (`validation_failed`).

### Review flow

```mermaid
flowchart TD
    R["POST /review"] --> C1{"status is NEEDS_REVIEW?"}
    C1 -->|"no"| X409["409 naming the status"]
    C1 -->|"yes"| C2{"body, type override,\nStrict schema,\nacknowledgements valid?"}
    C2 -->|"no"| X422["422 with fields"]
    C2 -->|"yes"| W["one transaction: review_records row,\nvalidation_results replaced,\ntype override applied"]
    W --> D{"failing rules not\nacknowledged?"}
    D -->|"none"| A["APPROVED"]
    D -->|"some"| N["stays NEEDS_REVIEW\nremaining_failures returned"]
```

- Strict gate: the data to approve (the submitted `corrected_json`, else the stored `extracted_json`) must pass the Strict schema before anything is written.
- The Validator is re-run on that data. Only non-data rules can be acknowledged, and today that is `duplicate`. Failures of `required_fields`, `date_validity`, `numeric_validity` and `total_consistency` must be fixed in `corrected_json`; they cannot be acknowledged away. An acknowledgement needs a non-blank reason and a rule that is currently failing.
- An unclassified or NULL-type document needs a `document_type` override (invoice, receipt or contract) and a `corrected_json`. The override sets `documents.document_type`, clears `classification_confidence` and is the only time the type changes in review; otherwise a `document_type` is rejected.
- `extraction_records.extracted_json` is immutable: a review writes only `review_records.corrected_json`.
- The `NEEDS_REVIEW` to `APPROVED` transition goes through `StatusTransitionService` after the review transaction commits.

### Lenient versus strict in validation

Validation rules work on lenient data, so a malformed value produces a readable rule failure instead of an exception. The Strict schema is used in two places only: `required_fields` takes its required field list from it, and the review submission must pass it before approval.

### Escalation

`decide_escalation` (section 6) gives `validation_failed` only when no earlier reason (empty text, unclassified, low confidence, invalid extraction) applies. `POST /validate` on a `COMPLETED` or `PROCESSING` document with a failing rule escalates the same way. A document already `NEEDS_REVIEW` or `APPROVED` keeps its status.

### Known risk OI-53

The validation input is the latest non-null review `corrected_json`, even when a later extraction exists. After a re-extraction, validation can therefore run against stale reviewed data. This is implemented as specified (Req 7.10, 7.11) and recorded in `docs/decisions.md` as an accepted risk.

### Review Center (UI)

`frontend/src/pages/ReviewCenter.tsx` shows a queue on the left (`GET /api/review-queue`, 50 per page, Previous and Next buttons, Next disabled when a page holds fewer than 50 items) and a panel for the selected document on the right. The panel shows the page image with page navigation, the extracted-field form, the type selector for re-extraction, and the validation failures with an acknowledgement control. It calls `POST /validate` when a document is opened. Approve sends `reviewer_status=approved` (no `corrected_json`); Save corrections is enabled after an edit and sends `corrected` with the edited JSON. For an unclassified document the chosen override type is sent as `document_type`. A 422 shows its `fields` next to the inputs, and a 200 shows the new status and the number of remaining failures. Escalated documents carry an "Escalated" badge.

## 8. Phase 5: indexing and search

### Components

| Part | File | Role |
|---|---|---|
| Chunker | `backend/app/services/chunking.py` | `chunk_pages` turns `(page_number, ocr_text)` pairs into chunks. |
| Embedder | `backend/app/services/ai/embed.py`, `backend/app/bootstrap/embedder.py` | `SentenceTransformerEmbedder`, one process-wide instance from `get_embedder`. |
| Vector store | `backend/app/services/ai/retrieve.py` (`QdrantVectorStore`), `backend/app/bootstrap/vectors.py` | Qdrant client wrapper and the shared `resolve_vector_store`. |
| Keyword index | `backend/app/db/migrations/versions/0008_chunks_fts.py`, `retrieve.py` (`KeywordIndex`) | FTS5 table `chunks_fts` over `document_chunks`. |
| Retriever | `retrieve.py` (`HybridRetriever`) | Keyword, semantic and hybrid search with the scoring below. |
| Indexer | `backend/app/services/indexing_service.py`, `backend/app/services/stages/indexing.py` | Fixed write order and failure handling. The stage runs after OCR and before classification. |
| Search service and route | `backend/app/services/search_service.py`, `backend/app/api/routes_search.py` | `POST /api/search`. `GET /api/documents/{id}/chunks` is in `routes_documents.py`. See `docs/api.md`. |
| UI | `frontend/src/components/documents/SearchPanel.tsx` | Search box on the Documents page. |
| Warm-up | `backend/app/bootstrap/warmup.py` | Optional vector warm-up (`VECTOR_WARMUP`). |

### Chunking

- Per page, text is split on blank lines (paragraphs), then on sentence ends (`.`, `!`, `?` and the full-width forms). Sentences are packed greedily into chunks of at most `CHUNK_MAX_CHARS` characters (default 500, D-CHUNK-500), joined with a single space.
- A chunk never spans two paragraphs or two pages (page-bounded). Only a sentence longer than the limit is hard-cut, preferably at whitespace. There is no overlap.
- `chunk_index` is document-wide: it starts at 0 and grows by 1 across all pages in page order. Empty or whitespace-only pages give no chunks. Only OCR pages with status `completed` are chunked.
- The function is pure and deterministic. `CHUNK_MAX_CHARS` is enforced by the chunker, not by the database schema.

### Embeddings

- `SentenceTransformerEmbedder` uses `sentence-transformers/all-MiniLM-L6-v2` (`EMBEDDING_MODEL`), 384 dimensions. The dimension is read from the model (`dim`), not hard-coded. Vectors are normalised.
- Lazy load: `torch` and `sentence_transformers` are imported, and the model is loaded, on the first call to `embed` or `dim`, never at import or startup (unless `VECTOR_WARMUP` is on). A load or encode error raises `EmbeddingError`.
- Offline: the model is loaded from the local cache with the Hugging Face offline flags set by `apply_offline_env` (`OFFLINE_MODE`). No chunk text leaves the machine.
- torch before paddle (D-TORCH-FIRST): on Windows, importing paddle before torch fails with WinError 127. The embedder imports `torch` first. With `OCR_ISOLATE_PROCESS=true` the OCR worker process owns paddle, so the backend process never imports it. In in-process OCR mode, `app.bootstrap.ocr` imports torch first.
- OI-45 (embedding input length): the model keeps at most 256 tokens of its input. The spike (`docs/spikes/embedding.md`) measured 100% truncation at 1,000 characters and 0% at 500, with a worst case of 236 of 256 tokens. That is why `CHUNK_MAX_CHARS` is 500. The embedder still logs a warning for any chunk above the token limit (advisory only; the tail of that chunk is not embedded, but the keyword index still sees all of it). If you raise `CHUNK_MAX_CHARS` or change the model, re-check the warning and recreate the collection when the dimension changes.

### Qdrant mode decision

D-26: Qdrant runs in embedded local mode (`QDRANT_LOCAL_PATH`). The core app needs no Qdrant server and no Docker (D-DOCKER-DEFER). Exactly one of `QDRANT_URL` and `QDRANT_LOCAL_PATH` must be set; `QDRANT_URL` selects server mode.

- `QdrantVectorStore` creates the collection `QDRANT_COLLECTION` (default `documind_chunks`) lazily on first use, with cosine distance and the embedder's dimension.
- Point id: `uuid5(namespace, "<document_id>:<chunk_index>")`, so re-indexing overwrites instead of duplicating.
- Payload per point: `document_id`, `page_number`, `chunk_index`, `document_type` (`unclassified` when none) and `chunk_text`. A reviewer type override updates `document_type` with `set_document_type`, best effort.
- Every client error is wrapped in `VectorStoreError`, which maps to `SEARCH_UNAVAILABLE` (503).
- Embedded mode locks its folder, so only one process can open it. `resolve_vector_store(app)` returns the one shared store: the injected stage bundle's store, then `app.state.vector_store`, else the lazy process-wide client from `get_vector_store`. The indexer, the search service and the warm-up all use it. `close_vector_store` runs at shutdown.
- `VECTOR_TIMEOUT_S` is not enforced by the Qdrant client in embedded local mode: the client in local mode takes no timeout and ignores the per-query one. The setting is only passed to the client in server mode. In both modes `HybridRetriever` waits at most `VECTOR_TIMEOUT_S` for the embed and vector query and then answers `SEARCH_UNAVAILABLE`. The worker thread it abandoned is not cancelled and runs on until the local call returns.

### Keyword index (FTS5)

Migration `0008_chunks_fts` creates `chunks_fts`, an external-content FTS5 table over `document_chunks` (`content_rowid='id'`, tokenizer `unicode61`). Triggers `document_chunks_ai`, `document_chunks_ad` and `document_chunks_au` keep it in sync on insert, delete (including cascade delete) and update, and the migration rebuilds the index for rows that already exist. The migration stops with a clear error if SQLite has no FTS5. See `docs/database.md`.

Query escaping (`fts_query`): the query is cut into `\w+` tokens, at most 32. Each token is double-quoted and the tokens are joined with `OR`. Words such as AND, OR, NOT and NEAR, and characters such as `*`, `^`, `:`, `-` and parentheses, are therefore plain text and cannot change the query structure. A query with no tokens returns no results.

### Search scoring

| Mode | Candidates | Score of a result |
|---|---|---|
| `keyword` | Top 50 chunks by `bm25()` over `chunks_fts` | The bm25 value is negated, then min-max normalised over those 50 candidates to 0 to 1. A single candidate, or equal scores, give 1.0. |
| `semantic` | Top 50 points by cosine similarity | `(cosine + 1) / 2`, clamped to 0 to 1. |
| `hybrid` | Union of both candidate sets, matched by `(document_id, chunk_index)` | `0.5 * keyword + 0.5 * semantic`. A chunk missing from one set gets 0 for that part. |

Results are sorted by score, highest first. Ties are broken by `document_id`, then `chunk_index`, both ascending. The first 10 are returned. A result carries the document's `original_filename`, page, chunk index, chunk text and score.

### `index_status` rules

| Mode | Uses `index_status`? |
|---|---|
| Keyword | No. It reads `document_chunks` and `chunks_fts` only, so it works with the vector store down, with the embedder missing and for `failed` documents. |
| Semantic | Excludes the vectors of documents whose `index_status` is `failed`, by a `must_not` filter on `document_id`. |
| Hybrid | Same exclusion for the vector part. The keyword hits of those documents stay in the results, with a semantic part of 0. |

An embedder or vector store error, or a timeout, in semantic or hybrid mode gives 503 `SEARCH_UNAVAILABLE` with no partial results, even in hybrid mode.

### Indexing order

SQLite is the source of truth. Qdrant is a derived index that can be rebuilt from it. The Indexer reads completed OCR pages only and writes in this order:

1. Chunk in memory (or load the stored chunks on a Retry at indexing).
2. One SQLite transaction (`BEGIN IMMEDIATE`) replaces the document's `document_chunks`. The triggers write the FTS rows. Commit.
3. Embed one vector per chunk, only after the commit.
4. Delete the document's points, then upsert one point per chunk.
5. Set `index_status='indexed'`, last, only after the upsert succeeded.

### Indexing failure table

| Failure point | Chunks and FTS rows | Vectors | `index_status` | Document status |
|---|---|---|---|---|
| Chunking or the SQLite transaction (steps 1 and 2) | Rolled back. The previous ones remain. | Unchanged | Not changed by this attempt | `FAILED`, `failed_stage=indexing`, after the stage retries |
| Embedding (step 3) | New chunks committed and kept | None written in this attempt | `failed` | `FAILED`, `failed_stage=indexing`, after the stage retries |
| Vector write (step 4) | New chunks committed and kept | Possibly the previous (stale) ones, or none | `failed` | `FAILED`, `failed_stage=indexing`, after the stage retries |
| Empty OCR text | Zero chunks | Untouched | `failed` (note "no text available") | Not an error: the run continues and `decide_escalation` gives `NEEDS_REVIEW` with `empty_text` |

Every error in the first three rows is raised as `IndexingError` (with its phase). The stage executor retries the stage up to `STAGE_MAX_RETRIES` times, each attempt limited by `INDEX_TIMEOUT_S`. If `index_status` cannot be recorded as `failed`, that is itself an `IndexingError` (phase `sqlite`).

### Retry at indexing

`POST /retry` on a document with `failed_stage=indexing` queues a job that starts at the `indexing` stage. OCR is not repeated. Because the job starts at `indexing`, the stage calls the Indexer with `reuse_chunks=True`. The stored chunks are reused as they are (rows and ids untouched, step 2 skipped). Chunks are created from the stored OCR text only when none are stored. Embedding, the vector delete and upsert, and `index_status` follow as in the normal order, which also removes any stale vector. Classification, extraction and validation then run. Automatic retries inside a job that started earlier re-run the whole order.

### Search flow

```mermaid
sequenceDiagram
    participant U as SearchPanel
    participant API as POST /api/search
    participant R as HybridRetriever
    participant DB as SQLite (chunks_fts, documents)
    participant E as Embedder
    participant Q as Qdrant
    U->>API: {query, mode}
    API->>API: validate (422 on a bad query or mode)
    API->>R: search(query, mode, 10)
    opt keyword or hybrid
        R->>DB: bm25 over chunks_fts, top 50
    end
    opt semantic or hybrid
        R->>DB: ids of documents with index_status = failed
        R->>E: embed(query)
        R->>Q: cosine search, top 50, excluding those ids
    end
    R->>R: normalise, combine, rank, keep 10
    R-->>API: hits (with original_filename)
    API-->>U: 200 plain array, or 503 SEARCH_UNAVAILABLE
```

### Search UI

`SearchPanel` (on the Documents page) has a text input, a mode selector (`keyword`, `semantic`, `hybrid`; default `hybrid`) and a Search button. An empty or blank query is stopped in the browser with the message "Enter a search query." and no request is sent. While a request runs it shows a spinner. Each result shows the filename (a link to the document page), page, chunk index, score to three decimals and a snippet of the first 240 characters. No results show "No results found." A 422 shows an "Invalid search query" message and a 503 shows "Search is unavailable right now", each with the server message and a Retry button. The panel calls the API only through `services/api.ts`.

### Vector warm-up

`VECTOR_WARMUP` (`false` in code, `true` in `backend/.env.example`) starts a daemon thread at startup that embeds the text "warm-up" and creates or opens the collection. The model load and the collection check then do not fall on the first search or index run. The thread never blocks startup and never raises; on failure it logs a warning and the first real use tries again. It uses the same shared embedder and `get_vector_store` as the rest of the app.
## Transition_Table

Document status changes only through `StatusTransitionService` (`backend/app/services/status_service.py`). A test (`tests/unit/test_transition_docs.py`) compares the table below with the `TRANSITIONS` constant. A self-transition is never permitted.

| From | Permitted targets |
|---|---|
| PENDING | PROCESSING |
| PROCESSING | COMPLETED, FAILED, NEEDS_REVIEW |
| NEEDS_REVIEW | APPROVED, PROCESSING, FAILED |
| FAILED | PROCESSING |
| COMPLETED | PROCESSING, NEEDS_REVIEW |
| APPROVED | PROCESSING |

```mermaid
stateDiagram-v2
    [*] --> PENDING: upload accepted
    PENDING --> PROCESSING: worker claims the upload job
    PROCESSING --> COMPLETED: all stages ok, all rules pass, indexed, no review needed
    PROCESSING --> NEEDS_REVIEW: decide_escalation returns (true, review_reason)
    PROCESSING --> FAILED: technical failure after retries, budget exceeded, startup sweep
    NEEDS_REVIEW --> APPROVED: review saved, strict valid, no unacknowledged failures
    NEEDS_REVIEW --> PROCESSING: POST /extract or POST /ocr; clears review_reason
    NEEDS_REVIEW --> FAILED: permitted by the table; no current flow uses it
    FAILED --> PROCESSING: POST /retry, POST /ocr, or POST /extract; clears failed_stage and last_error
    COMPLETED --> PROCESSING: re-run (POST /ocr or POST /extract)
    COMPLETED --> NEEDS_REVIEW: POST /validate finds a failing rule (validation_failed)
    APPROVED --> PROCESSING: re-run (POST /ocr or POST /extract)
```

### Who triggers each transition

| Transition | Triggered by | Condition |
|---|---|---|
| PENDING to PROCESSING | JobRunner worker (`claim`) | The upload job is picked up. This is the only transition made at claim time. |
| PROCESSING to COMPLETED | JobRunner end-of-run via `decide_escalation` | All stages succeeded, no failing rule, indexed, no review needed. Clears `failed_stage`, `last_error`, `review_reason`. |
| PROCESSING to NEEDS_REVIEW | JobRunner end-of-run via `decide_escalation` | Returns `(true, reason)` with reason `empty_text`, `unclassified`, `low_confidence`, `extraction_invalid`, or `validation_failed`. Sets `review_reason` and `escalated=true`. Never sets `failed_stage` or `last_error`. |
| PROCESSING to FAILED | JobRunner (technical failure after retries, or budget exceeded) and the startup sweep | Sets `failed_stage` and `last_error`. The audit entry carries `failed_stage`. |
| NEEDS_REVIEW to APPROVED | `ReviewService` | Strict valid and zero unacknowledged failures. `review_reason` is retained. |
| NEEDS_REVIEW to PROCESSING | `POST /extract` route (with or without `document_type` override) or `POST /ocr` route, in the same transaction that inserts the job | Clears `review_reason`. The audit entry keeps the previous one. |
| NEEDS_REVIEW to FAILED | None. The table permits it; no flow uses it. | Reserved. |
| FAILED to PROCESSING | `POST /retry`, `POST /ocr`, or `POST /extract` route, in the same transaction that inserts the job | Clears `failed_stage` and `last_error`. The audit entry keeps them. |
| COMPLETED to PROCESSING | `POST /ocr` or `POST /extract` route | Re-run. |
| COMPLETED to NEEDS_REVIEW | `ValidationService` via `decide_escalation` | `POST /validate` finds a failing rule: `review_reason=validation_failed`, `escalated=true`. |
| APPROVED to PROCESSING | `POST /ocr` or `POST /extract` route | Re-run. |

For a standalone `POST /validate` on a document with no permitted route to NEEDS_REVIEW (APPROVED, PROCESSING, FAILED, PENDING), results are stored and the status stays unchanged.

## 9. Phase 6: chat (RAG)

### Components

| Part | File | Role |
|---|---|---|
| Route | `backend/app/api/routes_chat.py` | `POST /api/chat` and `GET /api/chat/history`. See `docs/api.md`. |
| Service | `backend/app/services/rag_service.py` | `ask`: validates the question, checks the conversation, retrieves, generates, maps citations, stores the pair. |
| RAG stage | `backend/app/services/ai/rag.py` (`OllamaRag`, `map_citations`) | Builds the prompt from the retrieved chunks, calls Ollama, parses the reply. |
| Prompt | `backend/app/services/ai/prompts/` (`rag_answer`) | Numbered context and the JSON reply format. |
| Repository | `backend/app/repositories/chat_repo.py` | Conversations, message pairs and citations. Tables in `docs/database.md`. |
| UI | `frontend/src/pages/Chat.tsx`, `frontend/src/hooks/useChat.ts` | Calls the API through `services/api.ts`; request timeout `VITE_CHAT_TIMEOUT_MS`. |

### RAG flow

```mermaid
sequenceDiagram
    participant U as Chat page
    participant API as POST /api/chat
    participant S as rag_service.ask
    participant R as HybridRetriever
    participant L as OllamaRag (Ollama)
    participant DB as SQLite (chat_*)
    U->>API: {question, conversation_id?}
    API->>S: ask(...)
    S->>S: validate question (422), check conversation (404)
    S->>R: search(question, hybrid, 5)
    R-->>S: up to 5 chunks (503 SEARCH_UNAVAILABLE on failure)
    alt no chunks
        S->>S: refusal text, no citations
    else chunks found
        S->>L: question + numbered chunks, CHAT_TIMEOUT_S
        L-->>S: answer + used_chunk_indices (502 LLM_UNAVAILABLE on failure)
        S->>S: map indices to citations
    end
    S->>DB: one transaction: conversation if new, user message, assistant message, citations
    S-->>API: answer, citations, conversation_id
    API-->>U: 200
```

### Grounded answers and refusal

- Retrieval uses only the current question: a hybrid search (section 8) that keeps the top 5 chunks. Earlier messages of the conversation are stored and shown in the history but are not sent to the model and are not evidence.
- The prompt lists the chunks as numbered context, starting at 1. The model replies with JSON `{"answer": "...", "used_chunk_indices": [...]}`. The parser also accepts the key `used_context`. A reply that is not a JSON object with a string `answer` gets one repair re-prompt; after that it raises `LlmUnavailable`.
- Refusal: the answer is exactly `The documents do not contain the answer.` when the search returns no chunks, when the model itself answers with that text, or when none of the claimed indices is a valid citation. A refusal has no citations, returns 200 and is stored like any other answer.
- The model is told to answer from the context only. The code does not check the answer text against the chunks; the guarantee is that every returned citation points to a chunk that was retrieved for this question.

### Citations

`used_chunk_indices` are 1-based positions in the numbered context. The code ignores anything that is not an integer within 1 to the number of retrieved chunks (booleans included). Valid hits are deduplicated by `(document_id, page_number)` in first-claim order and capped at 5 (`MAX_CITATIONS`). Each citation carries `document_id`, `original_filename` and `page_number`. The page number is the chunk's page and is 1-based like the page image route.

### Failure behaviour

| Failure | Response | Stored |
|---|---|---|
| Invalid question | 422 `VALIDATION_ERROR` | Nothing |
| Unknown `conversation_id` | 404 `NOT_FOUND` | Nothing |
| Embedder or vector store failure in the retrieval | 503 `SEARCH_UNAVAILABLE` | Nothing |
| Ollama unreachable, error, timeout (`CHAT_TIMEOUT_S`) or unparsable reply | 502 `LLM_UNAVAILABLE` | Nothing |

A new conversation is created only together with its first message pair, after generation succeeded. If the database write fails, it is rolled back.

### Known limitation: Ollama request queueing

All LLM calls go to one local Ollama instance with `OLLAMA_NUM_PARALLEL` left at 1 (see `docs/spikes/model-tag.md`; the value was assumed, not measured). On a CPU-only machine, requests then run one after another or share the cores. A chat question sent while a pipeline job is classifying or extracting waits for that call to finish, and can take longer than `CHAT_TIMEOUT_S`. It then fails with 502 `LLM_UNAVAILABLE` and nothing is stored. Retrying after the job ends works. The app has no priority queue between chat and the pipeline. The 8 tokens/s measured generation speed (section 5) also means long answers use much of the 60 s default.

## 10. Phase 7: workflow agent

### Components

| Part | File | Role |
|---|---|---|
| Agent | `backend/app/services/ai/agent.py` | `SimpleAgent.next_stage(DocumentState)` picks the next stage name, or `None` for the decision step. Pure and instant. `decide_escalation` is the single escalation decision (section 6). |
| Agent runner | `backend/app/services/agent_runner.py` | `run_agent` loops: ask the agent, run the chosen stage body, repeat until the agent returns `None`, then apply the decision. `make_agent_executor` builds the executor for `JobRunner`. |
| Pipeline | `backend/app/services/pipeline.py` | `_run` delegates to `run_agent` with `SimpleAgent(CONFIDENCE_THRESHOLD)`. `pipeline._decide` applies `decide_escalation` and the final transition. `stage_timeout` and `reset_for_start` are shared with the runner. |
| Job service | `backend/app/services/job_service.py` | `resume_plan(start_stage)` and `PIPELINE_ORDER`. |

The agent only chooses a stage name. Stage logic stays in the stage modules, retries and timeouts stay in `StageExecutor`, and every status change goes through `StatusTransitionService`. The agent never writes the status.

### Agent decision table

`DocumentState.completed_stages` lists the stages that already ran in this job. A Retry starts at its `start_stage`, so `run_agent` marks every stage before it in `PIPELINE_ORDER` (`preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`) as completed (`job_service.resume_plan`, Req 23.10). Decisions use `completed_stages`, not outcomes stored by earlier runs. `SimpleAgent.next_stage` returns the first matching row:

| Order | Condition | Next stage |
|---|---|---|
| 1 | `preprocessing` not completed | `preprocessing` |
| 2 | `ocr` not completed | `ocr` |
| 3 | `indexing` not completed | `indexing`, whatever the later outcomes are. With empty text the stage records `index_status=failed`. |
| 4 | `classification` not completed | `classification`, also with empty text (the stage records the outcome). |
| 5 | Classification escalates (`empty_text`, `unclassified`, `low_confidence`) | none: skip extraction and validation, go to the decision step. |
| 6 | `extraction` not completed | `extraction` |
| 7 | Extraction status is not missing, `invalid` or `failed`, and `validation` not completed | `validation` |
| 8 | Otherwise | none: decision step. |

A stage with no registered body is recorded as `skipped`. If the agent returns an unknown or repeated stage, the run ends in FAILED at the current stage.

### Escalation

After the loop (or after a stage returns `escalates_early`), `pipeline._decide` calls `decide_escalation(state, CONFIDENCE_THRESHOLD)` once. There are five review reasons, first match wins (table in section 6): `empty_text`, `unclassified`, `low_confidence`, `extraction_invalid`, `validation_failed`. No reason means COMPLETED. A reason gives NEEDS_REVIEW with `review_reason` and `escalated=true`. `index_status` and technical failures are not inputs, so an indexing failure is FAILED, never a review reason.

`ESCALATION_BUDGET_S` is 5 s (Req 14.3). `run_agent` measures the decision step, stores it in `ctx.state["escalation_s"]` and logs `agent.escalation_slow` as a warning when it takes longer. The limit is measured and logged, not enforced.

### Retry policy

There is one retry mechanism: `StageExecutor.run_stage_with_retry`, used by the agent runner as by the earlier pipeline.

| Item | Behaviour |
|---|---|
| Attempts | 1 + `STAGE_MAX_RETRIES` (default 3). Backoff before each retry: 1 s, 2 s, 4 s. |
| Permanent errors | `PermanentStageError` is not retried. |
| Per-attempt timeout | `min(stage timeout, remaining job budget)`. Stage timeout is `INDEX_TIMEOUT_S` (120) for indexing and `JOB_BUDGET_S` for the others. The stage bodies apply their own limits inside it: `OCR_PAGE_TIMEOUT_S` (60) per page and `EXTRACT_TIMEOUT_S` (300) per extraction call. Classification applies no limit of its own: `CLASSIFY_TIMEOUT_S` is defined but unused (known limitation), so a classification attempt gets the remaining job budget. |
| Job budget | `JOB_BUDGET_S` (1800), stored as `deadline_at` at claim. When it is used up, the stage fails with "Job budget of N s exceeded". A backoff longer than the remaining budget also ends the run. |
| Heartbeat and watchdog | Each attempt and each OCR page refreshes `heartbeat_at`. `JobWatchdog` (every 30 s) fails running jobs past `deadline_at` or without a heartbeat for `STUCK_JOB_S` (720). The heartbeat is refreshed at each attempt start and each OCR page, not during an LLM call, so `STUCK_JOB_S` must stay above two `EXTRACT_TIMEOUT_S` calls (extraction plus one repair re-prompt); see D-CPU-TIMEOUTS. |
| Fencing | Writes of a job that is no longer `running` are discarded, so a late worker cannot overwrite a watchdog failure. |
| Terminal failure | `fail_job` marks the job failed and moves the document PROCESSING to FAILED with `failed_stage` and `last_error`. A stage outcome with `ok=false` and an unexpected exception in `run_agent` take the same path. |

`POST /api/documents/{id}/retry` creates a job with `start_stage=failed_stage`. Earlier stages count as completed, and every stage from there on runs in pipeline order, then the decision.

### Audit

Each accepted transition writes one `audit_log` row through `StatusTransitionService`: previous and new state, actor, reason, `job_id`, and `failed_stage` or `review_reason` where the transition has one. Rejected transitions write nothing. See `docs/database.md`.

### Verified recovery scenarios

Rows 1a to 9 of the design's recovery table (section 23) are verified by `tests/integration/test_recovery_scenarios_phase2.py` to `_phase5.py`. `tests/integration/test_recovery_transition_table.py` maps each row to its scenario tests, re-runs them while capturing every `audit_log` insert, and checks that every captured transition is in `TRANSITIONS`, none goes to PENDING, there is no PENDING to FAILED, and the transition table in this file equals `TRANSITIONS`.

| Row | Scenario | Result | Test module |
|---|---|---|---|
| 1a | Backend stopped while a job was running (startup sweep) | FAILED at the job's stage, "Interrupted by backend restart"; Retry resumes there | phase2 |
| 1b | Queued job of a PENDING document at startup | Stays PENDING, job queued again | phase2 |
| 2 | Classification technical failure | FAILED, `failed_stage=classification`; Retry reuses OCR and index data | phase3 |
| 3a | Extraction technical failure | FAILED, `failed_stage=extraction`, a `failed` extraction record; Retry adds a new record | phase3 |
| 3b | Invalid extraction output | NEEDS_REVIEW, `extraction_invalid`; correct with `POST /review` or re-run `POST /extract` | phase3, phase4 |
| 4a | OCR failed on every page | FAILED at `preprocessing` (no page rendered) or `ocr`; original kept | phase2 |
| 4b | OCR failed on some pages | Run continues; the decision gives COMPLETED or NEEDS_REVIEW | phase2 |
| 5 | Indexing failure (embedder or vector store) | FAILED, `failed_stage=indexing`, `index_status=failed`; keyword search still works; Retry reuses stored chunks | phase5 |
| 6 | Queue full | 429 `QUEUE_FULL`, nothing stored | phase2 |
| 7a | Stuck job (budget or no heartbeat) | FAILED at the running stage by the watchdog; late writes discarded | phase2 |
| 7b | Stage timeout on every attempt | FAILED at that stage after the retries | phase2 |
| 8 | Delete while PROCESSING | 409, nothing removed | phase2 |
| 9 | Wrong-status request (review, retry, extract override) | 409 naming the status, no change | phase2, phase3, phase4 |

### Escalation badge (UI)

`frontend/src/components/documents/EscalatedBadge.tsx` shows an informational badge for documents with `escalated=true`, with the `review_reason` as text. It is used in the Review Center queue and detail header and in the Documents list (`DocumentTable.tsx`), next to the status badge. It reads the API fields only and changes no behaviour.

## 11. Phase 8: deployment, Compose and port bindings

Two supported ways to run the stack. Details and commands are in `deployment/README.md`.

| Fact | Native path (default) | Compose stack (`deployment/docker-compose.yml`) |
|---|---|---|
| Backend | Uvicorn on `127.0.0.1:8000`, one process | Image `documind-backend:local`, one Uvicorn worker. Binds `0.0.0.0` inside the container; published as `127.0.0.1:8000:8000`. |
| Vector store | Embedded Qdrant, `QDRANT_LOCAL_PATH` (D-26). No Qdrant server. | Qdrant server `qdrant/qdrant:v1.20.2`, `QDRANT_URL=http://qdrant:6333` (server mode), published as `127.0.0.1:6333:6333`. `QDRANT_LOCAL_PATH` is set empty, because exactly one of the two may be set. |
| Ollama | On the host, `http://127.0.0.1:11434` | Default: the host Ollama through `http://host.docker.internal:11434` (`extra_hosts: host.docker.internal:host-gateway`). With `--profile ollama` an `ollama/ollama:0.40.16` container is added (published as `127.0.0.1:11434:11434`); set `DOCUMIND_OLLAMA_URL=http://ollama:11434` before `up`. |
| Data | `DATA_DIR` (default `./data`) | Named volumes: `documind_data` (SQLite and uploads), `qdrant_storage`, `model_cache` (embedding and OCR models), `ollama_models` (`ollama` profile only). |
| Migrations | `python -m alembic upgrade head` | `docker compose run --rm backend alembic upgrade head`, run once and after upgrades. The app never migrates on startup. |
| Models | Downloaded to the local caches | Not baked into the image. Downloaded once into `model_cache`; the container runs offline (`OFFLINE_MODE=true`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`). |

Every published port (8000, 6333, 11434) is bound to `127.0.0.1` only, so nothing is reachable from the network (Req 15.8). Ollama and Qdrant are never to be published or tunnelled; only the backend port can be, through the optional Cloudflare Tunnel with `REMOTE_MODE=true` and `API_AUTH_TOKEN`. There is no `depends_on`: a failing service leaves the others running. The Compose stack has a container health check on `GET /api/health`. The frontend is built separately (`VITE_API_BASE_URL`, read at build time) and is not part of the Compose stack.

## 12. Deliberate departures

The full record is `docs/decisions.md`. This list collects the departures from the Blueprint and from the original design text.

| Departure | Decision rows (`docs/decisions.md`) |
|---|---|
| pypdfium2 replaces PyMuPDF for rendering, page count and encrypted or corrupt detection (avoids AGPL). | D-PDFIUM, D-PDFIUM-LICENSE, D-PDF-ERR |
| Qdrant runs embedded (`QDRANT_LOCAL_PATH`) for the native app. Docker and Compose were deferred in Phase 1; the optional Compose stack uses a Qdrant server. | D-26, D-DOCKER-DEFER, D-26b, D-COMPOSE |
| LangGraph is not adopted. `SimpleAgent` plus `agent_runner` meets the agent requirements without a new dependency. LangChain is not used either. | D-AGENT-LANGGRAPH, D-AGENT-WIRING, D-28 |
| Axios in `frontend/src/services/api.ts` instead of a `fetch` wrapper. | D-AXIOS |
| Lenient extraction storage; strict schemas only for review approval. | D-LENIENT |
| Chunk size 500 characters instead of 1000. | D-CHUNK-500 |
| `GET /api/chat/history` returns `ChatConversation[]`, not `ChatMessage[]` as design.md line 192 says. design.md amendment pending. | D-CHAT-HISTORY |
| Extra endpoints (page image, `retry`, `ocr`, `GET /api/documents/{id}/jobs`), extra tables (`processing_jobs`, `audit_log`, `chat_*`) and extra `documents` columns. | D-14-endpoints, D-RETRY, D-ASYNC, D-06-chat, D-05 |
| `deployment/scripts/smoke.ps1` and `backend/.dockerignore` are outside the Req 19.4 file allow-list. The layout test allows each as a named exception; `requirements.md` amendments are pending. | D-LAYOUT-SMOKE, D-LAYOUT-DOCKERIGNORE |
| Timeout defaults raised for CPU-only machines: `EXTRACT_TIMEOUT_S` 300, `JOB_BUDGET_S` 1800, `OCR_PAGE_TIMEOUT_S` 60, and `STUCK_JOB_S` 720. | D-CPU-TIMEOUTS |
| wrangler is documentation-only, not a dependency. | D-WRANGLER |
| One persistent OCR worker process with a separate startup timeout (`STARTUP_TIMEOUT_S`, 180 s, not a setting). | D-OCR-WORKER |
| The 5 s escalation budget is measured and logged, not hard-enforced. | D-ESCALATION-BUDGET |

Known limitations (not departures): `CLASSIFY_TIMEOUT_S` is unused by classification (section 6); OI-24 (long OCR text is truncated before extraction); OI-53 (an older review beats a newer extraction as validation input); `OLLAMA_NUM_PARALLEL` is unmeasured (OI-PARALLEL).
