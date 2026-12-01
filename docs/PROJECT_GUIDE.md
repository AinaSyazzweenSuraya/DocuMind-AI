# DocuMind AI: Project guide (developer handover)

Read [../README.md](../README.md) first for setup and commands. This guide maps the code, explains the flow, and shows how to extend and test it. Commands run in PowerShell from `backend/` unless noted, with `.\.venv\Scripts\python.exe`.

The guide is written in two passes. All 13 sections are complete.

Reference documents this guide links instead of copying: [architecture.md](architecture.md), [api.md](api.md), [database.md](database.md), [decisions.md](decisions.md), [spikes/README.md](spikes/README.md) and [../deployment/README.md](../deployment/README.md).

Contents:

1. Project overview
2. Complete folder structure
3. Backend code walkthrough
4. AI components explained
5. Frontend walkthrough
6. Database explanation
7. Install and run on Windows
8. Using the application
9. API reference
10. Troubleshooting
11. Interview preparation
12. Learning priority
13. Appendix

How to read the process tables: each key process has a table with the columns **What happens**, **File / function**, **Input**, **Processing**, **Output** and **Next step**. Read a table top to bottom to follow the process.

## 1. Project overview

### What DocuMind AI is

DocuMind AI is a local web application that reads business documents (PDF, JPEG, PNG), turns the pictures into text, works out what kind of document each one is, pulls out the important fields, checks those fields, and lets you search and ask questions about the whole collection. Everything runs on your own machine. No document leaves it.

### Problems it solves

| Problem | How the application handles it |
|---|---|
| Scanned documents are pictures, so you cannot search them | OCR (optical character recognition: software that reads text from an image) converts every page to text |
| Invoices, receipts and contracts hold fields (vendor, total, dates) that people retype by hand | A local language model (an LLM, a program that reads and writes text) extracts the fields into JSON, a structured text format |
| Model output can be wrong | Rule-based validation checks required fields, dates, amounts, totals and duplicates. Uncertain results go to a human review queue |
| Finding one fact among many files is slow | Hybrid search combines keyword matching and meaning-based (semantic) matching |
| Answers must be trustworthy | The chat answers only from retrieved text and cites document and page, or says the documents do not contain the answer |

### Features

- Upload with size, type, page-count and duplicate checks.
- Background pipeline: preprocessing, OCR, indexing, classification, extraction, validation.
- Review Center for documents the pipeline is unsure about: correct fields, approve, or override the document type.
- Retry from the stage that failed. Re-run OCR or extraction on demand.
- Keyword, semantic and hybrid search with page-level results.
- Chat with citations and stored conversation history.
- Dashboard with service health and document counts.
- Optional bearer-token authentication, JSON logs with content redaction, offline mode.

### Technology stack

The reasons come from [decisions.md](decisions.md) (the approved decisions table and the dependency justifications).

| Layer | Technology | Why it is used |
|---|---|---|
| API | FastAPI (Python) | Typed routes, dependency injection and automatic request validation. Upload needs `python-multipart` |
| Settings | pydantic-settings | Typed settings checked at startup (D-SETTINGS) |
| Database | SQLite through SQLAlchemy, schema by Alembic | One local file, no server. Alembic builds every table, including the FTS5 keyword index (D-20, D-DB) |
| PDF rendering | pypdfium2 | Renders pages, counts pages, detects encrypted or corrupt PDFs. Chosen over PyMuPDF to avoid an AGPL licence (D-PDFIUM) |
| Image preprocessing | OpenCV | Grayscale, contrast, denoise, deskew and threshold before OCR (D-35) |
| OCR | PaddleOCR in a separate worker process | Accurate local OCR. The worker keeps its model loaded and can be killed on a timeout (D-PADDLE, D-OCR-WORKER) |
| LLM | Ollama, model set by `OLLAMA_MODEL` (recommended `qwen3:4b-instruct`) | Local model server called directly over HTTP, with no LangChain (D-28) |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` | Small local model with a 256-token limit, which is why chunks are 500 characters (D-CHUNK-500) |
| Vector store | Qdrant, embedded local mode by default | No separate server for the core app (D-26) |
| Keyword search | SQLite FTS5 with BM25 ranking | Built in, no extra service (D-20) |
| Tests | pytest, Hypothesis, Vitest, Testing Library | Unit, property and component tests (D-TESTS) |
| Frontend | React, TypeScript, Vite, Tailwind CSS, react-router-dom | Single-page app with routes |
| HTTP client | Axios, used only in `frontend/src/services/api.ts` | One module owns every HTTP call (D-AXIOS) |
| Prompts | jinja2 templates | Versioned prompt files for classification, extraction and chat |

### Architecture diagram

```mermaid
flowchart TB
    subgraph Browser["Browser (React app, http://localhost:5173)"]
        UI["Pages and components"]
        API["services/api.ts (Axios)"]
        UI --> API
    end
    subgraph Backend["FastAPI backend (http://127.0.0.1:8000)"]
        MW["CORS middleware, then bearer auth"]
        R["routes_*.py routers"]
        S["services/ (upload, search, rag, review, retry...)"]
        JR["JobRunner (thread pool) and JobWatchdog"]
        ST["Stages: preprocessing, ocr, indexing, classification, extraction, validation"]
        REPO["repositories/ (SQL)"]
        MW --> R --> S --> REPO
        S --> JR --> ST
    end
    subgraph Local["Local services and storage"]
        DB[("SQLite file + FTS5")]
        FILES[("DATA_DIR: uploads, processed, extracted")]
        QD[("Qdrant (embedded or server)")]
        OL["Ollama (LLM)"]
        OCRW["PaddleOCR worker process"]
        EMB["sentence-transformers embedder"]
    end
    API -->|"HTTP + JSON"| MW
    REPO --> DB
    ST --> FILES
    ST --> OCRW
    ST --> OL
    ST --> EMB
    ST --> QD
    S -->|"search, chat"| QD
    S --> OL
```

For a larger set of diagrams (status flow, review flow, search flow, RAG flow) see [architecture.md](architecture.md).

## 2. Complete folder structure

The tree below was generated by a throwaway script that skips `.venv*`, `node_modules`, `dist`, `data`, caches, `.git` and `__pycache__`, and summarises the large test folders. Comments after `#` were added by hand.

```text
DocuMind AI/
  README.md, LICENSE, .gitignore, .gitattributes
  backend/
    app/
      main.py                  # create_app(): app factory, lifespan, CORS, routers
      config.py                # Settings (pydantic-settings), validation, load_settings_or_exit
      dependencies.py          # get_settings, get_db, Stages bundle, get_* providers
      api/                     # HTTP routes
        registry.py            # discovers routes_*.py and applies bearer auth
        routes_documents.py    # upload, list, detail, delete, ocr, retry, extract, validate, review, page image, chunks, jobs
        routes_jobs.py         # GET /api/jobs/{job_id}
        routes_review.py       # GET /api/review-queue
        routes_search.py       # POST /api/search
        routes_chat.py         # POST /api/chat, GET /api/chat/history
        routes_dashboard.py    # GET /api/dashboard/stats
        routes_health.py       # GET /api/health (the only public route)
      bootstrap/               # startup wiring: modules with register(app, settings)
        __init__.py            # register_all
        jobs.py, health.py, startup_sweep.py, warmup.py, watchdog.py   # have register()
        embedder.py, ocr.py, ollama.py, vectors.py                     # lazy singleton builders (no register)
      core/                    # errors.py, logging.py, offline.py, security.py
      db/
        session.py             # engine, SQLite pragmas, session_scope, UTCDateTime
        migrations/            # Alembic: env.py, script.py.mako
          versions/            # 0001_baseline ... 0009_chat
      models/                  # SQLAlchemy tables: document, processing_job, ocr_result, extraction_record,
                               #   validation_result, review_record, document_chunk, chat, audit_log
      repositories/            # *_repo.py: all SQL access
      schemas/                 # pydantic: documents, invoice, receipt, contract, extraction, review
      services/                # business logic
        pipeline.py, agent_runner.py, stage_executor.py, job_runner.py, job_watchdog.py, job_service.py
        status_service.py      # the only writer of documents.status
        upload_service.py, resource_gate.py, document_service.py, retry_service.py, reset_service.py
        extraction_service.py, validation_service.py, review_service.py
        indexing_service.py, chunking.py, search_service.py, rag_service.py, health_service.py
        deletion_registry.py, ocr_timeout.py, ocr_worker.py
        stages/                # base.py plus one module per stage body
        ai/                    # providers behind Protocols: ocr, ocr_stage, paddle_ocr, ollama_client,
                               #   classify, extract, validate, embed, retrieve, rag, agent
          prompts/             # *.jinja2 templates and registry.py (PromptRegistry)
        preprocessing/         # render.py (pypdfium2), steps.py (OpenCV), processor.py, page_store.py
    scripts/                   # download_models, evaluate, measure_latency, metrics, check_traceability, seed_traceability
    tests/
      unit/                    # 61 files: pure functions, settings, docs and layout guards
      integration/             # 52 files: real SQLite, repositories, stages, runner, recovery, migrations
      api/                     # 25 files: FastAPI TestClient with fakes
      property/                # 59 files: Hypothesis property tests
      live/                    # 4 files: real PaddleOCR, Ollama, Docker (run with -m live)
      validation/              # package marker only
      fixtures/                # db.py, fakes.py, strategies.py, sample PDFs
      conftest.py
    alembic.ini, pytest.ini, requirements.txt, .env.example, .dockerignore
  frontend/
    index.html, package.json, tsconfig.json, vite.config.ts, .env.example
    src/
      main.tsx, App.tsx, config.ts, index.css, setupTests.ts
      pages/                   # Dashboard, Documents, DocumentDetails, ReviewCenter, Chat (+ *.test.tsx)
      components/
        layout/                # AppLayout, NavBar, TokenDialog
        documents/             # UploadDropzone, DocumentTable, SearchPanel, StatusBadge, EscalatedBadge
        review/                # ExtractionFieldForm, DocumentTypeSelector, ValidationIssueList
        chat/                  # CitationList
        ErrorBanner.tsx, JobStatusPanel.tsx, LoadingSpinner.tsx, OcrPageViewer.tsx
      hooks/                   # useAsync, usePolling, useChat
      services/                # api.ts, types.ts
      state/                   # empty (.gitkeep only)
      *.test.ts                # source-scan and config tests (apiModuleRule, noSkip, stack, buildConfig, config)
  deployment/                  # docker-compose.yml, Dockerfile.backend, scripts/smoke.ps1, README.md
  docs/                        # this guide, architecture, api, database, decisions, licenses, traceability,
                               #   evaluation, spikes/ (spike notes, scripts and measurements)
  qdrant/storage/              # placeholder for a Qdrant server volume
```

`data/` (uploads, rendered pages, the SQLite file, the embedded Qdrant folder) is created at run time and is not committed. `tests/unit/test_layout.py` enforces the layout: files outside its allow-list fail the suite.

### Folder responsibilities

| Folder | Responsibility |
|---|---|
| `backend/app/api` | Translate HTTP into service calls and service results into JSON. No business rules |
| `backend/app/bootstrap` | Create long-lived objects (job runner, health service, watchdog) when the app starts |
| `backend/app/core` | Cross-cutting code: error types, logging, offline flags, auth and upload security helpers |
| `backend/app/db` | Engine and session creation, Alembic migrations |
| `backend/app/models` | Table definitions |
| `backend/app/repositories` | The only place that writes SQL queries |
| `backend/app/schemas` | Request, response and extraction data shapes |
| `backend/app/services` | Business logic, the job pipeline and the status rules |
| `backend/app/services/stages` | One body per pipeline stage |
| `backend/app/services/ai` | AI providers hidden behind Protocols (interfaces) so tests can swap in fakes |
| `backend/app/services/preprocessing` | PDF rendering and image cleanup |
| `backend/scripts` | Command-line tools (model download, evaluation, traceability checks) |
| `backend/tests` | All backend tests |
| `frontend/src/pages` | One component per route |
| `frontend/src/components` | Reusable UI pieces |
| `frontend/src/hooks` | Reusable data-loading logic |
| `frontend/src/services` | API calls and TypeScript types |
| `deployment` | Docker Compose, backend Dockerfile, smoke script |
| `docs` | Documentation |

### Important files by category

| Category | File | What it is |
|---|---|---|
| Configuration | `backend/app/config.py` | `Settings` class and validation |
| Configuration | `backend/.env.example`, `frontend/.env.example` | Variable templates |
| Configuration | `backend/alembic.ini`, `backend/pytest.ini`, `frontend/vite.config.ts`, `frontend/tsconfig.json` | Tool settings |
| Entry point | `backend/app/main.py` | `create_app` and the lazy `app` for `uvicorn app.main:app` |
| Entry point | `frontend/src/main.tsx`, `frontend/src/App.tsx` | React mount and routes |
| Routes | `backend/app/api/routes_documents.py` | Document endpoints |
| Routes | `backend/app/api/routes_search.py`, `routes_chat.py`, `routes_review.py`, `routes_jobs.py`, `routes_dashboard.py`, `routes_health.py` | Other endpoints |
| Routes | `backend/app/api/registry.py` | Router discovery and auth |
| Services | `backend/app/services/upload_service.py`, `resource_gate.py` | Upload checks |
| Services | `backend/app/services/job_runner.py`, `stage_executor.py`, `job_watchdog.py`, `pipeline.py`, `agent_runner.py` | Job execution |
| Services | `backend/app/services/status_service.py` | Status transitions |
| Services | `backend/app/services/review_service.py`, `validation_service.py`, `extraction_service.py`, `retry_service.py` | Review, validation, extraction, retry |
| Services | `backend/app/services/search_service.py`, `rag_service.py`, `indexing_service.py` | Search, chat, indexing |
| Repositories | `backend/app/repositories/documents_repo.py`, `jobs_repo.py`, `ocr_results_repo.py`, `extraction_records_repo.py`, `validation_results_repo.py`, `review_records_repo.py`, `document_chunks_repo.py`, `chat_repo.py`, `audit_log_repo.py`, `duplicate_lookup_repo.py` | SQL access |
| Models | `backend/app/models/*.py` | Tables |
| Schemas | `backend/app/schemas/invoice.py`, `receipt.py`, `contract.py`, `extraction.py`, `review.py`, `documents.py` | Data shapes |
| AI | `backend/app/services/ai/paddle_ocr.py`, `ollama_client.py`, `classify.py`, `extract.py`, `validate.py`, `embed.py`, `retrieve.py`, `rag.py`, `agent.py` | AI components |
| AI | `backend/app/services/ai/prompts/registry.py` and `*.jinja2` | Prompts |
| Migrations | `backend/app/db/migrations/versions/0001_baseline.py` to `0009_chat.py` | Schema history |
| Frontend pages | `frontend/src/pages/Dashboard.tsx`, `Documents.tsx`, `DocumentDetails.tsx`, `ReviewCenter.tsx`, `Chat.tsx` | Screens |
| Frontend components | `frontend/src/components/**` | UI pieces |
| Frontend hooks | `frontend/src/hooks/useAsync.ts`, `usePolling.ts`, `useChat.ts` | Data hooks |
| Frontend services | `frontend/src/services/api.ts`, `types.ts` | HTTP and types |
| Deployment | `deployment/docker-compose.yml`, `Dockerfile.backend`, `scripts/smoke.ps1`, `README.md` | Optional container setup |
| Scripts | `backend/scripts/download_models.py`, `evaluate.py`, `measure_latency.py`, `check_traceability.py` | Tools |
| Tests | `backend/tests/**`, `frontend/src/**/*.test.ts(x)` | Test suites |

## 3. Backend code walkthrough

### 3.1 Application start: `main.py`

`create_app(settings=None, stages=None)` in `backend/app/main.py` builds the FastAPI app.

