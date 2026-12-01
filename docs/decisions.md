# DocuMind AI: Decisions

Single record of decisions, Blueprint departures, dependency justifications and checkpoint approvals (Req 19.5, 20.15). Source of the decision list: `design.md` section 19. Approvals are kept in this file, not in `docs/checkpoints.md`.

## 1. Approved decisions (design section 19)

"Open" rows are still decided by a spike; the resolution (if any) is in section 2.

| ID | Choice | Status |
|---|---|---|
| D-15 | Bounded `ThreadPoolExecutor` (`MAX_CONCURRENT_JOBS`, default 1) over `processing_jobs` rows | Approved |
| D-ASYNC | Long operations return 202 plus polling (`POLL_INTERVAL_MS`, 2 s); chat is synchronous | Approved |
| D-07 | Bounding boxes in `ocr_results.bounding_boxes` JSON, excluded from detail by default | Approved |
| D-08 | `documents.classification_confidence`; `extraction_records.field_confidence` is informational | Approved |
| D-CONF-OWNER | Only classification confidence drives escalation; NULL after reviewer override | Approved |
| D-09 | Extraction field lists per design section 6.3 | Approved |
| D-LENIENT | Lenient models store LLM output; strict schemas only for corrected or approved JSON | Approved |
| D-EXTRACT-CARD | Many extraction rows per document; latest by `created_at` is current | Approved |
| D-05 | Six uppercase statuses with a Transition_Table; boolean `escalated`; `failed_stage`, `last_error`, `review_reason`, `index_status` columns | Approved |
| D-STATUS-GUARD | `StatusTransitionService` is the only status writer | Approved |
| D-ESCALATE | One pure `decide_escalation` in `agent.py` | Approved |
| D-13 | Index OCR text only; NEEDS_REVIEW documents are indexed too | Approved |
| D-06-chat | Persisted `chat_*` tables | Approved |
| D-22 | Always OCR, never the PDF text layer | Approved |
| D-35 | Preprocessing order, 300 DPI, resize cap `OCR_MAX_SIDE_PX` 2600 | Approved |
| D-PDFIUM | pypdfium2 for render, page count, encrypted/corrupt detection, behind `PDFIUM_LOCK` | Approved (replacement) |
| D-PDFIUM-LICENSE | Verify the pypdfium2 and PDFium licenses in a spike | Resolved: verified permissive, `docs/spikes/pypdfium2-license.md` |
| D-PADDLE-OFFLINE | Setting that disables the PaddleOCR connectivity check | Open until spike recorded; see D-PADDLE |
| D-PDF-ENCRYPTED | Isolated `classify_pdfium_error` | Resolved by D-PDF-ERR |
| D-DISPLAY | Separate display copy of page images | Resolved: keep it (`docs/spikes/display-copy.md`) |
| D-MIT | Project license MIT | Approved |
| D-LIMITS | `MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`, streaming checks, new error codes | Approved |
| D-REVIEW-REASON | `documents.review_reason` set only for NEEDS_REVIEW; technical failures are FAILED | Approved |
| D-RETRY | `POST /api/documents/{id}/retry` resumes at `failed_stage` | Approved |
| D-EXTRACT-OVERRIDE | Optional `document_type` on `POST /extract`, only from NEEDS_REVIEW | Approved |
| D-INDEX-ORDER | SQLite chunks and FTS first, then embeddings, then Qdrant; `index_status` last | Approved |
| D-VALIDATE-INPUT | Latest `corrected_json`, else latest `extracted_json`, else 409 | Approved |
| D-QUEUE-429 | HTTP 429 `QUEUE_FULL` for a full queue; 503 for disk and RAM | Approved |
| D-SMOKE | `deployment/scripts/smoke.ps1`, results in `docs/spikes/docker-smoke.md` | Approved; see D-LAYOUT-SMOKE |
| D-ENV-EXAMPLE | `backend/.env.example` and `frontend/.env.example`, none at the root | Approved |
| D-PHASE-GATE | Each phase approved at its checkpoint before the next starts; approvals recorded here | Approved |
| D-42 | Manual magic-byte sniffing and SHA-256 hash | Approved |
| D-RESOURCE-GATE | Free disk 5 GB, total RAM 8 GB (503); queue depth 20 (429) | Approved |
| D-RELPATH | File paths stored relative to `DATA_DIR` | Approved |
| D-INDEX-OCR | Index OCR text only | Approved |
| D-20 | SQLite FTS5 `chunks_fts` for BM25, created by Alembic migration | Approved |
| D-25 | Hybrid weighted sum 0.5/0.5 | Approved |
| D-HYBRID-NORM | Cosine `(s+1)/2`; `-bm25` min-max over top-50 candidates; absent component 0 | Approved |
| D-CITE-1BASED | 1-based citations deduped by `(document_id, page_number)` | Approved |
| dist | Cosine distance | Approved |
| D-OLLAMA-OPTS | `num_ctx`, `temperature 0`, `keep_alive`, `format json`, thinking off, warm-up | Approved |
| D-18 | `OLLAMA_MODEL` has no default, chosen in a spike | Resolved by D-MODEL |
| D-19 | `EMBEDDING_MODEL` has no default, chosen in a spike | Resolved: all-MiniLM-L6-v2 (`docs/spikes/embedding.md`); see D-CHUNK-500 |
| D-26 | Qdrant mode | Resolved by D-26 below |
| D-26b | Docker Desktop eligibility | Closed 2026-11-30: eligible for free use (personal/portfolio), confirmed by the user |
| D-27 | Ollama on the host; optional `ollama` Compose profile | Approved |
| D-COMPOSE | Backend plus Qdrant, named volumes, `opencv-python-headless`, offline flags | Approved (superseded for opencv by D-OPENCV; Compose deferred by D-DOCKER-DEFER) |
| D-CLOUDFLARE | Tunnel and Pages opt-in, with documented limits | Approved |
| D-28 | No LangChain; LangGraph optional | Approved |
| D-01 | Token required whenever `API_AUTH_TOKEN` is set; `REMOTE_MODE` without a token refuses startup | Approved |
| D-16-err | Error envelope `{error:{code,message,fields}}` | Approved |
| D-14-endpoints | Job, job list, page image, chunks, review queue, stats, chat history, OCR trigger endpoints | Approved |
| D-worker | Cloudflare Worker proxy optional, not default | Approved |
| D-OI34-poll | Polling interval 2 s, configurable | Approved |
| D-TESTS | Tests mandatory; no skip or xfail; live tests by marker | Approved |
| D-DB | `busy_timeout` 5000 ms, WAL, `StaticPool` tests, Alembic `render_as_batch`, integer chunk id | Approved |
| D-SETTINGS | pydantic v2 settings, the 12 decided Req 24 settings, `MAX_CONCURRENT_JOBS` only pool name | Approved |

