# Design Document: DocuMind AI

## Status

**Approved, with open items.** This design is derived from `requirements.md`, which restates the DocuMind AI Project Blueprint. The design corrections listed in the Technical Decisions table (§19) are **Approved**. Four decisions stay **Open - decided during spikes**: D-18 (model tag), D-19 (embedding model), D-26 (Qdrant mode), D-26b (Docker Desktop eligibility). Four further decisions are marked **Open until spike recorded** because they depend on the technical spikes of Requirement 20.16: D-PDFIUM-LICENSE (OI-48), D-PADDLE-OFFLINE (OI-49), D-PDF-ENCRYPTED (OI-50), and D-DISPLAY (OI-51); see §24. Open Items OI-01..OI-54 in requirements.md that are not marked "Resolved" there remain open; where this design needs a value for one of them, the value is a proposed default recorded in §19 and is not a change to requirements.md. Nothing here overrides or edits acceptance criteria. Where the design adds something not in the Blueprint (for example a jobs table), it is labeled **[ADDITION]**.

Platform note: the development machine is Windows with PowerShell, and the workspace path `d:\DocuMind AI` contains a space with no Git repository yet (OI-47). PaddleOCR Windows/Python compatibility (OI-17) and Docker Desktop eligibility (D-26b) are verified in spikes, not assumed. The design does not install or run anything.

Section numbering note: the "Correctness Properties" heading below is §16. It is left unnumbered in the heading so the template section names stay exact. Cross-references in this document use "§16 (Correctness Properties)" or "Property N".

---

## Overview

DocuMind AI is a local-first document intelligence platform: a React/TypeScript frontend and a FastAPI backend that turn uploaded PDFs and images into searchable, structured, and chat-queryable data. It uses local OCR (PaddleOCR), a local LLM (Ollama, Qwen-family model, tag chosen in a spike), local embeddings (Sentence Transformers), a local vector store (Qdrant), and deterministic Python validation, at zero recurring cost and with no document content leaving the machine (except through the opt-in Cloudflare exception of Req 18.3).

Key approved design shifts since the first draft:

- Six uppercase document statuses (PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED) changed only through one guarded function (§7.3).
- Escalation is the boolean `documents.escalated`, not a status. `failed_stage`, `last_error`, `review_reason`, and `index_status` are stored on the document. A review reason (`low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`) is never an error: NEEDS_REVIEW never carries `failed_stage` or `last_error`, and only technical failures produce FAILED (§7.3).
- A FAILED document is recovered by `POST /api/documents/{id}/retry`, which resumes at `failed_stage` without repeating earlier successful stages (§3.5.1). A reviewer resolves NEEDS_REVIEW through `POST /api/documents/{id}/extract` with an optional `document_type` override, or through the review request (§7.4).
- Indexing writes chunks and FTS rows to SQLite in one transaction first, then embeddings, then Qdrant, so keyword search never depends on vectors (§9).
- Every tunable limit is a documented setting with a default and a rationale (§3.3). `MAX_CONCURRENT_JOBS` is the only name for the worker pool size.
- Lenient storage of LLM output and strict schemas only for corrected or approved JSON (§6.3, §7).
- Asynchronous background jobs on one bounded worker, with 202 plus polling for long operations and synchronous chat (§3.5).
- pypdfium2 replaces PyMuPDF; the project license is MIT.
- Upload limits (`MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`), a resource gate, and a token rule that does not depend on client address.
- Tests are mandatory and live tests are opt-in by marker (§15).

This document covers numbered areas §1-§25, a Technical Decisions log (§19), a Recovery Scenarios table (§23), a Technical Spikes section (§24), and 58 correctness properties in the Correctness Properties section (§16).

## Architecture

See §1 for the component diagram, pipeline data flow, and communication summary.

## 1. Overall System Architecture

### 1.1 Component Diagram

```mermaid
flowchart TB
    subgraph Client["Browser (localhost:5173 or Cloudflare Pages)"]
        FE["Frontend SPA\nReact + TS + Vite + Tailwind"]
    end

    subgraph Host["Local Machine / Docker"]
        subgraph BE["Backend: FastAPI + Uvicorn (port 8000, single process)"]
            API["API Routes"]
            SVC["Services Layer"]
            REPO["Repositories (SQLAlchemy)"]
            AI["services/ai/*\n(OCR, Classify, Extract, Validate,\nEmbed, Retrieve, RAG, Agent)"]
            ST["StatusTransitionService\n(only writer of documents.status)"]
            JOBS["JobRunner: bounded worker pool [ADDITION]"]
        end
        DB[("SQLite WAL\ndocumind.db")]
        FILES[("DATA_DIR\nuploads, processed,\nextracted, evaluation")]
        OLLAMA["Ollama (host, port 11434)\nQwen-family ~4B quantized"]
        QDRANT[("Qdrant (port 6333 or local mode)\ncollection: documind_chunks")]
    end

    FE -->|"HTTP JSON via services/api.ts\n(fetch, blob for images)"| API
    API --> SVC
    SVC --> REPO
    SVC --> AI
    SVC --> ST
    REPO --> DB
    ST --> DB
    SVC --> FILES
    AI -->|"HTTP :11434"| OLLAMA
    AI -->|"HTTP :6333 or local path"| QDRANT
    JOBS --> SVC
    API -.->|"enqueue (202)"| JOBS
```

### 1.2 Pipeline / Data Flow

Pipeline order follows the Blueprint, with one approved adjustment from Req 14.1: indexing runs as soon as OCR text exists, independent of classification, validation, or review. Escalation decisions are collected and applied once, at the end of a run, by the single decision function (§7.3), which returns whether to escalate and the `review_reason`. A technical failure of any stage (including classification) ends the run in FAILED with `failed_stage` and is recovered by Retry (§3.5.1).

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
    API-->>U: 201 {document, duplicate:false} (Req 1.2, 21.3)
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
    AG->>ST: PROCESSING -> COMPLETED, or NEEDS_REVIEW (escalated=true, review_reason set)
    Note over Q,ST: technical error after retries: PROCESSING -> FAILED with failed_stage, last_error. User recovery: POST /retry (FAILED -> PROCESSING)
    loop every POLL_INTERVAL_MS (default 2 s) while PENDING or PROCESSING
        U->>API: GET /api/documents/{id}
    end
```

### 1.3 Communication Summary

| Link | Protocol | Port | Sync/Background | Notes |
|---|---|---|---|---|
| Browser to Backend | HTTP/JSON | 5173 to 8000 | Sync request/response | All calls through `services/api.ts` (Req 12.2); page images fetched as blobs (Req 12.9) |
| Backend to Ollama | HTTP (Ollama REST) | 11434 | Sync call from a worker thread; chat from a request thread | Singleton client with warm-up (§5) |
| Backend to Qdrant | HTTP, or local mode | 6333 | Sync call from worker or request thread | Singleton client; 5 s search timeout (Req 10.8) |
| Backend to SQLite | SQLAlchemy in-process | file | Sync | WAL, `busy_timeout` 5000 ms (§8.7); one session per stage (§3.5) |
| Backend to file store | Local filesystem | n/a | Sync | Paths stored relative to `DATA_DIR` |
| JobRunner to stages | In-process calls | n/a | **Background** | Upload and trigger endpoints return before heavy work (Req 21.3) |

**Sync vs background (resolves OI-15, Approved D-15):** OCR, classification, extraction, indexing, and re-runs are asynchronous jobs: the trigger returns 202 with a job id, and the frontend polls. `POST /api/chat` stays synchronous with `CHAT_TIMEOUT_S`. See §3.5 for why a bounded `ThreadPoolExecutor` replaced plain `BackgroundTasks`.

---

## Components and Interfaces

§2-§7 cover the Frontend, Backend, OCR, LLM integration, classification and extraction, and validation and review components and their interfaces.

## 2. Frontend Architecture

### 2.1 Pages (Req 12.1)

| Page | Route | Purpose |
|---|---|---|
| Dashboard | `/` | Counts per status (all six), per type, and awaiting review (Req 12.4) |
| Documents | `/documents` | List, upload, delete (Req 2) |
| DocumentDetails | `/documents/:id` | Per-page OCR text and failures; for FAILED: `failed_stage`, `last_error`, job status, and a **Retry** control (Req 4.7, 12.10); for NEEDS_REVIEW: `review_reason` shown as a reason, not an error (Req 12.11); extraction, validation, review entry point (Req 2.3) |
| ReviewCenter | `/review` | Queue of NEEDS_REVIEW documents, 50 per page, oldest first (Req 8.1); side-by-side form, `review_reason`, validation failures, and the **display** page image (Req 8.2); for `low_confidence`, `unclassified`, and `empty_text` a document-type selector with an "Extract as this type" control that calls `POST /extract` with `document_type` (Req 8.15) |
| Chat | `/chat` | RAG conversation with citations (Req 11.6) |

The navigation element is visible on every page. `DocumentDetails` has no nav link and is reached from Documents or ReviewCenter (Req 12.1).

### 2.2 Component Sketch

```
frontend/src/
  pages/        Dashboard.tsx Documents.tsx DocumentDetails.tsx ReviewCenter.tsx Chat.tsx
  components/   NavBar.tsx StatusBadge.tsx DocumentTable.tsx UploadDropzone.tsx
                OcrPageViewer.tsx          // page image (blob URL) + text side by side
                JobStatusPanel.tsx         // FAILED: failed_stage, last_error, job status, Retry button; NEEDS_REVIEW: review_reason + job status (Req 4.7, 12.10, 12.11, 18.4)
                DocumentTypeSelector.tsx   // {invoice, receipt, contract} + extract control for low_confidence, unclassified, empty_text (Req 8.15)
                ExtractionFieldForm.tsx    // editable fields, document_type override, acknowledgements
                ValidationIssueList.tsx CitationList.tsx ChatMessage.tsx
                LoadingSpinner.tsx ErrorBanner.tsx
  services/     api.ts types.ts
  state/        useDocuments.ts useDocument.ts useReviewQueue.ts useChat.ts usePolling.ts
  App.tsx main.tsx
frontend/.env.example   // every VITE_* variable: VITE_API_BASE_URL, VITE_REQUEST_TIMEOUT_MS, VITE_CHAT_TIMEOUT_MS, VITE_POLL_INTERVAL_MS=2000 (Req 18.5, 24.2)
```

### 2.3 `services/api.ts` Interface (pseudocode)

```ts
// The ONLY module allowed to call the Backend (Req 12.2). No XMLHttpRequest, EventSource, or img src to the Backend.
export interface ApiError { status: number; code: string; message: string; fields?: Record<string,string>; }

export async function uploadDocument(file: File): Promise<UploadResult>;          // DocumentRecord + duplicate flag
export async function listDocuments(params?: { page?: number; pageSize?: number }): Promise<DocumentRecord[]>;
export async function getDocument(id: string, opts?: { includeBoxes?: boolean }): Promise<DocumentDetail>;
export async function deleteDocument(id: string): Promise<void>;                    // 409 while PROCESSING
export async function extractDocument(id: string, opts?: { documentType?: "invoice" | "receipt" | "contract" }): Promise<JobAccepted>;
                                                                                    // 202 {job_id, status}; documentType = override, valid only from NEEDS_REVIEW (409 otherwise)
export async function retryDocument(id: string): Promise<JobAccepted>;              // POST /retry, 202; 409 names the current status when not FAILED
export async function triggerOcr(id: string): Promise<JobAccepted>;                 // 202 {job_id, status}
export async function getJob(jobId: string): Promise<JobStatus>;
export async function listDocumentJobs(id: string): Promise<JobStatus[]>;
export async function validateDocument(id: string): Promise<ValidationResult[]>;
export async function submitReview(id: string, body: ReviewSubmission): Promise<ReviewResponse>;
export async function getPageImage(id: string, page: number, variant?: "display" | "ocr"): Promise<string>;
                                                                                    // fetch (bearer header) -> blob -> object URL; default variant "display"; 404/422 mapped to ApiError
export async function search(body: SearchRequest): Promise<SearchResult[]>;
export async function chat(body: ChatRequest): Promise<ChatResponse>;               // per-call timeout override
export async function getHealth(): Promise<HealthStatus>;
export async function getChunks(documentId: string): Promise<ChunkRecord[]>;
export async function getReviewQueue(page?: number): Promise<DocumentRecord[]>;
export async function getDashboardStats(): Promise<DashboardStats>;
export async function getChatHistory(conversationId?: string): Promise<ChatMessage[]>;
```

One `fetch`-wrapping client provides: base URL from `VITE_API_BASE_URL`, a default timeout of 30 s (`VITE_REQUEST_TIMEOUT_MS`, Req 12.5) with a per-call override (`chat` uses `VITE_CHAT_TIMEOUT_MS`, default `CHAT_TIMEOUT_S` + 10 s so the backend error arrives before the browser aborts), typed `ApiError` mapping, no automatic retry (manual retry control), and a bearer token read from `sessionStorage` when the user has entered one (§14.1). The token is never baked into the build because a Cloudflare Pages bundle is public. The api module sends `Authorization` on every call, including the image fetch.

### 2.4 State / Data Fetching Approach

- No global state library. Each page owns its data through small hooks built on a thin fetch wrapper (`useAsync`). Hooks expose `{ data, isLoading, error, refetch }`; `isLoading` drives the loading indicator (removed within 500 ms, Req 12.6) and `error` drives `ErrorBanner` with a retry button (Req 12.5).
- **Polling (Req 12.8, 24.1, 24.4, Approved D-OI34-poll):** `usePolling` calls `getDocument` every `POLL_INTERVAL_MS`, read in the Frontend as the build-time variable `VITE_POLL_INTERVAL_MS` (default 2000 ms), while the status is PENDING or PROCESSING. A value that is not a positive integer falls back to 2000 ms and logs `console.warn("VITE_POLL_INTERVAL_MS is invalid; using 2000")` naming the variable (Req 24.4); the frontend never fails to start because of it. It stops when the status becomes COMPLETED, FAILED, NEEDS_REVIEW, or APPROVED, or on unmount. It displays job progress from the `jobs` array in the document detail. The Documents list polls only while any visible document is PENDING or PROCESSING.
- A trigger (`extractDocument`, `retryDocument`, `triggerOcr`) returns `{job_id, status}`; the page then starts polling. A 409 response is shown with the backend message, which names the current status. A 429 on upload shows the "queue is full" message that names `MAX_QUEUED_JOBS`.

### 2.5 Routing

`react-router-dom` with routes as in §2.1. Unknown routes redirect to Dashboard.

### 2.6 Error / Loading Handling

- Loading is localized per page section, not a full-page blocker.
- Errors are non-blocking `ErrorBanner`s that keep displayed data (Req 12.5).
- Backend 422 bodies with per-field messages render inline in `ExtractionFieldForm` (Req 8.5). Acknowledgement errors (Req 8.13) render next to the acknowledgement control.
- For FAILED documents, `JobStatusPanel` shows `failed_stage`, `last_error`, job status, and the Retry control; for NEEDS_REVIEW documents it shows `review_reason` and job status, styled as information and not as an error (Req 4.7, 12.10, 12.11, 18.4).

### 2.7 Frontend Tests (see §15.5)

Vitest, React Testing Library, and jsdom, with `api.ts` tested against a mocked `fetch`. No property-based tests on the frontend: the backend halves of Properties 9 and 25 are property-tested, and the view halves use example-based table-driven tests (a frontend PBT library is not added; see §15.5).

---

## 3. Backend Architecture

### 3.1 Layering

```
Routes (FastAPI routers)  -- HTTP concerns, Pydantic request/response models, status codes, auth dependency
      |
Services                  -- business logic; orchestrate repositories and ai stages; StatusTransitionService
      |
Repositories              -- SQLAlchemy queries, one per table/aggregate
      |
SQLite (SQLAlchemy engine, WAL, busy_timeout, foreign_keys=ON)

