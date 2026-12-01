# DocuMind AI: Project guide (developer handover)

Read [../README.md](../README.md) first for setup and commands. This guide maps the code, explains the flow, and shows how to extend and test it. Commands run in PowerShell from `backend/` unless noted, with `.\.venv\Scripts\python.exe`.

## 1. Where to start reading

1. [architecture.md](architecture.md): components and pipeline.
2. `backend/app/main.py` (app factory) and `backend/app/bootstrap/__init__.py` (startup wiring).
3. `backend/app/api/registry.py`, then `routes_documents.py` (upload, retry, review, validate).
4. `backend/app/services/pipeline.py` and `services/agent_runner.py` (the job run).
5. `backend/app/services/stages/` (one file per stage) and `services/ai/agent.py` (`decide_escalation`).
6. [api.md](api.md) and [database.md](database.md) as references; [decisions.md](decisions.md) for the reasons.

## 2. Repository layout

```text
backend/
  app/
    main.py, config.py, dependencies.py   app factory, Settings, FastAPI dependencies and the Stages bundle
    api/                routes_documents, routes_jobs, routes_review, routes_search, routes_chat,
                        routes_dashboard, routes_health; registry.py mounts them
    bootstrap/          one module per singleton, each with register(app, settings): jobs, ocr, ollama,
                        embedder, vectors, health, watchdog, warmup, startup_sweep
    core/               errors (error envelope), logging, offline env, security (bearer token)
    db/                 session.py, migrations/ (Alembic, versions/0001 to 0009)
    models/             SQLAlchemy tables (document, processing_job, ocr_result, extraction_record,
                        validation_result, review_record, document_chunk, chat, audit_log)
    repositories/       *_repo.py: all SQL access; services call these
    schemas/            pydantic: invoice, receipt, contract (strict), extraction (lenient), review, documents
    services/           upload, document, job, job_runner, job_watchdog, status (the only status writer),
                        retry, review, validation, extraction, indexing, search, rag, health, reset,
                        resource_gate, chunking, pipeline, agent_runner, stage_executor, ocr_worker
      stages/           preprocessing, ocr, indexing, classification, extraction, validation (registered bodies)
      ai/               Protocols and providers: ocr, classify, extract, validate, embed, retrieve, rag, agent,
                        ollama_client, paddle_ocr, prompts/ (jinja2 templates + registry.py)
      preprocessing/    render (pypdfium2), steps, processor, page_store
  scripts/              download_models, evaluate, measure_latency, check_traceability, seed_traceability, metrics
  tests/                unit, integration, api, property, live, validation; fixtures/ (db, fakes, strategies, sample PDFs)
frontend/src/
  pages/                Dashboard, Documents (upload, table, search panel), DocumentDetails, ReviewCenter, Chat
  components/           layout, documents, review, chat, and shared pieces (ErrorBanner, OcrPageViewer, JobStatusPanel)
  services/             api.ts (the only module allowed to call HTTP; a test enforces it), types.ts
  hooks/                usePolling, useAsync, useChat
  config.ts             reads VITE_* settings
deployment/             docker-compose.yml, Dockerfile.backend, scripts/smoke.ps1, README.md
docs/                   this guide, architecture, api, database, decisions, licenses, traceability, evaluation, spikes/
data/                   local data and evaluation samples (gitignored content)
qdrant/                 storage folder placeholder
```

The layout is enforced by `tests/unit/test_layout.py`. Files outside its allow-list fail the suite.

## 3. Request and pipeline flow