## 2. Decisions recorded in Phase 1

Date: 2026-11-27 (user decisions unless noted).

| ID | Decision | Status |
|---|---|---|
| D-MIT | Project license is MIT. The pypdfium2 license was verified permissive in `docs/spikes/pypdfium2-license.md`. | Approved |
| D-PDFIUM | pypdfium2 (pin `5.15.2` or a verified later version) is the PDF library. | Approved |
| D-LAYOUT-SMOKE | `deployment/scripts/smoke.ps1` is not in the Req 19.4 allow-list. `requirements.md` must be amended to add it. The layout test allows it as one named exception. | Approved; requirements amendment pending |
| D-LAYOUT-DOCKERIGNORE | `backend/.dockerignore` is not in the Req 19.4 allow-list. It keeps `.env`, virtualenvs, `data/`, databases, caches and tests out of the build context and image (Req 18.5, 18.6). `requirements.md` must be amended to add it. The layout test allows it as one named exception. | Approved; requirements amendment pending |
| D-LAYOUT-PROJECT-GUIDE | `docs/PROJECT_GUIDE.md` is a developer handover guide requested by the user (task 59.2). It is not in the Req 19.4 allow-list. `requirements.md` must be amended to add it. The layout test allows it as one named exception. | Approved by the user; requirements amendment pending |
| D-APPROVALS-LOCATION | Checkpoint approvals are kept in this file (section 6), not in `docs/checkpoints.md`. | Approved |
| D-CHUNK-500 | `CHUNK_MAX_CHARS` default changed from 1000 to 500. The embedding model all-MiniLM-L6-v2 has a 256-token limit. The spike `docs/spikes/embedding.md` showed 100% truncation at 1000 and 0% at 500. | Approved |
| D-RAM | `MIN_TOTAL_RAM_GB` stays 8 (minimum). 16 GB is recommended for OCR and a local LLM together. | Approved |
| D-26 | Resolved: Qdrant embedded local mode (`QDRANT_LOCAL_PATH`) for initial development. Docker is not a dependency of the core local application. | Approved |
| D-DOCKER-DEFER | Docker-based testing and containerisation are deferred to a later approved task. Docker Desktop is not troubleshot now. D-26b (Docker Desktop eligibility) was closed on 2026-11-30 (eligible for free use: personal/portfolio). | Approved |
| D-AXIOS | The Phase 1 instruction asks to integrate frontend and backend with Axios. Axios (MIT) is used only inside `frontend/src/services/api.ts`. The single API module rule (Req 12.2) still holds, and the source-scan test forbids `axios` and `fetch(` outside `api.ts`. This replaces the fetch wrapper wording of design section 2 and task 8.1. Blob fetches use axios `responseType: 'blob'`. | Approved |
| D-TORCH-FIRST | From `docs/spikes/combined-env.md`: on Windows, torch (or sentence_transformers) must be imported before paddle, otherwise WinError 127. | Approved |
| D-OPENCV | paddlex pins `opencv-contrib-python==4.10.0.84`. Do not also install `opencv-python-headless`, because both write `cv2`. A Docker image would need `libgl1` and `libglib2.0-0` (deferred). | Approved |
| D-PADDLE | Python 3.11.9, paddlepaddle 3.3.1, paddleocr 3.7.0 (3.x `predict` API), `enable_mkldnn=False`, mobile models, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` (exact string), `OCR_ISOLATE_PROCESS` default on (`docs/spikes/paddleocr.md`). | Approved |
| D-MODEL | `OLLAMA_MODEL=qwen3:4b-instruct` (Apache-2.0), `num_ctx` 8192, think false. | Approved |
| D-DISPLAY | Keep a separate display copy (`docs/spikes/display-copy.md`). | Approved |
| D-PHASE2-DEPS | Installed into `backend\.venv` (Python 3.11.9) in task 14.2 and pinned in `backend/requirements.txt`: paddlepaddle 3.3.1, paddleocr 3.7.0 (paddlex 3.7.2), pypdfium2 5.15.2, Pillow 13.0.0, opencv-contrib-python 4.10.0.84. `pip check` clean. torch and sentence-transformers wait for Phase 5. `OCR_ISOLATE_PROCESS` default changed to `true` per D-PADDLE (`app/config.py`, `.env.example`). | Approved |
| D-PHASE5-DEPS | Installed once into `backend\.venv` in task 36.1 and pinned in `backend/requirements.txt`: torch 2.15.0+cpu (CPU wheel via `--extra-index-url https://download.pytorch.org/whl/cpu`), sentence-transformers 6.3.0 (transformers 5.24.1, tokenizers 0.23.3). `pip check` clean. Paddle and OpenCV untouched. Embedder: `app/services/ai/embed.py` (lazy load, imports torch first per D-TORCH-FIRST); the backend process never imports paddle with `OCR_ISOLATE_PROCESS=true`, and in-process mode imports torch first in `app/bootstrap/ocr.py`. | Approved |
| D-PDF-ERR | `classify_pdfium_error` rule: `err_code` 4 means encrypted, anything else means corrupt (`docs/spikes/pypdfium2-encrypted-pdf.md`). | Approved |
| D-FAULTHANDLER | pypdfium2 prints a harmless access-violation trace at import when pytest's faulthandler plugin is active, which makes the default `pytest -q` noisy and can give a non-zero exit in PowerShell. `backend/pytest.ini` therefore has `addopts = -p no:faulthandler -m "not live"`. Only the pytest plugin is disabled, the application is unchanged. | Approved |
| OI-24 | Known limitation (Phase 3): a document whose OCR text exceeds the model context can lose its tail. `PromptRegistry` (`app/services/ai/prompts/registry.py`) keeps the first `(OLLAMA_NUM_CTX - 1024 output tokens) x 3` characters minus the template size and drops the rest. Extraction records the cut in `extraction_records.error_details` ("OCR text truncated from N to M characters to fit the model context"), and the stage copies a non-success detail to the job's `error_details`. Truncation alone does not change `extraction_status` or the document status. No chunked or map-reduce extraction is planned for the first release. | Approved |