Services also call services/ai/* (one module per pipeline stage; Protocol + implementation in the same module)
```

```
backend/app/
  main.py                    # app factory, lifespan (singletons, warm-up, startup sweep), CORS, auth wiring, offline env
  config.py                  # Settings (pydantic-settings v2)
  dependencies.py            # Depends() providers: request-scoped session, singletons from app.state
  api/
    routes_documents.py      # upload, list, detail, delete, extract (+ override), retry, ocr, validate, chunks, page image (?variant), document jobs
    routes_review.py         # POST review, GET review-queue
    routes_search.py  routes_chat.py  routes_health.py
    routes_jobs.py           # GET /api/jobs/{id}
    routes_dashboard.py      # GET /api/dashboard/stats
  services/
    upload_service.py        # streaming upload, sniffing, PDF checks, dedupe, resource gate call
    resource_gate.py         # free disk, total RAM, queue depth
    document_service.py      # list/detail/delete orchestration
    status_service.py        # StatusTransitionService + TRANSITIONS (only writer of documents.status)
    validation_service.py    # POST /validate orchestration
    review_service.py
    indexing_service.py      # Indexer: chunk, embed, store, re-index, set_payload
    chunking.py
    search_service.py        # calls HybridRetriever (retrieve.py)
    rag_service.py
    job_service.py           # create/enqueue/query jobs; sweep; retry planning (resume_plan)
    job_runner.py            # bounded worker pool, own session per stage, retry/timeout/budget
    agent_runner.py          # runs stage plan using the WorkflowAgent decisions
    health_service.py        # concurrent probes
    preprocessing/
      render.py              # pypdfium2: inspect_pdf (page count, encrypted, corrupt), render_pages, PDFIUM_LOCK
      steps.py               # OpenCV/Pillow steps in fixed order
    ai/
      ollama_client.py       # shared singleton HTTP client (not a pipeline stage)
      ocr.py                 # OcrEngine Protocol + PaddleOcrEngine (+ optional subprocess runner)
      classify.py            # Classifier Protocol + OllamaClassifier
      extract.py             # Extractor Protocol + OllamaExtractor
      validate.py            # Validator + DuplicateLookup Protocols + RuleBasedValidator
      embed.py               # Embedder Protocol + SentenceTransformerEmbedder
      retrieve.py            # Retriever + VectorStore Protocols + HybridRetriever + QdrantVectorStore + FTS5 keyword retriever
      rag.py                 # RagGenerator Protocol + OllamaRag
      agent.py               # WorkflowAgent Protocol + SimpleAgent + decide_escalation (+ optional LangGraphAgent)
      prompts/               # *.jinja2
  repositories/
    documents_repo.py  ocr_results_repo.py  extraction_records_repo.py  validation_results_repo.py
    review_records_repo.py  document_chunks_repo.py  jobs_repo.py  audit_log_repo.py  chat_repo.py
  models/                    # SQLAlchemy ORM models
  schemas/
    invoice.py receipt.py contract.py   # each: Strict schema + Lenient model
    documents.py search.py chat.py review.py jobs.py
  db/
    session.py               # engine, pragmas, session_scope(), JSON serializer
    migrations/              # Alembic versions (incl. FTS5 table and triggers)
  core/
    errors.py logging.py security.py   # security: auth dependency, magic-byte sniffing, filename sanitation
alembic.ini                  # at backend/ (allowed by Req 19.4)
.env.example                 # at backend/: every Backend variable with its default or a placeholder (Req 18.5, 24.2)
```

### 3.2 Dependency Injection and Singletons

Heavy objects (PaddleOCR engine, SentenceTransformer embedder, Ollama client, Qdrant client, JobRunner) are created **once** in the FastAPI lifespan and stored on `app.state`. They are not created per request, because model loading takes seconds to tens of seconds and PaddleOCR is not safe to construct repeatedly. `Depends()` providers only read from `app.state` and create the request-scoped DB session.

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()                      # raises -> startup refusal (Req 15.11, 18.7)
    apply_offline_env(settings)                    # before importing torch/paddle (§17.9)
    engine = build_engine(settings)
    app.state.ocr = build_ocr_engine(settings)     # singleton
    app.state.embedder = SentenceTransformerEmbedder(settings.EMBEDDING_MODEL)
    app.state.ollama = OllamaClient(settings)      # singleton httpx.Client
    app.state.vectors = QdrantVectorStore(settings)
    app.state.jobs = JobRunner(engine, app.state, settings)
    app.state.jobs.startup_sweep()                 # Req 23.3, before accepting work
    app.state.jobs.start()                         # starts the worker pool and the JobWatchdog (§3.5)
    threading.Thread(target=warm_up, args=(app.state,), daemon=True).start()   # non-blocking (§5.7)
    yield
    app.state.jobs.shutdown(wait=False)

def get_ocr_engine(request: Request) -> OcrEngine:
    return request.app.state.ocr                   # tests override via app.dependency_overrides
```

Tests replace any singleton through `app.dependency_overrides` or by constructing the app with a `Stages` bundle of fakes (Req 19.2, 19.3).

### 3.3 Configuration via Environment (Req 18.5-18.8)

All configuration is read once in `config.py` with pydantic-settings v2. Every Backend variable appears in **`backend/.env.example`**, with a placeholder and no real secret, or (for the decided settings of Req 24) with its default value. Every Frontend `VITE_*` variable appears in **`frontend/.env.example`**. **No `.env.example` exists at the repository root** (Req 18.5, 24.2). Two kinds of variable are distinguished:

- **Required variables** (no default, listed below as "required"): a missing or empty one fails startup and the error names the variable (Req 18.7). No default secret is ever substituted.
- **Decided settings** (Req 24, table after the code block): an unset variable uses the listed default and is never reported as missing (Req 24.3). A variable that is set to an invalid value (non-numeric or non-positive for a numeric setting, `CONFIDENCE_THRESHOLD` outside 0.00 to 1.00, `REMOTE_MODE` other than `true` or `false`) stops startup with an error that names the variable and the invalid value.

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- required (no default; startup fails naming the variable) ---
    DATABASE_URL: str                       # e.g. sqlite:///./data/documind.db
    OLLAMA_BASE_URL: str                    # e.g. http://localhost:11434
    OLLAMA_MODEL: str                       # no default: tag chosen in spike 1.2 (D-18, OI-43)
    EMBEDDING_MODEL: str                    # no default: chosen in spike (D-19, OI-19)
    CORS_ALLOWED_ORIGINS: str               # comma-separated; validated below

    # --- storage ---
    DATA_DIR: Path = Path("./data")         # file_path columns are relative to this
    QDRANT_URL: str | None = None           # Docker/server mode (D-26)
    QDRANT_LOCAL_PATH: Path | None = None   # embedded mode; exactly one of the two must be set
    QDRANT_COLLECTION: str = "documind_chunks"

    # --- decided settings of Req 24 (positive values only; see the table below for purpose and rationale) ---
    MAX_UPLOAD_MB: PositiveInt = 25                       # Req 1.4
    MAX_PDF_PAGES: PositiveInt = 100                      # Req 1.9
    MIN_FREE_DISK_GB: PositiveFloat = 5.0                 # Req 21.5
    MIN_TOTAL_RAM_GB: PositiveFloat = 8.0                 # total installed RAM, never free RAM (Req 21.5)
    MAX_QUEUED_JOBS: PositiveInt = 20                     # Req 23.7 (queue-full rejection, HTTP 429)
    MAX_CONCURRENT_JOBS: PositiveInt = 1                  # worker pool size (Req 23.1); the only name, no alias (Req 24.5)
    OCR_MAX_SIDE_PX: PositiveInt = 2600                   # Req 3.2
    CHUNK_MAX_CHARS: PositiveInt = 500                    # Req 9.1 (changed from 1000 by D-CHUNK-500)
    CHAT_TIMEOUT_S: PositiveInt = 60                      # Req 11.1
    CONFIDENCE_THRESHOLD: float = Field(0.80, ge=0.0, le=1.0)    # Req 5.4, 14.4
    REMOTE_MODE: bool = False                             # strict "true"/"false" only (validator below), Req 15.11
    # POLL_INTERVAL_MS (default 2000) is a Frontend setting, read as VITE_POLL_INTERVAL_MS; it is not a Backend variable

    # --- jobs, timeouts, retries (Req 14.5, 23; proposed defaults, OI-36, OI-38) ---
    OCR_PAGE_TIMEOUT_S: PositiveInt = 30
    CLASSIFY_TIMEOUT_S: PositiveInt = 60
    EXTRACT_TIMEOUT_S: PositiveInt = 120
    INDEX_TIMEOUT_S: PositiveInt = 120
    JOB_BUDGET_S: PositiveInt = 600                       # overall per-document budget
    STAGE_MAX_RETRIES: PositiveInt = 3
    STUCK_JOB_S: PositiveInt = 120                        # watchdog: no heartbeat for this long marks a running job stuck (§3.5)
    VECTOR_TIMEOUT_S: PositiveInt = 5
    HEALTH_PROBE_TIMEOUT_S: PositiveFloat = 2.0
    SQLITE_BUSY_TIMEOUT_MS: PositiveInt = 5000

    # --- AI runtime ---
    OLLAMA_NUM_CTX: int = 4096              # sized in spike (OI-24)
    OLLAMA_KEEP_ALIVE: str = "30m"
    OLLAMA_THINK: bool | None = False       # False disables thinking text on models that emit it (§5.3)
    OCR_ENGINE: str = "paddleocr"
    OCR_LANG: str = "en"                    # OI-21
    OCR_ISOLATE_PROCESS: bool = False       # OI-46: run OCR in a killable subprocess

    # --- access and exposure (Req 15.6, 15.7, 15.11) ---
    API_AUTH_TOKEN: SecretStr | None = None

    # --- offline and telemetry (Req 18.8) ---
    OFFLINE_MODE: bool = True               # applies HF_HUB_OFFLINE etc. at runtime (§17.9)
    LOG_LEVEL: str = "INFO"

    @field_validator("API_AUTH_TOKEN", mode="before")
    @classmethod
    def _empty_token_is_none(cls, v): return None if v in (None, "") else v

    @field_validator("REMOTE_MODE", mode="before")
    @classmethod
    def _remote_mode_strict(cls, v):
        if isinstance(v, bool): return v
        if isinstance(v, str) and v.strip().lower() in ("true", "false"): return v.strip().lower() == "true"
        raise ValueError("REMOTE_MODE must be 'true' or 'false'")       # Req 24.3 (pydantic would accept 1, yes, on)

    @field_validator("CORS_ALLOWED_ORIGINS")
    @classmethod
    def _origins_ok(cls, v: str) -> str:
        origins = [o.strip() for o in v.split(",") if o.strip()]
        if not origins or "*" in origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must list explicit origins and must not contain '*'")
        return ",".join(origins)

    @model_validator(mode="after")
    def _cross_checks(self):
        if self.REMOTE_MODE and self.API_AUTH_TOKEN is None:
            raise ValueError("API_AUTH_TOKEN must be set when REMOTE_MODE=true")   # Req 15.11
        if (self.QDRANT_URL is None) == (self.QDRANT_LOCAL_PATH is None):
            raise ValueError("set exactly one of QDRANT_URL or QDRANT_LOCAL_PATH")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
```

`main.py` catches `ValidationError` from `Settings()`, prints each offending variable name together with the invalid value (the value of `API_AUTH_TOKEN` is never printed), and exits non-zero (Req 24.3). Defaults of the first block are the requirements' decided values; defaults of the other blocks are labeled proposed.

**Decided settings table (Req 24; defaults are decided, rationales are the design's reasoning).** Each row is covered by tests for the default, an overridden value, and an invalid value (Req 24.6, Property 58).

| Name | Purpose | Default | Rationale for the default |
|---|---|---|---|
| `MAX_UPLOAD_MB` | Largest accepted upload, enforced while streaming (Req 1.4) | 25 | Covers a multi-page 300 DPI scan or a phone photo, and bounds disk and memory per upload on a consumer machine |
| `MAX_PDF_PAGES` | Largest accepted PDF page count (Req 1.9) | 100 | At the 30 s per page OCR limit a 100-page file can run for about 50 minutes on CPU, so the limit bounds the work a single upload can queue; the 10-minute document budget (Req 14.5) is the failure bound |
| `MAX_CONCURRENT_JOBS` | Size of the worker pool (Req 23.1) | 1 | OCR and LLM stages are RAM, CPU, and VRAM heavy; one worker avoids memory spikes and Ollama contention on a single machine |
| `MAX_QUEUED_JOBS` | Queued jobs at which new uploads get HTTP 429 (Req 23.7) | 20 | At one worker, 20 queued documents is a wait of hours; beyond that a clear rejection is more useful than an unbounded queue |
| `MIN_FREE_DISK_GB` | Free disk required to accept an upload (Req 21.5) | 5 | Room for the upload, two page images per page (OCR-input and display), model caches, and the SQLite WAL file |
| `MIN_TOTAL_RAM_GB` | Installed RAM required to accept an upload (Req 21.5) | 8 | The ~4B quantized model, PaddleOCR, and the embedder together need several GB; total RAM is stable, free RAM is not (OI-18 may raise this) |
| `OCR_MAX_SIDE_PX` | Cap on the longest side of the OCR input image (Req 3.2) | 2600 | Keeps PaddleOCR time and memory bounded while leaving about 220 DPI on an A4 page; never enlarges a smaller image |
| `CHUNK_MAX_CHARS` | Maximum characters per indexed chunk (Req 9.1) | 500 (changed from 1000 by D-CHUNK-500) | Fits a paragraph or two for citation precision; the embedder input limit may require less (OI-45) |
| `CHAT_TIMEOUT_S` | Time limit for a chat answer (Req 11.1) | 60 | Local generation on CPU can take tens of seconds; the Frontend timeout is this value plus 10 s so the backend error arrives first |
| `CONFIDENCE_THRESHOLD` | Classification confidence below which a Document goes to NEEDS_REVIEW (Req 5.4, 14.4) | 0.80 | A conservative start that favors review over a wrong schema; tuned in evaluation (OI-23) |
| `REMOTE_MODE` | When `true`, `API_AUTH_TOKEN` is mandatory (Req 15.11) | false | Local use needs no token; remote exposure must never start without one |
| `POLL_INTERVAL_MS` (Frontend: `VITE_POLL_INTERVAL_MS`) | Interval for polling `GET /api/documents/{id}` (Req 12.8) | 2000 | Status changes feel immediate without hammering a single-worker backend; invalid values fall back to 2000 with a console warning (Req 24.4) |

Other settings listed in the Settings class (timeouts, retry count, `OLLAMA_*`, `OCR_*`, `QDRANT_*`, `OFFLINE_MODE`, `LOG_LEVEL`) are also in `backend/.env.example`, with their proposed defaults. There is no `WORKER_CONCURRENCY` anywhere in the code, the examples, or the documents (Req 24.5); a test greps the repository for it.

### 3.4 Pipeline-Stage Protocols (Req 19.1, 19.2)

Each of the eight stages lives in its own module under `backend/app/services/ai/`. **Each module holds its Protocol and its implementation classes**, and no stage is defined inside another stage's module. Tests replace one stage with a fake that satisfies the Protocol.

```python
# ocr.py
class OcrEngine(Protocol):
    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult: ...
# classify.py
class Classifier(Protocol):
    def classify(self, text: str, timeout_s: float) -> ClassificationResult: ...      # type, confidence
# extract.py
class Extractor(Protocol):
    def extract(self, text: str, document_type: str, timeout_s: float) -> ExtractionOutcome: ...
    # ExtractionOutcome: raw_output, lenient dict | None, status in {succeeded, invalid, failed}, error_details
# validate.py
class DuplicateLookup(Protocol):
    def has_earlier_duplicate(self, document_id: str, document_type: str, key: DuplicateKey) -> bool: ...
class Validator(Protocol):
    def validate(self, document_id: str, document_type: str, data: dict) -> list[ValidationRuleResult]: ...
class RuleBasedValidator:                                       # implementation lives here too
    def __init__(self, duplicates: DuplicateLookup): ...        # collaborator injected, so fakes satisfy the Protocol
# embed.py
class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
    @property
    def dim(self) -> int: ...
# retrieve.py
class VectorStore(Protocol):                                    # lives in retrieve.py, not embed.py
    def upsert(self, points: list[VectorPoint]) -> None: ...
    def search(self, vector: list[float], top_k: int, timeout_s: float) -> list[VectorHit]: ...
    def delete_document(self, document_id: str) -> None: ...
    def set_document_type(self, document_id: str, document_type: str) -> None: ...
class Retriever(Protocol):
    def search(self, query: str, mode: str, top_k: int) -> list[SearchHit]: ...
class HybridRetriever:                                          # the search implementation; search_service calls it
    def __init__(self, keyword: KeywordIndex, vectors: VectorStore, embedder: Embedder): ...
# rag.py
class RagGenerator(Protocol):
    def answer(self, question: str, context: list[SearchHit], timeout_s: float) -> RagAnswer: ...
# agent.py
class WorkflowAgent(Protocol):
    def next_stage(self, state: DocumentState) -> StageDecision: ...
def decide_escalation(state: DocumentState, threshold: float) -> tuple[bool, ReviewReason | None]: ...
# single decision function (Req 14.8): returns (escalate, review_reason); review_reason is None exactly when escalate is False
```

The Workflow_Agent calls the existing stage modules and does not duplicate their logic (Req 14.7); it is tested for that by an import and call-graph test (§15.1).

### 3.5 Background Job Execution [ADDITION, resolves OI-15, Approved D-15]

**Mechanism.** A `JobRunner` owns a `concurrent.futures.ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS)` (default 1, because OCR and LLM stages are CPU, RAM, and VRAM heavy). Jobs are rows in `processing_jobs`; the executor receives only the job id, so a worker always re-reads state from the database. Jobs beyond the pool size wait in the executor queue and their Document stays PENDING (Req 23.1). This replaces plain FastAPI `BackgroundTasks`, which has no concurrency bound, runs after the response in the request's thread pool, and cannot be swept or inspected.

```python
class JobRunner:
    def enqueue(self, job_id: str) -> None: self._pool.submit(self._run, job_id)

    def _run(self, job_id: str) -> None:
        with session_scope() as s:                       # own session per stage; never the request session (Req 23.2)
            job, doc = jobs.claim(s, job_id)             # None if document deleted or job cancelled -> return
            if doc.status == PENDING:                    # a new upload; every other trigger already moved the Document to PROCESSING
                status_service.transition(s, doc.id, PROCESSING, actor="worker", job_id=job_id)
        deadline = monotonic() + settings.JOB_BUDGET_S
        for stage in resume_plan(job.start_stage):       # §3.5.1: stages from start_stage onward, in pipeline order
            outcome = self._run_stage_with_retry(job, stage, deadline)   # each attempt: new session_scope()
            if outcome.terminal_failure:                 # technical failure after the allowed retries (Req 14.5)
                with session_scope() as s:
                    status_service.transition(s, doc.id, FAILED, failed_stage=stage, last_error=outcome.error, ...)
                return
            if outcome.escalates_early:                  # classification uncertainty: skip extraction and validation
                break
        with session_scope() as s:
            escalate, review_reason = decide_escalation(load_snapshot(s, doc.id), settings.CONFIDENCE_THRESHOLD)
            if escalate:
                status_service.transition(s, doc.id, NEEDS_REVIEW, review_reason=review_reason, escalated=True, actor="worker", job_id=job_id)
            else:
                status_service.transition(s, doc.id, COMPLETED, actor="worker", job_id=job_id)
        # the Processing_Job ends 'succeeded' in both cases: NEEDS_REVIEW is a result, not an error (Req 5.10)
```

**Stage order and plans.** The pipeline stages, in order, are `preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`, followed by the decision step. `start_stage` is one of these names and the plan is the list from `start_stage` onward (`resume_plan`).

| Trigger | `start_stage` | Plan |
|---|---|---|
| Upload, `POST /ocr` | `preprocessing` | preprocessing, ocr, indexing, classification, extraction, validation, decide |
| `POST /extract` (with or without `document_type` override) | `extraction` | extraction, validation, decide |
| `POST /retry` | the stored `failed_stage` | See §3.5.1 |

After a classification that escalates (low confidence, unclassified, or empty text), extraction and validation are skipped and the run goes straight to the decision step; indexing has already run. An indexing outcome of "no text available" for an empty OCR text (Req 9.2) sets `index_status=failed` and is recorded on the job as a stage note, but it does not fail the run: classification then yields NEEDS_REVIEW with `review_reason=empty_text` (Req 5.7). Only a technical indexing failure (embedding error, Vector_Store unavailable) is a stage failure.

**Transitions at request time.** The trigger routes (`/extract`, `/ocr`, `/retry`) insert the job and apply the transition to PROCESSING in one database transaction, because the Transition_Table has no transition to PENDING (Req 23.1): a re-run Document is PROCESSING while its job is `queued`. Only a new upload stays PENDING until a worker claims the job.

**Concurrency rules.**

| Rule | Design |
|---|---|
| Session per stage | `session_scope()` opens a new SQLAlchemy `Session` per stage attempt; the worker never receives a request-scoped session (Req 23.2) |
| Singletons | OCR engine, embedder, Ollama client, Qdrant client are shared, created in the lifespan (§3.2); engine calls are serialized by a lock where the library is not thread-safe (PaddleOCR, pypdfium2) |
| One active job per document | Partial unique index `processing_jobs(document_id) WHERE status IN ('queued','running')`; a trigger on a document with an active job returns 409 |
| Atomic status | Status changes use compare-and-set inside `StatusTransitionService` (§7.3) |
| Startup sweep (Req 23.3) | In the lifespan, before the pool starts, in one pass: (1) a `queued` job whose Document is PENDING stays queued and is submitted to the pool again (OI-54 b); (2) every other unfinished job (`running`, or `queued` with a Document that is already PROCESSING because a trigger moved it) is set to `failed` with "Interrupted by backend restart", and its Document is moved PROCESSING to FAILED with `failed_stage` = the job's `current_stage` (or its `start_stage` when no stage had started) and `last_error` describing the interruption; (3) every Document still PROCESSING without any unfinished job is moved to FAILED with `failed_stage` = the last stage recorded in `stage_progress` (or `preprocessing` when none) and the same kind of `last_error`. Each transition writes an audit entry. Documents in any other status are not touched, and the sweep uses no transition outside the table: PROCESSING to FAILED only. Every swept Document is eligible for Retry (§3.5.1) |
| Timeouts | Per attempt: OCR 30 s per page, classification 60 s, extraction 120 s, indexing `INDEX_TIMEOUT_S`; each is `min(stage_timeout, remaining budget)`. Overall budget `JOB_BUDGET_S` (10 min) is checked before every stage and attempt; exceeding it fails the Document with `last_error` naming the budget (Req 21.4) |
| Retries | Transient errors and timeouts: the initial attempt plus up to `STAGE_MAX_RETRIES` (3) retries with 1 s, 2 s, 4 s backoff, always capped by the budget. Results that are not errors (OCR page failure, invalid extraction JSON, failed validation rules) are recorded, not retried (Req 14.5, 4.4, 6.7) |
| Watchdog (stuck job, Req 14.5, 21.4) | A `JobWatchdog` thread in the API process wakes every 30 s and selects `running` jobs whose `deadline_at` has passed or whose `heartbeat_at` is older than `STUCK_JOB_S` (proposed 120 s, above the longest single call timeout). For each it marks the job `failed` ("exceeded the 10-minute budget" or "no progress"), moves the Document PROCESSING to FAILED with `failed_stage` = `current_stage`, and writes the audit entry. Workers are **fenced**: every stage write first checks that the job is still `running` and discards its result otherwise, so a thread that wakes up late cannot overwrite the FAILED state. A thread that never returns cannot be killed, so the pool slot stays occupied (the soft-timeout limitation of OI-46); with `MAX_CONCURRENT_JOBS=1`, later jobs stay queued until the backend restarts, and the startup sweep then repairs the state. `OCR_ISOLATE_PROCESS=true` avoids this for OCR by terminating the subprocess |
| DELETE while PROCESSING | 409, nothing modified (Req 23.5). Delete takes an in-process deletion lock (`DeletionRegistry`) that the worker checks in `claim`, so a queued job for a Document being deleted is skipped, and the check and delete run in one `BEGIN IMMEDIATE` transaction for the status read |
| Re-run OCR (Req 23.6) | At the start of a `preprocessing` run, one reset step deletes existing `ocr_results`, `extraction_records`, `validation_results`, `document_chunks`, Qdrant vectors, processed images, and `data/extracted` files of that Document, then sets `index_status=not_indexed`. `review_records` are kept as history. The reset runs after the transition to PROCESSING, so a failed reset ends in FAILED, not in a half-reset COMPLETED document |
| OCR hard timeout (OI-46) | A thread cannot be killed. Default: soft timeout, where the page is marked failed and the engine lock stays held until the stuck call returns, so later pages wait and time out quickly. Option `OCR_ISOLATE_PROCESS=true` runs OCR in a spawned subprocess that is terminated at the timeout. Which one ships is decided in the OCR spike |
| Single process | The design assumes one Uvicorn worker process (`--workers 1`); the in-process locks and the executor are not cross-process |

**Job endpoints.** `POST /api/documents/{id}/extract`, `POST /api/documents/{id}/ocr`, and `POST /api/documents/{id}/retry` validate eligibility and `can_transition(current, PROCESSING)`, then in one transaction apply the transition to PROCESSING and insert a `queued` job, and return `202 {"job_id": ..., "status": "PROCESSING", "job_status": "queued"}`. A request that would not be permitted creates no job and changes nothing (404, 409, or 422). `GET /api/jobs/{job_id}` returns one job. `GET /api/documents/{id}/jobs` lists jobs of a Document newest first so ids are discoverable after a page reload.

**Queue-full rule (Req 23.7).** `resource_gate.check` counts jobs with status `queued`. When the count has reached `MAX_QUEUED_JOBS`, the upload is rejected with HTTP 429 `QUEUE_FULL`, a message that states the processing queue is full, names `MAX_QUEUED_JOBS` and its current value, and asks the user to retry later; no file is stored and no documents or job row is created. The gate runs before any bytes are streamed. Trigger endpoints (`/extract`, `/retry`, `/ocr`) are not subject to the upload queue gate because they act on an existing Document.

### 3.5.1 Retry design (Req 23.8-23.13, 9.11) [ADDITION, Approved D-RETRY]

`POST /api/documents/{id}/retry` (no body) works as follows:

1. 404 if the Document does not exist. 409 `CONFLICT` if its status is not FAILED (including NEEDS_REVIEW), with a message that names the current status; no job is created and nothing changes (Req 23.9). 409 also if `failed_stage` is empty or unknown (defensive; the CHECK constraint makes this impossible for a FAILED row).
2. In one transaction: `StatusTransitionService.transition(FAILED -> PROCESSING)` (clears `failed_stage` and `last_error`; the audit entry keeps the cleared values, Req 14.11), insert a `queued` job with `start_stage = failed_stage`, return `202 {job_id, status, job_status}`.
3. The worker runs `resume_plan(start_stage)`. A stage is never repeated if it is earlier than `start_stage`, and the stored results of earlier stages are reused as they are (Req 23.10). Because a run stops at the first terminal failure, every stage after `failed_stage` never ran, so there is nothing to reuse in them.

| `failed_stage` | Stages re-run | Reused, not repeated | Data replaced before the stage runs |
|---|---|---|---|
| `preprocessing` | preprocessing, ocr, indexing, classification, extraction, validation, decide | original upload only | Everything derived (same reset as Req 23.6) |
| `ocr` | ocr, indexing, classification, extraction, validation, decide | Stored page images (both variants) | `ocr_results`, then everything downstream (Req 23.6 reset without deleting images) |
| `indexing` | indexing, classification, extraction, validation, decide | `ocr_results`, page images, stored `document_chunks` and FTS rows | Qdrant vectors of the Document (delete by `document_id`, then upsert) |
| `classification` | classification, extraction, validation, decide | `ocr_results`, page images, chunks, vectors | Classification result on `documents` |
| `extraction` | extraction, validation, decide | Everything up to and including classification | A new `extraction_records` row (history is kept, §8.2) |
| `validation` | validation, decide | Everything up to and including extraction | `validation_results` of the Document |

Rules that hold for every row:

- **Outcome of the resumed run.** After the last re-run stage, `decide_escalation` is applied to the stored snapshot, so a resumed classification that finds low confidence, an out-of-set type, or empty text ends in NEEDS_REVIEW with the matching `review_reason`, not in FAILED (Req 23.11, 5.4, 5.5, 5.7). A repeated technical failure ends in FAILED with the new `failed_stage` and `last_error`, and the user can retry again (Req 23.13).
- **Indexing retry.** The Indexer reuses the `document_chunks` already stored and creates chunks from the stored OCR text only when none are stored (Req 9.11). It re-embeds the chunks, deletes the Document's points by `document_id`, upserts one point per chunk, and sets `index_status=indexed` (§9.4). It never repeats OCR, classification, or extraction that had already succeeded. Where classification had not yet run (because indexing is ordered before it and the run stopped at indexing), classification, extraction, and validation run after indexing as in the table; this is how Req 23.12 "determine the final status from the stored results of the earlier stages" is met for stages that had never produced a result (see the interpretation noted in §20).
- **Retry vs automatic retry.** A Retry is a new job started by the user. The automatic stage retries of Req 14.5 (up to 3 retries with backoff) happen inside one job and are unchanged.
- **Retry and the budget.** The 10-minute budget (`JOB_BUDGET_S`) restarts for the new job, so a Document that exceeded the budget can be retried and resumes at the stage that was running.
- **Frontend.** The Retry control on DocumentDetails calls `retryDocument`, then resumes polling (Req 12.10).

### 3.6 Error Taxonomy and Logging

Defined in §14.4 and §14.5.

---

## 4. OCR Processing Architecture

### 4.1 Pipeline Order (Req 3, Req 4)

```mermaid
flowchart LR
    A[PDF or image file] --> B{Is PDF?}
    B -- yes --> C["pypdfium2 render\n300 DPI, page order from 1,\nlong side capped"]
    B -- no --> D[Load image with Pillow]
    C --> E[OpenCV/Pillow preprocessing]
    D --> E
    E --> F["OCR branch: grayscale -> resize -> contrast ->\ndenoise -> deskew -> threshold"]
    E --> F2["Display branch: contrast + deskew only,\nno binarization (OI-51)"]
    F2 --> G2["Save DATA_DIR/processed/{doc_id}/{page}_display.png"]
    F --> G["Save DATA_DIR/processed/{doc_id}/{page}_ocr.png"]
    G --> H["PaddleOCR.extract_text()\n30 s per page, reads the _ocr image"]
    H --> I["ocr_results row\n(text, boxes, timing)"]
    I --> J{Page OK?}
    J -- no --> K["row status=failed + error_details,\ncontinue remaining pages"]
    J -- yes --> L[Next page]
```

### 4.2 PDF Rendering with pypdfium2 (Req 3.1; approved amendment, OI-29)

pypdfium2 replaces PyMuPDF everywhere: rendering, page count at upload, and encrypted or corrupt detection (approved Blueprint amendment, OI-29). **Its license is not assumed.** The license of pypdfium2 and of its bundled PDFium binaries is **Open until spike OI-48 is recorded** in `docs/spikes/pypdfium2-license.md` and `docs/licenses.md` (Req 16.8, 20.16); until then the design makes no statement that it is permissive, nothing is published, and decisions that depend on it (D-PDFIUM-LICENSE, the MIT choice D-MIT) are marked open (§24).

```python
# services/preprocessing/render.py
PDFIUM_LOCK = threading.RLock()        # PDFium is not thread-safe: upload page counting and worker rendering share this lock
MAX_RENDER_SIDE_PX = 5000              # memory guard for oversized pages (proposed)

def classify_pdfium_error(exc: Exception) -> type[PdfRejected]:
    """PROVISIONAL (Open until spike OI-50 is recorded in docs/spikes/pypdfium2-encrypted-pdf.md).
    The only place that interprets a pypdfium2 error. The exception type, message, error code, and whether the
    page count is readable for a password-protected file are NOT assumed; the spike fixes this function and
    the real encrypted fixture PDF test pins it to the pinned library version."""
    ...

def inspect_pdf(path: Path) -> PdfInfo:
    """Return page_count, or raise PdfEncrypted / PdfCorrupt. Used by upload (Req 1.9, 1.10)."""
    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(path)
        except Exception as exc:                           # which exception types occur is fixed by spike OI-50
            raise classify_pdfium_error(exc)(str(exc)) from exc
        try:
            n = len(pdf)
            if n < 1: raise PdfCorrupt("no pages")
            return PdfInfo(page_count=n)
        finally:
            pdf.close()

def render_page(pdf, index: int) -> Image.Image:
    page = pdf[index]
    w_pt, h_pt = page.get_size()
    scale = min(300 / 72, MAX_RENDER_SIDE_PX / max(w_pt, h_pt))     # 300 DPI, bounded long side
    return page.render(scale=scale).to_pil()
```

Because the error behavior for password-protected PDFs is unverified (OI-50), the design isolates it in `classify_pdfium_error` and does not implement a string check. Until the spike is recorded, the upload rejection message "encrypted" is a provisional behavior verified only by the fixture-based test; a PDF that cannot be classified as encrypted is rejected as corrupt, never accepted. Pages are rendered one at a time and closed to bound memory.

### 4.3 Preprocessing Steps and Order (Req 3.2, Approved D-35, proposed default under OI-35)

1. **Grayscale conversion** (OpenCV `cvtColor`)
2. **Resizing**: scale down, preserving the aspect ratio, so the long side is at most `OCR_MAX_SIDE_PX` (decided setting, default 2600, Req 3.2, 24), never upscaling an image that is already within the cap. The cap bounds PaddleOCR input and memory. This is a second, smaller bound than the render cap in §4.2.
3. **Contrast adjustment** (CLAHE)
4. **Denoising** (`fastNlMeansDenoising` or median blur)
5. **Deskewing** (skew angle from min-area-rect on text contours, then rotate)
6. **Thresholding** (adaptive or Otsu)

`opencv-python-headless` is used (no GUI libraries, smaller Docker image). The order is the requirements' proposed default; some sources deskew before denoising, so the spike compares both on sample scans.

### 4.3.1 Two page images per page: OCR input and display copy (Req 3.3, 3.7-3.11) [ADDITION, D-DISPLAY, Open until spike OI-51 is recorded]

The thresholded image that PaddleOCR reads is hard for a human to read, so each page produces two separate files from the rendered page:

| Variant | Produced by | Used by |
|---|---|---|
| `ocr` (OCR_Input_Image) | The full sequence of §4.3 including thresholding | The OCR_Engine, and `?variant=ocr` for debugging |
| `display` (Display_Image) | Contrast adjustment (CLAHE on luminance) and deskewing only, **no thresholding or other binarization**; the colors of the rendered page are kept | The Review_Center, DocumentDetails, and the default of the image endpoint |

```python
def preprocess_page(rendered: Image.Image, settings) -> PageImages:
    gray = to_gray(rendered)
    angle = estimate_skew(gray)                      # computed once; both variants rotate by the same angle
    display = deskew(apply_clahe_luminance(rendered), angle)                      # no binarization (Req 3.7)
    ocr = threshold(deskew(denoise(clahe(resize_to_cap(gray, settings.OCR_MAX_SIDE_PX))), angle))
    return PageImages(ocr=ocr, display=display)
```

Storage and naming (Req 3.3, 3.10):

```
data/processed/<doc_id>/<page>_ocr.png        # page is 1-based, e.g. 3_ocr.png
data/processed/<doc_id>/<page>_display.png
data/uploads/<uuid>.<ext>                     # the original, never written by preprocessing (byte-for-byte unchanged)
```

The document, the page number, and the variant are all recoverable from the path (Req 3.3). The Preprocessor opens `data/uploads` read-only and writes only under `data/processed/<doc_id>/`; a test hashes the original before and after preprocessing (Property 56). The delete flow removes the whole `processed/<doc_id>/` folder (§8.4).

**Serving (Req 3.8, 3.9).** `GET /api/documents/{id}/pages/{page}/image` returns the `display` image by default and the `ocr` image when `?variant=ocr` is given (`variant=display` is accepted). 404 with a message naming the missing item when the Document does not exist, the page is outside the Document's pages, or the requested file was not produced (for example the page failed preprocessing); 422 identifying `variant` as invalid for any other value. The route requires the bearer token like every other `/api` route, so the Frontend fetches the image through `services/api.ts` with the `Authorization` header, turns the response into a blob, and displays `URL.createObjectURL(blob)`; it never uses the Backend URL as an `img src` (Req 12.9).

**Spike dependency (OI-51).** Until `docs/spikes/display-copy.md` records the decision, the default is to produce the display image. If the spike decides that a separate copy is not needed, Req 3 is amended, `preprocess_page` returns the OCR image for the `display` variant (one file, `PageImageStore.resolve("display")` falls back to `_ocr.png`), and the endpoint contract above does not change. The cost of keeping the default is roughly doubled page-image storage, which `MIN_FREE_DISK_GB` accounts for.

### 4.4 PaddleOCR Integration

```python
class PaddleOcrEngine:
    def __init__(self, lang: str = "en"):                 # OCR_LANG, OI-21
        self._ocr = PaddleOCR(lang=lang, use_angle_cls=True)   # constructed once (§3.2)
        self._lock = threading.Lock()                     # engine is not assumed thread-safe

    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult:
        start = time.monotonic()
        try:
            result = run_with_timeout(self._call, image_path, timeout_s)      # soft timeout or subprocess (OI-46)
            full_text, boxes = parse_paddle_result(result)  # parser adapted to the installed PaddleOCR major version (spike)
            return OcrPageResult(page_number, full_text, boxes, int((time.monotonic()-start)*1000), "completed")
        except Exception as exc:
            return OcrPageResult(page_number, "", [], None, "failed", error=str(exc))
```

### 4.5 Per-Page Failure Handling (Req 3.4, 3.5, 4.4-4.6)

- A page that fails rendering, preprocessing, or OCR (including the 30 s timeout) is stored as an `ocr_results` row with `status='failed'`, empty text, and `error_details`; remaining pages continue and earlier results are kept.
- A page with no detected text is stored with `extracted_text=''` and `status='completed'` (Req 4.5).
- When all pages have finished: if at least one page succeeded, the Document stays PROCESSING and the run continues (Req 4.6). If every page failed, the stage ends the run with `failed_stage` set to `preprocessing` (all render or preprocess failures, Req 3.5) or `ocr` (Req 4.6) and a `last_error` such as "no page could be processed". This is a result, not a retried error.

### 4.6 Bounding Box Storage [ADDITION, resolves OI-07, Approved D-07]

`ocr_results.bounding_boxes` is a JSON column holding `[{box: [[x,y]*4], text, confidence}]` per page. **`GET /api/documents/{id}` omits boxes by default** because they are large; pass `?include_boxes=true` to include them (separate query flag).

### 4.7 PDF Text-Layer Handling [OI-22, Approved D-22]

The design always rasterizes and OCRs every page and ignores any embedded text layer. Reasons: uniform bounding-box availability and one code path to test. Reading the text layer (pypdfium2 `get_textpage()`) for born-digital PDFs is the documented alternative if evaluation shows OCR is too slow or inaccurate. OI-22 itself stays open in requirements.md.

---

## 5. Local LLM Integration (Ollama)

### 5.1 HTTP Client (singleton)

```python
class OllamaClient:
    """One instance per process (app.state.ollama). Owns a pooled httpx.Client."""
    def __init__(self, s: Settings):
        self._http = httpx.Client(base_url=s.OLLAMA_BASE_URL)
        self._model, self._num_ctx = s.OLLAMA_MODEL, s.OLLAMA_NUM_CTX
        self._keep_alive, self._think = s.OLLAMA_KEEP_ALIVE, s.OLLAMA_THINK

    def generate_json(self, prompt: str, timeout_s: float) -> str:
        body = {
            "model": self._model, "prompt": prompt, "stream": False,
            "format": "json",                                  # JSON mode
            "keep_alive": self._keep_alive,
            "options": {"num_ctx": self._num_ctx, "temperature": 0},
        }
        if self._think is not None:
            body["think"] = self._think                        # False: no thinking text in the answer (model-dependent, spike)
        r = self._http.post("/api/generate", json=body, timeout=timeout_s)
        r.raise_for_status()
        return r.json()["response"]                            # raw string; callers parse leniently (§6.3)

    def health(self, timeout_s: float = 2.0) -> bool:
        try: return self._http.get("/api/tags", timeout=timeout_s).status_code == 200
        except httpx.HTTPError: return False
```

`generate_json` returns the raw string so the Extractor can store `raw_output` even when parsing fails. The client never logs prompts or responses by default (§14.5).

### 5.2 Timeouts per Call Site (proposed defaults, OI-36)

| Call | Timeout | Requirement |
|---|---|---|
| Classification | `CLASSIFY_TIMEOUT_S` = 60 s per attempt | Req 5.6 |
| Extraction | `EXTRACT_TIMEOUT_S` = 120 s per attempt | Req 6.8 |
| Chat answer | `CHAT_TIMEOUT_S` = 60 s, whole request | Req 11.1, 11.5 |
| Health probe | 2 s | Req 13.3 |

Chat shares the one Ollama instance with the worker, so a chat request issued during an extraction can wait inside Ollama. The chat timeout covers that wait and produces the Req 11.5 error. Documented in `docs/architecture.md` as a known limitation (Ollama request queueing; `OLLAMA_NUM_PARALLEL` is a spike item).

### 5.3 Model Options, Thinking, and JSON Mode

- `num_ctx` and `temperature: 0` are set on every request so behavior is deterministic and the context size is explicit, since the server default may be smaller than a long contract (OI-24). `keep_alive` keeps the model loaded between calls.
- Some Qwen-family models emit reasoning text. Where the chosen model does, `OLLAMA_THINK=false` is sent so the response contains only the answer; the spike confirms the flag works for the chosen tag, and the parser also strips a leading reasoning block as a fallback.
- Ollama's `format: "json"` constrains syntax only. The result is stored leniently (§6.3) and checked against the strict schema separately; a schema failure is a result (`invalid`), not an exception.

### 5.4 Model Configuration (Open, decided during spikes: D-18)

`OLLAMA_MODEL` has no default and `backend/.env.example` holds the placeholder `<set-in-spike-1.2>`. **This design does not hard-code a model tag**, because the tag, quantization, and license are unverified (OI-43, OI-18). Spike 1.2 picks the tag, records its license in `docs/licenses.md`, and measures RAM and speed. Model pulling is a manual setup step; the Backend never downloads models.

### 5.5 Prompt Management

```
backend/app/services/ai/prompts/
  classify.jinja2        # input: ocr_text -> {"document_type": ..., "confidence": ...}
  extract_invoice.jinja2 extract_receipt.jinja2 extract_contract.jinja2
  rag_answer.jinja2      # question + 1-based numbered context -> {"answer": ..., "used_context": [1,3]}
```

Plain Jinja2 templates loaded by a small `PromptRegistry`; prompt text changes need no code changes and are unit-testable. Long OCR text is truncated to fit `num_ctx` minus the output budget; truncation is recorded in `error_details` when it happens (OI-24).

### 5.6 Health

`GET /api/health` runs the three dependent probes **concurrently** (§12.1 #10, `health_service.py`): each probe has a 2 s timeout and the whole endpoint answers within 5 s (Req 13.1, 13.3). Probe failures become `"unavailable"`, never exceptions.

### 5.7 Warm-up

At startup a daemon thread issues a one-token `generate` call to load the model (with `keep_alive`), embeds one dummy sentence to load the embedder, and touches the Qdrant collection. The first real request therefore does not pay the model load cost against its timeout. If warm-up fails, it is logged and retried on first use; it never blocks startup or health.

---

## 6. Document Classification and Structured Extraction

### 6.1 Classification Flow (Req 5)

The Classifier only reports a result. The pipeline passes results to the single decision function (§7.3); the Classifier never sets status. Two kinds of outcome are kept strictly apart (Req 5.9):

- **Classification uncertainty** (empty text, out-of-set type, confidence below `CONFIDENCE_THRESHOLD`) is a **review reason**. The Document becomes NEEDS_REVIEW with `review_reason` set to `empty_text`, `unclassified`, or `low_confidence`; `failed_stage` and `last_error` are never set; the classification Processing_Job finishes `succeeded`; the review reason is written in the audit entry of the transition (Req 5.10).
- **Technical classification failure** (Ollama unreachable, error, no result within 60 s, or a response that cannot be parsed into a classification result, on every attempt allowed by Req 14.5, including the one repair re-prompt of §6.5) is an **error**. The Document becomes FAILED with `failed_stage=classification` and `last_error` describing the failure; the job is `failed`; the Document is eligible for Retry (§3.5.1).

```mermaid
flowchart TD
    A[OCR text for document] --> B{Text empty?}
    B -- yes --> C["document_type = unclassified, no LLM call (Req 5.7)\nreview_reason = empty_text"]
    B -- no --> D["Ollama classify prompt\n-> {document_type, confidence}"]
    D --> E{Technical failure on every allowed attempt?\nunreachable, error, 60 s timeout, unparsable}
    E -- yes --> F["FAILED, failed_stage=classification,\nlast_error set (Req 5.6); recover with POST /retry"]
    E -- no --> G{type in invoice/receipt/contract?}
    G -- no --> H["document_type = unclassified (Req 5.5)\nreview_reason = unclassified"]
    G -- yes --> I["store type + confidence on documents"]
    C --> Z["decide_escalation -> (true, reason)\nNEEDS_REVIEW, escalated=true, review_reason set,\nno failed_stage, no last_error, job succeeded"]
    H --> Z
    I --> J{confidence >= threshold?}
    J -- no --> L["review_reason = low_confidence\n(type and confidence are kept)"]
    L --> Z
    J -- yes --> K[continue to extraction]
```

When the Document is in NEEDS_REVIEW for `low_confidence`, `unclassified`, or `empty_text`, the reviewer chooses the type in the Review_Center and the Frontend calls `POST /api/documents/{id}/extract` with `document_type` (§6.2.1).

Classification confidence is the model's self-reported 0.00-1.00 value, stored in `documents.classification_confidence` (Approved D-08). It is **owned** by the Classifier and the documents row: only classification confidence drives escalation (Req 14.4, OI-23); per-field confidence is informational. When a reviewer overrides the type (§7.5), `classification_confidence` is set to NULL (the type is now reviewer-asserted), and the threshold rule does not apply to a NULL confidence.

### 6.2 Extraction Flow (Req 6)

```mermaid
flowchart TD
    A["POST /api/documents/{id}/extract\n{document_type?}"] --> B{Document exists?}
    B -- no --> Z1[404, no job, no record]
    B -- yes --> O{document_type supplied?}
    O -- yes --> O1{value in invoice/receipt/contract?}
    O1 -- no --> Z4[422 document_type invalid, no change, no job]
    O1 -- yes --> O2{status NEEDS_REVIEW?}
    O2 -- no --> Z5["409 CONFLICT naming the current status,\nno change, no job"]
    O2 -- yes --> C
    O -- no --> C{effective type in invoice/receipt/contract?}
    C -- no --> Z2[422 not eligible, no job, no record]
    C -- yes --> C2{PROCESSING allowed from current status?}
    C2 -- no --> Z3[409 CONFLICT, no job]
    C2 -- yes --> J["one transaction: override -> documents.document_type + audit entry;\nstatus -> PROCESSING (clears review_reason); insert job; return 202 {job_id, status}"]
    J --> W["worker: Ollama generate_json (120 s per attempt)"]
    W --> F{Reachable on some attempt?}
    F -- no --> G["extraction_records: status=failed, error_details;\nDocument FAILED, failed_stage=extraction (Req 6.8); recover with POST /retry"]
    F -- yes --> H{Output parses as a JSON object?}
    H -- no --> I["extraction_records: status=failed, extracted_json NULL, raw_output kept;\nno file saved; NEEDS_REVIEW, review_reason=extraction_invalid (Req 6.7)"]
    H -- yes --> K["store lenient JSON; check Strict schema"]
    K --> L{Strictly valid?}
    L -- no --> M["status=invalid + error_details; no file saved;\nNEEDS_REVIEW, review_reason=extraction_invalid (Req 6.7)"]
    L -- yes --> N["status=succeeded; save DATA_DIR/extracted/{id}.json (Req 6.9)"]
```

The eligibility checks run in the route (synchronously) before any job exists, so rejected requests create no job and no record (Req 6.2, 6.3). The effective type is the valid override when one is supplied, otherwise `documents.document_type`.

### 6.2.1 Extract with a `document_type` override (Req 6.11-6.14, 8.15) [ADDITION, Approved D-EXTRACT-OVERRIDE]

`ExtractRequest` has one optional field, `document_type: Literal["invoice", "receipt", "contract"] | None`. The override is valid only while the Document is NEEDS_REVIEW; the check order is fixed so each failure has one clear answer:

| Order | Check | Result |
|---|---|---|
| 1 | Document exists | else 404 |
| 2 | `document_type` value in the set | else 422 identifying `document_type` as invalid (Pydantic) |
| 3 | Status is NEEDS_REVIEW when an override is supplied | else 409 with a message naming the current status |
| 4 | Effective type is extractable; `can_transition(current, PROCESSING)` | else 422 `DOCUMENT_NOT_ELIGIBLE` or 409 |

Checks 1 to 4 change nothing and create no job when they fail (Req 6.12). When all pass, **one database transaction** does the following (Req 6.13, 6.14):

1. Set `documents.document_type` to the override and `classification_confidence` to NULL (the type is now reviewer-asserted).
2. Write one audit entry with the Document id, previous type, new type, source `"reviewer override"`, and the timestamp: an `audit_log` row with `reason='reviewer override'`, `previous_state` and `new_state` both `NEEDS_REVIEW` (the status is unchanged by this row), and `details={"event": "document_type_override", "previous_type": ..., "new_type": ...}`. It is not a status transition, so the one-row-per-accepted-transition rule (Property 27, Property 41) applies to the transition row of step 3 and counts this row separately.
3. `StatusTransitionService.transition(NEEDS_REVIEW -> PROCESSING)`, which clears `review_reason`; the audit entry of this transition keeps the previous `review_reason`.
4. Insert the `queued` job with `start_stage=extraction` and return 202.

The Extractor uses the Extraction_Schema of the override type. An extract request **without** an override on a NEEDS_REVIEW Document whose type is already valid (for example `extraction_invalid` or `validation_failed`) is a normal re-extraction, with the same NEEDS_REVIEW to PROCESSING transition. The review request (§7.4) remains an alternative path for an unclassified Document, where the reviewer supplies `corrected_json` with the override.

### 6.3 Lenient vs Strict Extraction Models [ADDITION, Approved D-LENIENT]

Two model families per type. Field lists are proposed under OI-09 and flagged for domain sign-off.

```python
# schemas/invoice.py  (receipt.py and contract.py follow the same pattern)
class LenientLineItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    description: str | None = None
    quantity: str | float | int | None = None
    unit_price: str | float | int | None = None
    amount: str | float | int | None = None

class InvoiceLenient(BaseModel):                 # storage form of LLM output (Lenient_Extraction)
    model_config = ConfigDict(extra="allow")     # unknown keys preserved
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None              # kept as returned, e.g. "31/02/2024"
    due_date: str | None = None
    line_items: list[LenientLineItem] | None = None
    subtotal: str | float | int | None = None
    tax_amount: str | float | int | None = None
    total_amount: str | float | int | None = None
    currency: str | None = None

class InvoiceSchema(BaseModel):                  # Strict_Schema: corrected/approved JSON only
    vendor_name: str
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    line_items: list[LineItem] = []
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal
    currency: str | None = None

class ReceiptSchema(BaseModel):
    merchant_name: str
    document_number: str                         # required by Req 6.4; used by the duplicate key
    transaction_date: date
    items: list[LineItem] = []
    total_amount: Decimal
    payment_method: str | None = None

class ContractSchema(BaseModel):
    parties: list[str]
    effective_date: date | None = None           # "contract date" for the duplicate key
    expiration_date: date | None = None
    contract_value: Decimal | None = None
    key_terms: list[str] = []
    document_number: str | None = None
```

Rules for the two families:

- **Storage.** `extraction_records.extracted_json` stores the parsed JSON object **as returned** (a dict; the Lenient model only provides a typed view and detects unusable shapes). `raw_output` stores the raw model text. Nothing is coerced or dropped, so reviewers see invalid dates and strings (Req 6.5).
- **Strict use.** `StrictSchema.model_validate(...)` is applied (a) to the lenient dict right after extraction to set `extraction_status`, and (b) to `corrected_json` or the approved lenient JSON in the review flow (§7.4). Approval requires strict validity.
- **Validator input.** The Validator runs on the lenient dict and parses dates and numbers itself (§7.1), so a bad date produces a failing rule instead of a rejected record (Req 7.3).
- **Serialization.** Strict models serialize with `model_dump(mode="json")` (Decimal to string, date to ISO). The SQLAlchemy engine also uses `json_serializer=lambda o: json.dumps(o, default=json_default)` where `json_default` encodes `Decimal` and `date`, so no repository fails on those types.
- **Required fields** for the `required_fields_rule` are derived from the Strict schema (`field.is_required()`), keeping the two families aligned.

### 6.4 Confidence Handling

- Classification confidence: §6.1.
- Per-field confidence (informational, Approved D-08): the extraction prompt may request a parallel `field_confidence` map, stored in `extraction_records.field_confidence` (JSON, nullable). It is shown in the review UI and never triggers escalation.

### 6.5 Retry / Repair Policy

- **Repair.** If the Extractor or Classifier receives text that is not a JSON object, it makes at most **one** repair re-prompt (bounded by the stage timeout and budget). If that also fails, extraction stores `status=failed` with `raw_output` and the run ends in NEEDS_REVIEW with `review_reason=extraction_invalid` (Req 6.7), while classification treats a response that cannot be parsed into a classification result as a **technical classification failure** (Req 5.6): the attempt counts as failed, the stage retries of §3.5 apply, and after the last attempt the Document is FAILED with `failed_stage=classification`. A well-formed result with an out-of-set type is not a failure; it is `unclassified` (Req 5.5).
- **Transport errors** (connection refused, timeout) are retried by the JobRunner, up to 3 times with backoff (§3.5), not inside the Extractor, so retry logic exists in exactly one place.

---

## 7. Validation and Human-in-the-Loop Review

### 7.1 Rule Engine Design (Req 7)

Pure deterministic Python, no LLM (Req 7.1, 7.9). The Validator operates on the **lenient** dict. Each rule parses what it needs:

```python
def parse_date(v) -> date | None:        # ISO 8601 and DD/MM/YYYY (proposed, OI-41); real calendar dates only
def parse_money(v) -> Decimal | None:    # str or number; strips whitespace and thousands separators; rejects NaN/inf

class RuleBasedValidator:
    RULES = {
        "invoice":  [required_fields, date_validity, numeric_validity, duplicate, total_consistency],
        "receipt":  [required_fields, date_validity, numeric_validity, duplicate],
        "contract": [required_fields, date_validity, numeric_validity, duplicate],
    }
    def __init__(self, duplicates: DuplicateLookup): self._dups = duplicates

    def validate(self, document_id, document_type, data) -> list[ValidationRuleResult]:
        out = []
        for rule in self.RULES[document_type]:
            try: out.append(rule(self, document_id, data))
            except Exception as exc:                       # a rule that cannot run is a FAIL, others continue (Req 7.8)
                out.append(ValidationRuleResult(rule.__name__, passed=False, details=f"cannot run: {exc}"[:1000]))
        return out
```

The Validator is a pure function of `(document_type, data, duplicate lookup answer)`. It never writes status; it returns results that the caller stores (`validation_results`) and passes to the decision function (Req 14.8).

**Validate input selection (Req 7.10, 7.11; OI-53).** `POST /api/documents/{id}/validate` (`validation_service.py`) chooses its input by one function, `select_validation_input(session, document_id)`:

1. The `corrected_json` of the latest `review_records` row (by `reviewed_at`) whose `corrected_json` is not NULL.
2. Otherwise, the `extracted_json` of the latest `extraction_records` row (by `created_at`, ties by `rowid`) whose `extracted_json` is not NULL.
3. Otherwise, **HTTP 409 `CONFLICT` with the message "no extraction available"**; no `validation_results` row is created and nothing else changes.

A Document that does not exist returns 404 first. The selection ignores `extraction_status`: an `invalid` extraction with stored lenient JSON is validated like any other. **Known risk (OI-53):** a `corrected_json` that is older than a newer re-extraction still takes precedence under this rule, so a re-extraction after a review is validated against the stale corrected data. The design implements the rule as written and records the risk; OI-53 stays open for a decision (for example, ignoring reviews older than the latest extraction).

### 7.2 Rule List (Req 7.3, proposed parameters pending OI-41)

| Rule | Checks | Proposed parameters |
|---|---|---|
| `required_fields` | Every field required by the Strict schema is present and non-empty after trimming | Derived from the Strict schema |
| `date_validity` | Every date field parses to a real calendar date | ISO `YYYY-MM-DD` and `DD/MM/YYYY` |
| `numeric_validity` | Every monetary field parses and lies within range | 0.00 to 999,999,999.99 |
| `duplicate` | An earlier-uploaded Document of the same type has the same key (§7.2.1) | Ordered by `(uploaded_at, id)`; only the later document is flagged |
| `total_consistency` (invoice) | sum(line amounts) + tax == total within tolerance | Tolerance 0.01 |

Details strings are at most 1,000 characters. A total mismatch records `expected`, `found`, and `difference` (found minus expected), each rounded to 2 decimals (Req 7.7).

#### 7.2.1 Duplicate keys and lookup

| Type | Key (normalized: trim, casefold, collapse spaces; amounts quantized to 0.01) |
|---|---|
| invoice | vendor_name, invoice_number, total_amount |
| receipt | merchant_name, document_number, total_amount |
| contract | sorted party names, effective_date (parsed) |

The `DuplicateLookup` implementation (`SqlDuplicateLookup`, a repository adapter) loads the latest extraction JSON of earlier-uploaded Documents of the same type, normalizes each with the same helper, and compares in Python. At the sizing assumption of up to 1,000 documents this is cheap. A document with an unparseable key field fails `required_fields` or `numeric_validity` and the duplicate rule reports fail with the field named (Req 7.8).

### 7.3 Status State Machine, Transition Table, and StatusTransitionService [Approved D-05]

**Statuses (uppercase):** PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED. The former values `ocr_failed`, `reviewed`, `indexed`, and `escalated` do not exist as statuses. Escalation is the boolean `documents.escalated`. Index progress is `documents.index_status`. Two mutually exclusive field groups explain a non-success status (Req 14.14):

| Status | Required fields | Must be NULL |
|---|---|---|
| FAILED | `failed_stage`, `last_error` | `review_reason` |
| NEEDS_REVIEW | `review_reason` (one of `low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`), `escalated=1` | `failed_stage`, `last_error` |
| APPROVED | none (`review_reason` is **retained** from NEEDS_REVIEW as history, Req 14.11) | `failed_stage`, `last_error` |
| PENDING, PROCESSING, COMPLETED | none | `failed_stage`, `last_error`, `review_reason` |

The requirements' list of review reasons has exactly these five values. A technical extraction failure is FAILED (`failed_stage=extraction`), not a review reason, so there is no `extraction_failed` reason.

```mermaid
stateDiagram-v2
    [*] --> PENDING: upload accepted
    PENDING --> PROCESSING: worker claims the upload job
    PROCESSING --> COMPLETED: all stages ok, all rules pass, indexed, no review needed
    PROCESSING --> NEEDS_REVIEW: decide_escalation returns (true, review_reason)
    PROCESSING --> FAILED: technical failure after retries, budget exceeded, startup sweep
    NEEDS_REVIEW --> APPROVED: review saved, strict valid, no unacknowledged failures
    NEEDS_REVIEW --> PROCESSING: POST /extract (with or without document_type override) or POST /ocr; clears review_reason
    NEEDS_REVIEW --> FAILED: permitted by the table; no current flow uses it
    FAILED --> PROCESSING: POST /retry (resume at failed_stage), POST /ocr, or POST /extract; clears failed_stage and last_error
    COMPLETED --> PROCESSING: re-run (POST /ocr or POST /extract)
    COMPLETED --> NEEDS_REVIEW: POST /validate finds a failing rule (validation_failed)
    APPROVED --> PROCESSING: re-run (POST /ocr or POST /extract)
```

**Transition_Table** (this exact table is also written to `docs/architecture.md`, and a test compares the document with the code constant):

| From | Permitted targets |
|---|---|
| PENDING | PROCESSING |
| PROCESSING | COMPLETED, FAILED, NEEDS_REVIEW |
| NEEDS_REVIEW | APPROVED, PROCESSING, FAILED |
| FAILED | PROCESSING |
| COMPLETED | PROCESSING, NEEDS_REVIEW |
| APPROVED | PROCESSING |

**Who triggers each transition:**

| Transition | Triggered by | Condition |
|---|---|---|
| PENDING to PROCESSING | JobRunner worker (`claim`) | The upload job is picked up (the only transition that happens at claim time) |
| PROCESSING to COMPLETED | JobRunner end-of-run via `decide_escalation` | All stages succeeded, no failing rule, indexed, no review needed (Req 14.13); clears `failed_stage`, `last_error`, `review_reason` |
| PROCESSING to NEEDS_REVIEW | JobRunner end-of-run via `decide_escalation` | Returns `(true, reason)` with reason `empty_text`, `unclassified`, `low_confidence`, `extraction_invalid`, or `validation_failed`; sets `review_reason` and `escalated=true`; never sets `failed_stage` or `last_error` (Req 14.3, 14.4, 14.9) |
| PROCESSING to FAILED | JobRunner (technical failure after retries, or budget exceeded) and the startup sweep | Sets `failed_stage` and `last_error`; audit entry carries `failed_stage` (Req 14.15) |
| NEEDS_REVIEW to APPROVED | `ReviewService` | Strict valid and zero unacknowledged failures (Req 8.8); `review_reason` is retained |
| NEEDS_REVIEW to PROCESSING | `POST /extract` route (with or without `document_type` override) or `POST /ocr` route, in the same transaction that inserts the job | Clears `review_reason`; the audit entry keeps the previous one (Req 6.14, 14.11) |
| NEEDS_REVIEW to FAILED | None. The table permits it (Req 14.10); no flow in this design uses it | Reserved |
| FAILED to PROCESSING | `POST /retry`, `POST /ocr`, or `POST /extract` route, in the same transaction that inserts the job | Clears `failed_stage` and `last_error`; the audit entry keeps them (Req 14.11) |
| COMPLETED to PROCESSING | `POST /ocr` or `POST /extract` route | Re-run |
| COMPLETED to NEEDS_REVIEW | `ValidationService` via `decide_escalation` | `POST /validate` finds a failing rule: `review_reason=validation_failed`, `escalated=true` |
| APPROVED to PROCESSING | `POST /ocr` or `POST /extract` route | Re-run |

For a standalone `POST /validate` on a Document whose status has no permitted route to NEEDS_REVIEW (for example APPROVED, PROCESSING, or FAILED), the results are stored and the status is left unchanged; the service asks the guard only when `can_transition` is true, so this does not produce rejected-transition log noise.

**`StatusTransitionService`: the only writer of `documents.status`.**

```python
TRANSITIONS: Mapping[Status, frozenset[Status]] = {
    PENDING:      frozenset({PROCESSING}),
    PROCESSING:   frozenset({COMPLETED, FAILED, NEEDS_REVIEW}),
    NEEDS_REVIEW: frozenset({APPROVED, PROCESSING, FAILED}),
    FAILED:       frozenset({PROCESSING}),
    COMPLETED:    frozenset({PROCESSING, NEEDS_REVIEW}),
    APPROVED:     frozenset({PROCESSING}),
}

def can_transition(current: Status, target: Status) -> bool: return target in TRANSITIONS[current]

class StatusTransitionService:
    def transition(self, session, document_id, target, *, actor, reason=None, job_id=None,
                   failed_stage=None, last_error=None, review_reason=None, escalated=None,
                   details=None) -> Document:
        """Validate, update, audit, in the caller's transaction. Raises InvalidTransitionError (maps to 409)."""
        row = session.execute(select(Document.status, Document.failed_stage, Document.last_error,
                                     Document.review_reason).where(Document.id == document_id)).one()
        current = row.status
        if not can_transition(current, target):
            log.error("status.transition_rejected", document_id=document_id, current=current, target=target)   # Req 14.12
            raise InvalidTransitionError(document_id, current, target)
        if target == FAILED and not (failed_stage and last_error):
            raise ValueError("FAILED requires failed_stage and last_error")                                    # Req 14.14
        if target == NEEDS_REVIEW and review_reason not in REVIEW_REASONS:
            raise ValueError("NEEDS_REVIEW requires a review_reason")                                          # Req 14.9, 14.14
        cleared = {k: v for k, v in (("failed_stage", row.failed_stage), ("last_error", row.last_error),
                                     ("review_reason", row.review_reason)) if v and target == PROCESSING}      # Req 14.11
        updated = session.execute(
            update(Document).where(Document.id == document_id, Document.status == current)                   # compare-and-set
            .values(status=target, **side_effects(target, failed_stage, last_error, review_reason, escalated))).rowcount
        if updated != 1:                                          # lost a race: re-read and reject the same way
            raise InvalidTransitionError(document_id, current, target)
        audit_log_repo.add(session, document_id, previous_state=current, new_state=target, actor=actor, reason=reason,
                           job_id=job_id,
                           review_reason=review_reason if target == NEEDS_REVIEW else None,    # Req 14.15
                           failed_stage=failed_stage if target == FAILED else None,            # Req 14.15
                           details={**(details or {}), **({"cleared": cleared} if cleared else {})})   # Req 14.2, 14.11, 6.13
```

`side_effects`:

| Entering | Effect |
|---|---|
| PROCESSING | Clears `failed_stage`, `last_error`, `review_reason`, and `escalated` (the previous values are kept in the audit entry, Req 14.11) |
| FAILED | Sets `failed_stage` and `last_error`; clears `review_reason` |
| NEEDS_REVIEW | Sets `review_reason` and `escalated=true`; clears `failed_stage` and `last_error` |
| COMPLETED | Clears `failed_stage`, `last_error`, and `review_reason` |
| APPROVED | Clears `failed_stage` and `last_error`; **retains** `review_reason` and `escalated` as history (Req 14.11) |

`updated_at` is set on every change.

Rejected transitions leave status unchanged and write a log entry with the document id, current status, and rejected target (Req 14.12); they do not write an `audit_log` row. No other code writes `documents.status`: `DocumentsRepo` has no status setter, and a source-scan test fails if `status=` is assigned or `UPDATE documents SET status` appears outside `status_service.py`.

**The single escalation decision function (Req 14.8)** is a pure function in `agent.py`:

```python
@dataclass(frozen=True)
class DocumentState:
    document_type: str | None            # None or 'unclassified' means unclassified
    classification_confidence: float | None
    ocr_text_present: bool
    extraction_status: str | None        # latest extraction: succeeded | invalid | failed | None
    validation_failures: tuple[str, ...] # failing rule names (unacknowledged)

ReviewReason = Literal["low_confidence", "unclassified", "empty_text", "extraction_invalid", "validation_failed"]
REVIEW_REASONS = frozenset(get_args(ReviewReason))

def decide_escalation(s: DocumentState, threshold: float) -> tuple[bool, ReviewReason | None]:
    """Pure. Returns (escalate, review_reason); review_reason is None exactly when escalate is False.
    Precedence: the first matching row wins, so each escalation has exactly one reason (Req 14.9)."""
    if not s.ocr_text_present:                                             return (True, "empty_text")          # Req 5.7
    if s.document_type in (None, "unclassified"):                          return (True, "unclassified")        # Req 5.5
    if s.classification_confidence is not None and s.classification_confidence < threshold:
                                                                           return (True, "low_confidence")      # Req 5.4
    if s.extraction_status in (None, "invalid", "failed"):                 return (True, "extraction_invalid")  # Req 6.7
    if s.validation_failures:                                              return (True, "validation_failed")   # Req 7.6
    return (False, None)                                                   # COMPLETED
```

Rules for the function and its callers:

- **Technical failures are not inputs.** A technical failure (classification, extraction transport, indexing, OCR, budget) ends the stage in FAILED before the decision step; `decide_escalation` never returns a failure and never sets `failed_stage` or `last_error` (Req 14.9).
- **Indexing is a precondition, not a review reason.** The runner calls `decide_escalation` only after the indexing stage succeeded, or after it recorded the "no text available" outcome for empty OCR text, which `empty_text` already covers. `index_status` is therefore not a field of `DocumentState`. (The earlier draft's `not_indexed` review reason is removed because it is not one of the five reasons of Req 14.9.)
- **`NEEDS_REVIEW` for `extraction_invalid` includes a missing extraction** (`None`) when the type is extractable but no extraction ran, so a Document is never COMPLETED without a strictly valid extraction.
- **Review override.** After a reviewer override, `classification_confidence` is NULL, so the threshold rule does not apply (§6.1).

Classifier, Extractor, and Validator only report results into `DocumentState`; they do not set status (Req 14.8). A `(True, reason)` result is applied as `NEEDS_REVIEW` with `escalated=true` and `review_reason=reason` (Req 14.3, 14.4, 14.9), and the reason is written in the audit entry (Req 14.15).

### 7.4 Review Flow (Req 8)

```mermaid
sequenceDiagram
    participant R as Reviewer (Frontend)
    participant API as POST /api/documents/{id}/review
    participant S as Strict schema
    participant VAL as Validator (lenient data)
    participant DB as SQLite
    participant ST as StatusTransitionService

    R->>API: {reviewer_status, corrected_json?, document_type?, acknowledgements?[{rule, reason}]}
    API->>DB: document exists? (404)  status == NEEDS_REVIEW? else 409 CONFLICT, message names the current status (Req 8.14)
    API->>API: reviewer_status valid? override only when type is unclassified, in {invoice,receipt,contract}? (422)
    API->>API: effective JSON = corrected_json, else latest extracted_json; none -> 422 corrected_json required
    API->>S: validate effective JSON against Strict schema of effective type (Req 8.4)
    alt strict invalid
        API-->>R: 422 per-field errors, nothing stored, status unchanged (Req 8.5)
    else strict valid
        API->>API: acknowledgements: rule must be a failing non-data rule (duplicate) with non-empty reason, else 422 (Req 8.12, 8.13)
        API->>VAL: re-run on effective JSON (as dict)
        VAL-->>API: results
        API->>DB: one transaction: insert review_records (corrected_json, document_type_override, acknowledgements), replace validation_results, set documents.document_type and NULL confidence if override
        Note over DB: extraction_records.extracted_json untouched (Req 8.10)
        alt every failing rule is acknowledged
            API->>ST: NEEDS_REVIEW -> APPROVED (Req 8.8)
        else unacknowledged failures remain
            Note over API: status stays NEEDS_REVIEW (Req 8.9)
        end
        API-->>R: 200 + remaining failures (if any)
    end
```

Details:

- **409 rule (Req 8.14).** The review route reads the Document status first. Any status other than NEEDS_REVIEW (PENDING, PROCESSING, COMPLETED, FAILED, APPROVED) returns `409 CONFLICT` with a message such as `"review requires status NEEDS_REVIEW; current status is COMPLETED"`; no `review_records` row is stored, no validation row is replaced, and the Document is unchanged. The check runs before body validation of `corrected_json`, so a stale browser tab never produces a misleading 422. A Document that is APPROVED stays APPROVED with its `review_reason` retained.
- **Selection in the Review_Center (Req 8.15).** For `review_reason` in `low_confidence`, `unclassified`, `empty_text` the preferred path is `POST /extract` with `document_type` (§6.2.1); the review request with an override remains available for an unclassified Document.
- **Unclassified documents** have no extraction record, so the reviewer supplies `corrected_json` together with the `document_type` override. An override on a Document whose type is already invoice, receipt, or contract is rejected with a field error on `document_type`.
- **Acknowledgements** are allowed only for non-data rules (`duplicate` today; the set is a constant `NON_DATA_RULES`). An acknowledgement for `required_fields`, `date_validity`, `numeric_validity`, or `total_consistency`, an unknown rule name, or an empty reason is rejected (Req 8.13). A strictly valid JSON cannot normally fail the data rules, so in practice data-rule failures only occur for values that pass the strict types but break a rule (for example, a total mismatch). Those can never be acknowledged and must be corrected.
- **Vector payload.** After the transaction commits, an override also calls `VectorStore.set_document_type` (best effort; failure is logged and recorded on the job log, since no search filter depends on it yet).
- **Indexing** is unaffected by review: the Indexer only ever reads OCR text (Approved D-13 dropped; see §7.6).

### 7.5 Original vs Corrected JSON (Req 8.10)

`extraction_records.extracted_json` and `raw_output` are immutable after the row is written. `review_records.corrected_json` holds the reviewer's version (NULL for an approval without edits). Approval of an uncorrected extraction requires that the stored lenient JSON passes the Strict schema.

### 7.6 What Is Indexed (Approved; replaces D-13)

The Indexer indexes **OCR text only**. Corrected or extracted values are not indexed, so a review never changes search results (Req 9.1, 8.10, OI-13 resolved). NEEDS_REVIEW documents are indexed as soon as OCR text exists. The earlier proposal `COALESCE(corrected_json, extracted_json)` is dropped.

---

## Data Models

§8-§10 cover the SQLite relational schema (ERD, the six Blueprint tables plus approved additions), the Qdrant vector collection, and the chunking, embedding, and hybrid-search shapes.

## 8. Database Design (SQLite)

### 8.1 ERD

```mermaid
erDiagram
    DOCUMENTS ||--o{ OCR_RESULTS : has
    DOCUMENTS ||--o{ EXTRACTION_RECORDS : has_attempts
    DOCUMENTS ||--o{ VALIDATION_RESULTS : has
    DOCUMENTS ||--o{ REVIEW_RECORDS : has
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : has
    DOCUMENTS ||--o{ PROCESSING_JOBS : has
    DOCUMENTS ||--o{ AUDIT_LOG : has
    DOCUMENTS ||--o{ CHAT_CITATIONS : cited_by
    CHAT_CONVERSATIONS ||--o{ CHAT_MESSAGES : has
    CHAT_MESSAGES ||--o{ CHAT_CITATIONS : has

    DOCUMENTS {
        text id PK
        text original_filename
        text file_path "relative to DATA_DIR"
        text file_hash UK
        text mime_type
        integer file_size
        integer page_count "nullable, PDFs and images"
        text status "PENDING PROCESSING COMPLETED FAILED NEEDS_REVIEW APPROVED"
        text document_type "nullable"
        real classification_confidence "nullable"
        text failed_stage "nullable, set only for FAILED"
        text last_error "nullable, set only for FAILED"
        text review_reason "nullable, low_confidence unclassified empty_text extraction_invalid validation_failed"
        integer escalated "boolean, default 0"
        text index_status "not_indexed indexed failed"
        text uploaded_at
        text updated_at
    }
    OCR_RESULTS {
        text id PK
        text document_id FK
        integer page_number
        text extracted_text
        text ocr_engine
        integer processing_time_ms
        text bounding_boxes "JSON nullable"
        text status "completed failed"
        text error_details "nullable"
        text created_at
    }
    EXTRACTION_RECORDS {
        text id PK
        text document_id FK
        text document_type
        text extracted_json "lenient JSON, nullable"
        text raw_output "lenient raw LLM text, nullable"
        text extraction_model
        text extraction_status "succeeded invalid failed"
        text error_details "nullable"
        text field_confidence "JSON nullable"
        text created_at
    }
    VALIDATION_RESULTS {
        text id PK
        text document_id FK
        text validation_rule
        text result
        text details
        text created_at
    }
    REVIEW_RECORDS {
        text id PK
        text document_id FK
        text reviewer_status
        text corrected_json "nullable"
        text document_type_override "nullable"
        text acknowledgements "JSON list of rule, reason"
        text reviewer_id "nullable"
        text reviewed_at
    }
    DOCUMENT_CHUNKS {
        integer id PK "autoincrement, also FTS rowid"
        text document_id FK
        integer page_number
        text chunk_text
        integer chunk_index
        text created_at
    }
    PROCESSING_JOBS {
        text id PK
        text document_id FK
        text job_type
        text start_stage
        text current_stage
        text status "queued running succeeded failed"
        text stage_progress "JSON"
        integer attempt
        text error_details "nullable"
        text created_at
        text started_at
        text heartbeat_at
        text deadline_at
        text finished_at
    }
    AUDIT_LOG {
        text id PK
        text document_id FK
        text job_id "nullable"
        text previous_state
        text new_state
        text actor
        text reason
        text review_reason "nullable, set on transitions into NEEDS_REVIEW"
        text failed_stage "nullable, set on transitions into FAILED"
        text details "JSON nullable: cleared values, document_type override"
        text created_at
    }
    CHAT_CONVERSATIONS {
        text id PK
        text created_at
    }
    CHAT_MESSAGES {
        text id PK
        text conversation_id FK
        text role
        text content
        text created_at
    }
    CHAT_CITATIONS {
        text id PK
        text message_id FK
        text document_id FK
        text original_filename
        integer page_number
    }
```

The duplicate `status` line of the first draft is removed. `chunks_fts` (FTS5 virtual table) is not drawn; see §8.3.

### 8.2 The Six Blueprint Tables (authoritative, per requirements.md; with approved column changes)

| Table | Columns (type) | Indexes / Constraints |
|---|---|---|
| `documents` | `id` TEXT PK (UUID), `original_filename` TEXT NOT NULL, `file_path` TEXT NOT NULL (**relative to `DATA_DIR`**, e.g. `uploads/<uuid>.pdf`), `file_hash` TEXT NOT NULL, `mime_type` TEXT NOT NULL, `file_size` INTEGER NOT NULL CHECK(file_size > 0), `page_count` INTEGER NULL [ADDITION], `status` TEXT NOT NULL CHECK(status IN ('PENDING','PROCESSING','COMPLETED','FAILED','NEEDS_REVIEW','APPROVED')), `document_type` TEXT NULL CHECK(document_type IN ('invoice','receipt','contract','unclassified')), `classification_confidence` REAL NULL CHECK(classification_confidence BETWEEN 0 AND 1), `failed_stage` TEXT NULL, `last_error` TEXT NULL, `review_reason` TEXT NULL CHECK(review_reason IN ('low_confidence','unclassified','empty_text','extraction_invalid','validation_failed')), `escalated` INTEGER NOT NULL DEFAULT 0 CHECK(escalated IN (0,1)), `index_status` TEXT NOT NULL DEFAULT 'not_indexed' CHECK(index_status IN ('not_indexed','indexed','failed')), `uploaded_at` TEXT NOT NULL, `updated_at` TEXT NOT NULL | UNIQUE index on `file_hash` (Req 1.6); index on `status`; index on `uploaded_at`; CHECK(status <> 'FAILED' OR (failed_stage IS NOT NULL AND last_error IS NOT NULL AND review_reason IS NULL)) and CHECK(status <> 'NEEDS_REVIEW' OR (review_reason IS NOT NULL AND failed_stage IS NULL AND last_error IS NULL)) (Req 14.14). The CHECK for PENDING, PROCESSING, and COMPLETED (all three NULL) is enforced by `StatusTransitionService` and Property 50, because APPROVED legitimately keeps `review_reason` |
| `ocr_results` | `id` TEXT PK, `document_id` TEXT NOT NULL FK, `extracted_text` TEXT NOT NULL DEFAULT '', `page_number` INTEGER NOT NULL **CHECK(page_number >= 1)**, `ocr_engine` TEXT NOT NULL, `processing_time_ms` INTEGER NULL, `bounding_boxes` TEXT NULL (JSON), `status` TEXT NOT NULL CHECK(status IN ('completed','failed')), `error_details` TEXT NULL, `created_at` TEXT NOT NULL | UNIQUE(`document_id`,`page_number`); FK ON DELETE CASCADE; index on `document_id`. The former upper bound of 500 is removed: the page limit is enforced by `MAX_PDF_PAGES` at upload (Req 1.9), so changing the setting never requires a migration |
| `extraction_records` | `id` TEXT PK, `document_id` TEXT NOT NULL FK, `document_type` TEXT NOT NULL, `extracted_json` TEXT **NULL** (lenient parsed JSON), `raw_output` TEXT NULL (lenient raw model text), `extraction_model` TEXT NOT NULL, `extraction_status` TEXT NOT NULL CHECK(extraction_status IN ('succeeded','invalid','failed')), `error_details` TEXT NULL, `field_confidence` TEXT NULL (JSON), `created_at` TEXT NOT NULL | FK ON DELETE CASCADE; **index on (`document_id`, `created_at`)**. **Cardinality: many rows per document** (every extraction attempt writes a row; rows are never updated). The **current** extraction is the latest by `created_at` (ties broken by `rowid`), read through `extraction_records_repo.latest(document_id)`. OCR re-run deletes all rows (Req 23.6) |
| `validation_results` | `id` TEXT PK, `document_id` TEXT NOT NULL FK, `validation_rule` TEXT NOT NULL, `result` TEXT NOT NULL CHECK(result IN ('pass','fail')), `details` TEXT NOT NULL CHECK(length(details) <= 1000), `created_at` TEXT NOT NULL | FK ON DELETE CASCADE; index on (`document_id`,`validation_rule`). A validation run replaces the document's rows in one transaction, so the table always holds the latest run |
| `review_records` | `id` TEXT PK, `document_id` TEXT NOT NULL FK, `reviewer_status` TEXT NOT NULL CHECK(reviewer_status IN ('approved','corrected')), `corrected_json` TEXT NULL, `document_type_override` TEXT NULL CHECK(document_type_override IN ('invoice','receipt','contract')), `acknowledgements` TEXT NULL (JSON list of `{rule, reason}`), `reviewer_id` TEXT NULL, `reviewed_at` TEXT NOT NULL | FK ON DELETE CASCADE; index on `document_id`. The detail endpoint returns the latest by `reviewed_at` |
| `document_chunks` | `id` INTEGER PK AUTOINCREMENT (also the FTS5 rowid; an integer key keeps the FTS rowid stable across `VACUUM`, which can renumber implicit rowids), `document_id` TEXT NOT NULL FK, `page_number` INTEGER NOT NULL CHECK(page_number >= 1), `chunk_text` TEXT NOT NULL CHECK(length(chunk_text) >= 1) (the upper bound is `CHUNK_MAX_CHARS`, enforced by the chunker, so changing the setting never needs a migration), `chunk_index` INTEGER NOT NULL CHECK(chunk_index >= 0), `created_at` TEXT NOT NULL | UNIQUE(`document_id`,`chunk_index`); FK ON DELETE CASCADE; index on `document_id` |

Storing `file_path` relative to `DATA_DIR` keeps the database portable between a native run and the Compose volume. Absolute paths are resolved with `resolve_under_data_dir(rel)`, which rejects any path that escapes `DATA_DIR`.

### 8.3 Approved Additions [ADDITION beyond the Blueprint's six tables]

| Addition | Where | Resolves | Rationale |
|---|---|---|---|
| `documents.failed_stage`, `last_error`, `review_reason`, `escalated`, `index_status`, `classification_confidence`, `page_count` | existing table | OI-05, OI-06, OI-08, Req 14.9, 14.14, 9.10 | Failure visibility, review reason (never an error), escalation flag, index state, classification confidence, upload page count |
| `audit_log.review_reason`, `failed_stage`, `details` | new table columns | Req 14.15, 14.11, 6.13 | Transition into NEEDS_REVIEW records the reason, into FAILED the stage; `details` keeps the values cleared by a transition to PROCESSING and the document_type override entry (previous type, new type, source "reviewer override") |
| `ocr_results.bounding_boxes`, `status`, `error_details` | existing table | OI-07, Req 4.2, 4.4 | Persist boxes; record failed pages with reason |
| `extraction_records.raw_output`, `error_details`, `field_confidence`; `extracted_json` nullable | existing table | OI-05, OI-08, Req 6.5-6.8 | Lenient storage without loss |
| `review_records.document_type_override`, `acknowledgements`, `reviewer_id` | existing table | Req 8.11, 8.12, OI-01 | Override and acknowledgement record; reviewer identity stays open |
| `processing_jobs` | new table | OI-06, OI-15, Req 14.5, 23 | Worker-visible job state (below) |
| `audit_log` | new table | OI-06, Req 14.2 | One row per accepted status transition |
| `chat_conversations`, `chat_messages`, `chat_citations` | new tables | OI-06, Req 11.6 | Persisted conversation history; `chat_citations` stores `original_filename` too so history survives without joins |
| `chunks_fts` FTS5 virtual table and triggers | new objects | OI-20, Req 10.1 | BM25 keyword search without a new dependency |

**`processing_jobs` (worker-visible fields).** `id`, `document_id` (FK, cascade), `job_type` (`pipeline`), `start_stage` (`preprocessing` or `extraction`), `current_stage`, `status` (`queued`, `running`, `succeeded`, `failed`), `stage_progress` (JSON map `{stage: {status, attempts, started_at, finished_at, error, pages_done, pages_total}}`), `attempt` (current stage attempt), `error_details`, `created_at`, `started_at`, `heartbeat_at` (updated at each stage and each OCR page), `deadline_at` (`started_at` plus the 10-minute budget), `finished_at`. A partial unique index `ux_jobs_active ON processing_jobs(document_id) WHERE status IN ('queued','running')` allows only one active job per document. The sweep and the frontend read the same row.

**FTS5 and triggers (created by an Alembic migration, never by `create_all`).**

```sql
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    chunk_text, content='document_chunks', content_rowid='id', tokenize='unicode61');

CREATE TRIGGER document_chunks_ai AFTER INSERT ON document_chunks BEGIN
  INSERT INTO chunks_fts(rowid, chunk_text) VALUES (new.id, new.chunk_text);
END;
CREATE TRIGGER document_chunks_ad AFTER DELETE ON document_chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, chunk_text) VALUES ('delete', old.id, old.chunk_text);
END;
CREATE TRIGGER document_chunks_au AFTER UPDATE ON document_chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, chunk_text) VALUES ('delete', old.id, old.chunk_text);
  INSERT INTO chunks_fts(rowid, chunk_text) VALUES (new.id, new.chunk_text);
END;
```

Because `ON DELETE CASCADE` deletes fire the delete trigger, FTS rows disappear with their chunks, which the Property 5 delete test checks. The migration first checks FTS5 availability (`SELECT sqlite_compileoption_used('ENABLE_FTS5')`) and fails with a clear message when FTS5 is missing (confirmed in the setup spike).

**Test schemas use migrations.** Test databases are built by running Alembic to `head`, not `Base.metadata.create_all`, because `create_all` omits the FTS table, the triggers, and the partial index (§15.3).

### 8.4 Cascade / Delete Consistency (Req 2.6-2.8, 23.5; resolves OI-12)

`PRAGMA foreign_keys=ON` on every connection plus `ON DELETE CASCADE` handles relational children atomically. Qdrant and files are not transactional with SQLite, so deletion is ordered and retry-safe:

```python
def delete_document(document_id: str):
    with deletion_lock(document_id):                        # in-process; worker `claim` checks it
        with session_scope() as s, s.begin():               # BEGIN IMMEDIATE for the status read
            doc = documents_repo.get_for_update(s, document_id)      # 404 if absent
            if doc.status == PROCESSING: raise Conflict("document is being processed")   # 409, nothing modified (Req 23.5)
        # 1. Qdrant points (filter on document_id)       -- failure: record part "vector points", abort before touching files/DB
        # 2. files under uploads/, processed/, extracted/ for this document_id -- failure: record part
        # 3. SQLite row delete (cascades to every child, FTS rows via triggers) in one transaction
        # Any failure returns an error naming each failed part (Req 2.8); the row is kept so DELETE can be repeated.
```

Vectors, then files, then the database row last: the row is the source of truth for existence, so a failed delete never hides a document that still has orphaned data, and the user can safely repeat the request. A queued (not yet running) job for the document is removed by the cascade; the worker's `claim` finds no row and skips.

### 8.5 Migrations (Alembic)

One migration per change, autogenerated then hand-reviewed, in `backend/app/db/migrations/` with `alembic.ini` at `backend/`. Because SQLite cannot alter most constraints in place, `env.py` sets `render_as_batch=True` (batch mode recreates the table). The FTS5 table, triggers, and the partial unique index are written as explicit `op.execute` SQL (autogenerate does not see them). Migrations run by an explicit `alembic upgrade head` step (and by the test fixtures); the application never migrates silently.

### 8.6 Timestamps

All `*_at` columns are ISO-8601 UTC strings with microseconds, read through a SQLAlchemy `TypeDecorator`. Microseconds matter because the latest extraction is chosen by `created_at`.

### 8.7 SQLite Connection Setup

```python
# db/session.py
engine = create_engine(settings.DATABASE_URL,
                       connect_args={"check_same_thread": False},
                       json_serializer=lambda o: json.dumps(o, default=json_default))   # Decimal, date, datetime

@event.listens_for(engine, "connect")
def _pragmas(dbapi_conn, _):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA foreign_keys=ON;")
    cur.execute(f"PRAGMA busy_timeout={settings.SQLITE_BUSY_TIMEOUT_MS};")   # Req 23.4: writers wait instead of failing
    cur.close()

def session_scope():                     # one new Session per stage attempt (Req 23.2)
    ...
```

WAL keeps API reads responsive while the worker writes. For in-memory test databases, `poolclass=StaticPool` with `check_same_thread=False` shares one connection, so every session sees the same database (§15.3). The database file sits on a Docker named volume or the native filesystem; bind-mounting it from Windows into a Linux container is avoided because WAL's shared-memory file is unreliable there (§17.1).

---

## 9. Vector Database Design (Qdrant)

### 9.1 Collection Configuration

```python
client.create_collection(
    collection_name="documind_chunks",
    vectors_config=VectorParams(size=embedder.dim, distance=Distance.COSINE),
)
```

- **Vector size** equals the chosen Embedding_Model output dimension (D-19 open); it is read from the embedder at startup, never hard-coded. Changing the model means recreating the collection and re-indexing every document.
- **Distance:** cosine (Approved). Qdrant returns cosine similarity `s` in [-1, 1]; search rescales it as `(s+1)/2` (§10.4).

### 9.2 Payload Schema (Req 9.5)

```json
{ "document_id": "uuid", "page_number": 3, "chunk_index": 12, "document_type": "invoice", "chunk_text": "..." }
```

`document_type` is `"unclassified"` when indexing runs before classification and is updated by `VectorStore.set_document_type` once the type is known or overridden.

### 9.3 Filtering and Delete by Document ID

```python
client.delete(collection_name="documind_chunks",
    points_selector=FilterSelector(filter=Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))])))
```

### 9.4 Indexing order, failure handling, and re-indexing (Req 9.3-9.11) [Approved D-INDEX-ORDER]

SQLite is the source of truth for chunks, and Qdrant is a derived index that can always be rebuilt from SQLite. The Indexer therefore writes in this fixed order:

```
 1. Chunk the OCR text in memory (or, on a Retry, load the stored document_chunks; §9.6).
 2. ONE SQLite transaction: delete the Document's old document_chunks (the delete trigger removes their FTS rows),
    insert the new document_chunks (the insert trigger writes the FTS rows), COMMIT.            (Req 9.3, 9.8)
 3. Generate one embedding per chunk, in memory.                                                (Req 9.4)
 4. Qdrant: delete all points whose payload document_id equals the Document id, then upsert one
    point per chunk. Point ids are deterministic: uuid5(NAMESPACE, f"{document_id}:{chunk_index}"). (Req 9.5)
 5. Set documents.index_status = 'indexed'. This is the last step and only after the upsert succeeded. (Req 9.10)
```

```mermaid
sequenceDiagram
    participant W as Worker (indexing stage)
    participant DB as SQLite (document_chunks + chunks_fts)
    participant E as Embedder
    participant Q as Qdrant
    W->>DB: BEGIN; delete old chunks; insert new chunks (FTS via triggers); COMMIT
    alt chunking or the SQLite transaction fails
        DB-->>W: rollback: previous chunks, FTS rows, and vectors unchanged (Req 9.9)
        W->>W: index_status=failed, error recorded
    else committed
        W->>E: embed(all chunk texts)
        alt embedding fails for any chunk
            E-->>W: error; no vector is written in this attempt (Req 9.7)
        else embeddings ready
            W->>Q: delete points where document_id = X, then upsert one point per chunk
            alt Qdrant unavailable or rejects the write
                Q-->>W: error (Req 9.6)
            else ok
                W->>DB: index_status = indexed
            end
        end
    end
    Note over W,DB: after a failure at embedding or Qdrant: chunks and FTS rows stay committed (keyword search keeps working);<br/>index_status=failed, failed_stage=indexing, last_error=error; the stage retries (Req 14.5);<br/>after the last attempt the Document is FAILED and can be retried (Req 23.12)
```

**Failure handling table (Req 9.6, 9.7, 9.9).**

| Failure point | Chunks and FTS rows | Vectors | `index_status` | Document status |
|---|---|---|---|---|
| Chunking or SQLite transaction (step 1 or 2) | Rolled back: the previous ones remain unchanged | Previous ones unchanged | Unchanged by this attempt, then `failed` on the recorded error | FAILED after retries, `failed_stage=indexing` |
| Embedding (step 3) | New chunks committed and kept | None written in this attempt | `failed` | FAILED after retries, `failed_stage=indexing` |
| Qdrant write (step 4) | New chunks committed and kept | May hold the previous vectors (stale) or none | `failed` | FAILED after retries, `failed_stage=indexing` |
| Empty OCR text (Req 9.2) | Zero chunks | None | `failed`, error "no text available" | Not FAILED: the run continues, classification yields NEEDS_REVIEW with `review_reason=empty_text` |

Re-indexing a Document that already has chunks and vectors (any indexing run that finds stored chunks and is not a Retry; the OCR re-run of Req 23.6 deletes the old chunks and vectors first and so starts from empty) follows the same five steps: the new chunk set replaces the old atomically in step 2 (Req 9.8), and vectors are replaced in step 4. If step 2 fails, nothing changed. **If step 2 commits and step 3 or 4 fails**, the old vectors may no longer match the new chunks. This window is made safe by `index_status=failed`: semantic and hybrid search exclude vectors of Documents whose `index_status` is `failed` (§10.4), and the indexing Retry reconciles vectors with the stored chunks (§9.6). Because deterministic point ids are overwritten by the upsert and the delete-by-`document_id` removes any leftover point, a Retry never leaves a stale or duplicate vector.

### 9.5 Search interaction with `index_status` (Req 10.11, 10.12; OI-54 a)

- **Keyword search** reads `document_chunks` and `chunks_fts` only. It works while the Vector_Store is down, while `index_status` is `failed`, and without the Embedding_Model (§10.3).
- **Semantic and hybrid search** exclude the vectors of Documents whose `index_status` is `failed`: the retriever reads the ids of such Documents from SQLite (a small set) and passes them to Qdrant as a `must_not` filter on `document_id`. Hybrid search still includes the keyword results of those Documents (the semantic component is 0 for them).

### 9.6 Indexing Retry (Req 9.11, 23.12)

When `POST /retry` resumes at `indexing`, the Indexer runs `index_document(document_id, reuse_chunks=True)`:

```
1. Load the stored document_chunks. If none are stored, create them from the stored OCR text (step 1-2 of §9.4).
2. Embed the stored chunks again.                                  (re-embeds; embeddings are not stored in SQLite)
3. Qdrant: delete points by document_id, upsert one point per chunk (deterministic ids). This also removes any stale vector left by a failed re-index.
4. index_status = indexed.
```

OCR, classification, and extraction are not repeated for the stages that already ran (§3.5.1). The same reuse applies to the automatic stage retries inside one job (Req 14.5): once step 2 of §9.4 has committed, later attempts skip it.

### 9.5 Docker vs Local (Embedded) Mode [OPEN, decided during spikes: D-26, D-26b]

| Option | Description | Trade-off |
|---|---|---|
| **Server mode** | `qdrant/qdrant` container (Compose), named volume | Matches the Blueprint's port 6333; needs Docker Desktop, whose eligibility the user confirms (D-26b) |
| **Local mode** | `QdrantClient(path=...)`, no server | No Docker for Qdrant; single-process access only; no telemetry service; fewer features |

Settings accept either (`QDRANT_URL` xor `QDRANT_LOCAL_PATH`). The spike measures both on the target machine. Req 15.1 allows either.

---

## 10. Embedding Generation and Hybrid Search

### 10.1 Embedding Model Options [OPEN, decided during spikes: D-19, OI-19]

| Model | Dim | Size | License | Note |
|---|---|---|---|---|
| `sentence-transformers/all-MiniLM-L6-v2` | 384 | ~90MB | Apache-2.0 | Fast; small input window (see 10.6) |
| `sentence-transformers/all-mpnet-base-v2` | 768 | ~420MB | Apache-2.0 | Higher quality, slower |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | ~470MB | Apache-2.0 | Only if Malay or multilingual text matters (OI-21) |

No model is selected here. Licenses and sizes above come from the first draft and are re-verified in the spike and recorded in `docs/licenses.md`.

### 10.2 Chunking Strategy (Req 9.1)

- At most `CHUNK_MAX_CHARS` characters per chunk (decided setting, default 500, changed from 1000 by D-CHUNK-500, Req 9.1, 24; overlap and boundaries stay open under OI-37). Split on blank lines and sentence ends first, hard-cut only a sentence longer than the limit. No overlap by default.
- A chunk never spans pages, so page citations stay accurate. `chunk_index` starts at 0 and increases by 1 in reading order across the Document.
- **Only OCR text is chunked.** Documents with empty OCR text produce zero chunks, `index_status='failed'`, and a recorded "no text available" error (Req 9.2). This is an indexing failure, not a stage retry.

### 10.3 Keyword Search: SQLite FTS5 [Approved D-20]

`chunks_fts` (§8.3) provides BM25 through `bm25(chunks_fts)`. FTS5 `bm25()` returns **negative numbers where lower is better**, so the retriever converts to higher-is-better before ranking.

```python
def fts_query(user_query: str) -> str | None:
    """Escape/quote so special characters never raise a syntax error (Req 10.9)."""
    tokens = re.findall(r"\w+", user_query, flags=re.UNICODE)          # drops quotes, *, (, ), :, -, ^ and similar
    if not tokens: return None                                         # nothing to search -> empty result list
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens[:32])    # each token quoted; AND/OR/NOT become literals

def keyword_search(session, user_query, limit=50) -> list[KwHit]:
    q = fts_query(user_query)
    if q is None: return []
    rows = session.execute(text("""
        SELECT c.document_id, c.page_number, c.chunk_index, c.chunk_text, bm25(chunks_fts) AS raw
        FROM chunks_fts JOIN document_chunks c ON c.id = chunks_fts.rowid
        WHERE chunks_fts MATCH :q ORDER BY raw LIMIT :n"""), {"q": q, "n": limit})
    return [KwHit(..., score=-raw) for ...]                             # score = -raw: higher is better
```

The query is a bound parameter, so it is also covered by Req 22.7. OR-joined quoted tokens favor recall and let BM25 rank partial matches.

### 10.4 Scoring and Fusion [Approved D-25; weights proposed under OI-25]

Each retriever returns its **top 50** as the candidate set.

- **Semantic score:** `(s + 1) / 2` where `s` is cosine similarity, clamped to [0, 1].
- **Keyword score:** `k = -bm25` (higher is better), then **min-max normalized over the keyword candidate set**: `(k - kmin) / (kmax - kmin)`; if `kmax == kmin`, every candidate gets 1.0.
- **Hybrid score:** `0.5 * keyword_norm + 0.5 * semantic_score`, where a chunk absent from one retriever receives 0 for that component. Results are sorted by descending score, ties broken by `(document_id, chunk_index)` for determinism, and cut to 10.
- **Keyword mode** returns the converted `-bm25` (higher is better) as `score`, sorted descending. **Semantic mode** returns the rescaled `(s+1)/2`.
- **Index-status rule (Req 10.11, 10.12).** The keyword retriever never consults `index_status`, the Vector_Store, or the Embedding_Model, so `POST /api/search` with mode `keyword` succeeds while Qdrant is down and for Documents with `index_status=failed`. The semantic retriever excludes Documents whose `index_status` is `failed` through a Qdrant `must_not` filter on `document_id` (§9.5); the hybrid retriever applies the same exclusion to its semantic candidates and keeps the keyword candidates of those Documents.

```python
def hybrid(kw: list[KwHit], sem: list[VecHit], w: float = 0.5, top_k: int = 10) -> list[SearchHit]:
    kn = minmax({h.key: h.score for h in kw})            # {key: 0..1}
    sn = {h.key: min(1.0, max(0.0, (h.cosine + 1) / 2)) for h in sem}
    keys = set(kn) | set(sn)
    scored = [(w * kn.get(k, 0.0) + (1 - w) * sn.get(k, 0.0), k) for k in keys]
    return top(sorted(scored, key=lambda t: (-t[0], t[1]))[:top_k])
```

Note: min-max over a candidate set makes the worst keyword candidate score 0 even when relevant, so keyword weight is relative to the candidate set. This is a known property of the approved method; Reciprocal Rank Fusion is the documented alternative if evaluation shows a problem.

### 10.5 Index Consistency Between SQLite and Qdrant

- `document_chunks` (with FTS rows) are committed first and Qdrant points are written after, in the same indexing stage. Point ids are `uuid5(NAMESPACE, f"{document_id}:{chunk_index}")`, deterministic so an upsert overwrites (§9.4).
- Qdrant is cleared before the SQLite row on delete, so a crash leaves fewer vectors than rows, not orphans (§8.4).
- A failed index sets `index_status='failed'` and, once retries are exhausted, FAILED with `failed_stage='indexing'`, so an inconsistent document is detectable and recoverable by Retry (Req 9.6, 9.7, 23.12).

### 10.6 Embedding Input Length Risk (OI-45)

Many Sentence Transformers models truncate input at a token limit (for example 256 or 512 tokens), which can be less than 1,000 characters of dense text. The Embedder logs a warning when `len(tokenizer(chunk)) > max_seq_length` and `docs/spikes` records the measured truncation rate on sample OCR text. Mitigations, chosen in the spike: lower the chunk size, choose a model with a longer window, or accept truncation. The chunk size is the setting `CHUNK_MAX_CHARS` (default 500), so the spike can lower it without a code or schema change.

### 10.7 Warm Embedder

The embedder is a singleton loaded in the lifespan and warmed with a dummy `embed(["warm-up"])` (§5.7), so the first search does not spend its 3 s budget on model load.

---

## 11. RAG Architecture and Citations

### 11.1 Sequence Diagram (Req 11)

```mermaid
sequenceDiagram
    participant U as User (Chat page)
    participant API as POST /api/chat (sync)
    participant RET as HybridRetriever
    participant LLM as Ollama
    participant DB as SQLite (chat_* tables)

    U->>API: {question}
    API->>API: validate length 1..2000, whitespace-only rejected (Req 11.2)
    API->>RET: search(question, hybrid, top_k=5)
    RET-->>API: up to 5 chunks
    alt no chunks retrieved
        API-->>U: refusal text, citations=[] (Req 11.4)
    else chunks retrieved
        API->>LLM: generate_json(prompt with context [1]..[n]), timeout CHAT_TIMEOUT_S
        alt timeout or unreachable
            API-->>U: error, no partial answer, nothing stored (Req 11.5)
        else answer returned
            LLM-->>API: {answer, used_context: [1-based numbers]}
            API->>API: map_citations (1-based, deduped by document_id+page_number, <=5)
            alt refusal or no valid citation
                API-->>U: refusal text, citations=[]
            else grounded
                API->>DB: store messages + citations
                API-->>U: {answer, citations}
            end
        end
    end
```

### 11.2 Context Assembly and Grounded Refusal

```
rag_answer.jinja2:
  "Answer using ONLY the context below. If the context does not contain the answer,
   set answer to exactly: 'The documents do not contain the answer.' and used_context to [].
   Reply as JSON: {"answer": "...", "used_context": [<context numbers you used>]}

   [1] (doc: {filename}, page {page}) {chunk_text}
   [2] (doc: {filename}, page {page}) {chunk_text}
   ...
   Question: {question}"
```

Context numbers are **1-based everywhere**: in the prompt, in the model's `used_context`, and in `map_citations`. The backend never mixes 0-based list positions with the numbers the model sees.

**Refusal handling.** The backend returns the canonical refusal text and `citations: []` when (a) no chunks were retrieved, (b) the answer equals the refusal phrase after trimming and case-folding, or (c) `used_context` contains no valid number. Case (c) means an answer with no supportable citation is not presented as grounded, because Req 11.3 requires 1 to 5 Citations whenever an answer is returned. The trade-off is that a model that forgets to cite gets a refusal; the prompt is tested for that behavior in the spike.

### 11.3 Citation Mapping

```python
def map_citations(used: list[int], retrieved: list[SearchHit], names: dict[str, str]) -> list[Citation]:
    seen: set[tuple[str, int]] = set(); out: list[Citation] = []
    for n in used:                                   # n is a 1-based context number
        if not (1 <= n <= len(retrieved)): continue  # out-of-range numbers (0, negative, too large) are ignored, never wrapped
        hit = retrieved[n - 1]
        key = (hit.document_id, hit.page_number)
        if key in seen: continue                     # dedupe by (document_id, page_number)
        seen.add(key)
        out.append(Citation(document_id=hit.document_id, original_filename=names[hit.document_id], page_number=hit.page_number))
    return out[:5]
```

### 11.4 Conversation Storage [ADDITION, Approved D-06-chat]

`chat_conversations`, `chat_messages`, and `chat_citations` (§8.3) persist history for the chronological Chat page. A failed generation stores nothing, so the previous conversation stays unchanged (Req 11.5). Questions and answers are document-derived data, so they are never logged (§14.5).

---

## 12. API Endpoint Design

### 12.1 Blueprint's 10 Endpoints (authoritative)

All `/api` endpoints except `GET /api/health` require the bearer token whenever `API_AUTH_TOKEN` is configured (§14.1). Document responses include `failed_stage`, `last_error`, `review_reason`, `escalated`, and `index_status`. Every 409 from a status check names the current status in its message.

| # | Method & Path | Request | Response | Status Codes |
|---|---|---|---|---|
| 1 | `POST /api/documents/upload` | multipart file | `UploadResult` = `DocumentRecord` + `duplicate: bool` | 201 created, 200 duplicate (existing record), 400 `UNSUPPORTED_FILE_TYPE` / `EMPTY_FILE`, 413 `FILE_TOO_LARGE`, 422 `PDF_TOO_MANY_PAGES` / `PDF_ENCRYPTED` / `PDF_CORRUPT`, **429 `QUEUE_FULL`** (queued jobs have reached `MAX_QUEUED_JOBS`; the message names the limit and asks the user to retry later; nothing is stored), 503 `INSUFFICIENT_RESOURCES` (free disk or total RAM below the minimum), 500 store failed |
| 2 | `GET /api/documents` | none defined by Blueprint (pagination OI-16) | `DocumentRecord[]` | 200 |
| 3 | `GET /api/documents/{id}` | path `id`; optional `include_boxes=true` | `DocumentDetail`: record + `jobs` + `ocr_results` (no bounding boxes unless requested) + latest extraction + validation results + latest review | 200, 404 |
| 4 | `DELETE /api/documents/{id}` | path `id` | success or partial-failure detail | 200, 404, **409 while PROCESSING**, 500 (names failed parts) |
| 5 | `POST /api/documents/{id}/extract` | path `id`; optional body `{document_type?: invoice\|receipt\|contract}` (override, valid only from NEEDS_REVIEW; §6.2.1) | **`202 {job_id, status, job_status}`** | 202, 404, **409 (transition not permitted, an active job exists, or an override is supplied while the status is not NEEDS_REVIEW; the message names the current status)**, 422 `VALIDATION_ERROR` (override value outside the set, identifies `document_type`), 422 `DOCUMENT_NOT_ELIGIBLE` |
| 6 | `POST /api/documents/{id}/validate` | path `id` | `ValidationResult[]` (sync, 5 s); input selection rule in §7.1 | 200, 404, **409 `CONFLICT` with message "no extraction available"** (no review `corrected_json` and no extraction `extracted_json`; no row created) |
| 7 | `POST /api/documents/{id}/review` | `{reviewer_status, corrected_json?, document_type?, acknowledgements?}` | `ReviewRecord` + remaining failures | 200, 404, **409 `CONFLICT` if the status is not NEEDS_REVIEW (the message names the current status; nothing stored)**, 422 (invalid field, strict schema errors, bad acknowledgement) |
| 8 | `POST /api/search` | `{query, mode}` | `SearchResult[]` | 200, 422, 503 `SEARCH_UNAVAILABLE` |
| 9 | `POST /api/chat` | `{question}` | `{answer, citations}` (sync, `CHAT_TIMEOUT_S`) | 200, 422, 502 `LLM_UNAVAILABLE` |
| 10 | `GET /api/health` | none; never requires auth | `{status, services:{backend,database,ollama,vector_store}}` | 200 always |

`GET /api/health` runs the three dependent probes concurrently (`asyncio.gather` over `to_thread`/async clients, each with `wait_for(2 s)`), so the endpoint returns within 5 s even when all three hang (Req 13.3). The overall status is `healthy` only if all four are `available`, otherwise `degraded`.

### 12.2 Error Response Format [Approved D-16-err, resolves part of OI-16]

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "One or more fields are invalid.",
             "fields": { "query": "must not be empty", "mode": "must be one of keyword, semantic, hybrid" } } }
```

A `RequestValidationError` handler produces this shape for every 422; other codes omit `fields`. `HTTPException` and unexpected exceptions are mapped by one handler (§14.4).

### 12.3 Additional Endpoints [ADDITION, Approved D-14-endpoints, resolves OI-14]

| Endpoint | Purpose | Notes |
|---|---|---|
| `POST /api/documents/{id}/ocr` | Re-run the pipeline from preprocessing (OCR trigger) | `202 {job_id, status, job_status}`; 404, 409 |
| `POST /api/documents/{id}/retry` | Resume a FAILED Document at `failed_stage` (§3.5.1); no body | `202 {job_id, status, job_status}`; 404; **409 when the status is not FAILED (including NEEDS_REVIEW), message names the current status**; no job and no change on 404 or 409 (Req 23.8, 23.9) |
| `GET /api/jobs/{job_id}` | One job: status, `current_stage`, `stage_progress`, error | 200, 404 |
| `GET /api/documents/{id}/jobs` | Jobs of a document, newest first, so ids are discoverable after a reload | 200, 404 |
| `GET /api/documents/{id}/pages/{page}/image` | Serves the **display** page image by default (readable: contrast and deskew, no binarization) and the OCR-input image with `?variant=ocr`; PNG (§4.3.1) | Requires auth like every other endpoint, so the frontend fetches it with the bearer header and displays a blob URL; 404 naming the missing item (Document, page, or image not produced); 422 `VALIDATION_ERROR` identifying `variant` when it is not `display` or `ocr` |
| `GET /api/documents/{id}/chunks` | A document's chunks | 200, 404 |
| `GET /api/review-queue` | NEEDS_REVIEW documents, oldest first, 50 per page (Req 8.1) | `routes_review.py` |
| `GET /api/dashboard/stats` | Counts per status (all six, zero-filled), per type, and awaiting review (Req 12.4) | `routes_dashboard.py` |
| `GET /api/chat/history` | Past conversations and messages | 200 |

**Job response shape.** `202 {"job_id": "…", "status": "PROCESSING" (the Document status after the trigger's transition), "job_status": "queued"}`. The display image is a separate readable copy of each page (§4.3.1); whether it is kept is decided by spike OI-51 (default: produced).

### 12.4 Pydantic Request/Response Schemas (pseudocode)

```python
class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Literal["keyword", "semantic", "hybrid"]

class SearchResult(BaseModel):
    document_id: str; page_number: int = Field(ge=1); chunk_index: int = Field(ge=0); chunk_text: str; score: float

class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)

class Acknowledgement(BaseModel):
    rule: str; reason: str = Field(min_length=1)

class ReviewSubmission(BaseModel):
    reviewer_status: Literal["approved", "corrected"]
    corrected_json: dict | None = None
    document_type: Literal["invoice", "receipt", "contract"] | None = None
    acknowledgements: list[Acknowledgement] = []

class ExtractRequest(BaseModel):                 # body is optional; an empty body means no override
    document_type: Literal["invoice", "receipt", "contract"] | None = None

class JobAccepted(BaseModel):
    job_id: str; status: DocumentStatus; job_status: Literal["queued"]

class DocumentRecord(BaseModel):
    id: str; original_filename: str; document_type: str | None; status: DocumentStatus
    failed_stage: str | None; last_error: str | None; review_reason: ReviewReason | None; escalated: bool; index_status: str
    classification_confidence: float | None; file_size: int; mime_type: str; uploaded_at: datetime; updated_at: datetime
```

Whitespace-only strings are rejected by a `field_validator` that strips and re-checks length (Req 10.5, 11.2). Pydantic validation runs before any business logic (Req 22.1, 22.2).

---

## 13. Project Folder Structure

Per the Blueprint layout (requirements.md Technical Constraint 14) with the allowed exceptions of Req 19.4. A test fails if a file appears outside this layout (§15.1).

```
documind-ai/
  frontend/                       # React + TS + Vite + Tailwind (§2)
    src/ pages/ components/ services/ state/
    public/
    .env.example                  # VITE_* variables, no secrets (allowed, Req 19.4)
    package.json
  backend/                        # FastAPI + Uvicorn (§3)
    app/
      main.py config.py dependencies.py
      api/        routes_documents.py routes_review.py routes_search.py routes_chat.py
                  routes_health.py routes_jobs.py routes_dashboard.py
      services/   upload_service.py resource_gate.py document_service.py status_service.py
                  validation_service.py review_service.py indexing_service.py chunking.py
                  search_service.py rag_service.py job_service.py job_runner.py
                  agent_runner.py health_service.py
        preprocessing/  render.py steps.py
        ai/       ollama_client.py ocr.py classify.py extract.py validate.py
                  embed.py retrieve.py rag.py agent.py prompts/
      repositories/ models/ schemas/ db/ (session.py, migrations/) core/
    scripts/                      # evaluate.py, download_models.py, check_env.py (allowed, Req 19.4)
    .env.example                  # every Backend variable with its default or a placeholder (Blueprint layout, Req 18.5, 24.2)
    alembic.ini                   # Alembic config (allowed, Req 19.4)
    tests/
      unit/ integration/ api/ validation/ property/ live/
      fixtures/                   # Req 20.4: all fixtures; conftest.py imports them
      conftest.py
    requirements.txt              # or pyproject.toml
  data/                           # gitignored (Req 16.7): uploads/ processed/ extracted/ evaluation/
  qdrant/
    storage/                      # gitignored; used by native Qdrant (server or local mode), not by Compose named volumes
  deployment/
    docker-compose.yml  Dockerfile.backend
    scripts/smoke.ps1             # Docker and Compose smoke test (Req 15.12) [ADDITION: not in the Req 19.4 allow-list; see §20]
    README.md                     # Compose, profiles, Windows volume notes, Cloudflare notes (allowed, Req 19.4)
  docs/
    architecture.md               # includes the Transition_Table (Req 14.10)
    api.md database.md evaluation.md
    licenses.md                   # Req 16.8, 17.3
    decisions.md                  # dependency justification register (Req 19.5)
    traceability.md               # criterion-to-test matrix (Req 20.13)
    spikes/                       # one note per spike: pypdfium2-license.md, paddleocr-connectivity.md,
                                  # pypdfium2-encrypted-pdf.md, display-copy.md, docker-smoke.md (Req 20.16, 15.13),
                                  # and model-tag, embedding, qdrant-mode, performance notes
  .gitignore  README.md  LICENSE  # LICENSE is MIT (Req 16.6). No .env.example at the repository root (Req 18.5)
```

**Stage-module rule (reconciled with the task list).** Each `services/ai/<stage>.py` holds that stage's Protocol **and** its implementation classes. Tasks that say "Protocol in module, implementation in the same package" mean this layout. Fakes for tests live in `backend/tests/fixtures/`, not in `app/`. Exceptions to the one-stage-per-module rule are only shared helpers (`ollama_client.py`), which are not pipeline stages. The `VectorStore` Protocol lives in `retrieve.py` (not `embed.py`). `HybridRetriever` in `retrieve.py` is the search implementation, and `search_service.py` calls it rather than reimplementing ranking.

---

## 14. Security, Error Handling, and Logging

### 14.1 Authentication [Approved D-01; OI-01, OI-30 remain open]

**Rule: if `API_AUTH_TOKEN` is configured, every `/api` request except `GET /api/health` requires `Authorization: Bearer <token>`, regardless of the client address.** There is no loopback detection: a client address can be spoofed or forwarded by a tunnel (every request through Cloudflare Tunnel arrives from localhost), so trusting it would silently disable auth for remote traffic.

- **Startup refusal (Req 15.11).** `REMOTE_MODE=true` without a non-empty `API_AUTH_TOKEN` makes `Settings()` fail, and the process exits with a message naming `API_AUTH_TOKEN`.
- **Constant-time compare.** `hmac.compare_digest(provided.encode(), expected.encode())`; missing or malformed headers return the same 401 body (`AUTH_REQUIRED`) with `WWW-Authenticate: Bearer`.
- **Wiring.** One FastAPI dependency `require_auth` is added to every router except `routes_health`. A test enumerates `app.routes` and fails if an `/api` route other than health lacks it (Property 49).
- **Frontend.** The token is not a build-time variable. The user types it into a small settings dialog and it is kept in `sessionStorage`; `api.ts` attaches it to every call. Page images use `fetch` then `Response.blob()` then `URL.createObjectURL` through `api.ts`, never an `<img src>` pointing at the Backend (Req 12.9).
- **Option B, Cloudflare Access (optional).** Access in front of the Tunnel can add identity, but it may require a payment method on the Cloudflare account, which conflicts with Req 17.1. Verify current terms (OI-44) before relying on it; the bearer token is the default and works without any account.
- Without a configured token (local-only default), no authentication is applied. Binding to loopback keeps the local default private (Req 15.8).

### 14.2 CORS (Req 22.5, 22.6)

```python
app.add_middleware(CORSMiddleware,
    allow_origins=settings.cors_origins,          # split on commas and stripped; "*" is rejected at startup
    allow_credentials=False,                      # bearer header, no cookies
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"])
```

Starlette matches origins exactly and omits CORS headers otherwise. Preflight requests carry no `Authorization` header and are answered by the middleware before the auth dependency runs.

### 14.3 Upload Validation and Path Safety (Req 1, 22.3, 22.4, 22.8)

Order of checks in `UploadService.store_upload` (cheapest and safest first; every rejection leaves no stored file and no row):

```python
def store_upload(file: UploadFile) -> UploadResult:
    if file is None or not file.filename:                        raise EmptyFile()                        # 400
    resource_gate.check(settings)                                              # 429 QUEUE_FULL (Req 23.7, 1.12); 503 INSUFFICIENT_RESOURCES (Req 21.5)
    ext = Path(file.filename).suffix.lower().lstrip(".")
    if ext not in {"pdf", "jpg", "jpeg", "png"}:                 raise UnsupportedType(supported=...)     # 400
    tmp, size, sha = stream_to_temp(file, DATA_DIR / "tmp", limit=MAX_UPLOAD_MB * 1024 * 1024)
        # reads in 1 MiB chunks, counts bytes, updates sha256; aborts at the limit -> FileTooLarge (413), temp deleted
    if size == 0:                                                raise EmptyFile()                        # 400
    sniffed = sniff_mime(tmp)                                    # manual magic bytes: %PDF-, FF D8 FF, 89 50 4E 47 0D 0A 1A 0A
    if EXT_TO_MIME[ext] != sniffed:                              raise UnsupportedType(mismatch=True)     # 400
    page_count = None
    if sniffed == "application/pdf":
        info = inspect_pdf(tmp)                                  # PdfEncrypted -> 422 PDF_ENCRYPTED; PdfCorrupt -> 422 PDF_CORRUPT
        if info.page_count > MAX_PDF_PAGES:                      raise PdfTooManyPages(limit, found)      # 422 PDF_TOO_MANY_PAGES
        page_count = info.page_count
    existing = documents_repo.by_hash(sha)
    if existing: delete(tmp); return UploadResult(existing, duplicate=True)                               # Req 1.6
    stored_rel = f"uploads/{uuid4()}.{ext}"                      # server-generated name (Req 22.3)
    atomic_move(tmp, DATA_DIR / stored_rel)
    try:
        doc = documents_repo.insert(..., original_filename=sanitize_filename(file.filename), file_path=stored_rel,
                                    file_hash=sha, status=PENDING, page_count=page_count)
        job = job_service.create_and_enqueue(doc.id, start_stage="preprocessing")
    except IntegrityError:                                       # concurrent upload of the same hash won the race
        remove(DATA_DIR / stored_rel); return UploadResult(documents_repo.by_hash(sha), duplicate=True)
    except Exception:
        remove(DATA_DIR / stored_rel); raise UploadFailed()                                               # Req 1.8
    return UploadResult(doc, duplicate=False)
```

- **Streaming size enforcement.** The size is checked while streaming to a temporary file, so an oversized upload is never read into memory and the temp file is removed on abort. `Content-Length`, if present, is used only for an early rejection and is never trusted alone.
- **Magic-byte sniffing.** `sniff_mime` reads the first bytes manually (no `python-magic`, which is not a Blueprint dependency and needs a native `libmagic` on Windows). The extension, the sniffed type, and the table `EXT_TO_MIME` must agree (Req 1.1, 1.3, OI-42 Approved D-42).
- **Hash.** SHA-256 (the single algorithm for every upload, OI-42).
- **Concurrent same-hash upload.** The UNIQUE index on `file_hash` makes the second insert raise `IntegrityError`; the handler deletes its stored file and returns the existing record as a duplicate, so a race never produces an error or two rows.
- **Resource gate (Req 21.5, 23.7).** `resource_gate.check` rejects with 503 `INSUFFICIENT_RESOURCES` when `psutil.disk_usage(DATA_DIR).free < MIN_FREE_DISK_GB` GB or `psutil.virtual_memory().total < MIN_TOTAL_RAM_GB` GB (installed RAM, never instantaneous free RAM); the error names the insufficient resource. It rejects with 429 `QUEUE_FULL` when the number of `queued` jobs is at or above `MAX_QUEUED_JOBS`; the message states that the processing queue is full, names `MAX_QUEUED_JOBS` and its value, and asks the user to retry later (§3.5). In both cases nothing is stored. Concurrency itself is bounded by `MAX_CONCURRENT_JOBS` (Req 23.1).
- **Filename handling (Req 22.4).** `sanitize_filename` takes `os.path.basename`, removes `..`, path separators, and control characters, and truncates to 255 characters; the result is display metadata only.
- **PDF integrity.** `inspect_pdf` uses `PDFIUM_LOCK` (§4.2) because the worker may be rendering at the same time.

### 14.4 Error Taxonomy

| Code | HTTP | Example |
|---|---|---|
| `VALIDATION_ERROR` | 422 | Bad search query, invalid `reviewer_status`, invalid acknowledgement |
| `NOT_FOUND` | 404 | Unknown document, job, or page |
| `UNSUPPORTED_FILE_TYPE` | 400 | Wrong extension, MIME, or extension/content mismatch |
| `EMPTY_FILE` | 400 | 0-byte or missing file |
| `FILE_TOO_LARGE` | 413 | Exceeds `MAX_UPLOAD_MB` (message states the limit) |
| `PDF_TOO_MANY_PAGES` | 422 | More than `MAX_PDF_PAGES` (message states the limit and the page count found) |
| `PDF_ENCRYPTED` | 422 | Password-protected PDF |
| `PDF_CORRUPT` | 422 | Page count cannot be read |
| `INSUFFICIENT_RESOURCES` | 503 | Free disk below `MIN_FREE_DISK_GB` or total RAM below `MIN_TOTAL_RAM_GB` |
| `QUEUE_FULL` | 429 | Queued jobs have reached `MAX_QUEUED_JOBS` (HTTP 429 is a proposed default, OI-54 d) |
| `CONFLICT` | 409 | Status transition not permitted, DELETE while PROCESSING, review or retry when the status is not the required one, extract override outside NEEDS_REVIEW, validate with no extraction ("no extraction available"), active job exists. The message always names the current status where a status caused the conflict |
| `DOCUMENT_NOT_ELIGIBLE` | 422 | Extract on an unclassified or non-extractable type without a valid override |
| `UPSTREAM_UNAVAILABLE` | 502/503 | Ollama or Qdrant unreachable; chat uses `LLM_UNAVAILABLE` (502), search uses `SEARCH_UNAVAILABLE` (503) |
| `AUTH_REQUIRED` | 401 | Missing or invalid token when `API_AUTH_TOKEN` is configured |
| `DELETE_PARTIAL_FAILURE` | 500 | Names each part that failed |
| `INTERNAL_ERROR` | 500 | Unexpected exception, stack trace only in the server log |

A duplicate upload is not an error (200 with `duplicate: true`). `QUOTA_EXHAUSTED` is **not** defined: no hosted quota-limited service is used, so Req 17.5 does not apply. One FastAPI handler maps internal exceptions to this table so the §12.2 envelope is always produced and no traceback reaches the client.

### 14.5 Structured Logging (no document content by default)

```python
logger.info("document.uploaded", document_id=doc.id, file_size=doc.file_size, mime_type=doc.mime_type)
logger.info("status.transition", document_id=doc.id, previous=prev, new=new, actor=actor)
logger.error("status.transition_rejected", document_id=doc.id, current=cur, target=tgt)
logger.warning("extraction.failed", document_id=doc.id, error_code="SCHEMA_INVALID")
```

JSON logs to stdout. Never logged by default: `extracted_text`, `extracted_json`, `raw_output`, `chunk_text`, questions, answers, or prompts. Identifiers, sizes, statuses, timings, and error codes only. `LOG_LEVEL=DEBUG` may log truncated snippets for local troubleshooting and is documented as developer-only.

---

## 15. Testing Strategy

### 15.1 Test Layers (all mandatory, Req 20.1, 20.10)

No test or task is optional. Each feature increment ships with unit tests, integration tests, API tests, and validation tests where applicable, and at least one automated test per acceptance criterion, in `backend/tests` (Req 20.1).

| Layer | Directory | Scope |
|---|---|---|
| Unit | `tests/unit/` | Pure functions: validators and rules, chunker, prompt rendering, filename sanitizer, FTS query escaping, score math, `decide_escalation`, `TRANSITIONS` |
| Integration | `tests/integration/` | Services plus real SQLite (migrated) plus fakes: pipeline runs, StatusTransitionService, JobRunner (sweep, retry, budget, deletion lock), indexing, delete cascade |
| API | `tests/api/` | `TestClient` against real routes with `dependency_overrides` or a fake `Stages` bundle: status codes, envelopes, 202 behavior, 409s, auth |
| Validation | `tests/validation/` | Request-schema rejection, upload rejections (type, size, pages, encrypted, corrupt), review rejections, search and chat input limits |
| Property | `tests/property/` | One Hypothesis test per property in §16 |
| Live | `tests/live/` | Real Ollama, Qdrant, PaddleOCR; explicit marker only (§15.7) |

Explicit tests required by the requirements (all in the default suite): Req 10.7 (empty result), 10.8 (Vector_Store failure), 10.9 (special-character queries), and 10.10 itself by listing them in the matrix; Req 6.4 (one strict and one lenient schema per type, receipt has `document_number`); Req 14.7 (agent calls the stage modules and does not duplicate their logic: an AST test that `agent.py` and `agent_runner.py` contain no OCR, LLM, rule, or chunking logic and import the stage modules); Req 19.1 (one module per stage under `services/ai`, no stage class defined in another stage module, no import cycles between stage modules); Req 19.4 (folder-layout allow-list test); Req 19.5 (every dependency in `requirements.txt` and `package.json` that is not in the Blueprint list has an entry in `docs/decisions.md`); Req 14.12 (`docs/architecture.md` table equals `TRANSITIONS`); Req 23.4 (every connection has `busy_timeout` set); Req 23.14 (one fake-based test per recovery scenario of §23: startup sweep, Retry from FAILED, classification Retry, indexing Retry, Retry rejection from a non-FAILED status); Req 24.6 (for each setting of §3.3: default, override, invalid value; plus a repository grep that `WORKER_CONCURRENCY` appears nowhere, Req 24.5, and that `backend/.env.example` lists every Backend setting with its default and `frontend/.env.example` lists `VITE_POLL_INTERVAL_MS=2000` while no `.env.example` exists at the repository root, Req 18.5); Req 15.12-15.13 (the Docker smoke test of §17.10, marker `live`, never skipped).

**No-skip guard.** A test `tests/unit/test_no_skip_xfail.py` parses every test file with `ast` and fails if it finds `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip`, `pytest.xfail`, or `pytest.importorskip` (Req 20.11). It checks syntax nodes, so the guard's own strings do not trip it. The full suite must report zero skipped and zero failed tests (Req 20.2).

### 15.2 Fakes for OCR / LLM / Qdrant

Fakes live in `backend/tests/fixtures/fakes.py` and satisfy the stage Protocols (§3.4):

```python
class FakeOcrEngine:
    def __init__(self, scripted: dict[int, OcrPageResult], delay_s: float = 0.0): ...
    def extract_text(self, image_path, page_number, timeout_s): ...
class FakeOllamaClient:                         # scripted responses or exceptions, records calls (Property 24 counts them)
class FakeVectorStore:                          # in-memory VectorStore Protocol implementation, can be told to fail
class FakeEmbedder:                             # deterministic hash-based vectors, can be told to fail
class FakeDuplicateLookup:                      # satisfies DuplicateLookup so RuleBasedValidator is constructed without a DB
```

Swapping any one stage leaves the other seven unchanged (Property 37).

### 15.3 Fixtures and Test Database (Req 20.4)

`backend/tests/fixtures/` holds synthetic sample PDFs and images (no real personal data, OI-04) including a real encrypted PDF, a corrupt PDF, and an over-page-limit PDF; OCR text snippets; valid and invalid lenient and strict JSON per type; and fixture modules. `conftest.py` imports them (`pytest_plugins = ["tests.fixtures.db", "tests.fixtures.fakes", ...]`).

- **Schema from migrations, not `create_all`.** A session-scoped fixture runs Alembic to `head` once into an in-memory template database. Each test gets a fresh copy using `sqlite3.Connection.backup()`. This keeps FTS5, triggers, and the partial unique index in every test schema.
- **In-memory engine** uses `poolclass=StaticPool` and `check_same_thread=False` so all sessions share the one connection.
- **Hypothesis rule.** Function-scoped pytest fixtures are not reset between Hypothesis examples. Property tests therefore **build the database inside the test body** (`db = new_test_db()`), or use session-scoped, read-only fixtures. Every property test uses `@settings(max_examples=100, deadline=None)` because database setup and Alembic copies exceed the default 200 ms deadline.

### 15.4 Property-Based Tests (Hypothesis)

**Library:** Hypothesis, not implemented from scratch. Each property in §16 is implemented by **one** property test with at least 100 examples, tagged with `# Feature: documind-ai, Property N: <title>`.

```python
# Feature: documind-ai, Property 13: Extraction records round-trip through storage
@settings(max_examples=100, deadline=None)
@given(data=lenient_extraction_strategy())
def test_extraction_record_round_trip(data):
    db = new_test_db()                                          # built inside the body (§15.3)
    rec = extraction_records_repo.create(db, document_id=make_doc(db), extracted_json=data, status="invalid")
    assert extraction_records_repo.latest(db, rec.document_id).extracted_json == data
```

Strategies are built per schema (`invoice_strategy()`, `receipt_strategy()`, `contract_strategy()` for strict instances; `lenient_extraction_strategy()` producing invalid dates, numeric strings, extra keys, missing fields). Property 5 (delete invariant) enumerates tables automatically (§15.8).

### 15.5 Frontend Tests (Vitest + React Testing Library + jsdom)

Component tests per page and component: render, loading state, error plus retry, upload, review form (override and acknowledgement controls), chat. `api.ts` is tested against a mocked `fetch`, including the bearer header, the image blob path, the per-call chat timeout, and the polling hook (fake timers: starts for PENDING and PROCESSING, stops for the other four statuses, stops on unmount). Dashboard rendering and OCR-page ordering are checked with table-driven example tests; their backend counterparts are Properties 9 and 25. No frontend PBT library (`fast-check`) is added (Req 19.5).

### 15.6 Evaluation Harness (Req 16.1-16.3)

`backend/scripts/evaluate.py` reads `data/evaluation`, runs the pipeline (real or fake), computes **CER and WER as unclamped values >= 0 (they can exceed 1.0)** and per-field precision, recall, and F1 in [0, 1], and writes `docs/evaluation.md`, overwriting any previous report, or aborts naming the missing directory or unlabeled documents while leaving the existing report unchanged. The metric functions are covered by Property 38; file output and abort conditions by example tests.

### 15.7 Live Tests and Markers

Live tests (`tests/live/`) carry `@pytest.mark.live` and are excluded by default (`addopts = -m "not live"` in `pytest.ini`). They run only with `pytest -m live`. If a required service (Ollama, Qdrant, PaddleOCR models) is unavailable, the test **fails** with a message naming the service; it never skips (Req 20.12). The default suite uses fakes and needs no live service.

### 15.8 Specific Test Designs

- **Property 5 delete invariant.** The test reflects the schema (`inspect(engine).get_table_names()`), selects every table with a `document_id` column (and `chat_citations`), seeds rows for two documents in each, plus chunks, FTS rows, fake vectors, and files, deletes one document, and asserts zero rows referencing it in every such table, zero FTS and vector entries, zero files, and that the other document is byte-identical. Because the table list is discovered, a new table is covered automatically; a second assertion fails if a table with `document_id` lacks `ON DELETE CASCADE`, so adding a table forces a fix or an explicit exemption.
- **Timing criteria (Req 21.6).** An automated background-load test runs fake stages that sleep while the test measures `GET /api/health` and `GET /api/documents` latency (generous thresholds, for example 1 s and 3 s at p95 over repeated calls, using fakes so CI-less runs are stable). The real 95th-percentile numbers for OCR and LLM load are measured manually and written to `docs/spikes/performance.md`. Other time limits (upload 5 s, search 2 s and 3 s, health 5 s, delete 30 s) use fakes with generous thresholds and a documented manual measurement. Absolute real-hardware timing is not asserted in the default suite.
- **Traceability (Req 20.13).** `docs/traceability.md` maps every acceptance criterion to at least one test id. `test_traceability_covers_all_criteria` parses `requirements.md` for criterion numbers and fails if any is missing from the matrix.
- **Requirement-specific tests.** Req 19.1, 19.4, 19.5, 14.7, 6.4, 10.7, 10.8 as listed in §15.1.

### 15.9 Local Commands

```powershell
# Backend
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head              # explicit operator step for a real database
pytest -q                         # default suite: unit + integration + api + validation + property, live excluded
pytest -q -m live                 # live tests only, fails (does not skip) if a service is missing

# Frontend
cd frontend
npm install
npm run test -- --run             # Vitest single run, not watch mode
npm run build
```

No CI pipeline is part of this design; the commands run manually before each feature's single commit (Req 20.2, 20.5). Git must be initialized first (OI-47), and the space in `d:\DocuMind AI` is quoted in all scripts.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system, essentially a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

PBT applies to this feature: the backend is dominated by pure functions and deterministic business logic (parsers, validators, scoring, state machines, chunking, decision tables) with large input spaces. Infrastructure behavior (Compose startup, Cloudflare, real model quality, UI look and feel, timing on real hardware) is **not** covered by properties and uses smoke, integration, example, or manual tests (§15). This is the section referred to as §16 elsewhere.

The prework pass classified each acceptance criterion. After reflection, criteria that test the same decision table from several angles were merged (all of Req 5's classification branches are one property; Req 14.9 and 14.10 are one transition property; Req 2.6-2.8 are subsumed by the delete invariant). The numbering of properties 1-39 from the first draft is **kept** so existing references stay valid; some are reworded for the approved changes (Properties 6, 10, 16, 17, 18, 19, 20, 21, 30, 36, 41, 44, 45, and 48 changed with the review-reason, retry, indexing-order, queue-full, and settings decisions). Properties 40-49 were added earlier, and Properties 50-58 are new in this revision. Requirement numbers follow the current `requirements.md` (for example Requirement 14.10 is the Transition_Table and 14.13 is COMPLETED).

### Property 1: Upload acceptance matches the type and emptiness rule exactly

*For any* file with a given extension, declared content type, detected content type, and size, the Upload_Service SHALL accept it only if the extension is one of pdf/jpg/jpeg/png, the sniffed content type matches that extension's expected MIME type, and the size is greater than 0; on acceptance a `documents` row with status PENDING and a stored file SHALL both exist, and on rejection neither SHALL exist. (Size and PDF limits are Property 40.)

**Validates: Requirements 1.1, 1.2, 1.3, 1.7**

### Property 2: Identical file content always yields the same document

*For any* two upload attempts with byte-identical content, including two attempts that run concurrently, the computed `file_hash` SHALL be equal, exactly one `documents` row SHALL exist, and every attempt that did not create it SHALL return the existing record marked duplicate (never an error).

**Validates: Requirements 1.5, 1.6**

### Property 3: Document listing is always sorted and reflects existence

*For any* set of documents with arbitrary `uploaded_at` timestamps, `GET /api/documents` SHALL return them ordered by `uploaded_at` descending (empty list when none), and for any document id not present, `GET /api/documents/{id}` and `DELETE /api/documents/{id}` SHALL return 404 without modifying stored data.

**Validates: Requirements 2.1, 2.2, 2.5**

### Property 4: Document detail reflects presence of sub-records accurately

*For any* document and any subset of {ocr_results, extraction_records, validation_results, review_records, processing_jobs} present for it, `GET /api/documents/{id}` SHALL return exactly those present items (the latest extraction and latest review when several exist), SHALL return null or an empty list for each absent item, SHALL include `status`, `failed_stage`, `last_error`, `escalated`, and `index_status`, and SHALL omit OCR bounding boxes unless `include_boxes=true` is requested.

**Validates: Requirements 2.3, 2.4**

### Property 5: Deleting a document leaves no trace of it and no effect on others (invariant)

*For any* set of documents with records in every table that has a `document_id` column (discovered from the schema, so tables added later are included), chunks and their FTS rows, vector points, and files, deleting one document that is not PROCESSING SHALL result in zero rows, zero FTS rows, zero vectors, and zero files referencing its id, while every other document's records, chunks, vectors, and files SHALL remain unchanged.

**Validates: Requirements 2.6, 2.7, 20.9**

### Property 6: Page rendering preserves order and count

*For any* PDF with N pages (N from 1 to `MAX_PDF_PAGES`), rendering with pypdfium2 SHALL produce exactly N pages numbered 1 through N in ascending order, no rendered image SHALL exceed the configured maximum side length, no OCR-input image SHALL have a longest side above `OCR_MAX_SIDE_PX` (and an image already within the cap SHALL not be enlarged), and the stored path of each processed image (`<doc_id>/<page>_ocr.png` and `<doc_id>/<page>_display.png`) SHALL encode its document id, page number, and variant so all three are recoverable from the path alone.

**Validates: Requirements 3.1, 3.2, 3.3**

### Property 7: Partial page failures never abort a document; total failure does

*For any* PDF and any subset of its pages designated to fail during rendering or preprocessing, every non-failing page SHALL keep its stored image and be processed, each failing page SHALL be recorded with its page number and an error, and the Document SHALL end FAILED with `failed_stage='preprocessing'` and a non-empty `last_error` if and only if the failing subset covers every page.

**Validates: Requirements 3.4, 3.5**

### Property 8: OCR per-page outcomes aggregate correctly

*For any* sequence of per-page OCR outcomes (success with text, success with empty text, failure, timeout), each page SHALL produce exactly one `ocr_results` row reflecting its own outcome with `page_number >= 1` (empty-text pages are `completed`, failed and timed-out pages are `failed` with `error_details`), bounding boxes SHALL be retained whenever the engine returns them, failed pages SHALL not prevent other pages from being recorded, and the run SHALL continue (Document stays PROCESSING) if at least one page succeeded, or the Document SHALL become FAILED with `failed_stage='ocr'` and a non-empty `last_error` if every page failed.

**Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6**

### Property 9: OCR results are returned and displayed in ascending page order with failure indicators

*For any* set of per-page OCR results stored in any order, the document detail response SHALL list them sorted ascending by `page_number`, and the DocumentDetails view SHALL show a failure indicator with the error reason for exactly the pages with `status='failed'` (the backend ordering is the property-tested part; the view is covered by an example-based component test).

**Validates: Requirements 4.7**

### Property 10: Classification uncertainty is a review reason, and only a technical failure is an error

*For any* OCR text (empty or non-empty) and any classifier outcome (valid type with confidence at or above the threshold, valid type below the threshold, well-formed result with a type outside {invoice, receipt, contract}, and a technical failure on every allowed attempt: Ollama unreachable, error, timeout, or a response that cannot be parsed into a classification result), the stored `document_type` and `classification_confidence`, the Document status, `review_reason`, `failed_stage`, `last_error`, and the Processing_Job status SHALL follow this mapping: empty text never invokes the classifier and yields `unclassified` and NEEDS_REVIEW with `review_reason=empty_text`; a valid type at or above the threshold proceeds to extraction; a valid type below the threshold keeps the type and confidence and yields NEEDS_REVIEW with `review_reason=low_confidence`; an out-of-set type yields `unclassified` and NEEDS_REVIEW with `review_reason=unclassified` and no extraction schema applied; and in each of these three NEEDS_REVIEW cases `failed_stage` and `last_error` SHALL be NULL, the classification job SHALL finish `succeeded`, and the audit entry of the transition SHALL contain the `review_reason`; a technical failure on every allowed attempt yields FAILED with `failed_stage='classification'`, a non-empty `last_error`, a `failed` job, and no `review_reason`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 14.9**

### Property 11: Extraction outcome is a deterministic function of eligibility and LLM output

*For any* document eligibility state (nonexistent, type not in {invoice, receipt, contract}, status that does not permit PROCESSING, or eligible) crossed with any LLM output (parsable JSON object that is strictly valid, parsable JSON object that fails the strict schema, non-JSON text, timeout or unreachable on every attempt), the system SHALL: reject nonexistent (404), ineligible (422), and status-conflicting (409) requests with no job and no `extraction_records` row created; and for eligible requests store exactly one `extraction_records` row per attempt with `extraction_status='succeeded'` only when the output is a strictly valid object (and only then save a file under `data/extracted`), `'invalid'` when an object is stored but fails the strict schema, and `'failed'` otherwise, never saving a file on `invalid` or `failed`.

**Validates: Requirements 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 6.9**

### Property 12: Strict extraction schemas round-trip through JSON

*For all* valid instances of the invoice, receipt, and contract Strict_Schema, serializing to JSON (Decimal and date encoded) and parsing the result back SHALL produce an instance equal to the original in every field value, verified over at least 100 generated instances.

**Validates: Requirements 20.6, 6.4**

### Property 13: Extraction records round-trip through storage, lenient or strict

*For all* extraction values the Extractor can produce (strictly valid objects, objects with invalid dates, non-numeric amounts, missing fields, and unknown extra keys, and raw non-JSON text with `extracted_json` NULL), storing them in an `extraction_records` row and loading the latest row for that document SHALL return `extracted_json`, `raw_output`, and `extraction_status` equal to what was stored, with Decimal and date values surviving the JSON encoder, verified over at least 100 generated values.

**Validates: Requirements 20.7, 6.5, 6.6**

### Property 14: Each validation rule's pass/fail matches its specification on lenient data

*For any* lenient extracted data (including missing or empty required fields, unparsable or non-calendar dates, non-numeric or out-of-range monetary strings, line items whose sum plus tax does not match the total, and key values matching an earlier-uploaded document of the same type), each validation rule SHALL report fail exactly when its specific condition is violated and pass otherwise; a rule that cannot run because an input is missing or unparsable SHALL report fail with the field named in `details` (at most 1,000 characters) and the remaining rules SHALL still run; an arithmetic mismatch SHALL record expected, found, and difference (found minus expected), each rounded to 2 decimals; and only a later-uploaded (by `uploaded_at` then `id`) duplicate SHALL be flagged.

**Validates: Requirements 7.3, 7.4, 7.5, 7.7, 7.8**

### Property 15: Validation is idempotent and deterministic

*For all* documents, running the Validator a second time on unchanged data SHALL produce validation results identical to the first run, including the same set of issues and the same pass or fail outcome per rule, and repeated runs SHALL leave exactly one result row per rule for that document.

**Validates: Requirements 20.8, 7.9**

### Property 16: The escalation decision function is the single source of the review decision and its reason

*For any* `DocumentState` (document type including unclassified, classification confidence including NULL, OCR text present or empty, extraction status, set of failing rules) and any threshold in [0.00, 1.00], `decide_escalation` SHALL return `(True, reason)` if and only if the OCR text is empty (`empty_text`), or the type is unclassified (`unclassified`), or a non-NULL confidence is below the threshold (`low_confidence`), or the extraction status is invalid, failed, or absent (`extraction_invalid`), or at least one validation rule failed (`validation_failed`), with exactly one reason chosen by that precedence; it SHALL return `(False, None)` otherwise, and `review_reason` SHALL be None exactly when the first element is False; and for any run of the Classifier, Extractor, or Validator, none of them SHALL write `documents.status` (the status changes only through the StatusTransitionService).

**Validates: Requirements 7.6, 14.3, 14.4, 14.8, 14.9, 14.13**

### Property 17: Review submission outcome is a deterministic function of its inputs

*For any* combination of document existence, document status, document type (classified or unclassified), `reviewer_status` (approved, corrected, missing, invalid), `corrected_json` (absent, strictly valid, strictly invalid), `document_type` override (absent, valid, invalid, supplied for an already classified document), and acknowledgements (none, valid non-data rule with reason, data rule, empty reason, unknown rule), the review endpoint SHALL: reject with 404 when the document does not exist; reject with 409 `CONFLICT`, with a message that names the current status, when the status is not NEEDS_REVIEW (for each of PENDING, PROCESSING, COMPLETED, FAILED, and APPROVED); reject identifying `reviewer_status`, `document_type`, or the acknowledgement as invalid; reject listing each failing field when the effective JSON fails the Strict_Schema; and in every rejection store no `review_records` row and leave status unchanged. Otherwise it SHALL store exactly one `review_records` row (with the override and acknowledgements), leave the original `extracted_json` byte-for-byte unchanged, re-run the Validator on the effective JSON, and set the status to APPROVED if and only if every failing rule is an acknowledged non-data rule, keeping NEEDS_REVIEW and returning the remaining failures otherwise.

**Validates: Requirements 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.12, 8.13, 8.14**

### Property 18: Chunking respects size, ordering, and page attribution

*For any* non-empty OCR text per page and any `CHUNK_MAX_CHARS` setting (default 500), splitting SHALL produce chunks each between 1 and `CHUNK_MAX_CHARS` characters, no chunk spanning two pages, `chunk_index` starting at 0 and increasing by 1 in reading order across the Document, and each chunk's `page_number` equal to the page of the source text it came from; and indexing SHALL read OCR text only, so changing corrected or extracted values SHALL NOT change the produced chunks.

**Validates: Requirements 9.1, 9.3**

### Property 19: Indexing writes chunks first and leaves the document safely queryable on failure

*For any* set of chunks and any injected failure (none, embedding failure for any chunk, Vector_Store unavailable or rejecting a write), the Indexer SHALL commit the `document_chunks` rows and their FTS rows in one SQLite transaction before it generates any embedding or writes any vector; on success it SHALL leave one vector per chunk with payload `document_id`, `page_number`, `chunk_index`, `document_type`, and `chunk_text`, no other vector for that `document_id`, and `index_status='indexed'` (set only after the upsert); on an embedding failure it SHALL write no vector in that attempt, and on a Vector_Store failure it SHALL keep the committed chunks and FTS rows, in both cases setting `index_status='failed'` and, once the retries of Requirement 14.5 are exhausted, setting the Document to FAILED with `failed_stage='indexing'` and the error in `last_error`, and leaving the Document retrievable by relational queries and keyword search; an empty-text document SHALL produce zero chunks and `index_status='failed'` with a "no text available" error without failing the Document.

**Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.10**

### Property 20: Re-indexing replaces chunks atomically and never leaves stale chunks or vectors after success

*For any* document with existing chunks and vectors and any new chunk set, a re-indexing whose SQLite transaction fails SHALL leave the previous chunks, FTS rows, and vectors completely unchanged; a re-indexing that succeeds SHALL leave no chunk, FTS row, or vector from the previous indexing; and a re-indexing whose SQLite transaction committed but whose vector write failed SHALL leave the new chunks and FTS rows committed with `index_status='failed'`, after which an indexing Retry SHALL make the Vector_Store contain exactly one vector per stored chunk and no other vector for that `document_id`.

**Validates: Requirements 9.8, 9.9, 9.11**



### Property 21: Search ranks, caps, normalizes, and shapes results correctly per mode

*For any* candidate chunks with arbitrary FTS5 bm25 values (negative, lower is better) and cosine similarities in [-1, 1], a keyword search SHALL (from the SQLite chunks only) return at most 10 results ordered by descending converted score (`-bm25`); a semantic search SHALL return at most 10 results ordered by descending `(s+1)/2`, with every score in [0, 1]; and a hybrid search SHALL return at most 10 results ordered by descending `0.5 * keyword_norm + 0.5 * semantic`, where `keyword_norm` is the min-max normalization of `-bm25` over the keyword candidate set (1.0 for all when the set has equal values), candidate sets are the top 50 of each retriever, and a chunk absent from one retriever contributes 0 for that component; every result SHALL include `document_id`, `page_number >= 1`, `chunk_index >= 0`, `chunk_text`, and `score`, and an empty candidate set SHALL return a successful empty list.

**Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.7**

### Property 22: Search input validation rejects invalid queries without side effects

*For any* query that is empty, whitespace-only, or longer than 1,000 characters, or any mode that is missing or not one of keyword, semantic, hybrid, the search endpoint SHALL reject the request with a field-identifying validation error and return no results.

**Validates: Requirements 10.5, 10.6**

### Property 23: RAG citations are 1-based, match claimed usage, are deduplicated, and never exceed 5

*For any* set of up to 5 retrieved chunks and any model output `used_context` (including numbers 0, negative, or beyond the chunk count, repeated numbers, several numbers pointing to the same `(document_id, page_number)`, the empty list, or the refusal phrase), the returned Citations SHALL contain exactly one entry per distinct `(document_id, page_number)` among the chunks whose 1-based context numbers were claimed and are in range, in first-claim order, SHALL never exceed 5 entries, and SHALL be empty together with the refusal answer whenever no chunks were retrieved, the answer is the refusal phrase, or no claimed number is valid.

**Validates: Requirements 11.3, 11.4**

### Property 24: Chat input validation rejects invalid questions without invoking the LLM

*For any* question that is empty, whitespace-only, or longer than 2,000 characters, the chat endpoint SHALL reject the request with a validation error and SHALL make zero calls to the Local_LLM; and *for any* generation failure or timeout, it SHALL return an error with no partial answer and leave stored conversation data unchanged.

**Validates: Requirements 11.2, 11.5**

### Property 25: Dashboard counts are a correct, complete tally

*For any* set of documents with arbitrary statuses (from all six) and types (including none), the dashboard counts per status, per type, and the count awaiting review (NEEDS_REVIEW) SHALL exactly match a reference tally, with every one of PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED and every type shown as 0 when it has no documents.

**Validates: Requirements 12.4, 12.7**

### Property 26: Health status aggregation reflects per-service availability correctly

*For any* combination of available, unavailable, and hanging states across the Relational_Store, Ollama, and Vector_Store (the Backend itself being available when it answers), `GET /api/health` SHALL report each service's own status independent of the others, SHALL report `healthy` if and only if all four are available and `degraded` otherwise, SHALL run the probes concurrently, and SHALL respond within the overall time budget even when every dependent probe hangs.

**Validates: Requirements 13.1, 13.2, 13.3, 13.4**

### Property 27: Workflow stage selection and indexing independence follow document state

*For any* document state (type, classification outcome, validation pass or fail, which stages are still pending), the Workflow_Agent SHALL select the next pending stage appropriate to that state, SHALL schedule indexing as soon as OCR text exists regardless of classification, validation, or review outcome, SHALL skip extraction and validation for an unclassified or low-confidence document, and SHALL cause exactly one `audit_log` row per accepted status transition recording document id, previous state, new state, and timestamp.

**Validates: Requirements 14.1, 14.2, 14.7**

### Property 28: Stage retries and the overall budget are bounded and converge to FAILED

*For any* pipeline stage configured to fail or time out on every attempt, the JobRunner SHALL make the initial attempt plus at most 3 retries and then set the Document to FAILED with `failed_stage` equal to that stage and a non-empty `last_error`, retain the data of completed stages, and record the failure in the audit log; and *for any* run whose elapsed time exceeds the overall budget, the Document SHALL end FAILED with a budget error, with the uploaded file retained and other API requests unaffected.

**Validates: Requirements 14.5, 21.4, 23.1**

### Property 29: Upload response time is independent of pipeline processing time

*For any* configured processing delay in the fake pipeline (including delays far above the upload response limit), the upload endpoint SHALL return its response with status PENDING or PROCESSING without waiting for that delay to elapse.

**Validates: Requirements 21.3, 1.2**

### Property 30: Upload is gated by free disk and total installed RAM without affecting existing documents

*For any* pair of (free disk, **total installed RAM**) relative to `MIN_FREE_DISK_GB` (default 5) and `MIN_TOTAL_RAM_GB` (default 8), an upload SHALL be rejected with `INSUFFICIENT_RESOURCES` identifying the insufficient resource if and only if at least one value is below its minimum; instantaneous free RAM SHALL NOT influence the outcome; a rejected upload SHALL store no file and create no `documents` row; and existing documents SHALL remain unchanged. (The queue-depth rejection is Property 57.)

**Validates: Requirements 21.5**

### Property 31: Request schema validation rejects malformed requests without side effects

*For any* request body, query parameter, or path parameter that violates its Pydantic schema on any endpoint, the Backend SHALL reject the request before executing business logic, return an error identifying each invalid field, and leave all stored data unchanged.

**Validates: Requirements 22.1, 22.2**

### Property 32: Filename sanitization never leaks user input into the storage path

*For any* user-supplied filename (path separators, `..`, non-ASCII characters, control characters, or length over 255), the file SHALL be stored under a server-generated name containing none of the user-supplied characters, and the retained display name SHALL have all path separators and `..` removed and be at most 255 characters.

**Validates: Requirements 22.3, 22.4**

### Property 33: CORS headers are emitted only for exact-match configured origins

*For any* Origin header value and any configured origin list, the response SHALL include CORS allow headers if and only if the Origin exactly matches one entry (after the list is split on commas and stripped), SHALL never emit a wildcard origin, and a configuration containing `*` SHALL fail at startup.

**Validates: Requirements 22.5, 22.6**

### Property 34: No outbound call carries document content to a non-local host

*For any* document content and any full pipeline or chat run, every outbound network call made by the Backend SHALL target only the configured local Ollama and Qdrant addresses (loopback or local Docker network); no call carrying document content, extracted text, embeddings, or queries SHALL go to any other host, and with `OFFLINE_MODE` the offline environment flags SHALL be set before model libraries load.

**Validates: Requirements 18.1, 18.3, 18.8**

### Property 35: A failed local component stops processing without a remote fallback

*For any* local processing component (OCR, classification, extraction, embedding, retrieval, generation) forced to fail, processing of the affected document SHALL stop, an error identifying the failed component SHALL be recorded (`failed_stage`, `last_error`) and shown, no call to any remote or paid service SHALL occur, and data already stored locally for that document SHALL be preserved.

**Validates: Requirements 18.4, 6.10, 11.8**

### Property 36: Startup fails closed on missing or invalid required configuration

*For any* subset of required environment variables left missing or empty (or CORS origins set to a list containing `*`, or neither or both of `QDRANT_URL` and `QDRANT_LOCAL_PATH`), startup SHALL refuse with an error naming an offending variable and SHALL NOT substitute a default secret; and every Backend variable the Settings class reads SHALL appear in `backend/.env.example` (a placeholder for secrets and required values, the default for the decided settings, including `MAX_UPLOAD_MB` and `MAX_PDF_PAGES`), every Frontend `VITE_*` variable SHALL appear in `frontend/.env.example`, and no `.env.example` SHALL exist at the repository root.

**Validates: Requirements 18.5, 18.7, 1.11, 24.2**

### Property 37: Swapping one pipeline stage for a fake leaves the other seven unaffected

*For each* of the eight pipeline stages (OCR, classification, extraction, validation, embeddings, retrieval, RAG, agent) in turn, substituting a fake that satisfies that stage's Protocol, including a `RuleBasedValidator` built with a fake `DuplicateLookup`, SHALL cause the pipeline to run the remaining seven stages unchanged and use the fake's output as that stage's output.

**Validates: Requirements 19.2, 19.3**

### Property 38: OCR and extraction evaluation metrics are computed correctly

*For any* pair of predicted and ground-truth texts and any pair of predicted and ground-truth field sets, the character error rate and word error rate SHALL each be a value of 0.0 or greater (and MAY exceed 1.0) and match the standard Levenshtein-based definitions, and the per-field precision, recall, and F1 SHALL each lie in [0.0, 1.0] and match the standard definitions.

**Validates: Requirements 16.1**

### Property 39: SQL-metacharacter values never corrupt a query

*For any* user-supplied value containing SQL or FTS metacharacters or injection payloads (including quotes, asterisks, parentheses, colons, hyphens, `OR`, `NOT`), Backend database operations SHALL execute through parameterized SQLAlchemy queries, SHALL treat the value as literal data, and a keyword search over such a query SHALL never raise a syntax error.

**Validates: Requirements 22.7, 10.9**

### Property 40: Upload limits and PDF integrity are enforced before any storage

*For any* upload with a size relative to `MAX_UPLOAD_MB`, a PDF page count relative to `MAX_PDF_PAGES`, and a PDF state (valid, encrypted, corrupt), the Upload_Service SHALL reject it with an error naming the limit (including the limit and, for pages, the count found) or the reason (encrypted or corrupt) if and only if the size exceeds `MAX_UPLOAD_MB` bytes-equivalent, or the page count exceeds `MAX_PDF_PAGES`, or the PDF is encrypted or corrupt, and a rejected upload SHALL leave no stored file, no temporary file, and no `documents` row; a size check SHALL stop reading the stream at the limit rather than buffering the whole body.

**Validates: Requirements 1.4, 1.9, 1.10, 22.8**

### Property 41: Document status changes only through the Transition_Table

*For any* current status and any requested target status (all 36 pairs, including self-transitions), the StatusTransitionService SHALL apply the change and write exactly one `audit_log` row if and only if the pair is in the Transition_Table (PENDING to PROCESSING; PROCESSING to COMPLETED, FAILED, NEEDS_REVIEW; NEEDS_REVIEW to APPROVED, PROCESSING, FAILED; FAILED to PROCESSING; COMPLETED to PROCESSING, NEEDS_REVIEW; APPROVED to PROCESSING); for every other pair it SHALL leave the status unchanged, write no `audit_log` row, log the document id, current status, and rejected target, and cause HTTP 409 where a request triggered it; a transition to FAILED SHALL require `failed_stage` and `last_error`, a transition to NEEDS_REVIEW SHALL require a `review_reason` from the five permitted values, a transition from FAILED or NEEDS_REVIEW to PROCESSING SHALL clear `failed_stage` and `last_error` or `review_reason` respectively with the cleared values retained in the audit entry, a transition from NEEDS_REVIEW to APPROVED SHALL retain `review_reason`, and the audit entry of a transition into NEEDS_REVIEW SHALL contain the `review_reason` and that of a transition into FAILED the `failed_stage`; the former values `ocr_failed`, `reviewed`, `indexed`, and `escalated` SHALL be rejected as statuses; and the trigger endpoints (`/ocr`, `/extract`, `/retry`) SHALL create no job when PROCESSING is not a permitted target.

**Validates: Requirements 14.2, 14.10, 14.11, 14.12, 14.14, 14.15, 4.9, 6.3**

### Property 42: Lenient storage never loses model output

*For any* model output string, the Extractor SHALL store it without loss: if it parses as a JSON object, `extracted_json` SHALL equal the parsed object exactly (invalid dates, strings in numeric fields, missing fields, and unknown keys preserved) and `raw_output` SHALL hold the text; if it does not parse, `extracted_json` SHALL be NULL and `raw_output` SHALL hold the text; in both non-strict cases a Document SHALL NOT receive a strict-schema rejection at storage time and no file SHALL be written under `data/extracted`.

**Validates: Requirements 6.5, 6.6, 6.7**

### Property 43: Approval requires strict validity

*For any* corrected or approved JSON and effective Document_Type, the Document SHALL reach APPROVED only if the JSON validates against the Strict_Schema of that type and the re-run Validator reports no unacknowledged failure; JSON that is lenient-valid but strict-invalid SHALL always be rejected with each failing field and its reason, and an unclassified Document SHALL not reach APPROVED without a valid `document_type` override.

**Validates: Requirements 8.4, 8.5, 8.8, 8.11**

### Property 44: Startup sweep leaves no stale PROCESSING document and no unfinished job that is not safely queued

*For any* database state left by a previous run (documents in any of the six statuses, jobs in any status, including PROCESSING documents with a `running` job, with a `queued` job, or with no job, and PENDING documents with queued jobs), running the startup sweep SHALL leave no Document in PROCESSING, SHALL set every swept Document to FAILED with `failed_stage` equal to the stage that was running or about to start and a `last_error` describing the interruption, SHALL write one audit entry per transition, SHALL change statuses only through the PROCESSING to FAILED transition of the Transition_Table, SHALL set each swept job to `failed`, SHALL keep a `queued` job whose Document is PENDING queued (submitted to the pool again) and its Document PENDING, and SHALL leave every Document in another status unchanged; and every swept Document SHALL be accepted by `POST /retry`.

**Validates: Requirements 23.3, 23.8, 14.10**

### Property 45: Trigger endpoints answer 202 immediately and create exactly one job

*For any* eligible Document and any fake stage duration, `POST /api/documents/{id}/ocr`, `POST /api/documents/{id}/extract`, and `POST /api/documents/{id}/retry` SHALL return HTTP 202 with a `job_id` and the Document status (PROCESSING) without waiting for the stage, SHALL create exactly one job row in `queued` state retrievable through `GET /api/jobs/{job_id}` and `GET /api/documents/{id}/jobs`, and a second trigger while a job is active SHALL return 409 and create no additional job.

**Validates: Requirements 4.8, 4.9, 6.1, 23.1, 23.8**

### Property 46: Deleting a PROCESSING document is rejected and changes nothing

*For any* Document whose status is PROCESSING (including a delete that races with the worker claiming a queued job), `DELETE /api/documents/{id}` SHALL return 409 and SHALL NOT modify or remove any file, row, chunk, or vector of that Document; and a delete that wins the race SHALL cause the worker to skip the job without writing any data for the deleted Document.

**Validates: Requirements 23.5, 2.6**

### Property 47: Keyword query escaping never raises and never changes query structure

*For any* non-empty query string (including quotes, asterisks, parentheses, colons, hyphens, carets, the words AND, OR, NOT, NEAR, and non-ASCII text), the FTS query builder SHALL return either a quoted-token query that FTS5 accepts without a syntax error or no query when the string has no word characters, and the keyword search SHALL then return a result list (possibly empty) rather than an error.

**Validates: Requirements 10.9, 10.7**

### Property 48: Re-running OCR resets downstream data completely

*For any* Document that has OCR results, extraction records, validation results, chunks, and vectors, running the preprocessing stage again SHALL replace the OCR results and SHALL leave zero extraction records, validation results, chunks, FTS rows, and vectors from the previous run (and `index_status='not_indexed'`) before the new results are stored, while the Document's `review_records` and original upload SHALL remain.

**Validates: Requirements 23.6, 9.8**

### Property 49: Authentication is required whenever a token is configured, regardless of client address

*For any* `/api` endpoint other than `GET /api/health`, any client address (loopback, private, or public), and any `Authorization` header (absent, malformed, wrong token, correct token), when `API_AUTH_TOKEN` is configured the Backend SHALL reject every request without the correct bearer token with 401 and perform no operation, SHALL accept the correct token, and SHALL always answer `GET /api/health` without a token; and *for any* configuration with `REMOTE_MODE=true` and a missing or empty `API_AUTH_TOKEN`, startup SHALL be refused with an error naming `API_AUTH_TOKEN`.

**Validates: Requirements 15.6, 15.7, 15.11**

### Property 50: A review reason is never an error, and an error is never a review reason

*For any* pipeline run outcome (every combination of OCR text empty or present, classifier outcome, extraction outcome, validation outcome, and an injected technical failure at any stage) and any sequence of reviewer and retry actions, whenever the Document status is NEEDS_REVIEW its `review_reason` SHALL be exactly one of `low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, or `validation_failed`, `escalated` SHALL be true, and `failed_stage` and `last_error` SHALL be NULL; whenever the status is FAILED, `failed_stage` and `last_error` SHALL be non-empty and `review_reason` SHALL be NULL; whenever the status is PENDING, PROCESSING, or COMPLETED all three SHALL be NULL; and an uncertainty result (low confidence, unclassified type, empty text, invalid extraction, failed rule) SHALL never produce FAILED while a technical failure SHALL never produce NEEDS_REVIEW.

**Validates: Requirements 5.4, 5.5, 5.7, 5.9, 5.10, 6.7, 7.6, 14.9, 14.14**

### Property 51: Retry resumes at the failed stage and repeats no earlier stage

*For any* Document in FAILED with `failed_stage` equal to any of preprocessing, ocr, indexing, classification, extraction, or validation (including a technical classification failure, which ends in FAILED with `failed_stage='classification'`, and a failure set by the startup sweep), `POST /api/documents/{id}/retry` SHALL return 202, move the Document FAILED to PROCESSING with `failed_stage` and `last_error` cleared and recorded in the audit entry, and create one job whose `start_stage` is that stage; the run SHALL execute exactly the stages of the plan table of §3.5.1 from that stage onward, SHALL make zero calls to any stage module earlier than `failed_stage` (for example zero OCR calls when `failed_stage` is classification), SHALL leave the stored data of earlier stages unchanged, and SHALL end in COMPLETED, in NEEDS_REVIEW with the matching `review_reason` (a resumed classification that finds low confidence, an out-of-set type, or empty text never ends in FAILED), or in FAILED with the new `failed_stage` and `last_error`, after which a further Retry SHALL be accepted; and for a Document in any status other than FAILED (including NEEDS_REVIEW) or a Document that does not exist, Retry SHALL return 409 naming the current status, or 404, create no job, and change nothing.

**Validates: Requirements 5.6, 23.8, 23.9, 23.10, 23.11, 23.13, 14.11**

### Property 52: Indexing Retry reuses the stored chunks and repeats no earlier stage

*For any* Document with `failed_stage='indexing'` and a stored chunk set (and for the case with no stored chunks and stored OCR text), a Retry SHALL reuse the `document_chunks` rows exactly as stored (same ids, texts, and `chunk_index` values; chunks are created from the stored OCR text only when none are stored), SHALL re-embed them and replace the Document's vectors by delete and upsert filtered by `document_id`, SHALL make zero calls to the OCR engine, SHALL set `index_status='indexed'` on success, and SHALL then determine the final Document status through `decide_escalation` after the remaining stages of the plan have produced their results; for any injected Vector_Store or embedding failure on the Retry, the Document SHALL be FAILED again with `failed_stage='indexing'` and the stored chunks SHALL be unchanged.

**Validates: Requirements 9.11, 23.10, 23.12, 23.13**

### Property 53: Keyword search is independent of vectors and index status; semantic and hybrid search exclude failed-index documents

*For any* set of Documents with arbitrary `index_status` values (not_indexed, indexed, failed), stored chunks, and any Vector_Store availability (up or down), a keyword search SHALL return the same results as with all vectors present, including chunks of Documents whose `index_status` is `failed`, and SHALL not call the Vector_Store or the Embedding_Model; a semantic search SHALL return no result for any Document whose `index_status` is `failed`; and a hybrid search SHALL include the keyword results of such Documents with a semantic component of 0 and none of their vector results.

**Validates: Requirements 10.1, 10.11, 10.12**

### Property 54: A document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded

*For any* Document (existing, in any of the six statuses, with any `review_reason` and current type) and any `document_type` value (absent, in {invoice, receipt, contract}, or outside it), `POST /api/documents/{id}/extract` SHALL: return 404 when the Document does not exist; return a validation error identifying `document_type` when the value is outside the set; return 409 naming the current status when an override is supplied and the status is not NEEDS_REVIEW; and in each of these rejections change no stored data and create no job; and when a valid override is supplied for a NEEDS_REVIEW Document it SHALL, in one transaction, store the override in `documents.document_type`, write one audit entry with the Document id, previous type, new type, source "reviewer override", and timestamp, move the Document NEEDS_REVIEW to PROCESSING with `review_reason` cleared and the previous `review_reason` retained in the transition's audit entry, create one job, and run extraction with the Extraction_Schema of the override type.

**Validates: Requirements 6.11, 6.12, 6.13, 6.14, 8.15, 14.11**

### Property 55: Validation input is the latest non-null corrected JSON, else the latest extraction, else 409

*For any* Document with any number of `review_records` (with `corrected_json` null or non-null, at distinct `reviewed_at` times) and `extraction_records` (with `extracted_json` null or non-null, at distinct `created_at` times), `POST /api/documents/{id}/validate` SHALL validate the `corrected_json` of the latest review whose `corrected_json` is non-null when one exists, otherwise the `extracted_json` of the latest extraction whose `extracted_json` is non-null, and when neither exists SHALL return HTTP 409 with the message "no extraction available", create no `validation_results` row, and leave all stored data unchanged.

**Validates: Requirements 7.10, 7.11**

### Property 56: Page images keep the original unchanged and the display copy is never binarized

*For any* uploaded PDF or image and any page, preprocessing SHALL leave the original file in `data/uploads` byte-for-byte unchanged, SHALL write the OCR-input image and the display image only as two separate files under `data/processed/<doc_id>/` named `<page>_ocr.png` and `<page>_display.png`, and the display image SHALL contain more than two distinct gray levels whenever the rendered page does (it is not binarized) while the OCR-input image SHALL be binarized; `GET /api/documents/{id}/pages/{page}/image` SHALL return the display image by default and with `?variant=display`, the OCR-input image with `?variant=ocr`, a validation error identifying `variant` for any other value, and 404 naming the missing item for a nonexistent Document, a page outside the Document's pages, or an image that was not produced.

**Validates: Requirements 3.3, 3.7, 3.8, 3.9, 3.10**

### Property 57: A full queue rejects uploads with HTTP 429 and stores nothing

*For any* number of queued jobs relative to `MAX_QUEUED_JOBS` (default 20) and any acceptable file, an upload SHALL be rejected with HTTP 429 `QUEUE_FULL` if and only if the number of queued jobs has reached `MAX_QUEUED_JOBS`; the message SHALL state that the processing queue is full, name `MAX_QUEUED_JOBS`, and ask the user to retry later; a rejected upload SHALL store no file, create no `documents` row, and create no job; and below the limit the upload SHALL be accepted.

**Validates: Requirements 1.12, 23.7, 24.1**

### Property 58: Every setting has its documented default, accepts an override, and rejects an invalid value

*For each* setting of the Req 24 table (`MAX_UPLOAD_MB` 25, `MAX_PDF_PAGES` 100, `MAX_CONCURRENT_JOBS` 1, `MAX_QUEUED_JOBS` 20, `MIN_FREE_DISK_GB` 5, `MIN_TOTAL_RAM_GB` 8, `OCR_MAX_SIDE_PX` 2600, `CHUNK_MAX_CHARS` 500, `CHAT_TIMEOUT_S` 60, `CONFIDENCE_THRESHOLD` 0.80, `REMOTE_MODE` false, and the Frontend `VITE_POLL_INTERVAL_MS` 2000) and any generated value, an unset variable SHALL yield the documented default and SHALL NOT be reported as a missing required variable; a valid value SHALL be used as given; and a non-numeric or non-positive value for a numeric setting, a `CONFIDENCE_THRESHOLD` outside 0.00 to 1.00, or a `REMOTE_MODE` other than `true` or `false` SHALL stop Backend startup with an error naming the variable and the invalid value, while an invalid `VITE_POLL_INTERVAL_MS` SHALL make the Frontend use 2000 and log a console warning naming the variable; and no alias such as `WORKER_CONCURRENCY` SHALL be read.

**Validates: Requirements 24.1, 24.3, 24.4, 24.5, 24.6, 23.1**

---

## 17. Docker and Optional Cloudflare Deployment Architecture

### 17.1 Compose Scope (Req 15.1-15.3, 15.8, 15.10; Approved D-COMPOSE, resolves OI-40)

`docker compose up`, run from `deployment/`, starts **Backend and Qdrant**. Qdrant MAY instead run in local embedded mode (then Compose starts only the Backend). **Ollama runs natively on the host by default**, with an optional Compose profile `ollama` for a containerized Ollama.

```yaml
# deployment/docker-compose.yml (illustrative; not run by this design step)
services:
  backend:
    build: { context: ../backend, dockerfile: ../deployment/Dockerfile.backend }
    ports: ["127.0.0.1:8000:8000"]                       # Req 15.8: loopback only
    env_file: ../backend/.env                            # copied from backend/.env.example; gitignored (Req 16.7, 18.6)
    environment:
      DATABASE_URL: sqlite:////var/lib/documind/documind.db
      DATA_DIR: /var/lib/documind/data
      QDRANT_URL: http://qdrant:6333
      OLLAMA_BASE_URL: ${OLLAMA_BASE_URL:-http://host.docker.internal:11434}   # host Ollama by default
      HF_HUB_OFFLINE: "1"
      HF_HUB_DISABLE_TELEMETRY: "1"
    extra_hosts: ["host.docker.internal:host-gateway"]
    volumes:
      - documind_data:/var/lib/documind                  # SQLite + uploads on a named volume
      - model_cache:/root/.cache                         # HF and Paddle model files, filled during setup
    depends_on: [qdrant]
  qdrant:
    image: qdrant/qdrant:<tag pinned in spike>
    ports: ["127.0.0.1:6333:6333"]                       # Req 15.8
    environment: { QDRANT__TELEMETRY_DISABLED: "true" }
    volumes: [qdrant_storage:/qdrant/storage]            # named volume
  ollama:                                                # optional: docker compose --profile ollama up
    profiles: ["ollama"]
    image: ollama/ollama
    ports: ["127.0.0.1:11434:11434"]
    volumes: [ollama_models:/root/.ollama]
volumes: { documind_data: {}, qdrant_storage: {}, model_cache: {}, ollama_models: {} }
```

- **Named volumes over Windows bind mounts.** SQLite in WAL mode needs working file locking and shared memory. A Windows folder bind-mounted into a Linux container (WSL2 or Hyper-V file sharing) does not provide those reliably, and Qdrant storage on a bind mount is slow and can corrupt. Named volumes live inside the Linux VM and avoid both problems. The alternative is to run the Backend natively on Windows (the primary developer workflow) and use Compose only for Qdrant. `deployment/README.md` states both, and `data/` and `qdrant/storage` at the repo root stay in use for native runs.
- **Image contents.** `opencv-python-headless` (no GUI libraries) and the CPU build of the model libraries; `libgomp1` for Paddle. The first image build and the model download are one-time setup steps that need internet; the models land in the `model_cache` volume (`docker compose run --rm -e HF_HUB_OFFLINE=0 backend python scripts/download_models.py`), after which runtime is offline (Req 18.8).
- **Reaching host Ollama.** The container reaches the host through `host.docker.internal`. Whether a host Ollama bound to `127.0.0.1` accepts that traffic on Docker Desktop must be verified in a spike; if it does not, the fix must not widen binding beyond what Req 15.8 allows (use the `ollama` profile instead).
- **Startup (Req 15.2, 15.3).** Compose reports each started service within 120 s (proposed, OI-36). A failing service does not stop the others; Compose reports its name and non-zero exit. This is Compose's native behavior and is checked by a smoke test, not a property.

### 17.2 Ollama on Host vs Container [Approved D-27, resolves OI-27]

| Option | Pro | Con |
|---|---|---|
| **Host-native Ollama (default)** | Full GPU access on Windows without container GPU passthrough; simplest | Not started by Compose; reached via `host.docker.internal` from the container |
| **Containerized (profile `ollama`)** | One command starts everything | GPU passthrough on Windows needs Docker Desktop with WSL2 GPU support; larger pulls; slower on CPU-only |

Req 15.1 (as updated) lists Backend and Qdrant for `docker compose up`; the profile adds Ollama when requested (Req 15.10).

### 17.3 Docker Desktop Consideration (Windows, **Open: D-26b**)

Docker Desktop is free for personal use, education, small business, and open-source projects under its published terms, which can change. The design does not assert the user's eligibility; the user confirms it in a spike. Qdrant local mode with a native backend (§9.5) is the no-Docker path.

### 17.4 Cloudflare Pages (Frontend, Req 15.4)

```powershell
cd frontend
npm run build          # static assets in frontend/dist, no server runtime
# Deploy frontend/dist via Cloudflare Pages (git-connected build or `wrangler pages deploy dist`)
```

`VITE_API_BASE_URL` is read **at build time**, so changing the backend URL means rebuilding and redeploying the frontend.

### 17.5 Cloudflare Tunnel (Req 15.5, 18.3; optional, opt-in, not default)

- **Content transit (Req 18.3 exception).** When a Tunnel or Pages deployment is used, API traffic carrying document content, extracted text, and queries transits the Cloudflare network. This is opt-in, off by default, and documented in the README. Local use does not involve it.
- **Named tunnel needs a domain.** A named Tunnel with a stable hostname requires a domain on the Cloudflare account.
- **Quick tunnel URL changes.** A quick tunnel (`trycloudflare.com`) needs no domain but gets a new random URL on each start, so `VITE_API_BASE_URL` changes and the frontend must be rebuilt each time. Suitable for short demos only.
- **Cloudflare Access may need a payment method**, which conflicts with Req 17.1 (verify; OI-44). If it does, the free options are the quick tunnel, or no remote access.
- **Mixed content and CORS (OI-03).** An HTTPS Pages site cannot call `http://localhost`; the Tunnel's HTTPS hostname solves that, and `CORS_ALLOWED_ORIGINS` must list the exact Pages origin (§14.2).

### 17.6 Cloudflare Workers (Optional, Req 15.9; Approved D-worker, low priority)

A Worker, if used at all, only forwards requests to the Backend and returns responses; it never runs OCR or LLM work. **The Worker is optional and never required (Req 15.14):** upload, processing, review, search, chat, and health work with the Backend, Ollama, and Qdrant alone, and neither the Worker, Cloudflare Pages, nor Cloudflare Tunnel is a dependency of any core local function. The Worker (and `wrangler`) are therefore not part of the default setup, the default test suite, or the smoke test of §17.10; no Backend code imports or calls anything Cloudflare-specific, and the README presents Cloudflare only under an "Optional remote access" heading.

### 17.7 Auth for Remote Exposure

§14.1 applies: whenever `API_AUTH_TOKEN` is configured, all `/api` endpoints except `GET /api/health` require the bearer token. `REMOTE_MODE=true` makes the token mandatory at startup (Req 15.11). Run the Tunnel only with `REMOTE_MODE=true`.

### 17.8 Port Binding (Req 15.8)

Ollama (11434) and Qdrant (6333) bind to `127.0.0.1` or the Compose network only, and Compose publishes ports only as `127.0.0.1:<port>:<port>`. A smoke test attempts a connection from a non-loopback address and expects refusal or timeout.

### 17.9 Offline and Telemetry Flags (Req 18.8)

`apply_offline_env(settings)` is the first call in `main.py`, before any import of `torch`, `sentence_transformers`, or `paddleocr`, and sets (with `os.environ.setdefault`) when `OFFLINE_MODE=true`:

| Variable | Purpose |
|---|---|
| `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` | No Hugging Face network calls at runtime |
| `HF_HUB_DISABLE_TELEMETRY=1` | No Hugging Face telemetry |
| `QDRANT__TELEMETRY_DISABLED=true` | Qdrant server telemetry off (set on the Qdrant service in Compose; local mode has no telemetry service) |
| `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` | **Provisional, Open until spike OI-49 is recorded** in `docs/spikes/paddleocr-connectivity.md`. This is the setting expected to skip the PaddleOCR model-source connectivity check, but the exact variable or parameter for the pinned PaddleOCR version is not assumed (D-PADDLE-OFFLINE, §24). Until the spike is recorded, Property 34's no-outbound-call test is the safeguard, and the design does not claim Req 18.8 is met for PaddleOCR |

Model downloads happen only in the setup script (`scripts/download_models.py`), which runs with `OFFLINE_MODE=false` explicitly. The Property 34 test asserts the flags are set before the model libraries are imported.

### 17.10 Docker and Compose smoke test (Req 15.12, 15.13; OI-52) [ADDITION, Approved D-SMOKE]

Compose startup, health, and loopback-only binding cannot be shown by unit tests, so one smoke test covers them. It is **not** part of the default suite (Req 20.12): it runs only when explicitly selected, by running the script directly or through the `live` marker.

**Entry points.**

| Entry point | Command | Notes |
|---|---|---|
| Script | `powershell -File deployment\scripts\smoke.ps1` | The documented way; no Python needed. Quote the workspace path (it contains a space, OI-47) |
| Marked test | `pytest -m live backend/tests/live/test_docker_smoke.py` | A thin wrapper that runs the script with `subprocess` and asserts its exit code and the recorded results. It **fails** when Docker is missing; it never skips (Req 20.11, 20.12) |

**Steps of `smoke.ps1`** (every step runs from the `deployment` directory; each step's command and result are appended to the record):

| # | Step | Pass condition |
|---|---|---|
| 1 | `docker version` | Docker is reachable, otherwise the script stops with exit code 2 and tells the user to follow the manual steps (below) |
| 2 | `docker compose config` | Exit code 0: the Compose file is valid, and the resolved config shows ports published as `127.0.0.1:<port>:<port>` only |
| 3 | `docker compose up -d` (add `--profile ollama` when the containerized Ollama is tested) | Exit code 0 and every started service reported running within 120 s (Req 15.2) |
| 4 | Poll `GET http://127.0.0.1:8000/api/health` every 2 s for at most 120 s | The Backend answers; the JSON contains a status for each of backend, database, ollama, and vector_store. The overall value may be `degraded` when host Ollama is not running: the test checks that a response arrives, not that every dependency is up |
| 5 | Loopback-binding check: find a non-loopback IPv4 address of the host (`Get-NetIPAddress`, excluding 127.0.0.0/8 and 169.254.0.0/16), then attempt `TcpClient.Connect(<that address>, 6333)` with a 3 s timeout, and the same for 11434 when Ollama is containerized or the host Ollama is running | The attempt is refused or times out. A successful connection fails the test (Req 15.8). The check also confirms that `127.0.0.1:6333` accepts a connection, so a refusal is not just a stopped container |
| 6 | `docker compose down` (always runs, also after a failure, in a `finally` block) | Exit code 0 |

**What this test can and cannot show.** Step 5 tests from the host's own non-loopback address, which exercises the published-port binding and the Windows firewall path, but it is not a test from another machine on the LAN. Where the host has no non-loopback address (for example an offline laptop), step 5 records "not testable on this machine" with the reason, and the same file lists the manual check (from a second device on the LAN: `Test-NetConnection <host-lan-ip> -Port 6333`, expected `TcpTestSucceeded: False`). The script never reports a pass for a check it could not perform.

**Record (Req 15.13).** The script appends to `docs/spikes/docker-smoke.md`: date, environment (OS, Docker version, Compose version, profiles used), the commands run, and the result of each step. Each run is a new dated section; earlier results are not overwritten.

**When Docker is unavailable (OI-52).** The same file contains a "Manual verification" section with the exact steps (build and start the Backend natively, run Qdrant in local mode or from a downloaded binary bound to 127.0.0.1, request `/api/health`, run the step-5 connection attempts against the host address) and the results of performing them, with the date. No `skip`, `skipif`, `xfail`, or `importorskip` is used for this case (Req 20.11).

---

## 18. Requirements Traceability

| Requirement | Design Section(s) |
|---|---|
| 1. Upload and Storage (incl. 1.4, 1.9-1.12) | §3.3 (settings), §3.5 (queue-full rule), §8.2, §12.1 #1, §14.3 (streaming, sniffing, PDF checks, dedupe race, gate), §24 (OI-50), Properties 1, 2, 30, 36, 40, 57 |
| 2. Listing, Retrieval, Deletion | §8.4, §12.1 #2-4, Properties 3, 4, 5, 46 |
| 3. Page Preprocessing (3.1-3.11) | §4.1-4.3, §4.3.1 (display and OCR images, endpoint), §4.5, §4.7, §24 (OI-51), Properties 6, 7, 56 |
| 4. OCR Text Extraction | §4.4-4.6, §3.5 (202), §12.3, Properties 8, 9, 45 |
| 5. Document Classification (5.1-5.10) | §6.1 (uncertainty vs technical failure), §6.5, §7.3, §3.5.1, Properties 10, 50, 51 |
| 6. Structured Extraction (6.1-6.14) | §5, §6.2, §6.2.1 (override), §6.3, §6.5, Properties 11, 12, 13, 42, 54 |
| 7. Deterministic Validation (7.1-7.11) | §7.1 (input selection), §7.2, §12.1 #6, Properties 14, 15, 16, 55 |
| 8. Human Review and Correction (8.1-8.15) | §2.1, §7.4 (409 rule, selection), §7.5, Properties 17, 43, 54 |
| 9. Indexing (9.1-9.11) | §9.4 (order, failures), §9.5, §9.6 (Retry), §10.2, §10.6, §7.6, Properties 18, 19, 20, 52 |
| 10. Search (10.1-10.12) | §9.5, §10.3, §10.4, §12.1 #8, Properties 21, 22, 39, 47, 53 |
| 11. Grounded Q&A (RAG) | §11, §12.1 #9, Properties 23, 24 |
| 12. Dashboard and Frontend (12.1-12.11) | §2, §2.4 (polling, `VITE_POLL_INTERVAL_MS`), §4.3.1 (blob images), §12.3 (stats, page image, retry), Properties 25, 58 |
| 13. Health | §5.6, §12.1 #10, Property 26 |
| 14. Workflow Routing and Agent (14.1-14.15) | §3.4, §3.5, §3.5.1, §7.3 (Transition_Table, decision function, clearing, audit), §8.3 (`audit_log`), Properties 16, 27, 28, 41, 50 |
| 15. Deployment and Remote Access (15.1-15.14) | §14.1, §17.1, §17.6 (Worker optional), §17.10 (smoke test), Property 49 |
| 16. Evaluation and Documentation | §15.6, §13 (docs), §24 (OI-48), Property 38 |
| 17. Cost and Licensing | §4.2 (pypdfium2 license open), §17.3, §17.5, §19, §24 |
| 18. Local-First Privacy | §3.3 (`backend/.env.example`, `frontend/.env.example`), §17.9, §24 (OI-49), Properties 34, 35, 36 |
| 19. Modularity and Maintainability | §3.1, §3.4, §13 (layout, allow-list note), §15.1 (architecture tests), Property 37 |
| 20. Testing (20.1-20.16) | §15, §24 (spikes), §25 (phase gating), Properties 5, 12, 13, 15 |
| 21. Performance and Resource Limits | §3.5, §14.3 (resource gate), §15.8, Properties 28, 29, 30 |
| 22. Security | §14.2-14.4, Properties 31, 32, 33, 39, 40 |
| 23. Background Job Robustness (23.1-23.14) | §3.5, §3.5.1 (Retry), §8.3 (`processing_jobs`), §8.4, §8.7, §23 (recovery scenarios), Properties 28, 44, 45, 46, 48, 51, 52, 57 |
| 24. Configuration Settings (24.1-24.6) | §3.3 (settings table), §2.4, §13, Properties 36, 58 |

Criteria added or changed by the latest requirements and where they land: 1.10-1.12 (§14.3, §24, P40, P57), 3.2-3.3 and 3.7-3.11 (§4.3, §4.3.1, §24, P6, P56), 4.8-4.9 (§3.5, §12.3, P41, P45), 5.4-5.10 (§6.1, §7.3, P10, P50), 5.6 and 23.8-23.13 (§3.5.1, §23, P51, P52), 6.1-6.3 and 6.11-6.14 (§3.5, §6.2, §6.2.1, P11, P45, P54), 6.4-6.7 (§6.3, P42), 7.3 (§7.1, P14), 7.10-7.11 (§7.1, §12.1 #6, P55), 8.11-8.15 (§2.1, §7.4, P17, P43, P54), 9.1-9.11 (§9.4-§9.6, §10.2, P18, P19, P20, P52), 10.1-10.3, 10.9, 10.11, 10.12 (§9.5, §10.3-10.4, P21, P47, P53), 11.1, 11.3, 11.5 (§11, P23, P24), 12.2, 12.8-12.11 (§2.3, §2.4, §2.6, §14.1, P58), 13.3 (§12.1, P26), 14.8-14.15 (renumbered; §7.3, P16, P41, P50), 15.1, 15.6, 15.10, 15.11, 15.12-15.14 (§14.1, §17.1, §17.6, §17.10, P49), 16.6 and 16.8 (§13, §19, §24), 18.5 and 18.8 (§3.3, §17.9, §24, P34, P36), 19.4-19.5 and 20.10-20.16 (§13, §15, §24, §25), 21.3-21.6 (§3.5, §14.3, §15.8, P29, P30), 22.8 (§14.3, P40), 23.1-23.7 (§3.5, P28, P44-P46, P48, P57), 24.1-24.6 (§3.3, P58).

---

## 19. Technical Decisions

Status values: **Approved** (design correction approved), or **Open - decided during spikes** (still undecided). Where requirements.md keeps an Open Item as a proposed default (for example OI-22, OI-25, OI-35), the design choice is Approved as the design baseline and the Open Item itself is unchanged there.

| ID | Decision | Options Considered | Chosen | Status | Rationale | Related Req / OI |
|---|---|---|---|---|---|---|
| D-15 | Background job mechanism | FastAPI `BackgroundTasks`; Celery or RQ with Redis; bounded `ThreadPoolExecutor` with DB job rows | Single bounded `ThreadPoolExecutor` (`MAX_CONCURRENT_JOBS`, default 1) over `processing_jobs` | Approved | Concurrency bound, sweepable and inspectable state, no broker | Req 21.3, 23.1 / OI-15 |
| D-ASYNC | Long operations return 202 plus polling; chat is synchronous | Sync everything; WebSocket; 202 plus polling | 202 `{job_id, status}`, `GET /api/jobs/{id}`, `GET /api/documents/{id}/jobs`, polling every `POLL_INTERVAL_MS` (default 2 s); chat sync with `CHAT_TIMEOUT_S` | Approved | No push channel in the Blueprint; simple | Req 4.8, 6.1, 11.1, 12.8 / OI-15 |
| D-07 | Bounding box storage | JSON column; boxes table | `ocr_results.bounding_boxes` JSON, excluded from detail by default | Approved | Simpler; boxes are page-scoped and large | Req 4.2 / OI-07 |
| D-08 | Confidence storage | New columns; confidence table | `documents.classification_confidence`; `extraction_records.field_confidence` (informational) | Approved | Minimal schema change | Req 5.2-5.4 / OI-08 |
| D-CONF-OWNER | Who owns confidence | Per-field drives escalation; classification only | Classification confidence only drives escalation; NULL after reviewer override | Approved | Matches Req 14.4 and OI-23 | Req 14.4 / OI-23 |
| D-09 | Extraction field lists | Many possible | Lists in §6.3 (receipt includes `document_number`) | Approved | Common fields, aligned for duplicate keys | Req 6.4 / OI-09 |
| D-LENIENT | Lenient vs strict extraction | Strict-only storage; lenient storage plus strict approval | Lenient models for LLM output; Strict schemas for corrected or approved JSON only; Validator works on lenient data | Approved | Users must see and fix invalid output | Req 6.4-6.7, 7.3, 8.4 |
| D-EXTRACT-CARD | Extraction cardinality | One row per document; many attempts | Many rows; latest by `created_at` is current; index `(document_id, created_at)` | Approved | Keeps history, simple re-extraction | Req 6.6 |
| D-05 | Status value set | Informal names; separate escalated status | Six uppercase statuses with the Transition_Table; escalation is the boolean `escalated`; `failed_stage`, `last_error`, `review_reason`, `index_status` columns | Approved | One state machine, one review queue | Req 14.10-14.15 / OI-05 |
| D-STATUS-GUARD | How status changes | Direct column writes; guarded service | `StatusTransitionService` is the only writer; compare-and-set, audit, rejection log | Approved | Enforces the table everywhere | Req 14.2, 14.10, 14.12 |
| D-ESCALATE | Escalation decision | Each stage sets status; one function | One pure `decide_escalation` in `agent.py`; stages only report | Approved | Req 14.8 | Req 14.8 |
| D-13 | Original vs corrected JSON for indexing | Original; corrected; COALESCE | **Dropped:** index OCR text only; NEEDS_REVIEW documents are indexed too | Approved | Req 9.1 and OI-13 resolved; review never changes search | Req 8.10, 9.1 / OI-13 |
| D-06-chat | Chat history persistence | Persisted; ephemeral | Persisted `chat_*` tables | Approved | Chronological history across reloads | Req 11.6 / OI-06 |
| D-22 | PDF text-layer handling | Always OCR; use text layer | Always OCR | Approved | One code path, uniform boxes | Req 3.6 / OI-22 |
| D-35 | Preprocessing order, DPI, resize cap | Various | grayscale, resize to `OCR_MAX_SIDE_PX` (2600), contrast, denoise, deskew, threshold at 300 DPI, render long side capped | Approved | Requirements' proposed default plus a memory bound; the cap is a decided setting | Req 3.1-3.2, 24 / OI-35 |
| D-PDFIUM | PDF library | PyMuPDF (AGPL or commercial); pypdfium2 | pypdfium2 for render, page count, encrypted and corrupt detection, behind `PDFIUM_LOCK` | Approved (replacement); its license assumption is D-PDFIUM-LICENSE | PDFium is not thread-safe; replaces an AGPL or commercial library as an approved amendment | Req 3.1 / OI-29 |
| D-PDFIUM-LICENSE | Is pypdfium2 permissive? | Assume permissive; verify first | Not assumed. Verify the pypdfium2 and bundled PDFium licenses in the spike | **Open until spike recorded** (OI-48, `docs/spikes/pypdfium2-license.md`) | Req 16.8 forbids assuming it; §24 lists what is provisional | Req 16.8, 17 / OI-48 |
| D-PADDLE-OFFLINE | How to disable the PaddleOCR connectivity check | Env var; constructor parameter; block network | `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` is provisional; the Property 34 network test is the safeguard | **Open until spike recorded** (OI-49, `docs/spikes/paddleocr-connectivity.md`) | Exact setting depends on the pinned version | Req 18.8 / OI-49 |
| D-PDF-ENCRYPTED | How an encrypted PDF is detected | Error-string match; error code; page-count probe | Isolated in `classify_pdfium_error`; not implemented as a string match | **Open until spike recorded** (OI-50, `docs/spikes/pypdfium2-encrypted-pdf.md`) | Exception type and message are unverified | Req 1.10 / OI-50 |
| D-DISPLAY | Display copy of page images | One OCR image; two images per page | Produce `<page>_ocr.png` and `<page>_display.png`; serve display by default, `?variant=ocr` for the OCR image; original unchanged | **Open until spike recorded** (OI-51, `docs/spikes/display-copy.md`); default is to produce it | A thresholded image is hard for a human to read | Req 3.3, 3.7-3.11, 8.2, 12.9 / OI-51 |
| D-MIT | Project license | AGPL-compatible; MIT | MIT (`LICENSE`) unless the user changes it | Approved, but see D-PDFIUM-LICENSE | Permissive choice; compatibility with pypdfium2 is confirmed by the license spike, not assumed | Req 16.6 / OI-39 |
| D-LIMITS | Upload limits and order of checks | Fixed; configurable | `MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`, streaming enforcement, page-count check, encrypted and corrupt rejection, new error codes | Approved | Req 1.4, 1.9, 1.10, 22.8 | OI-02 |
| D-REVIEW-REASON | How uncertainty differs from error | Reuse FAILED for low confidence; separate field | `documents.review_reason` (five values) set only for NEEDS_REVIEW; `decide_escalation` returns `(escalate, review_reason)`; technical failures are FAILED with `failed_stage`; no `extraction_failed` reason | Approved | Req 5.9, 14.9, 14.14; review needs are not errors | Req 5, 6.7, 14.9 / OI-05 |
| D-RETRY | Recovery of FAILED documents | Re-upload; rerun whole pipeline; resume at failed stage | `POST /api/documents/{id}/retry` (202) from FAILED, resume at `failed_stage`, reuse earlier stored results, plan table in §3.5.1; the transition to PROCESSING happens in the request, not at claim | Approved | Req 23.8-23.13; avoids repeating costly OCR | Req 23.8-23.13 |
| D-EXTRACT-OVERRIDE | Reviewer chooses the type | New endpoint; extend extract | Optional `document_type` on `POST /extract`, valid only from NEEDS_REVIEW; override, audit entry, and transition in one transaction | Approved | Req 6.11-6.14, 8.15 | Req 6.11-6.14 / OI-10 |
| D-INDEX-ORDER | Indexing write order | Qdrant first; SQLite first | Chunks and FTS rows in one SQLite transaction, then embeddings, then Qdrant delete-by-`document_id` and upsert with deterministic ids; `index_status` last | Approved | SQLite is the source of truth; keyword search never depends on vectors; vectors are rebuildable | Req 9.3-9.11, 10.11-10.12 / OI-54 |
| D-VALIDATE-INPUT | What `/validate` validates | Latest extraction only; latest review, else extraction | Latest non-null `corrected_json`, else latest non-null `extracted_json`, else 409 "no extraction available" | Approved (precedence risk open under OI-53) | Req 7.10, 7.11 | Req 7.10 / OI-53 |
| D-QUEUE-429 | Queue-full response | 503 with resource gate; 429 separate | HTTP 429 `QUEUE_FULL` counting `queued` jobs; 503 stays for disk and RAM | Approved (proposed default, OI-54 d) | Distinguishes "try later" from "machine too small" | Req 1.12, 23.7 / OI-54 |
| D-SMOKE | Docker and Compose verification | Unit tests; script plus marker | `deployment/scripts/smoke.ps1` (config, up -d, health wait, non-loopback connection attempts, down), `live` marker wrapper, results in `docs/spikes/docker-smoke.md`, manual steps when Docker is unavailable | Approved (location needs the Req 19.4 allow-list; OI-52) | Req 15.12, 15.13 | Req 15.12-15.13 / OI-52 |
| D-ENV-EXAMPLE | Where `.env.example` files live | Root; per package | `backend/.env.example` and `frontend/.env.example`; none at the repository root | Approved | Req 18.5, 19.4, 24.2 | Req 18.5, 24.2 |
| D-PHASE-GATE | Delivery gating | Free flow; gated phases | Each phase is completed, tested, verified, and approved at its checkpoint before the next phase starts; approvals recorded in `docs/decisions.md` | Approved | Req 20.14, 20.15 | Req 20.14-20.15 |
| D-42 | Content-type detection | Trust header; `python-magic`; manual magic bytes | Manual magic-byte sniffing, SHA-256 hash | Approved | No new dependency; header is spoofable | Req 1.1 / OI-42 |
| D-RESOURCE-GATE | Upload resource gate | Free RAM; total RAM; none | Free disk (`MIN_FREE_DISK_GB` 5) plus total installed RAM (`MIN_TOTAL_RAM_GB` 8) with 503; queue depth (`MAX_QUEUED_JOBS` 20) with 429 | Approved | Free RAM fluctuates; the queue bounds work | Req 21.5, 23.1, 23.7 |
| D-RELPATH | File path storage | Absolute; relative to `DATA_DIR` | Relative paths with an escape check | Approved | Portable between native and container | Req 1.2 |
| D-INDEX-OCR | What is indexed | OCR text; corrected JSON | OCR text only | Approved | See D-13 | Req 9.1 |
| D-20 | BM25 library | `rank-bm25`; `bm25s`; SQLite FTS5 | SQLite FTS5 virtual table `chunks_fts` with triggers, created in an Alembic migration | Approved | No new dependency; migrations, not `create_all`, build test schemas | Req 10.1 / OI-20 |
| D-25 | Hybrid fusion | Weighted sum; RRF | Weighted sum 0.5/0.5 | Approved | Req 10.3 default | Req 10.3 / OI-25 |
| D-HYBRID-NORM | Score normalization | Raw; min-max; rank-based | Cosine `(s+1)/2`; `-bm25` min-max over the top-50 candidate set; absent component 0 | Approved | Puts both scores in [0, 1] | Req 10.2, 10.3 |
| D-CITE-1BASED | Citation numbering | 0-based; 1-based | 1-based everywhere, deduped by `(document_id, page_number)`, refusal on no valid citation | Approved | Matches what the model sees | Req 11.3 |
| dist | Vector distance metric | Cosine; dot; Euclidean | Cosine | Approved | Standard for sentence embeddings | Req 9 / OI-19 |
| D-OLLAMA-OPTS | Ollama call options | Defaults; explicit | `num_ctx`, `temperature 0`, `keep_alive`, `format json`, thinking off where the model emits it, warm-up | Approved | Deterministic output, no cold-start timeouts | Req 5.6, 6.8 / OI-24 |
| D-18 | Exact LLM model tag and license | Several Qwen variants | Not pinned; `OLLAMA_MODEL` required with no default; chosen in spike 1.2 | **Open - decided during spikes** | Tag, quantization, license unverified | Req 6 / OI-18, OI-43 |
| D-19 | Embedding model | MiniLM-L6; mpnet-base; multilingual MiniLM | Not pinned; `EMBEDDING_MODEL` required; token-limit check in spike | **Open - decided during spikes** | Language and length limits unresolved | Req 9.4 / OI-19, OI-45 |
| D-26 | Qdrant deployment mode | Docker server; local embedded | Both supported by settings; not chosen | **Open - decided during spikes** | Depends on Docker eligibility and measurements | Req 15.1 / OI-26 |
| D-26b | Docker Desktop eligibility | User confirms | Not decided | **Open - decided during spikes** | Terms depend on the user's situation | OI-26 |
| D-27 | Ollama host vs container | Host; container | Host-native default; optional `ollama` Compose profile | Approved | GPU access on Windows | Req 15.1, 15.10 / OI-27 |
| D-COMPOSE | Compose scope and storage | Bind mounts; named volumes; backend native | Backend plus Qdrant (or local mode); named volumes for SQLite and Qdrant, or run the backend natively; `opencv-python-headless`; offline env flags | Approved | WAL and Qdrant are unreliable on Windows bind mounts | Req 15.1, 15.8, 18.8 / OI-40 |
| D-CLOUDFLARE | Cloudflare usage | Required; opt-in | Tunnel and Pages opt-in; content transit documented as the Req 18.3 exception; named tunnel needs a domain; quick tunnel URL changes (rebuild); Access may need a payment method | Approved | Honest limits for the zero-cost goal | Req 15.4-15.6, 18.3 / OI-03, OI-44 |
| D-28 | LangChain adoption | Use; skip | Skip LangChain; LangGraph optional | Approved | Avoids an unnecessary dependency | OI-28 |
| D-01 | Remote auth mechanism and rule | Static bearer token; Cloudflare Access; loopback exemption | Token required whenever `API_AUTH_TOKEN` is set, regardless of client address; no loopback detection; `REMOTE_MODE` without a token refuses startup; constant-time compare; token entered at runtime, not built into the frontend | Approved | Tunnel traffic appears as localhost | Req 15.6, 15.7, 15.11 / OI-01, OI-30 |
| D-16-err | Error envelope | `{error:{code,message,fields}}`; RFC 7807; ad hoc | `{error:{code,message,fields}}` | Approved | Uniform for the frontend | Req 22.2 / OI-16 |
| D-14-endpoints | Additional endpoints | Add; client-side only | Job, job list, page image, chunks, review queue, dashboard stats, chat history, OCR trigger | Approved | UI flows need backing data | Req 4.8, 8.2, 12.4 / OI-14 |
| D-worker | Cloudflare Worker proxy | Use; skip | Optional, not default | Approved | Blueprint lists it as optional | Req 15.9 |
| D-OI34-poll | Polling interval | 2 s; 3 s; 5 s | 2 s default (`POLL_INTERVAL_MS`, Frontend `VITE_POLL_INTERVAL_MS`), configurable; invalid value falls back to 2000 with a console warning | Approved (decided setting) | Req 12.8, 24.1, 24.4 | Req 12.8 / OI-34 |
| D-TESTS | Testing policy | Optional tests; mandatory | Tests mandatory; no skip or xfail (guard test); live tests by marker and fail instead of skip; Hypothesis builds DB inside the test body with `deadline=None`; fixtures in `tests/fixtures`; `docs/traceability.md` | Approved | Req 20.1-20.13 | Req 20 |
| D-DB | SQLite and migration settings | Defaults; explicit | `busy_timeout` 5000 ms, WAL, `StaticPool` in-memory tests, Alembic `render_as_batch`, integer chunk id for FTS rowid stability, JSON encoder for Decimal and date | Approved | SQLite constraints | Req 23.4 |
| D-SETTINGS | Settings implementation and defaults | Class `Config`; `SettingsConfigDict`; hard-coded values | pydantic v2 `SettingsConfigDict`; the 12 decided settings of Req 24 with defaults and rationale in §3.3; `MAX_CONCURRENT_JOBS` is the only pool-size name (no `WORKER_CONCURRENCY`); positive-only numeric validation; strict `REMOTE_MODE`; invalid values stop startup naming variable and value; `backend/.env.example` lists all, `frontend/.env.example` lists `VITE_*`; CORS list split and stripped, `*` rejected | Approved | Req 24, 22.5, 22.6 | Req 24 / OI-23, OI-35, OI-37, OI-38 |

---

## 20. Decisions: Approved and Open

**Approved** (design baseline; see §19 for details):

1. Six-status Transition_Table, `StatusTransitionService`, boolean `escalated`, `failed_stage`/`last_error`/`index_status` (D-05, D-STATUS-GUARD, D-ESCALATE).
2. Lenient storage and strict approval; many extraction rows with the latest as current; review override and acknowledgements (D-LENIENT, D-EXTRACT-CARD).
3. Bounded single worker, 202 plus polling, startup sweep, timeouts and retries, DELETE 409, OCR re-run reset (D-15, D-ASYNC).
4. pypdfium2 replaces PyMuPDF; MIT license (D-PDFIUM, D-MIT).
5. Upload limits, streaming, sniffing, PDF checks, resource gate, error codes (D-LIMITS, D-42, D-RESOURCE-GATE).
6. Auth rule, REMOTE_MODE refusal, constant-time compare, frontend token handling (D-01).
7. Ollama options, warm-up, no hard-coded model tag (D-OLLAMA-OPTS).
8. FTS5 keyword search, hybrid normalization, 1-based deduped citations (D-20, D-25, D-HYBRID-NORM, D-CITE-1BASED).
9. Compose scope, named volumes, offline flags, Cloudflare opt-in notes (D-27, D-COMPOSE, D-CLOUDFLARE).
10. Relative file paths, OCR-text-only indexing, confidence ownership (D-RELPATH, D-INDEX-OCR, D-CONF-OWNER).
11. Bounding boxes, confidence, field lists, chat tables, always-OCR, preprocessing order (D-07, D-08, D-09, D-06-chat, D-22, D-35).
12. Additional endpoints, error envelope, polling interval (D-14-endpoints, D-16-err, D-OI34-poll).
13. Mandatory tests and test infrastructure rules (D-TESTS, D-DB), settings implementation (D-SETTINGS).
14. LangChain skipped, Worker optional, cosine distance (D-28, D-worker, dist).
15. Review reasons separate from errors; `decide_escalation` returns `(escalate, review_reason)` (D-REVIEW-REASON).
16. Retry of FAILED documents at `failed_stage`; extract override from NEEDS_REVIEW; review and retry 409 rules naming the current status (D-RETRY, D-EXTRACT-OVERRIDE).
17. SQLite-first indexing order, Retry reusing stored chunks, failed-index exclusion from semantic and hybrid search (D-INDEX-ORDER).
18. Validate input selection, queue-full 429, settings with documented defaults and `*.env.example` locations (D-VALIDATE-INPUT, D-QUEUE-429, D-SETTINGS, D-ENV-EXAMPLE).
19. Docker and Compose smoke test script with manual fallback, and phase gating by approved checkpoints (D-SMOKE, D-PHASE-GATE).

**Open until spike recorded** (Req 20.16; dependent behavior stays provisional and is not assumed; details in §24):

| ID | Open question | Spike output |
|---|---|---|
| D-PDFIUM-LICENSE | Is pypdfium2 (and bundled PDFium) permissive (OI-48) | `docs/spikes/pypdfium2-license.md`, `docs/licenses.md` row |
| D-PADDLE-OFFLINE | Exact setting that disables the PaddleOCR connectivity check (OI-49) | `docs/spikes/paddleocr-connectivity.md` |
| D-PDF-ENCRYPTED | How pypdfium2 reports a password-protected PDF (OI-50) | `docs/spikes/pypdfium2-encrypted-pdf.md` |
| D-DISPLAY | Whether a separate display copy is needed (OI-51) | `docs/spikes/display-copy.md` |

**Interpretations and conflicts recorded by this revision** (the design implements the interpretation named here; requirements.md is not edited and the user confirms or amends the requirement):

1. **Req 23.12 vs the stage order.** Indexing runs before classification (Req 14.1), so an indexing failure stops the run before classification, extraction, and validation have produced results. Req 23.12 says the final status is determined "from the stored results of the earlier stages without re-running them". The design resumes at indexing, then runs the stages of the plan that never ran (§3.5.1); it does not re-run any stage that had succeeded. If the intent is that classification and extraction results already exist when indexing fails, indexing would have to run last or its failure would have to be deferred to the end of the run; that needs a requirement decision.
2. **Req 19.4 allow-list.** Req 15.12 asks for "a documented script", and the design places it at `deployment/scripts/smoke.ps1`. `deployment/scripts` is not in the allow-list of Req 19.4 (only `deployment/README.md` is), so the folder-layout test would fail until Req 19.4 allows it or the script moves to an allowed folder such as `backend/scripts`.
3. **NEEDS_REVIEW to FAILED.** The Transition_Table keeps this transition (Req 14.10) but, because triggers now move a Document to PROCESSING in the request (Req 23.1), no flow in this design uses it.
4. **Review reasons.** There are exactly five (Req 14.9). A technical extraction failure is FAILED (`failed_stage=extraction`), so there is no `extraction_failed` reason; `extraction_invalid` also covers output that is not a JSON object.
5. **Empty OCR text and indexing.** Req 9.2 sets `index_status=failed` for empty text, while Req 5.7 requires NEEDS_REVIEW (not FAILED) for it. The design records the "no text available" outcome without failing the Document, so a NEEDS_REVIEW `empty_text` Document can have `index_status=failed` and no `failed_stage`.
6. **Job budget vs page limit.** The 10-minute budget (Req 14.5, 21.4) can be exceeded by a 100-page PDF at normal OCR speed. A Retry gets a fresh budget and resumes at the stage, but a long document may need several Retries; whether the budget should scale with page count is an open requirement question (OI-36).

**Open - decided during spikes:**

| ID | Open question | Spike output |
|---|---|---|
| D-18 | Exact Ollama model tag, quantization, license, RAM and speed (OI-43, OI-18) | `docs/spikes/model-tag.md`, `docs/licenses.md` row |
| D-19 | Embedding model, dimension, input token limit versus 1,000-character chunks (OI-19, OI-45) | `docs/spikes/embedding.md` |
| D-26 | Qdrant server (Docker) or local mode | `docs/spikes/qdrant-mode.md` |
| D-26b | Docker Desktop eligibility on the user's machine | Recorded by the user in `docs/decisions.md` |

Other open items that remain in requirements.md and need spike evidence, not design decisions: OI-17 (PaddleOCR on Windows and the installed Python), OI-46 (OCR hard timeout by subprocess), OI-44 (Cloudflare Access and payment), OI-47 (Git init and the space in the workspace path).

---

## Error Handling

## 21. Error Handling

See §14.4 for the full taxonomy and §12.2 for the envelope. Cross-cutting rules:

- Every exception reaching FastAPI's boundary becomes the `{error:{code,message,fields?}}` envelope; no stack traces or file paths reach the client.
- Upstream failures (Ollama, Qdrant) use 502 or 503 codes so the Frontend can show "service temporarily unavailable" instead of a generic failure.
- Invalid status changes are rejected by `StatusTransitionService` (HTTP 409 `CONFLICT`), logged with document id, current status, and rejected target, and leave data unchanged. Review, retry, and extract-override requests in the wrong status return 409 with a message that names the current status.
- **Two kinds of "not completed" outcome (Req 5.9, 14.9).** A *technical failure* ends in FAILED with `failed_stage` and `last_error` and is recovered by `POST /retry`. A *review reason* ends in NEEDS_REVIEW with `review_reason`, no `failed_stage`, no `last_error`, and a job that finished `succeeded`; the user resolves it in the Review_Center (§6.2.1, §7.4). The Frontend displays the first as an error with a Retry control and the second as information (Req 12.10, 12.11).
- Destructive or partially completable operations (delete, re-index, review submission) leave previous data unchanged on failure (§7.4, §8.4, §9.4).
- **Background failures are stored, not thrown at a closed request.** A stage that fails after its retries sets the Document to FAILED with `failed_stage` and `last_error`, records the error on the job and in `audit_log` (with the `failed_stage`), and the Frontend sees it by polling. The uploaded file and the data of completed stages are kept, the Document stays eligible for Retry, and other requests keep working (Req 21.4). The complete scenario list with the resulting status and the user's recovery path is §23. Results that are not errors (a failed OCR page, low-confidence or unclassified classification, empty text, an invalid extraction, a failing rule) are recorded and routed to NEEDS_REVIEW with a `review_reason`, or continue the run.
- Startup problems (missing or invalid configuration, `REMOTE_MODE` without a token, FTS5 unavailable) stop the process with a message naming the cause; an interrupted previous run is repaired by the startup sweep (§3.5).
- A stage never falls back to a remote or paid service (Req 18.4).

---

## Testing Strategy

## 22. Testing Strategy (Summary)

See §15 for detail. Tests are mandatory in every increment. pytest unit, integration, API, and validation tests use fakes for OCR, LLM, and Qdrant; Hypothesis property tests (at least 100 examples, `deadline=None`, database built inside the test body, tag `Feature: documind-ai, Property N`) implement the 58 properties of §16 (Correctness Properties); one fake-based test per recovery scenario (§23) covers Req 23.14; the Docker smoke test (§17.10) runs only by script or the `live` marker; databases in tests are built by Alembic migrations (FTS5 and triggers included) over a `StaticPool` in-memory engine; live tests carry the `live` marker, run only on request, and fail rather than skip; a guard test forbids skip and xfail. Vitest, React Testing Library, and jsdom cover the frontend and `services/api.ts`. A background-load test with slow fake stages checks health and list latency, and real-hardware timing is measured manually and written to `docs/spikes`. `docs/traceability.md` maps every acceptance criterion to a test and is checked by a test. The full suite must exit 0 with zero failed and zero skipped tests before a feature increment is complete (Req 20.2).

---

## 23. Recovery Scenarios

Each row names the situation, the resulting Document status and fields, the transition used (checked against the Transition_Table of §7.3), and how the user recovers. A "review reason" row ends in NEEDS_REVIEW and is not an error; a "technical failure" row ends in FAILED.

| # | Scenario | Resulting status and fields | Transition(s) used | User recovery |
|---|---|---|---|---|
| 1a | **Startup sweep:** the backend stopped while a job was `running` (or `queued` for a Document already PROCESSING), or a Document is PROCESSING with no job | FAILED; `failed_stage` = the job's `current_stage` (or `start_stage`, or the last stage in `stage_progress`); `last_error` "Interrupted by backend restart"; job `failed`; audit entry per transition; earlier stage data kept | PROCESSING to FAILED | `POST /retry`: resumes at `failed_stage` without repeating earlier stages (Req 23.3, 23.10) |
| 1b | **Startup sweep:** a `queued` job whose Document is PENDING (new upload not yet started) | No change: Document stays PENDING, job re-queued | none | None needed; processing starts when a worker is free (OI-54 b) |
| 2 | **Classification technical failure** (Ollama unreachable, error, 60 s timeout, or unparsable response, after 3 retries) | FAILED; `failed_stage=classification`; `last_error` set; `review_reason` NULL; job `failed`; OCR results, chunks, and vectors kept | PROCESSING to FAILED | `POST /retry` reuses OCR and index data and re-runs classification onward; if classification then finds low confidence, an out-of-set type, or empty text, the result is NEEDS_REVIEW, not FAILED (Req 23.11) |
| 3a | **Extraction technical failure** (Ollama unreachable or 120 s timeout on every attempt) | FAILED; `failed_stage=extraction`; `last_error` set; an `extraction_records` row with `extraction_status=failed` and error details; classification result kept | PROCESSING to FAILED | `POST /retry` re-runs extraction, validation, and the decision (a new extraction row; earlier rows are history) |
| 3b | **Extraction output invalid** (not a JSON object, or fails the Strict_Schema): a review reason | NEEDS_REVIEW; `review_reason=extraction_invalid`; `escalated=true`; `failed_stage` and `last_error` NULL; lenient or raw output kept; job `succeeded` | PROCESSING to NEEDS_REVIEW | Reviewer corrects the fields and submits `POST /review` (NEEDS_REVIEW to APPROVED), or requests `POST /extract` again, which moves NEEDS_REVIEW to PROCESSING |
| 4a | **OCR: all pages failed** (render, preprocessing, or OCR on every page) | FAILED; `failed_stage` is `preprocessing` when no page could be rendered or preprocessed, otherwise `ocr`; `last_error` "no page could be processed" with per-page reasons on the `ocr_results` rows; the original file is kept | PROCESSING to FAILED | `POST /retry` (preprocessing: everything again; ocr: reuses stored page images), or `POST /ocr` after fixing the cause |
| 4b | **OCR: some pages failed** (at least one page succeeded) | Run continues; the failed pages show their error on DocumentDetails; the final status comes from the decision step (COMPLETED or NEEDS_REVIEW) | PROCESSING to COMPLETED or NEEDS_REVIEW | `POST /ocr` re-runs OCR for the whole document if the missing pages matter (Req 23.6 reset) |
| 5 | **Indexing failure** (embedding error, or Vector_Store unavailable or rejecting, after 3 retries) | FAILED; `failed_stage=indexing`; `last_error` set; `index_status=failed`; `document_chunks` and FTS rows kept; keyword search still works; semantic and hybrid search exclude its vectors | PROCESSING to FAILED | Start or fix Qdrant or the embedder, then `POST /retry`: reuses the stored chunks, re-embeds, replaces the vectors, sets `index_status=indexed`, then runs the remaining stages (Req 9.11, 23.12) |
| 6 | **Queue full** (`MAX_QUEUED_JOBS` jobs are `queued`) when a file is uploaded | HTTP 429 `QUEUE_FULL`; no file stored, no Document, no job, no status change | none | Wait for the queue to drain and upload again (Req 23.7) |
| 7a | **Stuck job** (a running job passes its 10-minute `deadline_at` or has no heartbeat for `STUCK_JOB_S`) | FAILED; `failed_stage` = the running stage; `last_error` "exceeded the 10-minute budget" or "no progress"; job `failed`; the worker's late writes are discarded (fencing) | PROCESSING to FAILED | `POST /retry` (fresh budget, resumes at that stage). If the worker thread never returns and blocks the pool, restart the backend; the startup sweep (1a) repairs any remaining PROCESSING Document |
| 7b | **Stage exceeds its own timeout** (a single call hits its stage timeout on every attempt) | Handled by the retry rule: after the allowed retries, FAILED with that stage as `failed_stage` (as rows 2, 3a, 4a, or 5) | PROCESSING to FAILED | `POST /retry` |
| 8 | **Delete while PROCESSING** (job queued with its Document already PROCESSING, or running) | HTTP 409 `CONFLICT`; nothing modified, no file, row, chunk, or vector removed; status unchanged | none | Wait until the Document leaves PROCESSING (polling), or until a stuck job is failed by 7a, then delete (allowed from every other status) (Req 23.5) |
| 9 | **Wrong-status request:** `POST /review` on a Document that is not NEEDS_REVIEW, `POST /retry` on a Document that is not FAILED (including NEEDS_REVIEW), or an extract request with a `document_type` override outside NEEDS_REVIEW | HTTP 409 `CONFLICT` whose message names the current status; no job, no record, no change | none | Use the control that matches the status: Retry for FAILED, review or extract-with-type for NEEDS_REVIEW |

**Verification of the transitions used.** Every transition in the table is a member of the Transition_Table of §7.3 (PENDING to PROCESSING; PROCESSING to COMPLETED, FAILED, NEEDS_REVIEW; NEEDS_REVIEW to APPROVED, PROCESSING, FAILED; FAILED to PROCESSING; COMPLETED to PROCESSING, NEEDS_REVIEW; APPROVED to PROCESSING):

| Transition used in §23 | Rows | In the table? |
|---|---|---|
| PROCESSING to FAILED | 1a, 2, 3a, 4a, 5, 7a, 7b | Yes (PROCESSING permits FAILED) |
| PROCESSING to NEEDS_REVIEW | 3b, and the review-reason endings of rows 2 (after Retry), 4b | Yes |
| PROCESSING to COMPLETED | 4b | Yes |
| FAILED to PROCESSING (the recovery step of `POST /retry`) | 1a, 2, 3a, 4a, 5, 7a, 7b | Yes (FAILED permits PROCESSING) |
| NEEDS_REVIEW to APPROVED | 3b | Yes |
| NEEDS_REVIEW to PROCESSING (re-extract) | 3b | Yes |
| none (request rejected or no change) | 1b, 6, 8, 9 | Not applicable |

No row relies on PENDING to FAILED (which the table does not permit): the earlier design's two-step sweep of PENDING Documents is replaced by re-queueing the job (row 1b). No row uses NEEDS_REVIEW to FAILED or any transition to PENDING. A test builds a table-driven fixture from these rows, runs each scenario with fakes, and asserts that every observed `audit_log` transition is in `TRANSITIONS` (Req 23.14, Property 41, Property 44).

---

## 24. Technical Spikes

Four technical spikes (Req 20.16) gate specific implementation decisions. Each result goes to the file named below, under `docs/spikes`, **before** the dependent decision is finalized. While a result is not recorded, the dependent behavior is **Open** and is marked "Open until spike recorded" in §19 and §20: the design states what it provisionally assumes, but the implementation does not treat the assumption as verified.

| Spike | Provisional assumption in this design | Result that unblocks | Recorded in | Dependent design decisions (marked "Open until spike recorded") |
|---|---|---|---|---|
| **OI-48** pypdfium2 licensing | None about permissiveness. pypdfium2 is used only as the approved replacement of PyMuPDF (OI-29). Development use only; nothing is published or released with it | The verified license identifiers and URLs of pypdfium2 and its bundled PDFium binaries, their compatibility with the MIT `LICENSE` (D-MIT) and with a public GitHub repository, recorded also as a row in `docs/licenses.md` (Req 16.8, 17.3) | `docs/spikes/pypdfium2-license.md` | D-PDFIUM-LICENSE (§4.2); D-MIT stays conditional. If incompatible, D-PDFIUM is reopened and another renderer is evaluated before Phase 2 is approved |
| **OI-49** PaddleOCR connectivity check | `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` is expected to disable the check; this is unverified for the pinned PaddleOCR version | The exact environment variable or constructor parameter for the pinned version, the version number, and a test that shows zero outbound connections during OCR initialization and use with models already downloaded (Req 18.8) | `docs/spikes/paddleocr-connectivity.md` | D-PADDLE-OFFLINE (§17.9). Until recorded, `apply_offline_env` sets the provisional variable and the Property 34 network test is the only safeguard |
| **OI-50** pypdfium2 password-protected PDF | An encrypted PDF is expected to raise an error that can be told apart from corruption, but the exception type, the message or code, and whether the page count is readable are not assumed | The exception type, message, and error code observed for an encrypted fixture and for a corrupt fixture with the pinned version, and the rule that separates them; the real encrypted fixture PDF is stored in `backend/tests/fixtures` | `docs/spikes/pypdfium2-encrypted-pdf.md` | D-PDF-ENCRYPTED (§4.2 `classify_pdfium_error`). Until recorded, an undetectable encrypted PDF is rejected as corrupt, never accepted |
| **OI-51** display-copy evaluation | Default: produce a separate display image (`<page>_display.png`) with contrast and deskew only | A decision with evidence (sample pages compared: readability of the OCR-input image against the display image, size and time cost): "keep a separate display copy" or "serve the OCR-input image as the display image" | `docs/spikes/display-copy.md` | D-DISPLAY (§4.3.1). If the decision is "not needed", Req 3 is amended and `PageImageStore.resolve("display")` falls back to the OCR image; the endpoint contract does not change |

Other spikes already in this design (model tag, embedding model, Qdrant mode, OCR timeout, performance, Docker smoke OI-52) keep their own files under `docs/spikes` (§13, §17.10, §20). Spikes that belong to a phase are completed and recorded before that phase's checkpoint (§25); the OI-48, OI-49, OI-50, and OI-51 spikes belong to Phase 2 (Req 1.10, 3, 16.8, and 18.8 are all exercised there).

---

## 25. Delivery Approach and Phase Gating

Delivery follows the phases of requirements.md (Phases table). **Phases are gated by approved checkpoints (Req 20.14, 20.15):** a later phase does not begin until the earlier phase is completed, tested, verified, and approved by the user, and a task of a later phase is not started while a required earlier checkpoint is unapproved. This is a delivery rule and changes no architecture.

| Gate step | What happens |
|---|---|
| Checkpoint contents | A passing full test run (zero failed, zero skipped, Req 20.2), the updated `docs/traceability.md` (Req 20.13), and the recorded spike results of the phase (§24) |
| Approval | The user approves, or lists changes; the outcome is recorded in `docs/decisions.md` before the next phase starts |
| Increments | Inside a phase, each feature is one increment with its tests and one commit (Req 20.5) |

Design sections by phase, so each checkpoint reviews a coherent slice: Phase 1 (§2, §3.1-3.4, §8.7, §13, §14.4, §14.5, health §5.6); Phase 2 (upload §14.3, preprocessing and both page images §4, jobs, startup sweep, watchdog, Retry framework §3.5-3.5.1 for the `preprocessing` and `ocr` stages, queue-full rule, settings §3.3, spikes OI-48 to OI-51, OCR page endpoint); Phase 3 (§5, §6, classification and extraction `failed_stage` rows of §3.5.1 are added to the Retry plan with their stages); Phase 4 (§7.1-7.2, §7.4-7.5, validate input rule, extract override §6.2.1 with the Review_Center selection); Phase 5 (§9, §10, indexing Retry §9.6, search status rules §9.5); Phase 6 (§11); Phase 7 (§7.3 `decide_escalation` as the orchestrating decision function with LangGraph optional, audit logs); Phase 8 (§17 including the smoke test §17.10, evaluation §15.6, documentation). Because `decide_escalation` and `StatusTransitionService` are needed from Phase 3 on, they are implemented in the first phase that needs them and are only *extended* (not introduced) in Phase 7.

---

*End of design document. This design is approved with the open items listed in §20. Task breakdown references to property numbers (Properties 1-58), `StatusTransitionService`, and the stage-module layout of §13 are updated in `tasks.md` separately.*