| Step | What happens | Key files |
|---|---|---|
| 1. Upload | Resource gate (disk, RAM), queue gate (429 when full), streamed size and magic-byte checks, SHA-256, store file, insert `PENDING` document and a queued job | `api/routes_documents.py`, `services/resource_gate.py`, `services/upload_service.py`, `services/document_service.py` |
| 2. Claim | The bounded pool (`MAX_CONCURRENT_JOBS`) claims the job; status goes to `PROCESSING` through the transition service | `services/job_runner.py`, `services/status_service.py` |
| 3. Run | `pipeline._run` hands over to `run_agent`, which executes stages in order and records `stage_progress` | `services/pipeline.py`, `services/agent_runner.py`, `services/stage_executor.py` |
| 4. Preprocess | pypdfium2 render at 300 DPI, resize cap, display copy | `services/stages/preprocessing.py`, `services/preprocessing/` |
| 5. OCR | PaddleOCR in an isolated worker, per-page timeout | `services/stages/ocr.py`, `services/ai/ocr_stage.py`, `ocr_worker.py`, `paddle_ocr.py` |
| 6. Index | Chunks and FTS rows first, then embeddings, then Qdrant, then `index_status` | `services/stages/indexing.py`, `services/indexing_service.py`, `services/chunking.py` |
| 7. Classify | Ollama JSON classification with a repair re-prompt | `services/stages/classification.py`, `services/ai/classify.py` |
| 8. Extract | Lenient extraction, strict schema check only to choose `succeeded` or `invalid` | `services/stages/extraction.py`, `services/ai/extract.py`, `services/ai/prompts/` |
| 9. Validate | Deterministic rules on reviewed or extracted data | `services/stages/validation.py`, `services/ai/validate.py`, `services/validation_service.py` |
| 10. Decide | `decide_escalation` once per run: `COMPLETED` or `NEEDS_REVIEW` with a review reason | `services/ai/agent.py`, `services/agent_runner.py` |
| Failure | A technical failure ends the run in `FAILED` with `failed_stage`; `POST /retry` resumes there | `services/retry_service.py` |
| Review | Approve or correct a `NEEDS_REVIEW` document; strict-valid data gives `APPROVED` | `api/routes_review.py`, `services/review_service.py` |
| Search and chat | Hybrid retrieval (0.5/0.5), RAG answer with 1-based page citations | `services/search_service.py`, `services/ai/retrieve.py`, `services/rag_service.py`, `services/ai/rag.py` |

All status changes go through `StatusTransitionService` (D-STATUS-GUARD). Do not write `Document.status` anywhere else.

## 4. How to extend

### Add a document type

1. Add the type to `DOCUMENT_TYPES` in `app/models/document.py`, the `DocumentType` Literal in `app/schemas/documents.py`, and the override lists (`EXTRACTABLE_TYPES` and `ExtractRequest` in `routes_documents.py`, `OVERRIDE_TYPES` in `review_service.py` and `review_record.py`, `EXTRACTION_TYPES` and `_STRICT_SCHEMAS` in `prompts/registry.py`, `EXTRACTABLE` in `stages/extraction.py`). The database `CHECK` constraint changes, so add an Alembic migration.
2. Add a strict schema in `app/schemas/<type>.py`. The prompt field list is derived from it.
3. Add `prompts/extract_<type>.jinja2` and the label to the classify prompt (`classify.jinja2`, `classify.py`).
4. Add its rule list to `RuleBasedValidator.RULES` in `ai/validate.py`.
5. Update the frontend types in `services/types.ts` and the review form, then add tests (see section 5).

### Add a validation rule

Write a function `rule(validator, document_id, document_type, data) -> ValidationRuleResult` in `app/services/ai/validate.py`, add it to the lists in `RuleBasedValidator.RULES`, and test it with a unit test and a property test. Rules work on lenient data, must not write to the database, and a rule that raises is recorded as a failure ("cannot run: ...") while the others continue. Keep `details` under 1,000 characters.

### Add a pipeline stage

1. Create `app/services/stages/<name>.py` with `@register_stage("<name>")`. The body is `body(ctx, timeout_s) -> StageOutcome`. `load_stage_modules()` imports every module in the package, so no other registration is needed.
2. Add the name to `STAGES` in `services/job_service.py`, `START_STAGES` and `FAILED_STAGES` (`models/processing_job.py`, `models/document.py`, `schemas/documents.py`), and to `PIPELINE_ORDER` and `resume_plan` (`services/job_service.py`). The `CHECK` constraints need an Alembic migration.
3. If it needs a collaborator, add a Protocol in `services/ai/`, a provider class, a lazy factory in `StageDeps` (`stages/base.py`), and a builder in `bootstrap/jobs.py`. Tests inject a fake through `create_app(stages=Stages(...))` (`app/dependencies.py`).
4. Update `decide_escalation` only if the stage can cause a review.