| D-OCR-WORKER | With `OCR_ISOLATE_PROCESS=true` the OCR engine runs in ONE persistent spawned worker (`app/services/ocr_worker.py`, per `docs/spikes/paddleocr.md`). The model loads once inside the worker, bounded by the module constant `STARTUP_TIMEOUT_S = 180` (not a setting, not counted against `OCR_PAGE_TIMEOUT_S`). A page timeout or a crash kills the worker and the next request respawns it. Requests are serialized by a lock. The worker is terminated in the lifespan shutdown. Startup vs watchdog: `STARTUP_TIMEOUT_S` (180 s) is longer than `STUCK_JOB_S` (120 s), so `run_ocr` calls `engine.prepare(heartbeat, interval_s, max_wait_s)`; the worker waits in slices of `min(30, STUCK_JOB_S/4)` s and calls the stage heartbeat (`StageExecutor.heartbeat`) between slices, so `heartbeat_at` stays fresh and `JobWatchdog` does not fail a slow but valid startup. The startup wait is also capped by the remaining job budget (`deadline_at`); if the budget is spent the startup fails cleanly (pages fail with a worker error). A warning is logged if `STARTUP_TIMEOUT_S` exceeds `JOB_BUDGET_S`. The page timeout (`OCR_PAGE_TIMEOUT_S`) is unchanged and does not include startup. | Approved |
| OI-53 | Known risk (Phase 4): the validation input is the latest non-null review `corrected_json`, else the latest non-null extraction `extracted_json` (`select_validation_input`). An older review therefore takes precedence over a newer extraction (for example after a re-extraction), which can validate stale reviewed data. Implemented as written (Req 7.10, 7.11). | Accepted risk |
| D-RAG-TEMPLATE | Phase 6: the `rag_answer` template asks the model for `used_chunk_indices`. The parser also accepts `used_context` as an alias. | Approved |
| D-RAG-CITATIONS | Phase 6: `map_citations` uses 1-based indices, de-duplicates by (document_id, page_number) and caps the result at 5. An answer with no valid citation is replaced by the refusal text "The documents do not contain the answer." | Approved |
| D-RAG-RETRIEVAL | Phase 6: retrieval uses only the current question. Chat history is not evidence. | Approved |
| D-CHAT-404 | Phase 6: an unknown `conversation_id` returns 404. | Approved |
| D-CHAT-HISTORY | Phase 6: `GET /api/chat/history` returns `ChatConversation[]`, following the frontend. `design.md` line 192 declared `getChatHistory(conversationId?): Promise<ChatMessage[]>`. This is a deviation from that signature. | Approved; design.md amendment pending |
| D-CHAT-TS | Phase 6: `chat_repo.add_message_pair` writes strictly monotonic timestamps, so the user and assistant messages keep order when the clock returns the same value (seen on Windows in `test_history_is_chronological_across_pairs`). | Approved |
| D-AGENT-LANGGRAPH | Phase 7 (task 50.6, Req 14.6, 19.5): LangGraph is NOT adopted. `SimpleAgent` (pure `next_stage` in `services/ai/agent.py`) plus `services/agent_runner.py`, which reuses the `StageExecutor` retry, timeout and budget and `StatusTransitionService`, meets Req 14.1 to 14.5. No new dependency, so `docs/licenses.md` needs no change. The `WorkflowAgent` Protocol allows a later `LangGraphAgent` without changing the stage modules. | Approved |
| D-AGENT-COMPLETED | Phase 7: `DocumentState.completed_stages` was added. The agent decides from the stages completed in the current run, not from stored results of earlier runs, so the stage order equals `resume_plan(start_stage)`. Retry treats the stages before `start_stage` as completed and always re-runs `start_stage` onward. | Approved |
| D-AGENT-WIRING | Phase 7: `pipeline._run` delegates to `agent_runner.run_agent` (lazy import to avoid an import cycle). `make_executor` is unchanged. | Approved |
| D-ESCALATION-BUDGET | Phase 7: the 5 s escalation budget (Req 14.3, 14.4) is measured and logged as a warning if exceeded. It is not hard-enforced. | Approved |
| D-TEST-REVIEW-STUB | Phase 7 (checkpoint 54): the stub in `tests/property/test_review_reason_not_error_property.py` used `details=` instead of `message=`. Fixed in the test only; no production change. | Approved |
| OI-CHUNK-ENV | Open item (Phase 7): `tests/unit/test_chunking.py::test_default_limit_is_500` is not hermetic. Its settings fixture relies on `QDRANT_URL` or `QDRANT_LOCAL_PATH` from the environment. Resolved in task 53.2: the fixture now sets `QDRANT_LOCAL_PATH` to a temporary path and unsets `QDRANT_URL`. Test-only change. | Resolved |
| OI-PARALLEL | Open item: `OLLAMA_NUM_PARALLEL` remains unmeasured. | Open |
| D-CPU-TIMEOUTS | Phase 8 (checkpoint 61): code defaults raised for CPU-only machines: `EXTRACT_TIMEOUT_S` 120 to 300, `JOB_BUDGET_S` 600 to 1800, `OCR_PAGE_TIMEOUT_S` 30 to 60 (`app/config.py`, `backend/.env.example`). Evidence (`docs/spikes/performance.md`, run 2026-12-01, Intel Core i5-1335U, 31.7 GB RAM, no GPU, `qwen3:4b-instruct` on CPU): a synthetic 3-page invoice failed at extraction because every attempt exceeded the 120 s `EXTRACT_TIMEOUT_S`, and a synthetic 20-page PDF averaged 28.8 s of OCR per page (548 s for 19 pages, close to the 30 s page timeout) and hit the 600 s budget at page 19 of 20, ending `FAILED`. Consequence: `STUCK_JOB_S` raised 120 to 720. The heartbeat is refreshed at each attempt start and each OCR page, not during an LLM call, and one extraction attempt can make two calls (extraction plus one repair re-prompt) of up to `EXTRACT_TIMEOUT_S` each, so 600 s can pass without a heartbeat; 720 s leaves a margin above that plus the 30 s watchdog interval. `CLASSIFY_TIMEOUT_S`, `INDEX_TIMEOUT_S`, `CHAT_TIMEOUT_S` and the frontend chat timeout (70 s) are unchanged. `STARTUP_TIMEOUT_S` (180 s, D-OCR-WORKER) is now below `STUCK_JOB_S`; its startup heartbeats stay in place. | Approved by the user 2026-11-30 |
| D-WRANGLER | Phase 8 (task 57.2): wrangler is documentation-only. deployment/README.md shows `npx wrangler pages deploy dist` for the optional Cloudflare Pages path (Req 15.4, 15.14). It is not a dependency of any package, and the default setup, tests and smoke script never install or call it. |
| D-QDRANT-PORT-OVERRIDE | Phase 8 (task 56.6): the Qdrant host port in `deployment/docker-compose.yml` is `127.0.0.1:${DOCUMIND_QDRANT_PORT:-6333}:6333`. The default and the loopback binding are unchanged. It exists because another local project's container held 127.0.0.1:6333 during the smoke run. `smoke.ps1` step 5 reads the same variable. The backend still uses `http://qdrant:6333` inside the network. | Approved by the user |