1. With no `settings` argument it calls `load_settings_or_exit()`, which prints the problems and exits with code 1 if the environment is invalid.
2. It defines a `lifespan` function (code that runs at start and at stop). On start, in this order:
   - `apply_offline_env(settings)` from `app/core/offline.py`. When `OFFLINE_MODE` is true it uses `os.environ.setdefault` to set `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY`, `QDRANT__TELEMETRY_DISABLED` and the PaddleOCR model-source check flag. It runs before any torch or paddle import and never overrides a value you already set.
   - `configure_logging(settings.LOG_LEVEL)`.
   - `create_db_engine` and `make_session_factory`, stored as `app.state.engine` and `app.state.session_factory`.
   - `bootstrap.register_all(app, settings)`.
3. On stop it calls `watchdog.shutdown(app)`, `shutdown_ocr_engine()`, `close_vector_store()` and `engine.dispose()`. The lifespan does not call `JobRunner.shutdown`.
4. It stores `settings` and the optional `stages` bundle on `app.state`, registers exception handlers, adds `CORSMiddleware` and calls `register_routers(app)`.
5. A module-level `__getattr__` builds `app` lazily, so `uvicorn app.main:app` works and importing `main.py` needs no environment.

CORS (cross-origin resource sharing, the browser rule that decides whether a page from one address may call another) is configured with `allow_origins=settings.cors_origins` (never `*`), `allow_credentials=False`, methods `GET`, `POST`, `DELETE`, and headers `Authorization` and `Content-Type`.

### 3.2 The bootstrap package

`app/bootstrap/__init__.py: register_all` imports every module in the package in name order and calls `register(app, settings)` on those that define it. Adding a module needs no change to `main.py`.

| Module | Has `register` | What it does |
|---|---|---|
| `health.py` | yes | Builds the Ollama client if missing and creates `app.state.health_service` with database, Ollama and vector-store probes |
| `jobs.py` | yes | Builds `StageDeps` (lazy factories for OCR, vector store, classifier, extractor, validator, indexer) and `app.state.jobs = JobRunner(..., executor=make_executor(settings, deps))` |
| `startup_sweep.py` | yes | Calls `app.state.jobs.startup_sweep()`; skips with a warning if the schema is not migrated |
| `warmup.py` | yes | Starts a daemon thread that loads the Ollama model; optionally warms the embedder and Qdrant when `VECTOR_WARMUP=true` |
| `watchdog.py` | yes | Starts `JobWatchdog`; its `shutdown(app)` stops it |
| `embedder.py`, `ocr.py`, `ollama.py`, `vectors.py` | no | Thread-safe lazy singleton builders (`get_embedder`, `get_ocr_engine`, `get_ollama_client`, `get_vector_store`). They exist so that heavy models load on first use and embedded Qdrant has one client per process |

Because `jobs` sorts before `startup_sweep` and `watchdog`, the job runner exists when the sweep and watchdog run.

### 3.3 Settings and validation: `backend/app/config.py`

