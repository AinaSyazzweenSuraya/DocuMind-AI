# DocuMind AI: Architecture

Source: `design.md` section 1, adjusted for the approved Phase 1 decisions in `docs/decisions.md` and the spike results in `docs/spikes/`.

## 1. Phase 1 adjustments to the design

| Area | Design text | Approved Phase 1 decision |
|---|---|---|
| Qdrant | Port 6333 or local mode | Embedded local mode via `QDRANT_LOCAL_PATH` (D-26). No Qdrant server and no HTTP link. |
| Docker | Local machine / Docker, Compose | Deferred (D-DOCKER-DEFER). The core app runs natively. D-26b stays pending. |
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
| Backend to Qdrant | In-process (embedded local mode) | none | Sync call from worker or request thread | Singleton client on `QDRANT_LOCAL_PATH`; 5 s search timeout (Req 10.8). Embedded mode allows one process to open the path. |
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

Each classification call uses `CLASSIFY_TIMEOUT_S` (60) and each extraction call `EXTRACT_TIMEOUT_S` (120), both inside `JOB_BUDGET_S`. Long text is truncated before the call. The cut is recorded in `error_details` (OI-24, `docs/decisions.md`).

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