## 3. Deliberate Blueprint departures

1. **pypdfium2 instead of PyMuPDF** (D-PDFIUM): avoids an AGPL or commercial dependency.
2. **Lenient extraction storage, strict validation only at review** (D-LENIENT): users can see and fix invalid model output.
3. **Extra endpoints** (D-14-endpoints, D-RETRY, D-ASYNC):
   - `GET /api/documents/{id}/pages/{page}/image`
   - `POST /api/documents/{id}/retry`
   - `POST /api/documents/{id}/ocr`
   - `GET /api/documents/{id}/jobs`
4. **Extra tables**: `processing_jobs`, `audit_log`, `chat_*` (chat sessions and messages).
5. **Extra `documents` columns**: `failed_stage`, `last_error`, `review_reason`, `index_status`, `escalated`, `classification_confidence` and the others listed in design section 5.
6. **Axios in the Frontend** (D-AXIOS): the API module uses Axios instead of a fetch wrapper.
7. **Qdrant embedded mode and no Docker for the core app** (D-26, D-DOCKER-DEFER).

## 4. Dependency justifications (Req 19.5)

Versions are pinned in the lock or requirements file when the dependency is first installed. This table records the reason.

| Name | Version | Reason |
|---|---|---|
| alembic | 1.20.1 | Schema migrations, including the FTS5 table and triggers; tests build schemas through migrations, not `create_all` (D-20, D-DB) |
| httpx | 0.29.0 | Direct Ollama HTTP calls (no LangChain, D-28) and the FastAPI test client |
| pydantic-settings | 2.16.3 | Typed settings with startup validation (D-SETTINGS) |
| python-multipart | 0.0.34 | Required by FastAPI for multipart file upload |
| hypothesis | 6.170.17 | Property-based tests (D-TESTS) |
| react-router-dom | 7.18.7 | Page routing in the Frontend |
| vitest | 5.1.2 | Frontend unit and source-scan tests |
| React Testing Library | 16.3.3 | Frontend component tests |
| jsdom | 29.1.1 | DOM environment for Vitest |
| psutil | 7.2.2 | Total RAM and free disk checks for the upload resource gate (D-RESOURCE-GATE) |
| jinja2 | 3.1.6 (BSD-3-Clause) | Prompt templates for classification, extraction and chat |
| wrangler | none (documentation-only, never installed) | Cloudflare Worker and Pages instructions in docs only (D-worker, D-CLOUDFLARE) |
| axios | 1.21.1 (MIT) | HTTP client, used only inside `frontend/src/services/api.ts` (D-AXIOS) |