### Add a provider (OCR, LLM, embedder, vector store)

Providers implement Protocols (`OcrEngine`, `Classifier`, `Extractor`, `Validator`, `Embedder`, `VectorStore`, `Retriever`, `RagGenerator`, `WorkflowAgent`). Add the class, build it in a `bootstrap/<name>.py` module with `register(app, settings)` (modules are discovered automatically, in name order), and read it through the `get_*` dependency in `app/dependencies.py`. The bundle entry wins over the singleton, which is how tests substitute fakes.

## 5. Testing strategy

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

## 6. Phase gates and checkpoints

Work is organised in phases from `.kiro/specs/documind-ai/tasks.md`. Each phase ends with a checkpoint task (10, 20, 29, 35, 43, 49, 54, 61). The next phase starts only after the user approves the checkpoint (D-PHASE-GATE). At a checkpoint:

1. Run the full backend suite, the live tests, the frontend tests and the build.
2. Run `scripts\check_traceability.py --phase N` for the phase.
3. Present the results and record `Checkpoint N: APPROVED <date>` with the verification summary in section 6 of [decisions.md](decisions.md), or record the requested changes.

Record new decisions, departures from the design and open items in [decisions.md](decisions.md), and record each dependency in [licenses.md](licenses.md) (no AGPL).

## 7. Key decisions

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

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `/api/health` reports Ollama unavailable; jobs fail with `LlmUnavailableError` | Ollama is not running or `OLLAMA_BASE_URL` is wrong. Start Ollama, run `ollama list`, and check `OLLAMA_MODEL=qwen3:4b-instruct` was pulled. Then use Retry on the failed documents |
| Model download or load fails offline | `OFFLINE_MODE=true` blocks downloads. Run once: `.\.venv\Scripts\python.exe scripts\download_models.py --allow-online`. In Docker, run it into the `model_cache` volume |
| Startup error about Qdrant settings | Set exactly one of `QDRANT_URL` (server) or `QDRANT_LOCAL_PATH` (embedded). Leave `QDRANT_URL` empty for embedded mode |
| Embedded Qdrant cannot open its folder | Only one process may use `QDRANT_LOCAL_PATH` at a time. Run a single backend process (one uvicorn worker) |
| Extraction or OCR timeouts on CPU | Expected on dense or long documents. Raise `EXTRACT_TIMEOUT_S`, `OCR_PAGE_TIMEOUT_S` and `JOB_BUDGET_S` in `backend/.env`. See [spikes/performance.md](spikes/performance.md) |
| Port 8000 is busy | `Get-NetTCPConnection -LocalPort 8000` shows the owner. Stop it, or start uvicorn with `--port 8001` and set `VITE_API_BASE_URL` (and `CORS_ALLOWED_ORIGINS` if the frontend origin changes) |
| `WinError 127` when importing paddle | Import torch (or sentence-transformers) before paddle (D-TORCH-FIRST). The app does this; keep the order in new entry points |
| Backend exits at start with a settings error | A required variable is missing (`OLLAMA_MODEL` has no default). Read the message, edit `backend/.env` |
| Paths with spaces fail | The workspace path contains a space. Quote every path in PowerShell |
| `curl` behaves oddly | Use `curl.exe`; `curl` is an alias of `Invoke-WebRequest` |
| CRLF or LF diffs | `.gitattributes` sets LF, and CRLF for `*.ps1`. Do not convert line endings by hand |
| Activating the venv is blocked | Call `.\.venv\Scripts\python.exe` directly, not `Activate.ps1` |
| Docker volumes on Windows | Keep SQLite and Qdrant data in named volumes, not Windows bind mounts. See [../deployment/README.md](../deployment/README.md) |