`Settings` (pydantic-settings, reads `.env` from the working directory) holds every setting. Required with no default: `DATABASE_URL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `EMBEDDING_MODEL`, `CORS_ALLOWED_ORIGINS`.

| Validation | Rule |
|---|---|
| `_required_not_empty` | The five required values must not be empty |
| `_empty_is_unset` | Empty `QDRANT_URL` or `QDRANT_LOCAL_PATH` becomes unset |
| `_empty_token_is_none` | Empty `API_AUTH_TOKEN` becomes unset |
| `_remote_mode_strict` | `REMOTE_MODE` must be the text `true` or `false` |
| `_origins_ok` | `CORS_ALLOWED_ORIGINS` must list explicit origins and not contain `*` |
| `_cross_checks` | `REMOTE_MODE=true` requires `API_AUTH_TOKEN`; exactly one of `QDRANT_URL` and `QDRANT_LOCAL_PATH` must be set |

Numeric settings use `PositiveInt`, `PositiveFloat` and `UnitFloat` (0 to 1). `format_settings_error` prints one line per problem with the variable name and value, and hides the token value. Key defaults: `MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`, `MAX_QUEUED_JOBS=20`, `MAX_CONCURRENT_JOBS=1`, `CHUNK_MAX_CHARS=500`, `CONFIDENCE_THRESHOLD=0.80`, `JOB_BUDGET_S=1800`, `STAGE_MAX_RETRIES=3`, `STUCK_JOB_S=720`, `OFFLINE_MODE=true`. The full list is in `config.py` and `.env.example`.

### 3.4 Routing and authentication

`app/api/registry.py: register_routers` imports every `app/api/routes_*.py` module that exposes `router`, in name order. Each router carries its own `/api` prefix. Every router except `routes_health` is included with `dependencies=[Depends(require_auth)]`.

`app/core/security.py: require_auth` reads `settings.API_AUTH_TOKEN`. If it is unset, nothing is enforced. If it is set, the request needs `Authorization: Bearer <token>`. The token is compared with `hmac.compare_digest`, a missing, malformed or wrong header gives the same `AuthRequiredError` (HTTP 401, with `WWW-Authenticate: Bearer`), and the client address is never used.

The same file holds upload helpers: `sanitize_filename`, `sniff_mime` (magic bytes for PDF, JPEG, PNG), `new_storage_name` (`<uuid4>.<ext>`) and `StreamingHasher` (SHA-256 plus byte count).

`app/dependencies.py` provides `get_settings`, `get_db` (one session per request, rolled back on error and closed at the end) and the `Stages` dataclass. A test passes `create_app(stages=Stages(ocr=fake, ...))`; the bundle entry wins over the bootstrap singleton.

### 3.5 Services and repositories

A route calls a service. A service calls repositories. Only repositories write SQL.

| Layer | Files | Role |
|---|---|---|
| Routes | `api/routes_*.py` | Parse the request, call one service, shape the response |
| Services | `services/*.py` | Rules and orchestration. Example: `upload_service.validate_upload`, `store_upload`; `review_service.submit_review`; `retry_service.start_retry`; `document_service.delete_document` |
| Repositories | `repositories/*_repo.py` | One module per table: `documents_repo`, `jobs_repo`, `ocr_results_repo`, `extraction_records_repo`, `validation_results_repo`, `review_records_repo`, `document_chunks_repo`, `chat_repo`, `audit_log_repo`. `duplicate_lookup_repo.SqlDuplicateLookup` serves the duplicate rule |

### 3.6 Models, migrations and schemas

Models are in `app/models/`; the schema is created only by Alembic migrations (never `create_all`). Table details are in section 6.

| Migration | What it adds |
|---|---|
| `0001_baseline` | Empty baseline |
| `0002_documents` | `documents` |
| `0003_jobs_audit` | `processing_jobs` (with the partial unique index `ux_jobs_active`) and `audit_log` |
| `0004_ocr_results` | `ocr_results` |
| `0005_extraction_validation` | `extraction_records` and `validation_results` |
| `0006_review_chunks` | `review_records` and `document_chunks` |
| `0007_job_start_stages` | Widens the `start_stage` CHECK so a retry can start at any stage |
| `0008_chunks_fts` | FTS5 table `chunks_fts` and three sync triggers |
| `0009_chat` | `chat_conversations`, `chat_messages`, `chat_citations` |

Pydantic schemas (`app/schemas/`) define data shapes. `documents.py` has the API response shapes (`DocumentRecord`, `DocumentDetail`, `JobRecord`, `ExtractionOut`, `ValidationOut`, `ReviewOut`, `JobAccepted`). `invoice.py`, `receipt.py` and `contract.py` each hold a **Lenient** model (stores raw model output, unknown keys kept, nothing coerced) and a **Strict** model (`InvoiceSchema`, `ReceiptSchema`, `ContractSchema`, real types). `extraction.py` has `schema_for(type)` and `lenient_for(type)`. `review.py` has `ReviewSubmission` and `Acknowledgement`.

### 3.7 Job execution

A **job** is a row in `processing_jobs` that tells a worker to run the pipeline for one document, starting at a named stage.

| Class or function | File | Role |
|---|---|---|
| `JobRunner` | `services/job_runner.py` | A `ThreadPoolExecutor` of `MAX_CONCURRENT_JOBS` workers. `enqueue(job_id)` submits only the id. `claim` re-reads the job, marks it `running`, sets `started_at`, `heartbeat_at` and `deadline_at = now + JOB_BUDGET_S`, and moves a `PENDING` document to `PROCESSING`. `_run` catches any exception so a worker never dies silently |
| `StageExecutor` | `services/stage_executor.py` | Runs one stage with retries, timeout, heartbeat, budget and fencing |
| `JobWatchdog` | `services/job_watchdog.py` | Background thread, every 30 s fails running jobs past `deadline_at` or silent for `STUCK_JOB_S` |
| Startup sweep | `JobRunner.startup_sweep` | At start, requeues queued jobs of `PENDING` documents and fails every other unfinished job and orphaned `PROCESSING` document ("Interrupted by backend restart") |
| `pipeline._run` | `services/pipeline.py` | Calls `run_agent(ctx, SimpleAgent(settings.CONFIDENCE_THRESHOLD))` |
| `run_agent` | `services/agent_runner.py` | Loop: ask the agent for the next stage, run it, then apply the end-of-run decision |
| `SimpleAgent` | `services/ai/agent.py` | Rule-based choice of the next stage (table in section 4.13) |
| Stage bodies | `services/stages/*.py` | Registered with `@register_stage(name)`; `load_stage_modules()` imports them all |

**StageExecutor details** (`run_stage_with_retry`):

- **Retries.** It calls the stage up to `1 + STAGE_MAX_RETRIES` times. Waits between attempts come from `BACKOFF_S = (1, 2, 4)` seconds. `PermanentStageError` is never retried.
- **Timeout.** Each attempt runs in a one-thread pool and is limited to `min(stage timeout, remaining budget)`. A timeout raises `StageTimeout`. The stage timeout is `INDEX_TIMEOUT_S` for indexing and `JOB_BUDGET_S` for every other stage (`pipeline.stage_timeout`). Extraction further caps its model call at `EXTRACT_TIMEOUT_S`; OCR uses `OCR_PAGE_TIMEOUT_S` per page.
- **Heartbeat.** `heartbeat` refreshes `heartbeat_at` and the stage's `pages_done` and `pages_total`. The preprocessing and OCR stages call it after every page. There is no heartbeat during a single LLM call, which is why `STUCK_JOB_S` (720 s) is more than twice `EXTRACT_TIMEOUT_S`.
- **Budget.** If `deadline_at` has passed before an attempt, or the backoff would pass it, the job fails with "Job budget of N s exceeded".
- **Fencing.** `fenced_write` runs a write and commits only while the job is still `running`. If the watchdog already failed the job, a late worker's write is discarded.
- **Terminal failure.** `fail_job` marks the job `failed` and moves the document `PROCESSING` to `FAILED` with `failed_stage` and `last_error`.

**`run_agent` loop** (`services/agent_runner.py`): compute the completed stages before `start_stage`; call `pipeline.reset_for_start` (which clears downstream data when the start stage is `preprocessing` or `ocr`); then repeat: `agent.next_stage(state)`; stop when it returns no stage; run the stage body through `run_stage_with_retry`; stop on a failed or fenced result; fail the job if the stage outcome has `ok=False`; leave the loop early if `escalates_early`. After the loop, `pipeline._decide` calls `decide_escalation` and moves the document to `COMPLETED` or `NEEDS_REVIEW`, and the job ends `succeeded` in both cases. `make_agent_executor` is an alternative executor factory; the bootstrap uses `pipeline.make_executor`.

### 3.8 Status transitions

`app/services/status_service.py` defines the `Status` enum and `TRANSITIONS`, and `StatusTransitionService.transition` is the **only** code that writes `documents.status`.

| From | Allowed next statuses |
|---|---|
| `PENDING` | `PROCESSING` |
| `PROCESSING` | `COMPLETED`, `FAILED`, `NEEDS_REVIEW` |
| `NEEDS_REVIEW` | `APPROVED`, `PROCESSING`, `FAILED` |
| `FAILED` | `PROCESSING` |
| `COMPLETED` | `PROCESSING`, `NEEDS_REVIEW` |
| `APPROVED` | `PROCESSING` |

`transition` reads the current status, rejects an edge that is not in the table (`InvalidTransitionError`, HTTP 409), requires `failed_stage` and `last_error` for `FAILED` and a valid `review_reason` for `NEEDS_REVIEW`, updates with a compare-and-set (`WHERE status = current`, so a lost race also gives 409), and writes one `audit_log` row in the caller's transaction. Side effects: moving to `PROCESSING` clears `failed_stage`, `last_error`, `review_reason` and `escalated`; `NEEDS_REVIEW` sets `escalated=1`.

### 3.9 Error taxonomy and envelope

`app/core/errors.py` defines `AppError` (fields `code`, `status`, `message`, optional `fields`) and subclasses. Every error response has the shape `{"error": {"code": "...", "message": "...", "fields": {...}}}` (`fields` only when present).

| Code | HTTP | Class |
|---|---|---|
| `VALIDATION_ERROR` | 422 | `ValidationAppError` (also request validation and 405) |
| `NOT_FOUND` | 404 | `NotFoundError` |
| `UNSUPPORTED_FILE_TYPE` | 400 | `UnsupportedFileTypeError` |
| `EMPTY_FILE` | 400 | `EmptyFileError` |
| `FILE_TOO_LARGE` | 413 | `FileTooLargeError` |
| `PDF_TOO_MANY_PAGES`, `PDF_ENCRYPTED`, `PDF_CORRUPT` | 422 | `PdfTooManyPagesError`, `PdfEncryptedError`, `PdfCorruptError` |
| `INSUFFICIENT_RESOURCES` | 503 | `InsufficientResourcesError` |
| `QUEUE_FULL` | 429 | `QueueFullError` |
| `CONFLICT` | 409 | `ConflictError` (and `InvalidTransitionError`) |
| `DOCUMENT_NOT_ELIGIBLE` | 422 | `DocumentNotEligibleError` |
| `UPSTREAM_UNAVAILABLE` | 502 | `UpstreamUnavailableError` |
| `LLM_UNAVAILABLE` | 502 | `LlmUnavailableError` |
| `SEARCH_UNAVAILABLE` | 503 | `SearchUnavailableError` |
| `AUTH_REQUIRED` | 401 | `AuthRequiredError` |
| `DELETE_PARTIAL_FAILURE` | 500 | `DeletePartialFailureError` |
| `INTERNAL_ERROR` | 500 | `InternalError`, and any unhandled exception |

`register_exception_handlers` installs handlers for `AppError`, `RequestValidationError`, Starlette `HTTPException` and plain `Exception`. An unhandled exception returns the fixed `INTERNAL_ERROR` message with no traceback; the stack goes to the log only. The endpoint-by-endpoint list is in [api.md](api.md).

### 3.10 JSON logging with redaction

`app/core/logging.py`: `configure_logging` installs one JSON handler on the `documind` logger (idempotent). `log_event(name, level, **fields)` writes one JSON object per line with `timestamp`, `level`, `logger`, `event` and `fields`. `redact` replaces the value of these keys with `<redacted>`, also inside nested dicts and lists: `extracted_text`, `extracted_json`, `raw_output`, `chunk_text`, `question`, `answer`, `prompt`, `content`, `corrected_json`. Document content never reaches the logs.

### 3.11 Trace: `POST /api/documents/upload`

| What happens | File / function | Input | Processing | Output | Next step |
|---|---|---|---|---|---|
| 1. Auth | `api/registry.py`, `core/security.require_auth` | `Authorization` header | Skipped when no token is configured; otherwise constant-time compare | Pass, or 401 `AUTH_REQUIRED` | Route handler |
| 2. Receive | `routes_documents.upload_document` | multipart field `file` | FastAPI builds `UploadFile`; `get_db` opens a session | Session, settings | Gates |
| 3. Gates | `resource_gate.check_upload_gates` (`check_resources`, `check_queue`) | `DATA_DIR`, settings, `job_service.queued_count` | Free disk at least `MIN_FREE_DISK_GB`; installed RAM at least `MIN_TOTAL_RAM_GB`; queued jobs below `MAX_QUEUED_JOBS` | Pass, or 503 `INSUFFICIENT_RESOURCES` or 429 `QUEUE_FULL` | Validate |
| 4. Validate | `upload_service.validate_upload` | file object, filename | Extension in `EXT_TO_MIME`; `stream_to_temp` writes `DATA_DIR/tmp/<uuid>.part` in 1 MiB chunks, counting bytes and SHA-256, stops past `MAX_UPLOAD_MB`; empty check; `sniff_mime` must match the extension; for PDFs `inspect_pdf` (pypdfium2) gives the page count and detects encrypted or corrupt files, then `MAX_PDF_PAGES` | `ValidatedUpload` (temp path, size, sha256, ext, mime, page_count), or a 400, 413 or 422 error. Temp file removed on every rejection | Store |
| 5. Store | `upload_service.store_upload` | `ValidatedUpload`, `enqueue` callback | `documents_repo.get_by_hash`: a known hash returns the existing document as a duplicate. Otherwise `os.replace` moves the file to `DATA_DIR/uploads/<uuid>.<ext>`, `documents_repo.create` inserts a `PENDING` row, `job_service.create_and_enqueue(session, id, "preprocessing")` inserts a `queued` job, then one `commit` | `UploadResult(document, duplicate)`. On a rollback the stored file is deleted. A unique-hash race returns the winner as a duplicate | Enqueue |
| 6. Enqueue | `routes_documents.upload_document` | job id | After the commit, `app.state.jobs.enqueue(job_id)` (only when not a duplicate) | Job submitted to the thread pool | Response and background run |
| 7. Respond | `DocumentRecord.model_validate`, `JSONResponse` | document | Adds `duplicate` flag | `201` with the record, or `200` for a duplicate | Client polls |
| 8. Claim | `JobRunner._run`, `claim` | job id | Re-reads the job; marks it `running`; `PENDING` to `PROCESSING` through `StatusTransitionService` | `ClaimedJob` | Executor |
| 9. Run | `pipeline.make_executor.execute`, `pipeline._run`, `agent_runner.run_agent` | `ClaimedJob` | `StageContext` is built; stages run as chosen by `SimpleAgent` | Stage results stored per table | `_decide` |
| 10. Decide | `pipeline._decide`, `agent.decide_escalation` | Snapshot of the document | One decision per run | `COMPLETED` or `NEEDS_REVIEW` (with `review_reason`); job `succeeded`. A failure instead gives `FAILED` | Client sees the status by polling |

### 3.12 Trace: `GET /api/documents/{id}`

| What happens | File / function | Input | Processing | Output | Next step |
|---|---|---|---|---|---|
| 1. Auth and session | `require_auth`, `dependencies.get_db` | Header, path id | Same auth rule; a request-scoped session | Session | Handler |
| 2. Load document | `routes_documents.get_document` | `document_id`, `include_boxes` (default false) | `db.get(Document, id)`; missing gives `NotFoundError`; `db.refresh` | `Document` row, or 404 envelope | Related rows |
| 3. Load related rows | `ocr_results_repo.list_by_document`, `extraction_records_repo.latest`, `review_records_repo.latest`, `validation_results_repo.list_by_document`, `job_service.list_for_document` | `document_id` | OCR rows per page (bounding boxes only if requested), newest extraction, newest review, all validation rows, jobs newest first | Row lists | Assemble |
| 4. Build response | `DocumentRecord`, `DocumentDetail`, `JobRecord.from_job`, `ExtractionOut`, `ValidationOut`, `ReviewOut` | Rows | Pydantic conversion | `DocumentDetail` JSON with `jobs`, `ocr_results`, `extraction`, `validation_results`, `review` | The frontend `usePolling` hook reads it every 2 s while the status is `PENDING` or `PROCESSING` |

### 3.13 How to extend

#### Add a document type

1. Add the type to `DOCUMENT_TYPES` in `app/models/document.py`, the `DocumentType` Literal in `app/schemas/documents.py`, and the override lists (`EXTRACTABLE_TYPES` and `ExtractRequest` in `routes_documents.py`, `OVERRIDE_TYPES` in `review_service.py` and `review_record.py`, `EXTRACTION_TYPES` and `_STRICT_SCHEMAS` in `prompts/registry.py`, `EXTRACTABLE` in `stages/extraction.py`). The database `CHECK` constraint changes, so add an Alembic migration.
2. Add a strict schema in `app/schemas/<type>.py`. The prompt field list is derived from it.
3. Add `prompts/extract_<type>.jinja2` and the label to the classify prompt (`classify.jinja2`, `classify.py`).
4. Add its rule list to `RuleBasedValidator.RULES` in `ai/validate.py`.
5. Update the frontend types in `services/types.ts` and the review form, then add tests (see Appendix A).

#### Add a validation rule

Write a function `rule(validator, document_id, document_type, data) -> ValidationRuleResult` in `app/services/ai/validate.py`, add it to the lists in `RuleBasedValidator.RULES`, and test it with a unit test and a property test. Rules work on lenient data, must not write to the database, and a rule that raises is recorded as a failure ("cannot run: ...") while the others continue. Keep `details` under 1,000 characters.

#### Add a pipeline stage

1. Create `app/services/stages/<name>.py` with `@register_stage("<name>")`. The body is `body(ctx, timeout_s) -> StageOutcome`. `load_stage_modules()` imports every module in the package, so no other registration is needed.
2. Add the name to `STAGES` in `services/job_service.py`, `START_STAGES` and `FAILED_STAGES` (`models/processing_job.py`, `models/document.py`, `schemas/documents.py`), and to `PIPELINE_ORDER` and `resume_plan` (`services/job_service.py`). The `CHECK` constraints need an Alembic migration.
3. If it needs a collaborator, add a Protocol in `services/ai/`, a provider class, a lazy factory in `StageDeps` (`stages/base.py`), and a builder in `bootstrap/jobs.py`. Tests inject a fake through `create_app(stages=Stages(...))` (`app/dependencies.py`).
4. Update `decide_escalation` only if the stage can cause a review.

#### Add a provider (OCR, LLM, embedder, vector store)

Providers implement Protocols (`OcrEngine`, `Classifier`, `Extractor`, `Validator`, `Embedder`, `VectorStore`, `Retriever`, `RagGenerator`, `WorkflowAgent`). Add the class, build it in a `bootstrap/<name>.py` module with `register(app, settings)` (modules are discovered automatically, in name order), and read it through the `get_*` dependency in `app/dependencies.py`. The bundle entry wins over the singleton, which is how tests substitute fakes.

## 4. AI components explained

All AI code is in `backend/app/services/ai/` and `backend/app/services/preprocessing/`. Each component sits behind a Protocol (a Python interface), so tests use fakes from `tests/fixtures/fakes.py`. The pipeline order is: preprocessing, OCR, indexing, classification, extraction, validation, then the escalation decision.

### 4.1 PDF rendering (pypdfium2)

| Receives | Processes | Returns |
|---|---|---|
| A stored PDF path, or an image file | `services/preprocessing/render.py`: `inspect_pdf` (page count, raises `PdfEncrypted` or `PdfCorrupt`), `render_page` (300 DPI, long side capped at `MAX_RENDER_SIDE_PX=5000`), `render_pdf_pages`, `load_image`. All pypdfium2 calls hold `PDFIUM_LOCK` | One RGB image per page |

Called from `services/stages/preprocessing.py` through `preprocessing/processor.py: process_document`. Images are always OCR'd; the PDF text layer is never used (D-22).

### 4.2 OpenCV preprocessing

| Receives | Processes | Returns |
|---|---|---|
| A rendered page | `preprocessing/steps.py: preprocess_page`. OCR image: `to_gray`, `resize_to_cap` (`OCR_MAX_SIDE_PX`, default 2600), `clahe` (contrast), `denoise` (`fastNlMeansDenoising`), `estimate_skew`, `deskew`, `threshold` (Otsu). Display image: contrast on luminance and deskew only, colour kept | `PageImages(ocr, display)`. `processor._store_page` writes both PNGs under `DATA_DIR/processed/<document_id>/` through `PageImageStore` |

A page that fails is recorded as a failed `ocr_results` row. The stage fails only if no page succeeds (`PreprocessResult.ok`).

### 4.3 PaddleOCR persistent worker

| Receives | Processes | Returns |
|---|---|---|
| The OCR image path of each page | `services/stages/ocr.py` calls `ai/ocr_stage.py: run_ocr`. The engine is `ai/paddle_ocr.py: PaddleOcrEngine` (models `PP-OCRv5_mobile_det` and `en_PP-OCRv5_mobile_rec`). With `OCR_ISOLATE_PROCESS=true` (default) it runs in `ocr_worker.py: PersistentOcrWorker`, a separate process that loads the model once and serves pages. `prepare` starts the worker before the per-page timers and sends heartbeats while the model loads (`STARTUP_TIMEOUT_S = 180`). Each page is limited to `OCR_PAGE_TIMEOUT_S`. A timeout kills the worker; the next page restarts it | One `ocr_results` row per page via `ocr_results_repo.upsert_page`: `completed` (empty text allowed) or `failed` with the reason. Text lines are joined with newlines, and `bounding_boxes` hold polygon, text and confidence per line. The stage fails only if every page failed ("OCR failed for every page") |

`parse_paddle_result` converts the PaddleOCR 3.x result. In-process mode (`OCR_ISOLATE_PROCESS=false`) first imports torch (D-TORCH-FIRST).

### 4.4 OllamaClient

| Receives | Processes | Returns |
|---|---|---|
| A prompt string and a timeout | `ai/ollama_client.py: OllamaClient.generate_json` posts to `/api/generate` with `format: "json"`, `options: {num_ctx, temperature: 0}`, `keep_alive` and `think` (from `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE`, `OLLAMA_THINK`). `health` calls `/api/tags`. `warm_up` sends a one-token call. Transport errors become `LlmUnavailable` (`LlmUnavailableError`, 502) | The raw `response` string |

Built by `bootstrap/ollama.py: build_ollama_client` and shared by the classifier, extractor, RAG and health probe. `bootstrap/warmup.py` loads the model in a daemon thread at startup.

### 4.5 Classification

| Receives | Processes | Returns |
|---|---|---|
| The joined text of the completed OCR pages | `services/stages/classification.py` calls `ai/classify.py: OllamaClassifier.classify`. Empty text gives `unclassified` with no model call. Otherwise `PromptRegistry.classify` renders `classify.jinja2` (long text is cut to fit `OLLAMA_NUM_CTX`). The reply must be a JSON object; if it is not, one repair re-prompt is sent; if that fails too, `LlmUnavailable` is raised so the executor retries. A type outside `invoice`, `receipt`, `contract` (including `other`) becomes `unclassified`. Confidence is clamped to 0.00 to 1.00 (`_clamp`; missing or non-numeric counts as 0.0) | `ClassificationResult(document_type, confidence)`. The stage stores it with `documents_repo.set_classification`, updates the vector payload type (best effort), and returns `escalates_early=True` when the text is empty, the type is `unclassified`, or confidence is below `CONFIDENCE_THRESHOLD` |

### 4.6 Extraction: lenient parse and repair

| Receives | Processes | Returns |
|---|---|---|
| OCR text and the document type | `services/stages/extraction.py` calls `extraction_service.run_extraction`, which uses `ai/extract.py: OllamaExtractor.extract`. The prompt comes from `extract_<type>.jinja2` with the field list derived from the strict schema. `parse_json_object` strips a leading `<think>` block and code fences and takes the first JSON object. If none is found, one repair re-prompt is sent. Still none: status `failed`, data `None`. If an object is found it is checked with the strict schema (`schema_for`): failing gives `invalid`, passing gives `succeeded`. The lenient model (`lenient_for`) is only a shape check | `ExtractionOutcome(raw_output, data, status, error_details)`. `run_extraction` stores an `extraction_records` row with the raw output and lenient JSON, and, only for `succeeded`, writes `DATA_DIR/extracted/<document_id>.json` (a failed file write keeps the record). `invalid` and `failed` are results, not errors: they lead to `NEEDS_REVIEW` with `extraction_invalid`. A transport error raises and is retried; after the last attempt `record_unavailable` stores a `failed` record and the job fails at `extraction` |

### 4.7 Strict schemas and `RuleBasedValidator`

| Receives | Processes | Returns |
|---|---|---|
| `document_id`, `document_type`, a data dict | `ai/validate.py: RuleBasedValidator.validate` runs the rules in `RULES[type]`. Input is chosen by `validation_service.select_validation_input`: the newest non-null reviewer `corrected_json`, else the newest non-null `extracted_json`. A rule that raises is recorded as a failure ("cannot run: ...") and the others still run | A list of `ValidationRuleResult(rule_name, passed, message)`. `services/stages/validation.py` replaces the document's `validation_results` rows with them |

Rules per type: invoice `required_fields`, `date_validity`, `numeric_validity`, `duplicate`, `total_consistency`; receipt and contract the first four.

| Rule | Check |
|---|---|
| `required_fields` | Every field required by the strict schema is present and non-empty. Invoice: `vendor_name`, `invoice_number`, `invoice_date`, `total_amount`. Receipt: `merchant_name`, `document_number`, `transaction_date`, `total_amount`. Contract: `parties` |
| `date_validity` | Date fields parse as `YYYY-MM-DD` or `DD/MM/YYYY` and are real calendar dates |
| `numeric_validity` | Money fields (and line `amount` and `unit_price`) parse and lie between 0.00 and 999,999,999.99 |
| `total_consistency` | Invoice only: sum of line amounts plus tax equals the total within 0.01. Passes when the total or the line amounts are absent |
| `duplicate` | Builds a normalised key (`build_duplicate_key`) and fails when an earlier upload of the same type has the same key. Invoice key: vendor, invoice number, total. Receipt: merchant, document number, total. Contract: sorted parties, effective date |

`repositories/duplicate_lookup_repo.py: SqlDuplicateLookup.has_earlier_duplicate` implements the lookup. It considers only documents of the same type uploaded earlier (ordered by `uploaded_at`, then `id`), so the later document is the one flagged. It reads each candidate's effective JSON (newest review `corrected_json`, else newest extraction) and compares keys. `duplicate` is the only rule in `NON_DATA_RULES`, so a reviewer may acknowledge it with a reason and still approve.

### 4.8 Embeddings

| Receives | Processes | Returns |
|---|---|---|
| A list of chunk texts (or one query) | `ai/embed.py: SentenceTransformerEmbedder.embed`. The model named by `EMBEDDING_MODEL` loads on first use (torch is imported first, D-TORCH-FIRST). Batch size 32. A warning is logged when a chunk exceeds the model's `max_seq_length`. Failures raise `EmbeddingError` | One float vector per text. The `dim` property gives the vector size |

### 4.9 QdrantVectorStore

| Receives | Processes | Returns |
|---|---|---|
| `VectorPoint` objects, or a query vector and filters | `ai/retrieve.py: QdrantVectorStore`. `ensure_collection` creates the collection (name `QDRANT_COLLECTION`, default `documind_chunks`) on first use with **cosine** distance and a vector size equal to `embedder.dim` (384 for `all-MiniLM-L6-v2`). Point id is `point_id(document_id, chunk_index)`, a deterministic UUID5, so re-indexing overwrites. Payload: `document_id`, `page_number`, `chunk_index`, `document_type`, `chunk_text`. `search` filters by `document_id` or `document_type` and can exclude document ids. `delete_document` and `set_document_type` use a `document_id` filter. Errors become `VectorStoreError` (`SEARCH_UNAVAILABLE`, 503) | `VectorHit(id, score, payload)` sorted by score, then id |

`bootstrap/vectors.py: build_vector_store` uses `QdrantClient(url=...)` when `QDRANT_URL` is set and `QdrantClient(path=...)` for embedded mode. Embedded mode locks its folder, so run one backend process.

### 4.10 FTS5 keyword retriever

| Receives | Processes | Returns |
|---|---|---|
| A user query string | `ai/retrieve.py: fts_query` takes up to 32 `\w+` tokens, wraps each in double quotes and joins them with `OR`. Quoting turns `AND`, `OR`, `NOT`, `NEAR`, `*`, `^`, `:`, parentheses and hyphens into plain words, so user text cannot change the query structure. A query with no tokens gives no results. `keyword_search` runs `SELECT ... FROM chunks_fts JOIN document_chunks ... WHERE chunks_fts MATCH :q ORDER BY bm25(chunks_fts) LIMIT :k` (top 50). It reads only SQLite; it never consults `index_status` or Qdrant | `KeywordHit(chunk_id, document_id, page_number, chunk_index, chunk_text, bm25, score)` |

### 4.11 HybridRetriever scoring

| Receives | Processes | Returns |
|---|---|---|
| `query`, `mode` (`keyword`, `semantic`, `hybrid`), `top_k` | `HybridRetriever.search`. Keyword scores: `-bm25`, min-max normalised to 0..1 over the top-50 candidates (one candidate or equal scores give 1.0). Semantic scores: `(cosine + 1) / 2`, clamped to 0..1, from the top-50 vector hits. Hybrid: `0.5 * keyword + 0.5 * semantic` per chunk, with 0 for a retriever that lacks the chunk. Ranking: score descending, then `(document_id, chunk_index)`; keep `RESULT_TOP_K = 10`. Semantic and hybrid exclude documents with `index_status='failed'` from the vector query. The vector call has a hard timeout of `VECTOR_TIMEOUT_S`. Any vector or embedder error or timeout raises `VectorStoreError` (503) with no partial results | `SearchHit` list. `search_service.search` maps it to `SearchResult(document_id, original_filename, page_number, chunk_index, chunk_text, score)` |

### 4.12 RAG (chat answers)

RAG (retrieval-augmented generation) means the model answers from retrieved text rather than from memory.

| What happens | File / function | Input | Processing | Output | Next step |
|---|---|---|---|---|---|
| Validate | `rag_service.validate_question`, `routes_chat.ChatRequest` | question | 1 to 2000 characters, not blank. Unknown `conversation_id` gives 404 | Clean question | Retrieve |
| Retrieve | `rag_service.ask` | question | `retriever.search(question, "hybrid", CHAT_TOP_K=5)`. Only the current question is used; stored history is never evidence | Up to 5 `SearchHit` | Generate, or refuse |
| Refuse | `rag_service.ask` | empty hit list | No model call | `REFUSAL_TEXT = "The documents do not contain the answer."` and no citations | Persist |
| Generate | `ai/rag.py: OllamaRag.generate` | question, chunks | `PromptRegistry.rag_answer` renders `rag_answer.jinja2` with **numbered context**: `[1] (doc: <filename>, page <n>) <text>`, numbered from 1. The model must reply as JSON `{"answer": "...", "used_chunk_indices": [...]}`. One repair re-prompt; still unparsable raises `LlmUnavailable` (502) | `RagGeneration(answer, used_chunk_indices)` | Map citations |
| Map citations | `OllamaRag.answer` using `_cited_hits`; `map_citations` is the public helper with the same rules | 1-based numbers | Numbers outside `1..len(context)` are ignored; duplicates by `(document_id, page_number)` removed; first-claim order; at most `MAX_CITATIONS = 5`. A reply equal to `REFUSAL_TEXT`, or with no valid citation, becomes the refusal | `RagAnswer(answer, sources)` | Filter and persist |
| Persist | `rag_service.ask`, `chat_repo.create_conversation`, `add_message_pair` | answer, citations | `_citations` keeps only sources that were retrieved; no valid citation gives `REFUSAL_TEXT`. Saves the user and assistant messages and citations in one commit only after success | `ChatAnswer(conversation_id, answer, citations)` | Response `{answer, citations, conversation_id}` |

The route calls `rag_service.ask` with `CHAT_TIMEOUT_S` (60). A timeout or transport failure gives 502 `LLM_UNAVAILABLE`; a vector failure gives 503 `SEARCH_UNAVAILABLE`.

### 4.13 `SimpleAgent.next_stage` and `decide_escalation`

`SimpleAgent` (in `ai/agent.py`) only picks a stage name. It uses `completed_stages` of the current run, not outcomes stored by earlier runs, so a retry that starts at a later stage works. First matching row wins:

| # | Condition | Next stage |
|---|---|---|
| 1 | `preprocessing` or `ocr` not completed | that stage |
| 2 | `indexing` not completed | `indexing` (also with empty text) |
| 3 | `classification` not completed | `classification` (also with empty text) |
| 4 | Classification done and `decide_escalation` gives `empty_text`, `unclassified` or `low_confidence` | none: skip extraction and validation, go to the decision |
| 5 | `extraction` not completed | `extraction` |
| 6 | Extraction status is not `invalid` or `failed` (and exists) and `validation` not completed | `validation` |
| 7 | Otherwise | none: go to the decision |

`decide_escalation(state, threshold)` is a pure function with five review reasons. The first match wins, so each escalation has exactly one reason:

| Order | Reason | Condition |
|---|---|---|
| 1 | `empty_text` | OCR text is empty after trimming |
| 2 | `unclassified` | `document_type` is `None` or `unclassified` |
| 3 | `low_confidence` | `classification_confidence` is below the threshold (`CONFIDENCE_THRESHOLD`, 0.80) |
| 4 | `extraction_invalid` | Extraction status is none, `invalid` or `failed` |
| 5 | `validation_failed` | At least one validation rule failed |

No match gives `COMPLETED`. `index_status` and technical failures are not inputs: a technical failure ends in `FAILED`, never in a review reason.

### 4.14 Key settings and limitations

| Setting | Default | Used by |
|---|---|---|
| `OLLAMA_MODEL` | none (recommended `qwen3:4b-instruct`) | All LLM calls |
| `OLLAMA_NUM_CTX` | 8192 | Prompt truncation and the Ollama context |
| `CONFIDENCE_THRESHOLD` | 0.80 | `SimpleAgent`, `decide_escalation`, classification stage |
| `OCR_PAGE_TIMEOUT_S` | 60 | Each OCR page |
| `EXTRACT_TIMEOUT_S` | 300 | Cap on one extraction attempt |
| `INDEX_TIMEOUT_S` | 120 | One indexing attempt |
| `CHAT_TIMEOUT_S` | 60 | One chat answer |
| `VECTOR_TIMEOUT_S` | 5 | Qdrant server client and the semantic search call |
| `JOB_BUDGET_S` | 1800 | Whole job; also the per-attempt limit of stages without their own timeout |
| `STAGE_MAX_RETRIES` | 3 | Retries per stage |
| `CHUNK_MAX_CHARS` | 500 | Chunk size |

Limitations:

- **`CLASSIFY_TIMEOUT_S` is unused.** It is defined in `config.py` but no code reads it. The classification call is limited only by the stage timeout (`JOB_BUDGET_S`, shortened by the remaining budget).
- **CPU speed.** OCR and the LLM are slow on CPU-only machines. Measurements and recommended timeout values are in [spikes/performance.md](spikes/performance.md).
- **Prompt truncation.** `PromptRegistry` cuts long OCR text to fit `OLLAMA_NUM_CTX` minus 1024 output tokens (about 3 characters per token). Extraction notes the truncation in `error_details` (known risk OI-24 in [decisions.md](decisions.md)).
- **No LLM heartbeat.** A single model call sends no heartbeat, so `STUCK_JOB_S` must stay above two extraction calls.
- **Hung worker threads.** A worker thread that never returns keeps its pool slot (OI-46); a restart repairs the state.
- **No keyword fallback.** `hybrid` and `semantic` search and chat raise `SEARCH_UNAVAILABLE` when Qdrant or the embedder fails. The code does not switch to keyword results by itself. Only the client choosing `mode: "keyword"` avoids the vector store.
- **One agent.** `pipeline._run` always builds `SimpleAgent`; `Stages.agent` and `get_agent` exist in `dependencies.py` but the pipeline does not read them.

## 5. Frontend walkthrough

The frontend is a React single-page app in `frontend/src`. Build tool: Vite. Language: TypeScript. Styling: Tailwind CSS. Scripts in `package.json`: `npm run dev` (Vite dev server), `npm run test` (Vitest), `npm run build` (`tsc --noEmit && vite build`).

### 5.1 Entry files and routes

`main.tsx` mounts `<App />` inside `StrictMode` and `BrowserRouter` (react-router-dom). `App.tsx` defines the routes inside one layout route, `AppLayout` (left `NavBar`, an `Outlet` for the page, and the `TokenDialog`):

| Path | Page | Notes |
|---|---|---|
| `/` | `Dashboard` | Service health and document counts |
| `/documents` | `Documents` | Upload, list, search |
| `/documents/:id` | `DocumentDetails` | One document; optional `?page=N` |
| `/review` | `ReviewCenter` | Documents in `NEEDS_REVIEW` |
| `/chat` | `Chat` | Question and answer |
| `*` | redirect | `Navigate` to `/` |

The nav bar links are Dashboard, Documents, Review and Chat.

### 5.2 Pages

| Page | What it does | API calls (from `services/api.ts`) |
|---|---|---|
| `Dashboard.tsx` | Two `useAsync` calls: service health and counts by status and type, plus the number awaiting review | `getHealth`, `getDashboardStats` |
| `Documents.tsx` | `UploadDropzone` and `DocumentTable`, delete with confirmation, and the `SearchPanel`. While any document is `PENDING` or `PROCESSING` it refetches the list after each `VITE_POLL_INTERVAL_MS` | `listDocuments`, `uploadDocument`, `deleteDocument` |
| `DocumentDetails.tsx` | Status, jobs (`JobStatusPanel`), OCR text per page (`OcrPageViewer`), extraction, validation, review. Uses `usePolling(id)`. A query string such as `?page=2` selects the page to show (`useSearchParams`; only whole numbers of 1 or more are accepted). Buttons: retry (only when `FAILED`), re-run OCR, extract (disabled while `PROCESSING`) and validate. `DocumentTypeSelector` offers an extraction type override | `getDocument` (via `usePolling`), `listDocumentJobs`, `triggerOcr`, `retryDocument`, `validateDocument`, `extractDocument`, `fetchPageImage` |
| `ReviewCenter.tsx` | Loads the review queue page by page (`page` state, 50 per page), shows the selected document with `usePolling`, the page image, `ExtractionFieldForm`, `ValidationIssueList` (failures from `validateDocument`), `DocumentTypeSelector` and rule acknowledgements, then submits | `getReviewQueue`, `submitReview`, `validateDocument`, `fetchPageImage` |
| `Chat.tsx` | Question box (1 to 2000 characters), message list, citations through `CitationList`, retry after an error. State is in `useChat` | `chat`, `getChatHistory` (inside `useChat`) |

`SearchPanel` (in `components/documents/`) holds a query, a mode (`keyword`, `semantic`, `hybrid`, default `hybrid`), a loading flag, results and an error. Each result links to `/documents/<id>`. It calls `search`.

### 5.3 Key components and hooks

| Item | File | Role |
|---|---|---|
| `AppLayout`, `NavBar`, `TokenDialog` | `components/layout/` | Page frame. `AppLayout` listens for the `AUTH_REQUIRED_EVENT` and opens `TokenDialog` so you can paste the API token |
| `UploadDropzone`, `DocumentTable`, `StatusBadge`, `EscalatedBadge` | `components/documents/` | Upload area, list with links to `/documents/<id>`, status and review-reason badges |
| `ExtractionFieldForm`, `DocumentTypeSelector`, `ValidationIssueList` | `components/review/` | Edit extracted fields; start extraction with a type (only when the status is `NEEDS_REVIEW` and the review reason allows it); list failed rules |
| `CitationList` | `components/chat/` | Show chat citations |
| `ErrorBanner`, `JobStatusPanel`, `LoadingSpinner`, `OcrPageViewer` | `components/` | Shared pieces; `OcrPageViewer` fetches the display or OCR page image as an object URL |
| `useAsync(fn, deps)` | `hooks/useAsync.ts` | Runs `fn` on mount and when `deps` change; returns `data`, `isLoading`, `error`, `refetch`. A failed call keeps the previous data; results of superseded calls are ignored |
| `usePolling(documentId)` | `hooks/usePolling.ts` | Calls `getDocument` every `getPollIntervalMs()` while the status is `PENDING` or `PROCESSING`; stops otherwise; a failed poll does not stop polling; `resume()` restarts it |
| `useChat()` | `hooks/useChat.ts` | Loads the latest conversation from `getChatHistory`, `send` adds the user message and calls `chat` with the stored `conversation_id`, `retry` repeats the last question, `classifyChatError` maps errors to timeout, llm, search or validation messages |

### 5.4 State management

There is no state library (no Redux or similar). State is local `useState` in each page, shared data-loading logic is in the three hooks above, and the route (`useParams`, `useSearchParams`) carries the selected document and page. The API token lives in `sessionStorage` only (key `documind.apiToken`), read by `getApiToken` and written by `setApiToken` in `services/api.ts`. The `src/state/` folder holds only `.gitkeep`.

### 5.5 `services/api.ts` and Axios

`api.ts` is the only module allowed to use Axios or `fetch`; `src/apiModuleRule.test.ts` scans the source to enforce it.

| Item | Behaviour |
|---|---|
| Instance | `http = axios.create({ baseURL: getApiBaseUrl(), timeout: getRequestTimeoutMs() })`. No retry is configured |
| `VITE_API_BASE_URL` | Read by `config.ts: getApiBaseUrl`; an unset value gives an empty string (same origin). `frontend/.env.example` sets `http://127.0.0.1:8000` |
| Request timeout | `VITE_REQUEST_TIMEOUT_MS`, default 30000 ms |
| Chat timeout | `chat()` passes `getChatTimeoutMs()`: `VITE_CHAT_TIMEOUT_MS`, default 70000 ms (the backend `CHAT_TIMEOUT_S` of 60 plus 10) |
| Poll interval | `VITE_POLL_INTERVAL_MS`, default 2000 ms. Invalid values log a warning and use the default |
| Bearer token | A request interceptor adds `Authorization: Bearer <token>` when a token is in `sessionStorage` |
| Error mapping | `toApiError` turns any failure into an `ApiError(code, message, status, fields)`: no response gives `TIMEOUT` (aborted) or `NETWORK_ERROR`; a response with the backend envelope keeps its `code`, `message` and `fields`; anything else gives `HTTP_ERROR`. `apiRequest` also dispatches `AUTH_REQUIRED_EVENT` on `AUTH_REQUIRED` or status 401 |
| Binary files | `fetchBlob` and `fetchPageImage` request a Blob with the token and return an object URL |
| Helper functions | One per endpoint: `getHealth`, `uploadDocument`, `listDocuments`, `getDocument`, `deleteDocument`, `triggerOcr`, `retryDocument`, `extractDocument`, `getJob`, `listDocumentJobs`, `getDashboardStats`, `validateDocument`, `submitReview`, `getReviewQueue`, `search`, `chat`, `getChatHistory`, `getChunks`, `fetchPageImage` |

### 5.6 How a request reaches FastAPI

| What happens | File / function | Input | Processing | Output | Next step |
|---|---|---|---|---|---|
| 1. User action | a page, for example `Documents.onFile` | A file the user dropped | Calls `uploadDocument(file)` | Function call | `apiRequest` |
| 2. Build request | `services/api.ts: apiRequest`, `http` | Axios config | Base URL plus path, timeout, request interceptor adds the bearer token | HTTP request to `http://127.0.0.1:8000/api/...` | Browser |
| 3. CORS | Browser, `CORSMiddleware` in `main.py` | Page origin (`http://localhost:5173`) | The page and the API have different origins. For JSON or an `Authorization` header the browser first sends an `OPTIONS` preflight; the middleware allows it only if the origin is in `CORS_ALLOWED_ORIGINS` and the method and headers are in its lists | Preflight answer, then the real request | FastAPI routing |
| 4. Auth | `registry.register_routers`, `require_auth` | Header | Skipped when no token is configured | Pass or 401 | Route |
| 5. Handle | `routes_*.py` handler, service, repository | Request | Business logic and SQL | JSON or an error envelope | Response |
| 6. Map result | `apiRequest` | HTTP response | Success returns `res.data`; failure goes through `toApiError` | Typed data or a thrown `ApiError` | The page or hook shows data or `ErrorBanner` |

## 6. Database explanation

The database is one SQLite file (`DATABASE_URL`, default `sqlite:///./data/documind.db`) in WAL journal mode with `foreign_keys=ON` and a busy timeout of `SQLITE_BUSY_TIMEOUT_MS`, set for every connection in `db/session.py`. The entity-relationship diagram (ERD) and column-by-column reference are in [database.md](database.md); this section explains how each kind of record is used. All child tables reference `documents.id` with `ON DELETE CASCADE`.

### 6.1 Tables at a glance

| Table | Model | Key columns | Relationship |
|---|---|---|---|
| `documents` | `models/document.py` | `id`, `original_filename`, `file_path` (relative to `DATA_DIR`), `file_hash` (unique), `mime_type`, `file_size`, `page_count`, `status`, `document_type`, `classification_confidence`, `failed_stage`, `last_error`, `review_reason`, `escalated`, `index_status`, `uploaded_at`, `updated_at` | Parent of every other table |
| `processing_jobs` | `models/processing_job.py` | `document_id`, `start_stage`, `current_stage`, `status` (`queued`, `running`, `succeeded`, `failed`), `stage_progress` (JSON), `attempt`, `error_details`, `created_at`, `started_at`, `heartbeat_at`, `deadline_at`, `finished_at` | Many per document; at most one active per document |
| `ocr_results` | `models/ocr_result.py` | `document_id`, `page_number`, `extracted_text`, `ocr_engine`, `processing_time_ms`, `bounding_boxes` (JSON), `status` (`completed`, `failed`), `error_details` | One row per page (unique on `document_id, page_number`) |
| `extraction_records` | `models/extraction_record.py` | `document_id`, `document_type`, `extracted_json`, `raw_output`, `extraction_model`, `extraction_status` (`succeeded`, `invalid`, `failed`), `error_details`, `field_confidence`, `created_at` | Many per document; the newest is current |
| `validation_results` | `models/validation_result.py` | `document_id`, `validation_rule`, `result` (`pass`, `fail`), `details` (at most 1000 characters) | One row per rule; replaced as a set |
| `review_records` | `models/review_record.py` | `document_id`, `reviewer_status` (`approved`, `corrected`), `corrected_json`, `document_type_override`, `acknowledgements` (JSON), `reviewer_id`, `reviewed_at` | Many per document; the newest with `corrected_json` wins |
| `document_chunks` | `models/document_chunk.py` | integer `id`, `document_id`, `page_number`, `chunk_text`, `chunk_index` | Unique on `document_id, chunk_index` |
| `chunks_fts` | migration `0008_chunks_fts` | FTS5 virtual table over `chunk_text` | External-content table kept in sync by triggers |
| `chat_conversations`, `chat_messages`, `chat_citations` | `models/chat.py` | conversation `id`; message `conversation_id`, `role` (`user`, `assistant`), `content`; citation `message_id`, `document_id`, `original_filename`, `page_number` | Conversation to messages to citations; citations also reference `documents` |
| `audit_log` | `models/audit_log.py` | `document_id`, `job_id`, `previous_state`, `new_state`, `actor`, `reason`, `review_reason`, `failed_stage`, `details` (JSON), `created_at` | One row per accepted status change |

Allowed values: `documents.status` is one of `PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `NEEDS_REVIEW`, `APPROVED`; `document_type` is `invoice`, `receipt`, `contract` or `unclassified`; `index_status` is `not_indexed`, `indexed` or `failed`. These are database `CHECK` constraints, so changing them needs a migration.

### 6.2 How each record type is stored

| Record | Written by | How it is stored and used |
|---|---|---|
| `documents` | `upload_service.store_upload` (insert), `StatusTransitionService` (status), `documents_repo.set_classification`, `set_index_status` | `file_hash` is the SHA-256 of the file; a unique index makes a repeated upload a duplicate. `file_path` is stored relative to `DATA_DIR` and resolved under it only (`resolve_under_data_dir`). The original filename is sanitised and used for display only |
| `ocr_results` | `ai/ocr_stage.run_ocr` via `ocr_results_repo.upsert_page` | One row per page: the page text, the engine name, time taken, and per-line bounding boxes. The detail endpoint leaves boxes out unless `include_boxes=true` |
| `extraction_records` | `extraction_service.run_extraction`, `record_unavailable` | Stores the model's raw reply and the lenient JSON exactly as returned (D-LENIENT). A re-extraction adds a new row instead of overwriting; `extraction_records_repo.latest` returns the newest. The strict schema is used only to set `succeeded` or `invalid` and when approving |
| `validation_results` | `validation_service`, `stages/validation.py`, `review_service.submit_review` through `validation_results_repo.replace_for_document` | The set of rule results for a document is replaced in full each time rules run |
| `review_records` | `review_service.submit_review` | An append-only history. `corrected_json` is the reviewer's data; `document_type_override` and `acknowledgements` (rule and reason) are kept. `extraction_records` is never changed by a review |
| `document_chunks` and `chunks_fts` | `indexing_service.Indexer` via `document_chunks_repo.replace_chunks` | `chunking.chunk_pages` splits each page by paragraph, then sentence, packing up to `CHUNK_MAX_CHARS` (500) characters with no overlap; a longer sentence is cut at whitespace. Triggers `document_chunks_ai`, `_ad` and `_au` mirror inserts, deletes (including cascades) and updates into `chunks_fts` (tokenizer `unicode61`, rowid = `document_chunks.id`) |
| `chat_*` | `rag_service.ask` via `chat_repo` | The user message, assistant message and its citations are written in one commit, only after an answer exists. A failed request leaves the conversation unchanged |
| `processing_jobs.stage_progress` | `job_service.update_stage_progress`, `StageExecutor` | A JSON object keyed by stage name. Each entry has `status` (`pending`, `running`, `succeeded`, `failed`, `skipped`), `attempts`, `started_at`, `finished_at`, `error`, `pages_done`, `pages_total`. The API returns it in each `JobRecord`; `JobStatusPanel` shows the job status and `current_stage`, and for a `FAILED` document the failed stage and last error |
| `audit_log` | `audit_log_repo.add`, called inside `StatusTransitionService.transition` | One row per accepted status change with the actor (`api`, `worker`, `system`, `reviewer`), the reason, the job id, and `review_reason` or `failed_stage`. A reviewer type override also writes a row with `details.event = "document_type_override"` |

Other facts:

- The partial unique index `ux_jobs_active` (`document_id` where `status IN ('queued','running')`) allows one active job per document. `job_service.create_and_enqueue` turns a violation into a `ConflictError`.
- Timestamps use `UTCDateTime` in `db/session.py`, which stores UTC.
- JSON columns use a serializer (`json_default`) that writes `Decimal` as a string, so amounts stay exact.
- Files on disk live under `DATA_DIR`: `uploads/`, `processed/<document_id>/` (page images), `extracted/<document_id>.json`, `tmp/` (partial uploads).

### 6.3 How Qdrant stores vectors

Qdrant holds one **point** per chunk in the collection `QDRANT_COLLECTION` (default `documind_chunks`).

| Part | Value |
|---|---|
| Point id | Deterministic UUID5 from `document_id:chunk_index` (`retrieve.point_id`), so indexing the same chunk again overwrites it |
| Vector | One embedding per chunk, size `embedder.dim` (384 for the default model), cosine distance |
| Payload | `document_id`, `page_number`, `chunk_index`, `document_type`, `chunk_text` |
| Mode | Embedded local folder `QDRANT_LOCAL_PATH` (default `./data/qdrant`) or server `QDRANT_URL`; exactly one must be set |

The payload carries the chunk text and page number, so a semantic hit can be shown without reading SQLite. `document_type` is filled at indexing time from the document's current type (`unclassified` before classification). The classification stage and a reviewer type override then call `set_document_type` to keep it current.

### 6.4 How SQLite and Qdrant work together

SQLite is the source of truth. Qdrant is a derived index that can be rebuilt from the chunks.

- **SQLite-first indexing.** `Indexer.index_document_outcome` runs a fixed order: (1) chunk the completed OCR pages in memory; (2) one SQLite transaction replaces `document_chunks`, the FTS rows follow through triggers, and it commits; (3) embed every chunk; (4) delete the document's old vectors, then upsert the new points; (5) set `index_status='indexed'` last. Keyword search works after step 2 even if later steps fail.
- **`index_status`.** `not_indexed` is the default; `indexed` is set only after the upsert succeeded; `failed` is recorded for an embedding or vector-store failure, and for empty OCR text (no chunks, no error). On a technical failure the indexing stage raises `IndexingError`, the executor retries, and after the last attempt the job and document fail with `failed_stage='indexing'`. A retry at indexing reuses the stored chunks (`reuse_chunks`) and re-runs steps 3 to 5, which reconciles any stale or missing vectors.
- **Search and `index_status`.** Semantic and hybrid search exclude documents with `index_status='failed'` from the vector query. Hybrid still returns their keyword hits, with a semantic score of 0. Keyword search ignores `index_status`.
- **Delete order.** `document_service.delete_document` holds a `DeletionRegistry` guard and a `BEGIN IMMEDIATE` transaction, refuses a `PROCESSING` document (409), then deletes in this order: vectors (`vector_store.delete_document`), the upload file, the `processed/` folder, the `extracted/` file, and only then the database row (cascading to every child table and, through triggers, `chunks_fts`). If any file or vector step fails, the row is kept and the call returns `DELETE_PARTIAL_FAILURE` so you can repeat the delete.
- **Keyword fallback.** The keyword path reads only SQLite, so it keeps working when Qdrant or the embedder is down, but only if the client asks for `mode: "keyword"`. The backend does not fall back by itself (see section 4.14).
- **Re-running a stage.** `reset_service.reset_downstream` (called when a job starts at preprocessing or OCR) deletes the vectors, OCR rows, extraction records, validation rows and chunks, sets `index_status='not_indexed'`, and removes the processed images unless the job starts at OCR. It also removes the `extracted/<id>.json` file.

## 7. Install and run on Windows

Commands are PowerShell. The repository path contains a space, so always quote it. The short version is in [../README.md](../README.md); this section adds the reasons and the checks.

### 7.1 Required software

| Software | Version | Needed for | Notes |
|---|---|---|---|
| Python | 3.11 (3.11.9 was used) | Backend | The pins are in [spikes/combined-env.md](spikes/combined-env.md) |
| Node.js | LTS (v24.13.1 was used) | Frontend | `frontend/package.json` sets no `engines` field |
| Ollama | current | LLM (classification, extraction, chat) | Download from https://ollama.com |
| Docker Desktop | optional | Compose stack only | Not needed for the core app |
| Hardware | 8 GB RAM minimum, 16 GB recommended, about 6 GB free disk | OCR and the LLM | The upload gate refuses uploads below 5 GB free disk or 8 GB total RAM |

### 7.2 Backend: virtual environment and packages

```powershell
cd "d:\DocuMind AI\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The README uses `py -3.11` (the Python launcher) so that the right version is chosen even when several are installed. `python -m venv .venv` also works if `python --version` prints 3.11.x.

`requirements.txt` contains the line `--extra-index-url https://download.pytorch.org/whl/cpu` and pins `torch==2.15.0`. pip therefore downloads the CPU-only build of torch (smaller, no GPU needed). You do not have to add anything. Call `.\.venv\Scripts\python.exe` directly; do not use `Activate.ps1` (script execution is often blocked).

### 7.3 Frontend: packages

```powershell
cd "d:\DocuMind AI\frontend"
npm install
Copy-Item .env.example .env.local   # optional, see 7.7
```

### 7.4 Ollama and the language model

1. Install Ollama and start it (the desktop app, or `ollama serve` in its own terminal). It listens on `http://127.0.0.1:11434`.
2. Download the model once (several GB):

```powershell
ollama pull qwen3:4b-instruct
ollama list        # the model must appear in the list
```

### 7.5 One-time download of the embedding and OCR models

The backend runs in offline mode by default (`OFFLINE_MODE=true`) and refuses to download anything. This script is the only step that needs the internet. It downloads the embedding model and the PaddleOCR models into the local caches.

```powershell
cd "d:\DocuMind AI\backend"
.\.venv\Scripts\python.exe scripts\download_models.py --allow-online
```

Without `--allow-online` the script prints "Refusing to download models: OFFLINE_MODE=true" and stops. (The environment variable `DOCUMIND_ALLOW_MODEL_DOWNLOAD=1` is an equivalent switch.) The offline flags are cleared only inside that one process.

### 7.6 Backend configuration

```powershell
cd "d:\DocuMind AI\backend"
Copy-Item .env.example .env
notepad .env
```

`.env` is gitignored. Never commit it.

| Setting | You must set it? | What to do |
|---|---|---|
| `OLLAMA_MODEL` | **Yes** | The template holds the placeholder `<set-from-docs/spikes/model-tag.md>`. Replace it with `qwen3:4b-instruct`. There is no default, and the backend will not start without a real value |
| `API_AUTH_TOKEN` | Only for remote access | Leave empty for local use. Required when `REMOTE_MODE=true` |
| `DATABASE_URL`, `OLLAMA_BASE_URL`, `EMBEDDING_MODEL`, `CORS_ALLOWED_ORIGINS` | No | Required by the code, but the template already holds working local values. Change them only if your setup differs (for example another frontend port) |
| `QDRANT_URL`, `QDRANT_LOCAL_PATH` | No | Keep the template: `QDRANT_URL` empty and `QDRANT_LOCAL_PATH=./data/qdrant` (embedded mode). Exactly one of the two must be set |
| `DATA_DIR`, `QDRANT_COLLECTION` | No | Paths are relative to `backend/`. Start the backend from `backend/` so they resolve there |
| `OFFLINE_MODE=true`, `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY`, `QDRANT__TELEMETRY_DISABLED`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` | No | Offline and telemetry flags. `apply_offline_env` in `app/core/offline.py` also sets them for you at start without overriding values you set |
| Limits, timeouts, retries, `OLLAMA_NUM_CTX`, `OCR_*`, `LOG_LEVEL` | No | Defaults suit a CPU-only laptop (D-CPU-TIMEOUTS). Full list: [api.md](api.md) and `.env.example` |

### 7.7 Frontend configuration (optional)

`frontend/.env.example` has `VITE_API_BASE_URL=http://127.0.0.1:8000`, `VITE_POLL_INTERVAL_MS=2000`, `VITE_REQUEST_TIMEOUT_MS=30000` and `VITE_CHAT_TIMEOUT_MS=70000`. If `.env.local` is missing, `src/config.ts` falls back to the same timing values, but `VITE_API_BASE_URL` then defaults to an empty string, so **copy the file** unless you use a proxy.

### 7.8 Database

```powershell
cd "d:\DocuMind AI\backend"
.\.venv\Scripts\alembic.exe upgrade head
```

This creates `data\documind.db` with every table and the FTS5 keyword index (migrations 0001 to 0009). The app never creates tables itself, so run this once, and again after pulling new migrations.

### 7.9 Start everything

Start Ollama first. Then use two terminals.

```powershell
# Terminal 1: backend (from backend/)
cd "d:\DocuMind AI\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend (from frontend/)
cd "d:\DocuMind AI\frontend"
npm run dev
```

Run exactly one backend process (no `--workers`, no `--reload`): embedded Qdrant allows one client per folder, and the job pool lives in the process. `--host 127.0.0.1` keeps the API reachable from this computer only.

Health check (use `curl.exe`; `curl` is an alias of `Invoke-WebRequest`):

```powershell
curl.exe http://127.0.0.1:8000/api/health
```

A healthy answer is `{"status":"healthy","services":{"backend":"available","database":"available","ollama":"available","vector_store":"available"}}`. `degraded` means a service is down, usually Ollama (see section 10).

| What | URL |
|---|---|
| Web app (Vite dev server, default port 5173) | http://localhost:5173 |
| API | http://127.0.0.1:8000 |
| Interactive API docs | http://127.0.0.1:8000/docs |
| Ollama | http://127.0.0.1:11434 |

`vite.config.ts` sets no port, so Vite uses its default 5173, which is the origin listed in `CORS_ALLOWED_ORIGINS`.

### 7.10 Stop everything

- Press Ctrl+C in each terminal. The backend closes the database, OCR worker and Qdrant client. A job that was running is marked failed with "Interrupted by backend restart" the next time the backend starts, and you can press Retry.
- If port 8000 stays busy (for example a closed terminal left a process):

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress, OwningProcess
Stop-Process -Id <OwningProcess>
```

Replace `<OwningProcess>` with the number shown. Use `-LocalPort 5173` for the frontend. Stop Ollama from its tray icon.

### 7.11 Docker alternative

Docker is optional. The Compose stack runs the backend and a Qdrant server; Ollama stays on the host. Migrations, the model download into a volume, profiles, the Windows volume rules and the smoke script are all explained in [../deployment/README.md](../deployment/README.md). Read it before `docker compose up`. The recorded Docker smoke status is in [spikes/docker-smoke.md](spikes/docker-smoke.md).

## 8. Using the application

Open http://localhost:5173. The left navigation has **Dashboard** (`/`), **Documents** (`/documents`), **Review** (`/review`) and **Chat** (`/chat`). A document opens at `/documents/<id>`. If the backend has `API_AUTH_TOKEN` set, use **API token** in the navigation to enter the bearer token (kept in the browser tab session only). Unknown URLs redirect to `/`.

Use small synthetic documents. Expect minutes per page on a CPU.

| Step | What you do in the UI | What the UI shows | API call behind it |
|---|---|---|---|
| 1. Upload | Documents page: drop a PDF, JPEG or PNG on the upload area, or press **Choose file** | A notice: `"<name>" uploaded. Processing will start shortly.` A duplicate gives `"<name>" was already uploaded. No new processing was started.` Errors are explained in words (too large, encrypted PDF, queue full, and so on) | `POST /api/documents/upload` (multipart field `file`): 201 new, 200 duplicate |
| 2. Processing status | Watch the **Status** column, or open the document | The table and the detail page poll every `VITE_POLL_INTERVAL_MS` (2 s) while the status is `PENDING` or `PROCESSING`. The detail page's job panel shows Document status, Job status and the list of jobs with the current stage | `GET /api/documents` (table), `GET /api/documents/{id}` and `GET /api/documents/{id}/jobs` (detail) |
| 3. OCR text and page image | Click the file name to open the detail page | One section per page ("Page 1", "Page 2") with the OCR text and the page image. A failed page shows "OCR failed: <error>" | `GET /api/documents/{id}` (`ocr_results`) and `GET /api/documents/{id}/pages/{n}/image` |
| 3b. Jump to a page | Open `/documents/<id>?page=2` (a chat citation does this) | Page 2's section is highlighted. A missing or invalid `page` highlights nothing | The same calls; `?page=` is read only by the browser |
| 4. Classification and extracted JSON | Scroll the detail page | "Document type", "Classification confidence", then **Extraction** with a status badge (`succeeded`, `invalid`, `failed`), the extracted JSON, per-field confidence and, for `invalid`, a "Raw model output" block | `GET /api/documents/{id}` (`document_type`, `extraction`) |
| 5. Validation results | Press **Validate**, or read the **Validation** section | A list of rules (`required_fields`, `date_validity`, `numeric_validity`, `duplicate`, `total_consistency` for invoices) each marked pass or fail with details | `POST /api/documents/{id}/validate` (200 array) and `validation_results` in the detail |
| 6. Review | Review page: pick a document from the queue on the left | Page image with **Previous page** and **Next page**, the "Extracted fields" form, "Validation failures" and the reason (`low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`) | `GET /api/review-queue?page=1`, then `GET /api/documents/{id}` |
| 6b. Correct and approve | Edit a field, press **Save corrections** (enabled only after you change something). Or press **Approve** to accept the data as is. For an unclassified document choose the type (**Extract as this type** re-runs extraction with that type). A failing `duplicate` rule can be acknowledged with a reason | "Review submitted; document status is now APPROVED" (or `NEEDS_REVIEW` with the remaining failures listed). Field errors from the server appear next to the fields | `POST /api/documents/{id}/review` (`reviewer_status` `approved` or `corrected`); `POST /api/documents/{id}/extract` for the type override |
| 7. Search | Documents page, **Search** panel: type a query, choose the mode (`keyword`, `semantic`, `hybrid`; default `hybrid`), press **Search** | Up to 10 hits: file name (link to the detail page), "Page N · Chunk N · Score", and a 240-character snippet. "No results found." when empty. The search link does not carry `?page=` | `POST /api/search` with `{"query": "...", "mode": "..."}` |
| 8. Chat | Chat page: type a question (max 2,000 characters, a counter is shown), press **Send** | The answer, then citation links such as `invoice.pdf, page 1`. With no citations the line "Not enough information in your documents to answer this." appears under the stored refusal text | `POST /api/chat` (`question`, optional `conversation_id`); history on load: `GET /api/chat/history` |
| 8b. Open a cited page | Click a citation | The browser goes to `/documents/<id>?page=<n>` and highlights that page (step 3b) | `GET /api/documents/{id}` |
| 9. Workflow status and history | Detail page: job panel | Document status; Job status; one line per job `<job id>: <status> (<current stage>)`; for `FAILED` the "Failed stage" and "Last error"; for `NEEDS_REVIEW` the "Review reason" and a link **Open the Review Center** | `GET /api/documents/{id}/jobs`, `GET /api/jobs/{job_id}` |
| 10. Retry | Detail page, document `FAILED`: press **Retry**. **Run OCR again** and **Extract** are always shown | Polling resumes; the status returns to `PROCESSING`. Retry continues at the failed stage and skips finished stages | `POST /api/documents/{id}/retry` (202). `POST .../ocr` and `POST .../extract` (202) for the other buttons |
| 11. Delete | Documents table: trash icon (label "Delete <file name>") | A dialog "Delete document?" with **Cancel** and **Confirm delete**. While the document is processing: "This document is being processed and cannot be deleted yet." | `DELETE /api/documents/{id}` (204; 409 while `PROCESSING`; 500 `DELETE_PARTIAL_FAILURE` keeps the document, repeat the delete) |

**What only the API shows.** The detail page does not display `stage_progress` (per-stage status, attempts, `pages_done`, `pages_total`), `heartbeat_at` or `deadline_at`; read them with `GET /api/jobs/{job_id}`. The **audit trail** (every status change, written to the `audit_log` table by `StatusTransitionService`) has no endpoint and no screen; read it in SQLite (see [database.md](database.md)). The Dashboard shows service health from `GET /api/health` and the counts from `GET /api/dashboard/stats`. Chunks are only available from `GET /api/documents/{id}/chunks`, and bounding boxes from `GET /api/documents/{id}?include_boxes=true`.

**Deleting safely.** Delete removes the vectors, then the files, then the database row (and the chat citations of that document). It is refused while the document is `PROCESSING`; wait for the job to end first. If you see `DELETE_PARTIAL_FAILURE`, the document is kept, so repeat the delete. There is no undo: re-upload the original file if you need it again.

## 9. API reference

All 19 endpoints. Base URL `http://127.0.0.1:8000`. With `API_AUTH_TOKEN` set, every endpoint except `/api/health` needs `Authorization: Bearer <token>` (otherwise 401 `AUTH_REQUIRED`). Every error has the shape `{"error": {"code", "message", "fields"?}}`.

| # | Method | Path | Purpose | Success | Common errors |
|---|---|---|---|---|---|
| 1 | GET | `/api/health` | Service health (public) | 200 | none (always 200; read `status`) |
| 2 | POST | `/api/documents/upload` | Upload a file, queue processing | 201 new, 200 duplicate | 400 `UNSUPPORTED_FILE_TYPE`, `EMPTY_FILE`; 413 `FILE_TOO_LARGE`; 422 `PDF_TOO_MANY_PAGES`, `PDF_ENCRYPTED`, `PDF_CORRUPT`; 429 `QUEUE_FULL`; 503 `INSUFFICIENT_RESOURCES` |
| 3 | GET | `/api/documents` | List documents, newest first | 200 | 401 |
| 4 | GET | `/api/documents/{id}` | Detail: jobs, OCR, extraction, validation, review | 200 | 404 `NOT_FOUND` |
| 5 | DELETE | `/api/documents/{id}` | Delete document, files, vectors | 204 | 404; 409 `CONFLICT` (`PROCESSING`); 500 `DELETE_PARTIAL_FAILURE` |
| 6 | POST | `/api/documents/{id}/ocr` | Re-run from preprocessing | 202 | 404; 409 `CONFLICT` |
| 7 | POST | `/api/documents/{id}/retry` | Resume a `FAILED` document at its failed stage | 202 | 404; 409 `CONFLICT` (not `FAILED`) |
| 8 | POST | `/api/documents/{id}/extract` | Re-run extraction, optional type override | 202 | 404; 409 `CONFLICT`; 422 `VALIDATION_ERROR`, `DOCUMENT_NOT_ELIGIBLE` |
| 9 | POST | `/api/documents/{id}/validate` | Run rule validation now | 200 | 404; 409 `CONFLICT` (no extraction); 422 `DOCUMENT_NOT_ELIGIBLE` |
| 10 | POST | `/api/documents/{id}/review` | Approve or correct a `NEEDS_REVIEW` document | 200 | 404; 409 `CONFLICT` (not `NEEDS_REVIEW`); 422 `VALIDATION_ERROR` |
| 11 | GET | `/api/documents/{id}/pages/{page}/image` | Page PNG (`variant=display` or `ocr`) | 200 | 404; 422 `VALIDATION_ERROR` |
| 12 | GET | `/api/documents/{id}/chunks` | Indexed text chunks | 200 | 404 |
| 13 | GET | `/api/documents/{id}/jobs` | Jobs of a document, newest first | 200 | 404 |
| 14 | GET | `/api/jobs/{job_id}` | One job with `stage_progress` | 200 | 404 |
| 15 | GET | `/api/review-queue?page=N` | `NEEDS_REVIEW` documents, 50 per page | 200 | 422 `VALIDATION_ERROR` (bad `page`) |
| 16 | POST | `/api/search` | Keyword, semantic or hybrid search | 200 | 422 `VALIDATION_ERROR`; 503 `SEARCH_UNAVAILABLE` |
| 17 | POST | `/api/chat` | Ask a question, answer with citations | 200 | 404 (unknown `conversation_id`); 422; 502 `LLM_UNAVAILABLE`; 503 `SEARCH_UNAVAILABLE` |
| 18 | GET | `/api/chat/history` | Conversations with messages and citations | 200 | 404 (unknown `conversation_id`) |
| 19 | GET | `/api/dashboard/stats` | Counts by status and type | 200 | 401 |

### Examples

JSON bodies are sent from a file, because quoting `"` for a native program differs between Windows PowerShell 5.1 and PowerShell 7. Replace `<id>` with a real document id. Responses are shortened.

**Health**

```powershell
curl.exe http://127.0.0.1:8000/api/health
```

```json
{"status":"healthy","services":{"backend":"available","database":"available","ollama":"available","vector_store":"available"}}
```

**Upload** (201 new document; 200 with `"duplicate": true` for the same file)

```powershell
curl.exe -F "file=@invoice.pdf" http://127.0.0.1:8000/api/documents/upload
```

```json
{"id":"5b0c…","original_filename":"invoice.pdf","mime_type":"application/pdf","file_size":12345,"page_count":1,
 "status":"PENDING","document_type":null,"index_status":"not_indexed","escalated":false,"duplicate":false}
```

**List and detail**

```powershell
curl.exe http://127.0.0.1:8000/api/documents
curl.exe "http://127.0.0.1:8000/api/documents/<id>"
```

The list is an array of the record above. The detail adds `jobs`, `ocr_results` (`page_number`, `status`, `text`), `extraction` (`extraction_status`, `extracted_json`, `field_confidence`), `validation_results` and `review`.

**Retry** (only for a `FAILED` document)

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/documents/<id>/retry
```

```json
{"job_id":"c1d2…","status":"PROCESSING","job_status":"queued"}
```

A document in another status gives `409 CONFLICT`: "Cannot retry: the document status is COMPLETED, only FAILED documents can be retried."

**Review** (approve as is)

```powershell
Set-Content -Path "$env:TEMP\review.json" -Value '{"reviewer_status":"approved"}' -Encoding ascii
curl.exe -X POST -H "Content-Type: application/json" --data-binary "@$env:TEMP\review.json" http://127.0.0.1:8000/api/documents/<id>/review
```

```json
{"id":"…","reviewer_status":"approved","status":"APPROVED","remaining_failures":[]}
```

To correct data, send `{"reviewer_status":"corrected","corrected_json":{…}}`. If a rule still fails, `status` stays `NEEDS_REVIEW` and `remaining_failures` lists the rules.

**Search**

```powershell
Set-Content -Path "$env:TEMP\search.json" -Value '{"query":"total amount","mode":"keyword"}' -Encoding ascii
curl.exe -X POST -H "Content-Type: application/json" --data-binary "@$env:TEMP\search.json" http://127.0.0.1:8000/api/search
```

```json
[{"document_id":"5b0c…","original_filename":"invoice.pdf","page_number":1,"chunk_index":0,"chunk_text":"Total amount 110.00 …","score":0.873}]
```

**Chat**

```powershell
Set-Content -Path "$env:TEMP\chat.json" -Value '{"question":"What is the invoice total?"}' -Encoding ascii
curl.exe -X POST -H "Content-Type: application/json" --data-binary "@$env:TEMP\chat.json" http://127.0.0.1:8000/api/chat
```

```json
{"answer":"The total is 110.00.","citations":[{"document_id":"5b0c…","original_filename":"invoice.pdf","page_number":1}],"conversation_id":"9e1f…"}
```

When the documents do not hold the answer, `answer` is exactly `The documents do not contain the answer.` and `citations` is `[]` (still HTTP 200).

Full request and response schemas, the complete error-code table, validation rules per endpoint and the settings table are in [api.md](api.md).

## 10. Troubleshooting

Each row gives the symptom, the cause and the fix. Error codes and messages are the real ones from the code.

### 10.1 Startup and configuration

| Symptom | Cause | Fix |
|---|---|---|
| Backend exits at once and prints a list such as `OLLAMA_MODEL: …` | `load_settings_or_exit` found invalid settings and exits with code 1. `OLLAMA_MODEL` has no default, and the template holds a placeholder | Read the printed line (it names the variable), edit `backend/.env`, start again. Set `OLLAMA_MODEL=qwen3:4b-instruct` |
| "set exactly one of QDRANT_URL or QDRANT_LOCAL_PATH" | Both are set, or both are empty | Embedded mode: leave `QDRANT_URL` empty and keep `QDRANT_LOCAL_PATH=./data/qdrant`. Server mode: set only `QDRANT_URL` |
| "CORS_ALLOWED_ORIGINS must list explicit origins and must not contain '*'" | A wildcard or an empty list | List exact origins, for example `http://localhost:5173,http://127.0.0.1:5173` |
| "API_AUTH_TOKEN must be set when REMOTE_MODE=true"; "REMOTE_MODE must be 'true' or 'false'" | Remote mode without a token, or a value like `1` or `yes` | Set a long random token, or set `REMOTE_MODE=false` |
| Backend starts but the database is empty or errors say a table does not exist; the log warns that the startup sweep was skipped | Migrations were never applied | `.\.venv\Scripts\alembic.exe upgrade head` from `backend/`, then restart. Run it from `backend/`, because `DATABASE_URL` is relative |
| `alembic` fails with "No such file" or cannot find `alembic.ini` | Wrong folder or venv | `cd "d:\DocuMind AI\backend"` and call `.\.venv\Scripts\alembic.exe` |
| Port 8000 is busy ("only one usage of each socket address") | An old backend is still running | Section 7.10 (`Get-NetTCPConnection -LocalPort 8000`, `Stop-Process`), or start with `--port 8001` and set `VITE_API_BASE_URL` and the CORS origins |
| `WinError 127` when importing paddle | Import order on Windows (D-TORCH-FIRST) | The app already imports torch first. Keep that order in any new entry point |
| Activating the venv is blocked | PowerShell execution policy | Call `.\.venv\Scripts\python.exe` directly |
| Paths with spaces fail | Unquoted path | Quote every path in PowerShell |
| `curl` behaves oddly | `curl` is an alias of `Invoke-WebRequest` | Use `curl.exe` |
| CRLF or LF diffs | `.gitattributes` sets LF (CRLF for `*.ps1`) | Do not convert line endings by hand |

### 10.2 Frontend, network and CORS

| Symptom | Cause | Fix |
|---|---|---|
| Pages show a network error banner; the browser console shows a CORS error | The backend is not running, the browser origin is not in `CORS_ALLOWED_ORIGINS`, or `VITE_API_BASE_URL` points to the wrong host or port | Check `curl.exe http://127.0.0.1:8000/api/health`. Open the app at an origin listed in `CORS_ALLOWED_ORIGINS` (`http://localhost:5173`). Restart the backend after editing `.env`, and restart `npm run dev` after editing `.env.local` |
| Every call returns 401 `AUTH_REQUIRED` | `API_AUTH_TOKEN` is set | Use **API token** in the navigation and enter the token, or empty the token for local use |
| The chat request times out in the browser before the server answers | `VITE_CHAT_TIMEOUT_MS` is smaller than `CHAT_TIMEOUT_S` | Keep it at `CHAT_TIMEOUT_S` plus 10 s (default 70000) |
| Port 5173 is taken | Another Vite server | Stop it, or let Vite choose another port and add that origin to `CORS_ALLOWED_ORIGINS` |

### 10.3 Ollama and models

| Symptom | Cause | Fix |
|---|---|---|
| `/api/health` shows `"ollama":"unavailable"` (status `degraded`); jobs fail at classification or extraction; chat gives 502 `LLM_UNAVAILABLE` | Ollama is not running, `OLLAMA_BASE_URL` is wrong, or the model is not pulled | Start Ollama, run `ollama list`, run `ollama pull qwen3:4b-instruct`, then press **Retry** on failed documents |
| Chat gives 502 `LLM_UNAVAILABLE` only while a document is processing | One Ollama instance serves requests one after another, so chat can wait past `CHAT_TIMEOUT_S` | Ask again when processing is done |
| First model call is slow | The model loads into memory. The backend warms it in a background thread at start | Wait; later calls are faster (`OLLAMA_KEEP_ALIVE=30m`) |
| Model or embedder download fails, or the app reports it cannot load a model | `OFFLINE_MODE=true` blocks downloads at run time and the models were never downloaded | Run once: `.\.venv\Scripts\python.exe scripts\download_models.py --allow-online`. Keep `OFFLINE_MODE=true` afterwards. In Docker, download into the `model_cache` volume |
| OCR job fails with "OCR worker did not start within 180 s" (or "exited during startup") | The OCR worker process loads PaddleOCR (about 20 s normally). `STARTUP_TIMEOUT_S` is 180 s in `ocr_worker.py` and is not a setting. A slow disk, missing models or a low-memory machine can exceed it | Run the model download (above), close heavy programs, then **Retry**. The startup wait is also capped by the remaining job budget |
| OCR error `OcrTimeoutError` on a page | The page took longer than `OCR_PAGE_TIMEOUT_S` (60 s); the worker is killed and restarts for the next page | Raise `OCR_PAGE_TIMEOUT_S` and `JOB_BUDGET_S`, then **Retry** |

### 10.4 Qdrant and search

| Symptom | Cause | Fix |
|---|---|---|
| Search or chat returns 503 `SEARCH_UNAVAILABLE`; health shows `"vector_store":"unavailable"` | The embedder or Qdrant failed or timed out (`VECTOR_TIMEOUT_S`). There is no automatic fallback to keyword search | Use mode `keyword` meanwhile (it reads SQLite only). Fix the cause below and retry |
| Embedded Qdrant error about the storage folder being "already accessed by another instance" | A second process (a second uvicorn, `--workers`, or a leftover process) opened `QDRANT_LOCAL_PATH` | Run one backend. Stop leftovers (section 7.10) |
| Server mode: connection refused on port 6333, or port 6333 is in use | Qdrant container not running, or another program holds 6333 | Start the Compose stack, or set `DOCUMIND_QDRANT_PORT` (see [../deployment/README.md](../deployment/README.md)). Native runs need no Qdrant server |
| Semantic or hybrid search finds nothing for a new document | `index_status` is `not_indexed` or `failed` | Open `GET /api/documents/{id}`. After `failed`, press **Retry** (resumes at indexing) or **Run OCR again**. Keyword search still works |
| Search returns 422 `VALIDATION_ERROR` | Empty or blank query, longer than 1,000 characters, or a bad `mode` | Fix the field named in `error.fields` |

### 10.5 Upload errors

| Symptom | Cause | Fix |
|---|---|---|
| 400 `UNSUPPORTED_FILE_TYPE` | Not a PDF, JPEG or PNG. Extension and content (magic bytes) are both checked | Convert the file |
| 400 `EMPTY_FILE` | Zero bytes or no `file` part | Select a real file. With curl use `-F "file=@path"` |
| 413 `FILE_TOO_LARGE` | Larger than `MAX_UPLOAD_MB` (25) | Reduce the file or raise `MAX_UPLOAD_MB` |
| 422 `PDF_TOO_MANY_PAGES`, `PDF_ENCRYPTED`, `PDF_CORRUPT` | More than `MAX_PDF_PAGES` (100) pages; password-protected; unreadable | Split the PDF, remove the password, or re-export the file |
| 429 `QUEUE_FULL` | `MAX_QUEUED_JOBS` (20) jobs wait | Wait for jobs to finish and upload again |
| 503 `INSUFFICIENT_RESOURCES` | Free disk below `MIN_FREE_DISK_GB` (5) or total RAM below `MIN_TOTAL_RAM_GB` (8) | Free disk space. On an 8 GB machine lower `MIN_TOTAL_RAM_GB` knowingly |
| Upload returns 200 and nothing runs | Duplicate file (same SHA-256). The existing document is returned | Open the existing document, or delete it first |

### 10.6 Slow processing, failures and recovery

| Symptom | Cause | Fix |
|---|---|---|
| OCR takes 25 to 40 s per page; extraction takes minutes | CPU-only machine. See measurements in [spikes/performance.md](spikes/performance.md) | Normal. Use 1 to 2 page synthetic documents |
| Document `FAILED` with `failed_stage` `ocr` or `extraction` and a timeout in `last_error`; or the job message "Job budget of N s exceeded" or "Job exceeded the N-minute budget" | Dense pages or very long line-item lists exceed `OCR_PAGE_TIMEOUT_S`, `EXTRACT_TIMEOUT_S` (300) or `JOB_BUDGET_S` (1800). D-CPU-TIMEOUTS already raised these defaults | Raise the three settings in `backend/.env`, restart, press **Retry** |
| Document `FAILED`, `last_error` "Job made no progress for 720 s" | The watchdog (checks every 30 s) found a running job without a heartbeat for `STUCK_JOB_S` | Press **Retry**. If it repeats, check that Ollama is responsive |
| Document `FAILED`, `last_error` "Interrupted by backend restart" | The backend stopped while the job ran. The startup sweep fails unfinished jobs (it requeues jobs of `PENDING` documents) | Press **Retry** |
| **Retry** gives 409 `CONFLICT` | The document is not `FAILED`, or another request already started it | Reload the page. Use **Run OCR again** or **Extract** to re-run a finished document |
| Retry keeps failing at the same stage | The cause is not fixed (Ollama down, model missing, text too long) | Fix the cause, then Retry. Retry resumes at `failed_stage` and does not redo earlier stages |
| Chat answers `The documents do not contain the answer.` | Retrieval found no chunk, or the model cited no valid chunk. The question may be outside the documents, the document may not be indexed, or the wording differs | Check the document is `indexed` (`GET /api/documents/{id}`) and has OCR text. Ask with words that appear in the document. Try the search panel first |
| Extraction `invalid` or `failed` and status `NEEDS_REVIEW` | The model's JSON did not match the schema, or two attempts gave no JSON object. This is a result, not an error | Fix the fields in the Review Center, or use **Extract as this type**. Long text is truncated to fit `OLLAMA_NUM_CTX` (known risk OI-24; see `error_details`) |
| Review gives 422 with `fields` | A corrected value fails the strict schema, or an acknowledgement is not allowed (only `duplicate` can be acknowledged) | Read `error.fields`; the form shows them beside the fields |
| Delete gives 409 | The document is `PROCESSING` | Wait for the job to end (or the watchdog to fail it), then delete |
| Docker volumes on Windows | SQLite and Qdrant data should live in named volumes, not Windows bind mounts | See [../deployment/README.md](../deployment/README.md) |

## 11. Interview preparation

### Key decisions

All are in [decisions.md](decisions.md). The ones you hit first:

- D-STATUS-GUARD and D-05: one status writer and a Transition_Table.
- D-ESCALATE and D-REVIEW-REASON: one pure `decide_escalation`; `NEEDS_REVIEW` is a review reason, `FAILED` is a technical error.
- D-RETRY: retry resumes at `failed_stage`.
- D-LENIENT: store what the model returned, apply strict schemas only for approval.
- D-22 and D-INDEX-OCR: always OCR, index OCR text only.
- D-26: embedded Qdrant; D-CHUNK-500: 500-character chunks for a 256-token embedder.
- D-PADDLE and D-TORCH-FIRST: PaddleOCR settings; import torch before paddle on Windows.
- D-CPU-TIMEOUTS: raised timeouts for CPU-only machines.
- D-AXIOS: Axios only inside `api.ts`.
- Known risks: OI-24 (truncation), OI-53 (stale reviewed data), OI-PARALLEL, D-ESCALATION-BUDGET.

### Decisions explained

**Local-first.** Documents contain money, names and contract terms, so nothing is sent to a cloud service. OCR (PaddleOCR), the LLM (Ollama), embeddings (sentence-transformers) and the vector store (embedded Qdrant) all run on the user's machine, and no paid API is needed. The price is speed on CPU (section 10.6) and a one-time model download. `OFFLINE_MODE=true` makes the no-network rule the default (`app/core/offline.py`).

**Hybrid search, not vector-only.** Keyword search (SQLite FTS5 with BM25) is exact: it finds an invoice number such as `INV-1001`, which embeddings blur. Semantic search finds meaning ("cloud hosting agreement") when the words differ. `HybridRetriever` in `services/ai/retrieve.py` (called by `search_service.py`) combines both, and keyword mode needs no vector store, so it still works when Qdrant is down. Chat retrieval uses hybrid search (`rag_service.py`, five chunks).

**Deterministic validation, not trusting the LLM.** A small model can invent a total or a date. `services/ai/validate.py` checks the extracted JSON with plain code: required fields, dates, numbers, duplicates and (invoices) that line items add up to the total. The same input always gives the same result, it can be unit-tested, and the LLM never decides whether data is "valid".

**Human in the loop.** The system escalates instead of guessing: low classification confidence, an unknown type, empty OCR text, invalid extraction or a failed rule send the document to `NEEDS_REVIEW` (`decide_escalation` in `services/ai/agent.py`). A person corrects or approves it in the Review Center. Corrections are stored in `review_records` and never overwrite the model output in `extraction_records` (D-LENIENT), so the original is auditable.

**Workflow orchestration.** `SimpleAgent` (`services/ai/agent.py`) picks the next stage from the stages already done, and `run_agent` (`services/agent_runner.py`) runs them. The order is fixed and the decision is a small rule table. LangGraph was not adopted (D-AGENT-LANGGRAPH) because it would add a large dependency for a linear pipeline with one decision. The agent sits behind the `WorkflowAgent` Protocol, so a different one can be swapped in later.

**Retries and recovery.** There is one retry mechanism: `run_stage_with_retry` in `stage_executor.py` (up to 3 retries per stage, waits 1, 2 and 4 s, never for a `PermanentStageError`). It is bounded by a job budget (`JOB_BUDGET_S`), a per-stage timeout and a heartbeat. Three safety nets sit around it. The `JobWatchdog` fails jobs past the deadline or silent for `STUCK_JOB_S`. Fencing (`fenced_write`) discards a late worker's writes after the watchdog failed the job. The startup sweep (`JobRunner.startup_sweep`) fails jobs left over from a crash. The user presses **Retry** (`retry_service.start_retry`), which starts a new job at `failed_stage` and skips the finished stages.

**Security and privacy.**
- Upload validation (`core/security.py`, `upload_service.py`): extension plus magic-byte sniffing (`sniff_mime`), size limit, page limit, encrypted and corrupt PDF detection, SHA-256 duplicate check, disk and RAM gate.
- Filename sanitisation: `sanitize_filename` cleans the display name, and the file on disk is named `<uuid4>.<ext>` (`new_storage_name`), so a user-supplied name never becomes a path.
- Bearer auth: optional `API_AUTH_TOKEN`, compared with `hmac.compare_digest`, same 401 for every failure, no loopback exemption.
- Loopback only: the documented start command uses `--host 127.0.0.1`, and Compose binds ports to `127.0.0.1`. CORS lists explicit origins, never `*`.
- Offline flags: `apply_offline_env` stops model downloads and telemetry.
- Log redaction: `core/logging.py` replaces content keys (`extracted_text`, `question`, `answer`, `prompt` and more) with `<redacted>`.
- No secrets in the repository: `.env` is gitignored, templates hold placeholders, and `tests/unit/test_secrets_in_repo.py` checks it.

**Testing strategy and traceability.** Unit, integration (real SQLite), API (`TestClient` with fakes), Hypothesis property tests, live tests (`-m live`) and Vitest for the frontend (appendix A). Fakes implement the same Protocols as the real providers, so the default suite needs no models. Guards reject skipped tests and enforce the layout and docs. [traceability.md](traceability.md) maps each requirement criterion to test ids, and `scripts\check_traceability.py` checks the mapping.

### Limitations and future improvements

From [architecture.md](architecture.md) section 12 (known limitations) and the findings in section 4.14:

| Limitation | Detail | Possible improvement |
|---|---|---|
| CPU speed | About 27 s per OCR page and about 5.4 tokens per second for the LLM. Long invoices can exceed `EXTRACT_TIMEOUT_S` and the job budget ([spikes/performance.md](spikes/performance.md)) | Chunked line-item extraction, a faster model or a GPU |
| `CLASSIFY_TIMEOUT_S` is unused | Classification is limited only by the stage timeout (the job budget) | Wire the setting into the classification call |
| OI-24 truncation | OCR text longer than the context (`OLLAMA_NUM_CTX` minus 1024 output tokens) is cut, so the tail is never seen. The cut is noted in `error_details` | Split long text and merge results |
| OI-53 stale review | Validation input is the latest reviewer-corrected data even if a newer re-extraction exists | Prefer the newer record, or clear the review on re-extraction |
| OI-PARALLEL | `OLLAMA_NUM_PARALLEL` is not measured, so chat can wait behind extraction | Measure and tune |
| No keyword fallback | Semantic and hybrid search and chat return `SEARCH_UNAVAILABLE` when Qdrant or the embedder fails | Fall back to keyword results |
| One agent | `pipeline._run` always builds `SimpleAgent`; `Stages.agent` is not read | Read the injected agent |
| No LLM heartbeat | One long model call sends no heartbeat, so `STUCK_JOB_S` must exceed two extraction calls | Stream tokens and beat on each |
| Hung worker thread (OI-46) | A thread that never returns keeps its pool slot until restart | Run stages in killable processes |
| Escalation budget (D-ESCALATION-BUDGET) | The 5 s budget is logged, not enforced | Enforce or relax the requirement |
| `VECTOR_TIMEOUT_S` in embedded mode | The client does not enforce it; the retriever stops waiting and returns 503 | Use server mode when timing matters |
| Docker | The recorded smoke run failed because Docker Desktop was unavailable, so Compose is unverified on this machine ([spikes/docker-smoke.md](spikes/docker-smoke.md)) | Re-run `deployment\scripts\smoke.ps1` |
| Single user, no audit screen | No user accounts, and the audit trail has no endpoint or page | Add roles and an audit view |

### Likely interview questions

1. **Why is the status written in only one place?** `StatusTransitionService.transition` (`services/status_service.py`) is the only writer of `documents.status`. It checks `TRANSITIONS`, uses a compare-and-set update (`WHERE status = current`) so two requests cannot both win, and writes an `audit_log` row in the same transaction.
2. **How does the app decide that a document needs human review?** `decide_escalation` in `services/ai/agent.py` is one pure function called once per run. It returns a review reason (`low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`) or nothing. `pipeline._decide` then moves the document to `NEEDS_REVIEW` or `COMPLETED`.
3. **What happens if the backend crashes in the middle of a job?** On the next start, `bootstrap/startup_sweep.py` calls `JobRunner.startup_sweep`. It requeues jobs of `PENDING` documents and fails the rest with "Interrupted by backend restart". The user presses Retry.
4. **How does Retry avoid repeating finished work?** `retry_service.start_retry` creates a job whose `start_stage` is the document's `failed_stage`. `run_agent` computes the stages before it as done, so the agent skips them. Migration `0007_job_start_stages` widened the CHECK constraint for this.
5. **Why is OCR run in a separate process?** `services/ocr_worker.py` keeps one persistent worker so PaddleOCR loads once, and it can kill the process when a page exceeds `OCR_PAGE_TIMEOUT_S`. A thread cannot be killed safely (D-OCR-WORKER).
6. **How is a stuck job detected, and what stops a late worker from overwriting the result?** `JobWatchdog.tick` fails running jobs past `deadline_at` or without a heartbeat for `STUCK_JOB_S`. `fenced_write` in `stage_executor.py` commits only while the job is still `running`, so the late worker's write is dropped.
7. **Why does chat sometimes answer "The documents do not contain the answer."?** `rag_service.py` retrieves five chunks. With no chunks, or no valid citation in the model's reply, it returns `REFUSAL_TEXT` from `services/ai/rag.py` with no citations. This prevents answers that are not grounded in a source page.
8. **How does hybrid search combine the two rankings?** `HybridRetriever` (`services/ai/retrieve.py`, called by `services/search_service.py`) takes the FTS5 BM25 candidates and the Qdrant candidates, matches them by document and chunk index, and scores each as 0.5 x keyword + 0.5 x semantic (a missing part counts 0). At most 10 hits are returned. The scoring description is in [architecture.md](architecture.md) section 8.
9. **Why store LLM output leniently?** `schemas/invoice.py` has a Lenient model (keeps whatever the model returned) and a Strict model. Only review approval needs strict data (D-LENIENT), so a slightly wrong output is still shown to the reviewer instead of being lost.
10. **How do you swap in a fake OCR or LLM for tests?** Providers implement Protocols in `services/ai/`. `create_app(stages=Stages(ocr=fake, ...))` in `main.py` overrides the bootstrap singleton through the `get_*` functions in `dependencies.py`. The fakes are in `tests/fixtures/fakes.py`.
11. **How is the frontend kept simple and safe?** All HTTP goes through `frontend/src/services/api.ts` (D-AXIOS), enforced by `apiModuleRule.test.ts`. Polling lives in `hooks/usePolling.ts`. Server errors become `ApiError` objects with `code` and `fields`.
12. **How do you prove a requirement is tested?** Every acceptance criterion has a row in [traceability.md](traceability.md) with test ids. `scripts\check_traceability.py --phase N` fails if a row has no test, and each property test file names the requirements it validates.

## 12. Learning priority

Study in this order. It follows the real flow of a request, from startup to the tests. Paths are under `backend/` unless noted. Read [architecture.md](architecture.md) first for the big picture. Budget about 30 to 60 minutes per step.

| Step | Files | What to look for |
|---|---|---|
| 1. Settings and app start | `app/config.py`, `app/main.py`, `app/bootstrap/__init__.py`, `app/core/offline.py` | The five required settings and the two cross-checks (`_cross_checks`). `create_app`, the `lifespan` order (offline env, logging, engine, `register_all`), the lazy `app` for uvicorn. How CORS is set |
| 2. Routing, auth, errors | `app/api/registry.py`, `app/core/security.py`, `app/core/errors.py`, `app/dependencies.py` | Every `routes_*.py` is auto-registered. Only health is public. The single error envelope. `get_db` gives one session per request |
| 3. Upload route and service | `app/api/routes_documents.py` (`upload_document`), `app/services/upload_service.py`, `app/services/resource_gate.py` | The gate order (resources 503, queue 429, then file checks). Streaming hash, magic-byte check, page count, duplicate (200 versus 201), then the job is enqueued after the commit |
| 4. Job runner, executor, agent | `app/services/job_runner.py`, `stage_executor.py`, `agent_runner.py`, `pipeline.py`, `job_watchdog.py`, `status_service.py`, `app/services/ai/agent.py` | `claim`, `startup_sweep`, `run_stage_with_retry` (retries, timeout, heartbeat, budget, `fenced_write`), the `run_agent` loop, `SimpleAgent.next_stage`, `decide_escalation`, the `TRANSITIONS` table |
| 5. The stages, in order | `app/services/stages/preprocessing.py`, `ocr.py`, `indexing.py`, `classification.py`, `extraction.py`, `validation.py`, plus `base.py` | What each reads and writes, which exceptions are permanent versus retried, and how it reports progress (`heartbeat`) |
| 6. AI modules | `app/services/preprocessing/` (`render.py`, `steps.py`), `ai/paddle_ocr.py`, `ocr_worker.py`, `ai/ollama_client.py`, `ai/classify.py`, `ai/extract.py`, `ai/validate.py`, `ai/embed.py`, `ai/prompts/` | Protocols versus implementations. The OCR worker process. JSON repair re-prompt in extraction. Lenient versus Strict schemas (`app/schemas/`). The validation rules |
| 7. Search and RAG | `app/services/chunking.py`, `indexing_service.py`, `ai/retrieve.py`, `search_service.py`, `ai/rag.py`, `rag_service.py` | 500-character chunks, FTS5 plus Qdrant, the 0.5 / 0.5 hybrid score, `REFUSAL_TEXT`, `map_citations`, what is stored in `chat_*` tables |
| 8. Review, retry, delete | `review_service.py`, `retry_service.py`, `reset_service.py`, `document_service.py`, `deletion_registry.py` | Corrections never overwrite the extraction. `start_retry` uses `failed_stage`. The delete order |
| 9. Database | `app/db/session.py`, `app/models/`, `app/repositories/`, `app/db/migrations/versions/` | Pragmas (WAL, foreign keys), the partial unique index `ux_jobs_active`, the FTS5 triggers. Read [database.md](database.md) beside it |
| 10. Frontend | `frontend/src/services/api.ts`, `types.ts`, `hooks/usePolling.ts`, `useAsync.ts`, `useChat.ts`, `pages/Documents.tsx`, `DocumentDetails.tsx`, `ReviewCenter.tsx`, `Chat.tsx`, `components/documents/SearchPanel.tsx`, `components/chat/CitationList.tsx` | One module owns HTTP. How errors become `ApiError`. Polling stops on final statuses. The `?page=` highlight. Error text per code |
| 11. Tests | `tests/fixtures/fakes.py`, `tests/conftest.py`, `tests/unit/test_status_service*.py` (and its neighbours), `tests/integration/`, `tests/api/`, one file in `tests/property/`, `tests/unit/test_layout.py`, `test_docs.py`, `frontend/src/**/*.test.tsx` | Fakes implement the Protocols. A property test names the requirement it validates. Guards for layout, docs and no-skip. Then [traceability.md](traceability.md) |

Reference reading alongside: [api.md](api.md) for endpoints, [decisions.md](decisions.md) for the reasons, [spikes/README.md](spikes/README.md) for the measurements.

## 13. Appendix

### A. Testing strategy

| Type | Where | Notes |
|---|---|---|
| Unit | `tests/unit/` | Pure functions, settings, docs and layout guards |
| Integration | `tests/integration/` | Real SQLite (temporary), repositories, stages, runner, recovery scenarios, migrations |
| API | `tests/api/` | FastAPI `TestClient` with fakes |
| Property | `tests/property/` | Hypothesis; strategies in `tests/fixtures/strategies.py`. Each file cites a design property and the requirements it validates |
| Live | `tests/live/` | `-m live`; real PaddleOCR, Ollama and the embedder. Deselected by default through `addopts` in `pytest.ini` |
| Frontend | `frontend/src/**/*.test.ts(x)` | Vitest and Testing Library. Run `npm run test -- --run` |

- Fakes live in `tests/fixtures/fakes.py`, so the default suite needs no PaddleOCR, Ollama or Qdrant. Do not mock to make a test pass; use a fake that implements the Protocol.
- No-skip guards: `tests/unit/test_no_skip_xfail.py` rejects `skip`, `skipif`, `xfail` and `importorskip` in backend tests, and `frontend/src/noSkip.test.ts` does the same for the frontend. A test that cannot run is a failing test.
- Other source-scan guards: `frontend/src/apiModuleRule.test.ts` (only `api.ts` may use Axios or `fetch`), `tests/unit/test_secrets_in_repo.py`, `tests/unit/test_layout.py`, `tests/unit/test_docs.py`.
- Traceability: [traceability.md](traceability.md) maps every requirement criterion to test ids. Check it with `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase N`. Add the test id to the row when you add a test.
- Run a subset while developing, for example `.\.venv\Scripts\python.exe -m pytest -q tests\unit`. The full suite takes tens of minutes.

### B. Phase gates and checkpoints

Work is organised in phases from `.kiro/specs/documind-ai/tasks.md`. Each phase ends with a checkpoint task (10, 20, 29, 35, 43, 49, 54, 61). The next phase starts only after the user approves the checkpoint (D-PHASE-GATE). At a checkpoint:

1. Run the full backend suite, the live tests, the frontend tests and the build.
2. Run `scripts\check_traceability.py --phase N` for the phase.
3. Present the results and record `Checkpoint N: APPROVED <date>` with the verification summary in section 6 of [decisions.md](decisions.md), or record the requested changes.

Record new decisions, departures from the design and open items in [decisions.md](decisions.md), and record each dependency in [licenses.md](licenses.md) (no AGPL).

### C. First-time setup checklist

Tick each box in order. Commands are in section 7.

- [ ] Python 3.11 is installed (`py -3.11 --version`).
- [ ] Node.js LTS is installed (`node --version`, `npm --version`).
- [ ] Ollama is installed and running (`ollama list` works).
- [ ] The model is pulled (`ollama pull qwen3:4b-instruct`) and appears in `ollama list`.
- [ ] The backend venv exists (`py -3.11 -m venv .venv` in `backend/`).
- [ ] Python packages are installed (`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`).
- [ ] Embedding and OCR models are downloaded (`.\.venv\Scripts\python.exe scripts\download_models.py --allow-online`).
- [ ] `backend\.env` exists (copied from `.env.example`) and `OLLAMA_MODEL=qwen3:4b-instruct` is set.
- [ ] Exactly one of `QDRANT_URL` and `QDRANT_LOCAL_PATH` is set (the template uses the embedded path).
- [ ] The database is migrated (`.\.venv\Scripts\alembic.exe upgrade head`).
- [ ] Frontend packages are installed (`npm install` in `frontend/`) and `.env.local` is copied from `.env.example`.
- [ ] The backend starts and `curl.exe http://127.0.0.1:8000/api/health` shows all four services `available`.
- [ ] `npm run dev` starts and http://localhost:5173 shows the Dashboard with zero documents.