## 5. Pending amendments

- `requirements.md` Req 19.4 allow-list must include `deployment/scripts/smoke.ps1` (D-LAYOUT-SMOKE).
- `requirements.md` Req 19.4 allow-list must include `backend/.dockerignore` (D-LAYOUT-DOCKERIGNORE).
- `requirements.md` Req 19.4 allow-list must include `docs/PROJECT_GUIDE.md` (D-LAYOUT-PROJECT-GUIDE).

## 6. Checkpoint approvals (Req 20.15)

Checkpoint 10: APPROVED 2026-11-29

Phase 1 (Foundation and UI) approved by the user.
Checkpoint 20: APPROVED 2026-11-29
Phase 2 (OCR, PDF and image processing) approved by the user.
Checkpoint 29: APPROVED 2026-11-30

Phase 3 (classification, structured extraction, override, persistent OCR worker) approved by the user. Verification: backend 944 passed, 0 failed, 0 skipped, 5 live tests deselected (27 min 13 s); live tests passed; Phase 3 traceability check passed; the verification run modified no project files. Observations: 166 deprecation warnings; a job-watchdog OperationalError logged during test teardown was not investigated and did not fail any test (non-blocking).

Checkpoint 35: APPROVED 2026-11-30

Phase 4 (deterministic validation, human-in-the-loop review, Review Center) approved under the user's pre-authorisation to record approval when the verification criteria are met. Verification: backend 1061 passed, 0 failed, 0 skipped, 5 live tests deselected (26 min 32 s); frontend 117 tests passed and production build succeeded; Phase 4 traceability check passed; real API smoke (PaddleOCR + qwen3:4b-instruct): an invoice with a wrong total ended NEEDS_REVIEW validation_failed (total_consistency), appeared in the review queue, was corrected through POST /review and became APPROVED with extracted_json unchanged; the verification run created no project files. Observations: 185 deprecation warnings; OI-53 (an older corrected_json takes precedence over a newer re-extraction) remains open; the validation pipeline stage is a no-op when no validator is configured (production always configures one).

Checkpoint 43: APPROVED 2026-11-30

Phase 5 (chunking, local embeddings, embedded Qdrant, FTS5 keyword, semantic and hybrid search, SQLite-first indexing with Retry, search UI) approved under the user's pre-authorisation to record approval when the verification criteria are met. Verification: backend 1189 passed, 0 failed, 0 skipped, 6 live tests deselected (18 min 26 s); live tests 6 passed (real PaddleOCR, Ollama qwen3:4b-instruct, all-MiniLM-L6-v2); frontend 125 tests passed and production build succeeded; Phase 5 traceability check passed; real smoke: an invoice and a contract were indexed (COMPLETED, index_status indexed), keyword 'INV-2024-0101' ranked the invoice first, semantic 'cloud hosting provider agreement' and hybrid 'termination notice' ranked the contract first, OCR re-run did not duplicate chunks or hits, health reported vector_store available, and delete removed all search hits; the verification run created no project files. Observations: 212 deprecation warnings; VECTOR_TIMEOUT_S is not enforced by the Qdrant client in embedded mode (the retriever waits at most that long, then returns 503; the worker thread is not cancelled); a keyword query can return other documents at normalised score 0.0 when they share a token (e.g. '2024'); OI-53 remains open.

Checkpoint 49: APPROVED 2026-11-30