### D. End-to-end demonstration checklist

Use small synthetic documents of 1 to 2 pages (for example a made-up invoice with 3 line items, and a one-page contract). Never use real personal or financial data. On a CPU expect about 25 to 40 s per OCR page and several minutes for extraction, so a one-page invoice takes about 3 to 8 minutes in total. The dense or long documents in [spikes/performance.md](spikes/performance.md) can fail on timeouts by design.

- [ ] **Health.** Dashboard, "System health" shows backend, database, Ollama and vector store available. Expected: all four available; counts show zero.
- [ ] **Upload.** Documents page: upload the invoice. Expected: the notice "uploaded. Processing will start shortly." and a new row with status `PENDING`, then `PROCESSING`.
- [ ] **Duplicate.** Upload the same file again. Expected: "was already uploaded. No new processing was started." and no new row.
- [ ] **Upload rejections.** Upload a `.txt` file renamed to `.pdf`, and an empty file. Expected: an "unsupported" message (400) and an "empty" message (400).
- [ ] **Processing and polling.** Open the document. Expected: job status changes without reloading, each stage in turn, ending `COMPLETED` or `NEEDS_REVIEW`.
- [ ] **OCR text and image.** Detail page. Expected: a "Page 1" section with the recognised text and the page image.
- [ ] **Classification.** Expected: "Document type" is `invoice` with a confidence percentage.
- [ ] **Extraction.** Expected: Extraction badge `succeeded` and JSON with vendor, dates, line items and total. `invalid` is also a valid outcome and leads to review.
- [ ] **Validation.** Press **Validate**. Expected: a list of rules with pass or fail. For a wrong total (edit the synthetic invoice so totals do not add up) expect `total_consistency` fail and status `NEEDS_REVIEW` with reason `validation_failed`.
- [ ] **Review.** Review page: select the document, change one field, press **Save corrections**. Expected: "Review submitted; document status is now APPROVED" (or remaining failures are listed).
- [ ] **Approve.** On another `NEEDS_REVIEW` document press **Approve**. Expected: status `APPROVED`.
- [ ] **Search.** Documents page, Search panel: search a word from the invoice in `keyword`, `semantic` and `hybrid` modes. Expected: hits with file name, "Page 1", a score and a snippet. Search for a nonsense word: "No results found."
- [ ] **Chat with citation.** Chat page: "What is the total on the invoice?". Expected: an answer and a link such as `invoice.pdf, page 1`.
- [ ] **Cited page.** Click the citation. Expected: the URL ends with `?page=1` and Page 1 is highlighted.
- [ ] **Refusal.** Ask "What is the capital of France?". Expected: `The documents do not contain the answer.` and the note "Not enough information in your documents to answer this."
- [ ] **Workflow status.** Detail page job panel. Expected: Document status, Job status and the job list. API: `curl.exe http://127.0.0.1:8000/api/documents/<id>/jobs` shows `stage_progress`.
- [ ] **Retry.** Stop Ollama, upload a new synthetic document and wait for `FAILED` (failed stage `classification`). Start Ollama and press **Retry**. Expected: the job resumes at the failed stage and ends `COMPLETED` or `NEEDS_REVIEW`.
- [ ] **Delete.** Press the trash icon, then **Confirm delete**. Expected: the row disappears, search no longer finds its text. Deleting during `PROCESSING` shows the "cannot be deleted yet" message.
- [ ] **Stop.** Press Ctrl+C in both terminals. Expected: `Get-NetTCPConnection -LocalPort 8000 -State Listen` returns nothing.