Phase 6 (RAG answers with citations, chat endpoints and history, Chat UI) approved under the user's pre-authorisation to record approval when the verification criteria are met. Verification: backend 1244 passed, 0 failed, 0 skipped, 6 live tests deselected (24 min 26 s; the first run had one flaky failure, test_history_is_chronological_across_pairs, fixed in chat_repo.add_message_pair and rerun clean); live tests 6 passed; frontend 134 tests passed and production build succeeded; Phase 6 traceability check passed; real RAG smoke (qwen3:4b-instruct, PaddleOCR, all-MiniLM-L6-v2, embedded Qdrant under %TEMP%): grounded answers for invoice number and total, contract parties and term, notice period, subtotal and tax, each citing the correct document page 1; out-of-scope questions returned exactly 'The documents do not contain the answer.' with no citations; history was ordered; deleting a document cascaded chat_citations. Observations: 235 deprecation warnings (alembic); OLLAMA_NUM_PARALLEL remains unmeasured; OI-53 remains open.

Checkpoint 54: APPROVED 2026-11-30

Phase 7 (workflow agent: stage routing, NEEDS_REVIEW escalation, failure and Retry resume, review queue) approved under the user's pre-authorisation to record approval when the verification criteria are met. Verification: backend 1372 passed, 0 failed, 0 skipped, 6 live tests deselected (38 min 05 s; the first run had one failure from a test-stub defect in test_review_reason_not_error_property.py, `details=` changed to `message=`, test-only fix, rerun clean); live tests 6 passed; frontend 142 tests passed (19 files) and production build succeeded; Phase 7 traceability check passed; real workflow run (PaddleOCR, qwen3:4b-instruct, all-MiniLM-L6-v2, under %TEMP%): an invoice ran preprocessing, ocr, indexing, classification, extraction, validation and ended COMPLETED; bad totals ended NEEDS_REVIEW (validation_failed, indexed); irrelevant text ended NEEDS_REVIEW (unclassified, extraction and validation skipped, indexed); the review queue listed both; a forced Ollama outage gave FAILED at classification and Retry resumed at classification only and COMPLETED; all audit transitions were valid. Observations: 242 deprecation warnings (alembic); LangGraph not adopted (D-AGENT-LANGGRAPH); OI-CHUNK-ENV resolved (test fixture sets QDRANT_LOCAL_PATH).

Checkpoint 61: APPROVED 2026-11-30

Phase 8 (deployment, evaluation and documentation; final phase) approved under the user's pre-authorisation to record approval when the verification criteria are met. Verification: backend 1455 passed, 0 failed, 0 skipped, 7 live tests deselected, 242 warnings (alembic deprecation) (25 min 14 s); live tests 7 passed, including the Docker smoke wrapper (steps 1-6 PASS with DOCUMIND_QDRANT_PORT=6335 because another local project holds 6333 and 6334); frontend 148 tests passed and production build succeeded; check_traceability.py --phase 8 passed with no planned, TBD or deferred rows; real native end-to-end run on synthetic data passed: 2-page invoice PDF COMPLETED in 239.5 s, receipt PNG and contract JPG COMPLETED, totals mismatch escalated to NEEDS_REVIEW (validation_failed), review rejected an invalid correction with 422 and approved a valid one, hybrid search returned results with document and page, chat gave grounded answers with correct citations and the exact refusal for an out-of-scope question, Retry resumed at classification, delete removed all rows, files and Qdrant points. Security checks passed: 413 oversized upload, 422 over 100 pages, 400 content mismatch, path-traversal filename sanitized, malformed JSON 422, no document content in logs, loopback connections only, offline flags set. OI-46: a typical-density 20-page PDF completed OCR in 754.4 s (34-46 s per page) with no timeouts; dense pages (about 105 s) still exceed the 60 s limit on this CPU. Evaluation on 5 synthetic documents: mean CER 0.0416, WER 0.0038, document type accuracy 1.0, field F1 1.0. D-26b closed: Docker Desktop eligible for free use (personal/portfolio).
