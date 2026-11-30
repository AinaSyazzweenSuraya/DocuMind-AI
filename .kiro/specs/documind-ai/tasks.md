# Implementation Plan: DocuMind AI

## Overview

This plan implements DocuMind AI in the 8 roadmap phases of requirements.md (Requirements 1 to 24, Open Items OI-01 to OI-54) and follows design.md (sections 1 to 25, all 58 correctness properties). Backend is Python (FastAPI, SQLAlchemy, Pydantic, pytest, Hypothesis). Frontend is TypeScript (React, Vite, Tailwind, Lucide, Vitest). Decisions that shape the tasks:

- Six uppercase statuses (PENDING, PROCESSING, COMPLETED, FAILED, NEEDS_REVIEW, APPROVED). Only `StatusTransitionService` writes `documents.status` (Req 14.10, 14.12). Only the pure `decide_escalation` decides escalation and returns `(escalate, review_reason)` (Req 14.8, 14.9).
- A review reason is not an error. Classification uncertainty (low confidence, unclassified type, empty OCR text), invalid extraction and failed rules end in NEEDS_REVIEW with `review_reason` and never set `failed_stage` or `last_error` (Req 5.4 to 5.10). A technical failure after the automatic retries ends in FAILED with `failed_stage` and `last_error`, including `failed_stage=classification`. `POST /api/documents/{id}/retry` (202, FAILED only, 409 otherwise) resumes at `failed_stage` (Req 23.8 to 23.13).
- `POST /api/documents/{id}/extract` accepts an optional `document_type` override only from NEEDS_REVIEW, in one transaction (audit entry, status NEEDS_REVIEW to PROCESSING, job). `POST /api/documents/{id}/review` works only from NEEDS_REVIEW, otherwise 409 naming the current status (Req 6.11 to 6.14, 8.14, 8.15).
- Indexing writes SQLite chunks and FTS rows in one transaction first, then embeddings, then Qdrant. A Qdrant failure keeps the chunks, sets `index_status=failed`, `failed_stage=indexing` and `last_error`. The indexing Retry reuses the stored chunks. Keyword search never depends on vectors; semantic and hybrid search exclude `index_status=failed` documents (Req 9.3 to 9.11, 10.11, 10.12).
- `POST /api/documents/{id}/validate` validates the latest non-null review `corrected_json`, else the latest extraction `extracted_json`, else returns 409 "no extraction available" (Req 7.10, 7.11).
- Each page has an OCR-input image and a readable display image. The original upload is never changed. `GET /api/documents/{id}/pages/{page}/image` serves the display image by default and `?variant=ocr` the OCR image. The Frontend fetches images as blobs (Req 3.3, 3.7 to 3.11, 12.9).
- OCR, classification, extraction and indexing run as asynchronous jobs on one bounded worker pool sized only by `MAX_CONCURRENT_JOBS`. Trigger endpoints return 202 and the Frontend polls every `VITE_POLL_INTERVAL_MS` (default 2000 ms). `POST /api/chat` is synchronous with `CHAT_TIMEOUT_S`.
- No LangChain. Ollama is called directly with httpx. pypdfium2 replaces PyMuPDF and its license is verified by a spike, never assumed. The project license is MIT, conditional on that spike. Free and local-first, no paid APIs, and no new dependency without a `docs/decisions.md` entry (Req 19.5).
- The Cloudflare Worker, Pages and Tunnel are optional and documentation only. Docker and Compose are verified by static tests plus the real smoke script `deployment/scripts/smoke.ps1` (Req 15.12, 15.13).

## Conventions (apply to every task)

- **Strict checkpoint-first phase ordering (Req 20.14, 20.15).** Kiro MUST stop and ask the user for approval at every checkpoint task and MUST NOT start any task of a later phase until the user has approved the checkpoint and the approval is recorded. Every leaf task of Phase N (N >= 2) other than the checkpoint itself ends its `Depends on` line with `Phase gate: <checkpoint id of Phase N-1>`, and every checkpoint lists every other leaf task of its own phase. Gates: Phase 2 needs checkpoint 10, Phase 3 needs 20, Phase 4 needs 29, Phase 5 needs 35, Phase 6 needs 43, Phase 7 needs 49, Phase 8 needs 54. Phase 8 ends with checkpoint 61. Inside Phase 1, the spike tasks (1.2 to 1.10) precede every task that depends on their result.
- **What a checkpoint requires.** (1) The full backend suite (`cd backend; .\.venv\Scripts\python.exe -m pytest -q`) and the full frontend suite (`cd frontend; npm run test -- --run`) exit 0 with zero failed and zero skipped tests. Deselected `live` tests are not skipped tests. (2) `docs/traceability.md` is updated for the phase and its test ids exist (`backend\scripts\check_traceability.py --phase N`). (3) The spike results relevant to the phase are recorded in `docs/spikes` and indexed in `docs/spikes/README.md`. (4) The docs of the phase are updated. (5) The user's explicit approval, or the requested changes, is recorded in the "Checkpoint approvals" section of `docs/decisions.md` (the location Req 20.15 names; no `docs/checkpoints.md` is created because it is outside the Req 19.4 allow-list).
- **How the ordering is enforced.** (a) The explicit `Phase gate` entries above. (b) Each checkpoint depends on all leaves of its phase. (c) The Task Dependency Graph places each phase in its own contiguous block of waves, and the checkpoint is the last wave of the block. (d) `backend/tests/unit/test_phase_gates.py` (task 3.4) parses this file and fails when a leaf has no `Phase gate`, when a checkpoint omits a leaf of its phase, when a wave holds a leaf of phase N+1 before the checkpoint wave of phase N, or when a leaf of phase N is marked done while the checkpoint of phase N-1 is not marked done or has no approval line in `docs/decisions.md`.
- **One feature, one commit (Req 20.5).** Commit each sub-task with its tests and its `docs/traceability.md` rows (Req 20.13). Message: `feat(<area>): <sub-task title> [task N.M]`.
- **Tests are mandatory (Req 20.1, 20.10).** No `*` markers exist. Every implementation sub-task ships its unit, integration, API and validation tests in the same sub-task. Each correctness property is its own sub-task. A task is done only when its code and tests exist and the full suites are green with zero failed and zero skipped tests (Req 20.2, 20.3). Spike and documentation tasks are verified by recorded evidence plus the docs tests.
- **No skip, ever (Req 20.11, 20.12).** No `skip`, `skipif`, `xfail` or `importorskip` anywhere. Live tests (Ollama, Qdrant, PaddleOCR models, the Docker smoke wrapper) live in `backend/tests/live`, carry `@pytest.mark.live`, are deselected by `addopts = -m "not live"`, run only when selected with `pytest -m live`, and fail with a message naming the missing service or tool. The static Compose tests (task 56.3) stay in the default suite.
- **Spikes first, results cited (Req 20.16).** Results are recorded before the dependent task: `pypdfium2-license.md` (OI-48, 1.3), `paddleocr-connectivity.md` (OI-49, 1.9), `pypdfium2-encrypted-pdf.md` (OI-50, 1.8), `display-copy.md` (OI-51, 1.10), plus `paddleocr.md` (1.2), `model-tag.md` (1.4), `qdrant-mode.md` (1.5), `embedding.md` (1.6), `combined-env.md` (1.7). Each dependent task names the spike file in its text, uses the recorded result, and assumes no behavior.
- **Test layout.** `tests/unit`, `integration`, `api`, `validation`, `property`, `live`; fixtures only in `backend/tests/fixtures` (Req 20.4). Test databases are built by running Alembic to `head`, never by `Base.metadata.create_all`.
- **Fakes have one owner.** Task 12.2 creates `backend/tests/fixtures/fakes.py` (`FakeOcrEngine`, `FakeOllamaClient`, `InMemoryVectorStore`, `FakeEmbedder`, `FakeDuplicateLookup` and fakes of the other stages). Later tasks extend it only.
- **Hypothesis rules.** `@settings(max_examples=100, deadline=None)`, the database built inside the test body with `new_test_db()`, and the comment `# Feature: documind-ai, Property N: <title>` (numbers 1 to 58 as in design.md).
- **Registries avoid shared-file edits.** Routers register through `app/api/registry.py` (task 6.1), singletons through modules in `app/bootstrap/` (task 12.3), and pipeline stage bodies through modules in `app/services/stages/` (task 16.7). A task adds its own module and never edits another task's file in the same wave.
- **Single writers.** Status changes go through `StatusTransitionService`. Escalation is decided by `decide_escalation`. Classifier, Extractor and Validator report results and never set status (scan test in task 11.3).
- **Settings.** The decided settings of Req 24 and every other Backend variable are read in `app/config.py` (task 4.1) and listed with defaults in `backend/.env.example` (task 4.2). Frontend `VITE_*` variables are listed in `frontend/.env.example` (task 8.1). There is no `.env.example` at the repository root. `MAX_CONCURRENT_JOBS` is the only worker-pool name.
- **Dependencies.** Each non-Blueprint dependency (alembic, httpx, pydantic-settings, python-multipart, hypothesis, react-router-dom, vitest, React Testing Library, jsdom, psutil, jinja2, wrangler) gets its `docs/decisions.md` entry in the task that adds it (Req 19.5). `wrangler` is a documentation-only entry and is never installed or required. Versions and licenses go into `docs/licenses.md` before merge (Req 17.3).
- **Layout (Req 19.4).** Allowed outside the Blueprint layout: `docs/spikes`, `docs/licenses.md`, `docs/decisions.md`, `docs/traceability.md`, `backend/scripts`, the alembic folder and configuration, `deployment/README.md`, `frontend/.env.example`. `backend/.env.example` is part of the Blueprint layout. `deployment/scripts/smoke.ps1` is not in that list: task 2.2 records it in `docs/decisions.md` as D-LAYOUT-SMOKE (requirements.md must be amended) and the layout test names it as one constant exception.
- **Logs never contain document content** (design 14.5).
- **PowerShell and Windows.** Run commands from `d:\DocuMind AI` (the path has a space, so quote it). Call `.\.venv\Scripts\python.exe -m pip ...` and `-m pytest ...` directly, not `Activate.ps1`. Use `curl.exe` for multipart, for example `curl.exe -F "file=@sample.pdf" http://127.0.0.1:8000/api/documents/upload`.
- **Polling interval.** The default is 2000 ms (2 seconds), configurable through `VITE_POLL_INTERVAL_MS`. No task uses another default.
- **Cross-phase prerequisites.** Prerequisites from earlier phases are satisfied through the checkpoint chain. A `Depends on` line lists same-phase prerequisites, the spike tasks it cites, and the phase gate.

## Tasks

### Phase 1: Foundation and UI

- [x] 1. Environment setup and risk spikes (record outcomes in docs, never skip)
  - [x] 1.1 Initialize Git, line endings and path notes
    - Run `git init` in `d:\DocuMind AI`. Create a minimal `.gitignore` (`.venv*/`, `node_modules/`, `data/`, `.env`) so spike environments are never committed; task 3.3 completes it. Create `.gitattributes` with `* text=auto eol=lf` and `*.ps1 text eol=crlf`.
    - Record in `docs/spikes/environment.md`: the workspace path contains a space (quote every path), Git was initialized here (OI-47), and the first commit is made after task 3.3.
    - Verification: `git status` runs, and `git check-ignore backend/.venv-spike` reports the path as ignored.
    - _Requirements: 20.5, 16.7_
    - _Depends on: none_
  - [x] 1.2 Spike: PaddleOCR on Windows, API version and resource use
    - List interpreters (`py -0p`, `python --version`). In the throwaway venv `backend\.venv-spike` run `.\.venv-spike\Scripts\python.exe -m pip install paddlepaddle paddleocr` and OCR one synthetic PNG.
    - Record in `docs/spikes/paddleocr.md`: Python version, paddlepaddle and paddleocr versions, whether PaddleOCR is 3.x or 2.x and the shape of the result object (the `parse_paddle_result` adapter of task 14.2 follows it), first-run model download size, languages (English first, OI-21), offline use after download, peak RAM, disk size and CPU cores (Req 21.1). Time 20 pages to decide between the soft thread timeout and `OCR_ISOLATE_PROCESS` (OI-46).
    - Acceptance: the file names a pinned Python version and working package versions, or documents the failure and the chosen local alternative. It never picks a paid or remote fallback.
    - _Requirements: 4.1, 17.3, 18.3, 21.1_
    - _Depends on: 1.1_
  - [x] 1.3 Spike: pypdfium2 licensing and version (OI-48)
    - In the throwaway venv install pypdfium2 and record in `docs/spikes/pypdfium2-license.md`: version, SPDX license identifiers and URLs of pypdfium2 and of its bundled PDFium binaries, bundled third-party notices, whether either is AGPL (Req 17.6), and compatibility with the MIT `LICENSE` and with a public GitHub repository. Never assume the license is permissive.
    - Create synthetic fixtures with a throwaway script: a valid 3-page PDF and a valid multi-page PDF for `backend/tests/fixtures/` (OI-04).
    - Acceptance: the file states a verified result. If the license is incompatible with MIT or a public repository, stop and ask the user. Task 13.1 adds pypdfium2 only after this file records an accepted license.
    - _Requirements: 16.8, 17.3, 17.6, 20.16_
    - _Depends on: 1.1_
  - [x] 1.4 Spike: Ollama install, Qwen model tag, license, RAM and thinking mode
    - Check RAM and disk (`Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory`, `Get-PSDrive D`) and `ollama --version`. Choose a candidate from the Ollama library page and `ollama show <tag>` (real tag, quantization, size, license text). Never document an unverified tag. Pull it, run one `ollama run` smoke prompt and note tokens per second.
    - Measure peak RAM with the LLM, OCR model and embedder loaded together, whether `think: false` removes reasoning text, the working `num_ctx`, and whether `OLLAMA_NUM_PARALLEL` matters for chat during extraction.
    - Record in `docs/spikes/model-tag.md`: `OLLAMA_MODEL` tag, quantization, disk size, RAM, peak concurrent RAM, free disk, CPU cores, VRAM or "no GPU required", model license name and URL. Propose `MIN_TOTAL_RAM_GB` and `MIN_FREE_DISK_GB` values from the numbers.
    - _Requirements: 6.10, 17.2, 17.3, 18.3, 21.1_
    - _Depends on: 1.1_
  - [x] 1.5 Spike: Docker Desktop eligibility and Qdrant mode
    - Check `docker --version` and `docker info`. Check the current Docker Desktop terms and record the user's own eligibility confirmation (D-26b); do not assume it.
    - If Docker is available confirm Qdrant binds to loopback only (`docker run --rm -p 127.0.0.1:6333:6333 qdrant/qdrant`, then `Invoke-RestMethod http://127.0.0.1:6333/healthz`) and that a container reaches host Ollama through `host.docker.internal` without widening Ollama's binding. Confirm the embedded `QdrantClient(path=...)` local mode works as the no-Docker path.
    - Record the mode decision (D-26), Qdrant version, license, pinned image tag and telemetry setting in `docs/spikes/qdrant-mode.md`, and whether Docker is available for the smoke test of task 56.6 (OI-52).
    - _Requirements: 15.1, 15.8, 17.2, 17.3_
    - _Depends on: 1.1_
  - [x] 1.6 Spike: embedding model and SQLite FTS5
    - Check FTS5: `.\.venv-spike\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('create virtual table t using fts5(x)'); print('fts5 ok')"`.
    - Choose the Sentence Transformers model (design 10.1). Record name, version, dimension, size, license, language coverage and maximum input tokens in `docs/spikes/embedding.md`, the measured truncation rate on 1,000-character synthetic OCR text (OI-45) and the decision: keep `CHUNK_MAX_CHARS` 1000, lower it, or accept truncation.
    - Acceptance: records `EMBEDDING_MODEL`, `EMBEDDING_DIM` and whether FTS5 works. If FTS5 is missing, record the rank-bm25 fallback with a Req 19.5 justification.
    - _Requirements: 9.4, 10.1, 17.3, 19.5_
    - _Depends on: 1.1_
  - [x] 1.7 Spike: installed-together import check
    - In the throwaway venv install the chosen versions together (paddlepaddle, paddleocr, torch with sentence-transformers, opencv-python-headless, pypdfium2, qdrant-client, numpy) and run `.\.venv-spike\Scripts\python.exe -c "import paddle, torch, cv2, pypdfium2, qdrant_client, numpy, sentence_transformers, paddleocr; print('ok')"`, then one OCR call and one embedding call in the same process.
    - Record conflicting pins and the final working set and pinned Python version in `docs/spikes/combined-env.md`. This set becomes `backend/requirements.txt` in task 3.1.
    - _Requirements: 17.3, 21.1_
    - _Depends on: 1.2, 1.3, 1.5, 1.6_
  - [x] 1.8 Spike: pypdfium2 password-protected and corrupt PDF handling (OI-50)
    - In the throwaway venv create an encrypted PDF (with a tool installed only in the throwaway venv) and a truncated PDF. Open each with `pdfium.PdfDocument` and record in `docs/spikes/pypdfium2-encrypted-pdf.md`: exception type, message and error code for each, whether the page count is readable, the rule that tells them apart in the pinned version, and when an encrypted file cannot be told from a corrupt one.
    - Copy the real encrypted PDF into `backend/tests/fixtures/` (synthetic content). Corrupt and over-page-limit PDFs are generated at test time.
    - Acceptance: the file states the rule. Task 13.1 implements `classify_pdfium_error` from it, with no assumed behavior; an undetectable encrypted PDF is rejected as corrupt, never accepted.
    - _Requirements: 1.10, 20.16_
    - _Depends on: 1.3_
  - [x] 1.9 Spike: PaddleOCR model-source connectivity-check configuration (OI-49)
    - With the PaddleOCR version pinned by spike 1.2 and models already downloaded, find the exact environment variable or constructor parameter that disables the model-source connectivity check for that version (the name `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` is unverified). Show with a socket-level recording or a blocked network that initialization and one OCR call open zero outbound connections.
    - Record the version, the setting name and value, the commands and the evidence in `docs/spikes/paddleocr-connectivity.md`, or state that none exists and what the Property 34 network test must cover instead.
    - Acceptance: tasks 4.2 (`apply_offline_env`) and 14.2 use exactly this recorded setting.
    - _Requirements: 18.8, 20.16_
    - _Depends on: 1.2_
  - [x] 1.10 Spike: display-copy evaluation (OI-51)
    - With a throwaway script (never committed) render synthetic pages (clean, skewed, low-contrast) with pypdfium2, produce the OCR-input image (grayscale, resize to 2600, contrast, denoise, deskew, threshold) and a display candidate (contrast and deskew only, no binarization), and compare readability, file size, time cost and whether PaddleOCR results differ.
    - Record in `docs/spikes/display-copy.md` the evidence and one decision: "keep a separate display copy" (default) or "serve the OCR-input image as the display image". If "not needed", also record in `docs/decisions.md` that Req 3.3 and 3.7 to 3.11 must be amended; the endpoint contract does not change.
    - Acceptance: the preprocessing storage task 13.4 is not finalized until this file exists, and it implements the recorded decision.
    - _Requirements: 3.3, 3.7, 3.11, 20.16_
    - _Depends on: 1.2, 1.3_

- [x] 2. Registers: licenses, decisions and the spike index
  - [x] 2.1 Create `docs/licenses.md`
    - One row per component (name, version, license id, license URL, free-tier limits, accepted or rejected, compatibility with MIT and a public GitHub repository; Req 16.8, 17.3, 17.4), filled from spikes 1.2 to 1.10 including pypdfium2 (the verified result, never assumed permissive) and the Qwen model. Later tasks add rows.
    - _Requirements: 16.8, 17.3, 17.4, 17.6_
    - _Depends on: 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10_
  - [x] 2.2 Create `docs/decisions.md`
    - Include: the approved decision list of design section 19; the project license MIT (D-MIT, conditional on the pypdfium2 result) and pypdfium2 as PDF library (D-PDFIUM); the deliberate Blueprint departures (pypdfium2 instead of PyMuPDF; lenient extraction storage with strict validation only at review; the extra endpoints `GET /api/documents/{id}/pages/{page}/image`, `POST /api/documents/{id}/retry`, `POST /api/documents/{id}/ocr` and `GET /api/documents/{id}/jobs`; the extra tables `processing_jobs`, `audit_log`, `chat_*`; the extra `documents` columns); a dependency justification table (name, version, reason); a "Checkpoint approvals" section (Req 20.15).
    - Record the open item D-LAYOUT-SMOKE: `deployment/scripts/smoke.ps1` (required by Req 15.12) is not in the Req 19.4 allow-list, so requirements.md must be amended; the layout test of task 3.6 allows it as one named exception. Record that approvals are kept in this file and not in a `docs/checkpoints.md`.
    - _Requirements: 16.6, 16.8, 17.1, 19.4, 19.5, 20.15_
    - _Depends on: 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10_
  - [x] 2.3 Create the spike index `docs/spikes/README.md`
    - A table of every spike (file, task, requirement or open item, status, decision recorded, date) and the decisions that need user approval at checkpoint 10 (Python version, model tag and license, Qdrant mode and Docker eligibility, embedding model, pypdfium2 license and MIT, PaddleOCR connectivity setting, encrypted-PDF rule, display-copy decision). `docs/spikes/docker-smoke.md` is listed as pending until task 56.6.
    - _Requirements: 20.15, 20.16_
    - _Depends on: 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10_

- [x] 3. Repository scaffold and test infrastructure
  - [x] 3.1 Scaffold the backend project and test harness
    - Create `backend/requirements.txt` (direct, pinned dependencies from `docs/spikes/combined-env.md` for what exists now: fastapi, uvicorn, pydantic, pydantic-settings, sqlalchemy, alembic, httpx, pytest, hypothesis). `psutil`, `python-multipart`, `jinja2` and the ML packages are added by the tasks that use them, each with its `docs/decisions.md` entry.
    - Create the layout of design 3.1 (`app/api`, `app/bootstrap`, `app/services/ai`, `app/services/stages`, `app/services/preprocessing`, `app/repositories`, `app/models`, `app/schemas`, `app/db`, `app/core`) with `__init__.py`, and `tests/{unit,integration,api,validation,property,live,fixtures}` with `conftest.py`. `backend/pytest.ini` registers markers `live` and `property` with `addopts = -m "not live"`.
    - PowerShell: `cd backend; py -3.<pinned> -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt`.
    - Tests: one trivial unit test, and one proving a `live`-marked test is deselected by default. Acceptance: `.\.venv\Scripts\python.exe -m pytest -q` exits 0.
    - _Requirements: 19.1, 19.4, 19.5, 20.1, 20.4, 20.12_
    - _Depends on: 1.7, 2.2_
  - [x] 3.2 Scaffold the frontend project with a trivial Vitest test
    - Create the Vite React TypeScript app in `frontend/` with Tailwind CSS, `lucide-react`, `react-router-dom` and dev dependencies vitest, React Testing Library and jsdom (a `docs/decisions.md` entry each). Scripts `dev`, `build`, `test`. Create `src/{pages,components,services,state}`, a placeholder `App.tsx` and one trivial Vitest test.
    - Acceptance: `cd frontend; npm run test -- --run` and `npm run build` exit 0.
    - _Requirements: 12.3, 19.5, 20.1_
    - _Depends on: 2.2_
  - [x] 3.3 Create the root skeleton and complete `.gitignore`
    - `.gitignore`: `data/`, `qdrant/storage/`, `*.db`, `*.db-wal`, `*.db-shm`, model files (`*.gguf`, `*.safetensors`, `*.onnx`, `*.pdparams`, `.paddleocr/`, `.cache/`), `.env`, `.env.*` (except `.env.example` in `backend/` and `frontend/`), `.venv*/`, `node_modules/`, `dist/`, `__pycache__/`, `.pytest_cache/`, `.hypothesis/`.
    - Create the Blueprint folders (`frontend/`, `backend/`, `data/{uploads,processed,extracted,evaluation}`, `qdrant/storage`, `deployment/`, `docs/`, `docs/spikes/`). Add `.gitkeep` only where a tracked folder would be empty.
    - Tests: `backend/tests/unit/test_gitignore.py` runs `git check-ignore -q` for `data`, `qdrant/storage`, a model file and `.env`, and asserts `backend/.env.example` and `frontend/.env.example` are not ignored.
    - _Requirements: 16.7, 18.6, 19.4, 20.1_
    - _Depends on: 1.1, 3.1_
  - [x] 3.4 Add the no-skip guards and the phase-gate guard
    - `backend/tests/unit/test_no_skip_xfail.py` parses every test file with `ast` and fails on `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip`, `pytest.xfail`, `pytest.importorskip`; it also fails if a task checkbox in `tasks.md` is followed by an asterisk. `frontend/src/noSkip.test.ts` fails on `it.skip`, `test.skip`, `describe.skip`, `.todo`, `xit`, `xdescribe`, `.only` and `skipIf`.
    - `backend/tests/unit/test_phase_gates.py` parses `tasks.md` (phase headings, task ids, `Depends on` lines, the dependency graph JSON, checkbox states) and fails when: a leaf of Phase N >= 2 (other than the checkpoint) lacks `Phase gate: <previous checkpoint>`; a checkpoint omits any leaf of its phase; a wave contains a leaf of Phase N+1 at or before the wave of checkpoint N; a wave lists a task before one of its prerequisites; a leaf is marked done while the previous checkpoint is not marked done or has no `Checkpoint N: APPROVED` line in `docs/decisions.md`.
    - _Requirements: 20.2, 20.10, 20.11, 20.12, 20.14, 20.15_
    - _Depends on: 3.1, 3.2_
  - [x] 3.5 Create the traceability matrix, its seed script and the phase check
    - `backend/scripts/seed_traceability.py` parses `requirements.md` for every `N.M` criterion and writes `docs/traceability.md` (criterion, short text, owning phase, planned test ids, status). The owning phase is the earliest phase whose task cites the criterion in a `_Requirements:` line.
    - `backend/scripts/check_traceability.py --phase N` fails when a row of phase <= N has no test id or names a test id that does not exist (backend ids from `pytest --collect-only -q`, frontend ids from `*.test.ts(x)`). Each later task updates its rows in its own commit (Req 20.13).
    - Test: `tests/unit/test_traceability_structure.py` fails if any criterion number of `requirements.md` is missing from the matrix.
    - _Requirements: 20.13_
    - _Depends on: 3.1_
  - [x] 3.6 Add the layout allow-list and dependency-justification tests
    - `tests/unit/test_layout.py`: every tracked file lies inside the Blueprint layout (including `backend/.env.example`) or the Req 19.4 allow-list; `deployment/scripts/smoke.ps1` is held in one named constant `SMOKE_EXCEPTION` and the test asserts `docs/decisions.md` contains D-LAYOUT-SMOKE. It fails if a `.env.example` exists at the repository root, and (once tasks 4.2 and 8.1 are done) if `backend/.env.example` or `frontend/.env.example` is missing.
    - `tests/unit/test_dependency_register.py`: every dependency in `backend/requirements.txt` and `frontend/package.json` that is not in the Blueprint list has an entry in `docs/decisions.md` (and a `docs/licenses.md` row for paddlepaddle, qdrant-client, torch and numpy). `wrangler` is a documentation-only entry.
    - _Requirements: 19.4, 19.5, 18.5, 20.1_
    - _Depends on: 2.2, 3.1, 3.2, 3.3_

- [x] 4. Backend core: configuration, logging, errors
  - [x] 4.1 Implement `Settings` with startup validation (all settings of design 3.3)
    - In `app/config.py` (pydantic-settings v2) define every setting of design 3.3. Required, no default: `DATABASE_URL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `EMBEDDING_MODEL`, `CORS_ALLOWED_ORIGINS`. Storage: `DATA_DIR`, `QDRANT_URL`, `QDRANT_LOCAL_PATH`, `QDRANT_COLLECTION`. Decided settings with exactly these defaults: `MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`, `MAX_CONCURRENT_JOBS=1`, `MAX_QUEUED_JOBS=20`, `MIN_FREE_DISK_GB=5`, `MIN_TOTAL_RAM_GB=8`, `OCR_MAX_SIDE_PX=2600`, `CHUNK_MAX_CHARS=500 (changed from 1000 by D-CHUNK-500)`, `CHAT_TIMEOUT_S=60`, `CONFIDENCE_THRESHOLD=0.80`, `REMOTE_MODE=false`. Jobs and timeouts: `OCR_PAGE_TIMEOUT_S=30`, `CLASSIFY_TIMEOUT_S=60`, `EXTRACT_TIMEOUT_S=120`, `INDEX_TIMEOUT_S=120`, `JOB_BUDGET_S=600`, `STAGE_MAX_RETRIES=3`, `STUCK_JOB_S=120`, `VECTOR_TIMEOUT_S=5`, `HEALTH_PROBE_TIMEOUT_S=2.0`, `SQLITE_BUSY_TIMEOUT_MS=5000`. AI runtime: `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE`, `OLLAMA_THINK`, `OCR_ENGINE`, `OCR_LANG`, `OCR_ISOLATE_PROCESS`. Also `API_AUTH_TOKEN` (empty means none), `OFFLINE_MODE`, `LOG_LEVEL`.
    - `MAX_CONCURRENT_JOBS` is the only worker-pool name; no alias such as `WORKER_CONCURRENCY` is defined or read (Req 24.5). The poll interval is a Frontend setting (task 8.1), not a Backend variable.
    - Validators: numeric settings are positive; `CONFIDENCE_THRESHOLD` is 0.00 to 1.00; `REMOTE_MODE` accepts only `true` or `false` (case-insensitive; `1`, `yes`, `on` are invalid); CORS list is split, stripped, and rejects `*` or an empty list; exactly one of `QDRANT_URL` and `QDRANT_LOCAL_PATH`; `REMOTE_MODE=true` requires a non-empty `API_AUTH_TOKEN` and the error names it (Req 15.11). An unset decided setting uses its default and is never reported as a missing required variable (Req 24.3).
    - `main.py` catches `ValidationError`, prints each offending variable name with its invalid value (never the value of `API_AUTH_TOKEN`) and exits non-zero. Invalid values stop startup and are never replaced by defaults.
    - Tests (unit), for every setting of the Req 24 table and for `STUCK_JOB_S`: the default, an overridden valid value, and rejection of an invalid value naming the variable (non-numeric, zero, negative; threshold 1.01 and -0.01; `REMOTE_MODE=maybe`); each required variable missing or empty is named; `REMOTE_MODE` true without a token; CORS `*`; Qdrant xor.
    - _Requirements: 1.4, 1.9, 15.11, 18.7, 21.5, 23.1, 23.4, 23.7, 24.1, 24.3, 24.5, 24.6_
    - _Depends on: 3.1_
  - [x] 4.2 Write `backend/.env.example` and the offline and telemetry helper
    - Create `backend/.env.example` (and no `.env.example` at the repository root) listing every Settings variable. Decided settings carry their default (`MAX_UPLOAD_MB=25`, `MAX_PDF_PAGES=100`, `MAX_CONCURRENT_JOBS=1`, `MAX_QUEUED_JOBS=20`, `MIN_FREE_DISK_GB=5`, `MIN_TOTAL_RAM_GB=8`, `OCR_MAX_SIDE_PX=2600`, `CHUNK_MAX_CHARS=500 (changed from 1000 by D-CHUNK-500)`, `CHAT_TIMEOUT_S=60`, `CONFIDENCE_THRESHOLD=0.80`, `REMOTE_MODE=false`, `STUCK_JOB_S=120`). Required variables and secrets carry placeholders only (`OLLAMA_MODEL=<set-from-docs/spikes/model-tag.md>`, `API_AUTH_TOKEN=` empty). Add the offline flags `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `QDRANT__TELEMETRY_DISABLED=true` and the PaddleOCR connectivity-check opt-out exactly as recorded in `docs/spikes/paddleocr-connectivity.md`.
    - `apply_offline_env(settings)` in `app/core/offline.py` is called first in `main.py`, before any import of torch, sentence_transformers or paddleocr. It uses `os.environ.setdefault` when `OFFLINE_MODE=true` and sets the PaddleOCR setting recorded by spike 1.9 (if the spike found none, it records that and relies on the Property 34 test).
    - Tests (unit): every Settings field appears in `backend/.env.example`; each decided setting's example value equals its default; placeholders only; no root `.env.example`; the helper sets each flag without overriding an explicit value; the PaddleOCR flag equals the spike record.
    - _Requirements: 18.5, 18.8, 1.11, 24.2_
    - _Depends on: 1.9, 4.1_
  - [x] 4.3 Write property test for fail-closed configuration
    - **Property 36: Startup fails closed on missing or invalid required configuration**
    - **Validates: Requirements 18.5, 18.7, 1.11, 24.2**
    - _Depends on: 4.2_
  - [x] 4.4 Implement structured JSON logging with content redaction
    - `app/core/logging.py`: JSON formatter to stdout and `log_event(name, **fields)` that replaces `extracted_text`, `extracted_json`, `raw_output`, `chunk_text`, `question`, `answer`, `prompt`, `content`, `corrected_json` with `"<redacted>"`.
    - Tests (unit): a log call carrying `chunk_text` never emits the text; output is valid JSON.
    - _Requirements: 18.1, 14.12_
    - _Depends on: 4.1_
  - [x] 4.5 Implement the error taxonomy and exception handlers
    - `app/core/errors.py`: `VALIDATION_ERROR` 422, `NOT_FOUND` 404, `UNSUPPORTED_FILE_TYPE` 400, `EMPTY_FILE` 400, `FILE_TOO_LARGE` 413, `PDF_TOO_MANY_PAGES` 422, `PDF_ENCRYPTED` 422, `PDF_CORRUPT` 422, `INSUFFICIENT_RESOURCES` 503, `QUEUE_FULL` 429 (the message states the processing queue is full, names `MAX_QUEUED_JOBS` and asks the user to retry later), `CONFLICT` 409 (names the current status where a status caused it), `DOCUMENT_NOT_ELIGIBLE` 422, `UPSTREAM_UNAVAILABLE` 502/503 (`LLM_UNAVAILABLE` 502, `SEARCH_UNAVAILABLE` 503), `AUTH_REQUIRED` 401, `DELETE_PARTIAL_FAILURE` 500, `INTERNAL_ERROR` 500. No `QUOTA_EXHAUSTED`.
    - One handler set always emits `{error:{code,message,fields?}}`, including `RequestValidationError` (one `fields` entry per invalid field). Unhandled exceptions return `INTERNAL_ERROR` with no traceback.
    - Tests (unit and API): every code and status, field-level 422, no tracebacks or file paths in bodies.
    - _Requirements: 22.2, 1.3, 1.4, 1.9, 1.10, 1.12, 2.5, 23.7_
    - _Depends on: 4.4_
  - [x] 4.6 Write property test for settings defaults, overrides and invalid values
    - **Property 58: Every setting has its documented default, accepts an override, and rejects an invalid value**
    - **Validates: Requirements 24.1, 24.3, 24.4, 24.5, 24.6, 23.1**
    - Backend half: for each Req 24 setting and any generated value, unset gives the default and is not reported as missing, a valid value is used as given, an invalid value stops startup naming the variable and value. A repository grep test fails if `WORKER_CONCURRENCY` appears in code, examples or docs. The Frontend half (`VITE_POLL_INTERVAL_MS`) is the table-driven test of task 8.1.
    - _Depends on: 4.2_

- [x] 5. Database foundation (SQLite, SQLAlchemy, Alembic)
  - [x] 5.1 Implement engine, session scope and SQLite connection setup
    - `app/db/session.py`: engine from `DATABASE_URL` with `check_same_thread=False` and a `json_serializer` that encodes `Decimal`, `date` and `datetime`. On every connection set `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON` and `PRAGMA busy_timeout` from `SQLITE_BUSY_TIMEOUT_MS`. `session_scope()` opens a new Session per call (one per stage attempt, never a request session). `StaticPool` for in-memory databases. A UTC ISO-8601 (microseconds) `TypeDecorator` for `*_at` columns.
    - Tests (unit and integration): pragmas set on every new pooled connection (Req 23.4); `Decimal` and `date` JSON round trip; two `session_scope()` sessions are distinct; microseconds kept.
    - _Requirements: 23.2, 23.4, 22.7, 2.6_
    - _Depends on: 4.1_
  - [x] 5.2 Set up Alembic and the test database fixture
    - Add `backend/alembic.ini` and `app/db/migrations/` with `env.py` using `render_as_batch=True`. Document `cd backend; .\.venv\Scripts\alembic.exe upgrade head` as an explicit operator step (the app never migrates silently). One migration per change, hand-reviewed, linear (one head).
    - `tests/fixtures/db.py`: a session-scoped template database built by running Alembic to `head` into in-memory SQLite (`StaticPool`), and `new_test_db()` returning a fresh copy through `sqlite3.Connection.backup()`. `conftest.py` loads it through `pytest_plugins`.
    - Tests: `new_test_db()` returns independent databases; the schema comes from migrations (the Alembic version table exists).
    - _Requirements: 19.4, 20.4, 22.7_
    - _Depends on: 5.1_
  - [x] 5.3 Implement the `documents` model, migration and repository
    - Per design 8.2: `id`, `original_filename`, `file_path` (relative to `DATA_DIR`), `file_hash` (UNIQUE), `mime_type`, `file_size` CHECK > 0, `page_count`, `status` CHECK in the six uppercase values (default PENDING), `document_type` CHECK in invoice/receipt/contract/unclassified, `classification_confidence` CHECK 0..1, `failed_stage` CHECK in preprocessing/ocr/indexing/classification/extraction/validation, `last_error`, `review_reason` CHECK in low_confidence/unclassified/empty_text/extraction_invalid/validation_failed, `escalated` 0/1, `index_status` CHECK not_indexed/indexed/failed, `uploaded_at`, `updated_at`. Consistency CHECKs (Req 14.14): FAILED requires `failed_stage` and `last_error` and a NULL `review_reason`; NEEDS_REVIEW requires `review_reason` and NULL `failed_stage` and `last_error`. Indexes on `status` and `uploaded_at`.
    - `documents_repo.py`: create (status from the column default; no status setter), get, get_by_hash, get_for_update, list by `uploaded_at` descending, set classification, set index_status, and `resolve_under_data_dir(rel)` rejecting paths that escape `DATA_DIR`. Pydantic `DocumentRecord`.
    - Tests: CHECK and UNIQUE constraints, the FAILED and NEEDS_REVIEW consistency CHECKs, path escape rejection, list ordering.
    - _Requirements: 1.2, 1.5, 1.6, 2.1, 5.3, 5.9, 9.10, 14.9, 14.14_
    - _Depends on: 5.2_
  - [x] 5.4 Implement the `processing_jobs` and `audit_log` models, migration and repositories
    - `processing_jobs` per design 8.3 (`job_type`, `start_stage`, `current_stage`, `status` queued/running/succeeded/failed, `stage_progress` JSON, `attempt`, `error_details`, `created_at`, `started_at`, `heartbeat_at`, `deadline_at`, `finished_at`; FK cascade) with the partial unique index `ux_jobs_active ON processing_jobs(document_id) WHERE status IN ('queued','running')` as explicit SQL. `audit_log` (`document_id`, `job_id`, `previous_state`, `new_state`, `actor`, `reason`, `review_reason`, `failed_stage`, `details` JSON, `created_at`; FK cascade).
    - `jobs_repo.py` (create, get, list by document newest first, update progress and heartbeat, count `queued` jobs, list running jobs past `deadline_at` or stale `heartbeat_at`) and `audit_log_repo.py` (add, list).
    - Tests: a second active job for one document violates the index; finished jobs do not; cascade delete.
    - _Requirements: 6.13, 14.2, 14.5, 14.15, 23.1, 23.3, 23.7_
    - _Depends on: 5.3_
  - [x] 5.5 Implement the `ocr_results` model, migration and repository
    - Per design 8.2: `extracted_text` default empty, `page_number` CHECK >= 1 (no upper bound; `MAX_PDF_PAGES` is enforced at upload), `ocr_engine`, `processing_time_ms`, `bounding_boxes` JSON, `status` completed/failed, `error_details`, UNIQUE(`document_id`, `page_number`), FK cascade, index on `document_id`. `ocr_results_repo.py`: upsert per page, list ordered by page, delete by document, optional boxes projection.
    - Tests: constraints, ordering, empty-text row with status completed, failed row with error details.
    - _Requirements: 4.2, 4.3, 4.4, 4.5, 1.9_
    - _Depends on: 5.4_
  - [x] 5.6 Implement the `extraction_records` and `validation_results` models, migration and repositories
    - `extraction_records`: `extracted_json` nullable, `raw_output`, `extraction_model`, `extraction_status` CHECK succeeded/invalid/failed, `error_details`, `field_confidence`, index on (`document_id`, `created_at`); many rows per document, never updated. `validation_results`: `result` CHECK pass/fail, `details` CHECK length <= 1000, index on (`document_id`, `validation_rule`). FK cascade on both. Repositories: `extraction_records_repo` (create, latest by `created_at` then `rowid`, list, delete by document) and `validation_results_repo` (replace the Document's rows in one transaction, list).
    - Tests: constraints, latest with a tie, atomic replace, details length limit.
    - _Requirements: 6.5, 6.6, 7.5_
    - _Depends on: 5.5_
  - [x] 5.7 Implement the `review_records` and `document_chunks` models, migration and repositories
    - `review_records`: `reviewer_status` CHECK approved/corrected, `corrected_json`, `document_type_override` CHECK invoice/receipt/contract, `acknowledgements` JSON, `reviewer_id`, `reviewed_at`, index on `document_id`. `document_chunks`: integer autoincrement `id` (the future FTS rowid), `page_number` >= 1, `chunk_text` length >= 1 (the upper bound is `CHUNK_MAX_CHARS`, enforced by the chunker, so the setting needs no migration), `chunk_index` >= 0, UNIQUE(`document_id`, `chunk_index`). FK cascade on both. Repositories: `review_records_repo` (create, latest by `reviewed_at`) and `document_chunks_repo` (bulk insert, list, delete by document).
    - Tests: constraints, UNIQUE chunk index, latest review.
    - _Requirements: 8.3, 8.11, 8.12, 9.3_
    - _Depends on: 5.6_
  - [x] 5.8 Add database-wide schema tests
    - Integration tests over the migrated schema: foreign keys enforced; deleting a document cascades through every child table; `PRAGMA foreign_key_list` shows `ON DELETE CASCADE` for every table with a `document_id` column; unique `file_hash`; WAL on a file-backed database.
    - _Requirements: 2.6, 14.12, 22.7, 23.4_
    - _Depends on: 5.7_
  - [x] 5.9 Write property test for SQL-metacharacter safety
    - **Property 39: SQL-metacharacter values never corrupt a query**
    - **Validates: Requirements 22.7, 10.9**
    - Generate filenames, ids and review reasons containing quotes, `%`, `;`, `--`, `OR 1=1`; insert and query through the repositories and assert literal round trip and that no other row changes. The keyword-search half is Property 47 (task 37.6).
    - _Depends on: 5.7_

- [x] 6. FastAPI application assembly and access control
  - [x] 6.1 Implement the app factory, lifespan skeleton and registries
    - `app/main.py`: `create_app(settings=None, stages=None)`. The lifespan calls `get_settings()` and `apply_offline_env` first, builds the engine, then calls `bootstrap.register_all(app, settings)`, which imports every module of `app/bootstrap/` that exposes `register(app, settings)` (later tasks add their own module there; none edits `main.py`). Register the exception handlers of task 4.5. `app/api/registry.py` `register_routers(app)` includes every `app/api/routes_*.py` module that exposes `router`; task 6.4 adds `require_auth` to every router except health.
    - `app/dependencies.py`: `get_settings`, request-scoped `get_db`. Singleton providers only read `app.state`.
    - Tests (API): the app starts with test settings; an unhandled route error returns the envelope; `GET /openapi.json` works; a dummy bootstrap module and a dummy router are discovered.
    - _Requirements: 22.1, 22.2, 19.2_
    - _Depends on: 4.5, 5.1_
  - [x] 6.2 Add CORS middleware
    - `CORSMiddleware` with `allow_origins=settings.cors_origins`, `allow_credentials=False`, methods GET, POST, DELETE, headers Authorization and Content-Type. Never a wildcard.
    - Tests (API): exact-match origin gets CORS headers; a near-match (other port, scheme, trailing slash) does not; preflight works without a token.
    - _Requirements: 22.5, 22.6_
    - _Depends on: 6.1_
  - [x] 6.3 Write property test for CORS
    - **Property 33: CORS headers are emitted only for exact-match configured origins**
    - **Validates: Requirements 22.5, 22.6**
    - _Depends on: 6.2_
  - [x] 6.4 Implement bearer-token authentication
    - `core/security.py` `require_auth`: whenever `API_AUTH_TOKEN` is configured every `/api` request except `GET /api/health` needs `Authorization: Bearer <token>`, compared with `hmac.compare_digest`, regardless of client address (no loopback detection). Missing, malformed and wrong credentials return the same `AUTH_REQUIRED` 401 body with `WWW-Authenticate: Bearer` and perform no operation. With no token configured, no authentication applies.
    - A test enumerates `app.routes` and fails if an `/api` route other than health lacks `require_auth`, so every later router is checked.
    - Tests (API): health without a token; a protected route with missing, malformed, wrong and correct token; a forwarded client address still needs the token.
    - _Requirements: 15.6, 15.7_
    - _Depends on: 6.1_
  - [x] 6.5 Write property test for authentication
    - **Property 49: Authentication is required whenever a token is configured, regardless of client address**
    - **Validates: Requirements 15.6, 15.7, 15.11**
    - Include the startup refusal: `REMOTE_MODE=true` with a missing or empty token raises an error naming `API_AUTH_TOKEN`.
    - _Depends on: 6.4_

- [x] 7. Health endpoint
  - [x] 7.1 Implement the concurrent health aggregation service
    - `app/services/health_service.py`: a probe per service (backend, database, ollama, vector_store). The three dependent probes run concurrently under `asyncio.wait_for(HEALTH_PROBE_TIMEOUT_S)`, never raise, and the call returns within 5 s even if all three hang. Overall `healthy` only when all four are `available`, otherwise `degraded`. A failed probe never modifies data. The database probe is real; the Ollama and Qdrant probes are injectable placeholders until tasks 21.2 and 36.4.
    - Tests (unit): hanging probes cut at the timeout; probes run concurrently; an exception becomes `unavailable`.
    - _Requirements: 13.1, 13.2, 13.3, 13.4_
    - _Depends on: 4.1, 5.1_
  - [x] 7.2 Implement `GET /api/health`
    - `routes_health.py` returns `{status, services:{backend, database, ollama, vector_store}}` with `available` or `unavailable`, always HTTP 200, never requiring authentication.
    - Tests (API): all available gives `healthy`; failing Ollama and Qdrant probes give `degraded`, are named `unavailable` and still answer within 5 s.
    - _Requirements: 13.1, 13.2, 13.3, 13.4_
    - _Depends on: 6.4, 7.1_
  - [x] 7.3 Write property test for health aggregation
    - **Property 26: Health status aggregation reflects per-service availability correctly**
    - **Validates: Requirements 13.1, 13.2, 13.3, 13.4**
    - _Depends on: 7.2_

- [x] 8. Frontend foundation and API client
  - [x] 8.1 Implement the single API module core, frontend configuration and `frontend/.env.example`
    - `frontend/src/services/api.ts`: Axios-based client (D-AXIOS) with base URL `VITE_API_BASE_URL`, default timeout `VITE_REQUEST_TIMEOUT_MS` (30 s) through `AbortController`, a per-call timeout override, `ApiError` mapping of the error envelope, a bearer token read from `sessionStorage` and sent on every call including image fetches, no automatic retry, a `fetchBlob` helper that returns an object URL, and `getHealth()`. `services/types.ts` with `HealthStatus` and `ApiError`.
    - `frontend/src/config.ts`: `getPollIntervalMs()` reads `VITE_POLL_INTERVAL_MS` (default 2000 ms, that is 2 seconds). A non-numeric, zero or negative value returns 2000 and calls `console.warn` with a message naming `VITE_POLL_INTERVAL_MS` (Req 24.4). All polling code uses this function and never a literal interval.
    - Create `frontend/.env.example` (the only Frontend example file) listing every `VITE_*` variable the Frontend reads: `VITE_API_BASE_URL` (placeholder `http://127.0.0.1:8000`), `VITE_POLL_INTERVAL_MS=2000`, `VITE_REQUEST_TIMEOUT_MS=30000`, `VITE_CHAT_TIMEOUT_MS` (placeholder; default derived as `CHAT_TIMEOUT_S` + 10 s). No token or secret appears in any `VITE_*` variable.
    - Tests (Vitest, mocked `fetch` and `console.warn`): success, error envelope, timeout, per-call override, bearer header present only when a token is stored, blob helper; `getPollIntervalMs` default 2000, a valid override, and invalid values (`abc`, `0`, `-5`, empty) giving 2000 plus a warning naming the variable (table-driven; the Frontend half of Property 58); every `VITE_*` name read in `frontend/src` appears in `frontend/.env.example`.
    - _Requirements: 12.2, 12.5, 12.8, 12.9, 15.6, 18.5, 24.2, 24.4_
    - _Depends on: 3.2_
  - [x] 8.2 Implement `useAsync`, `LoadingSpinner` and `ErrorBanner`
    - `useAsync` returns `{data,isLoading,error,refetch}`, keeps previous data when a refetch fails, and clears `isLoading` within 500 ms of settle. `ErrorBanner` shows the failure and a retry button.
    - Tests: loading removal, previous data kept on failure, retry calls refetch.
    - _Requirements: 12.5, 12.6_
    - _Depends on: 8.1_
  - [x] 8.3 Implement routing, `NavBar` and page stubs
    - Routes `/`, `/documents`, `/documents/:id`, `/review`, `/chat`; unknown routes redirect to `/`. `NavBar` is visible on every page and links Dashboard, Documents, Review and Chat (no link to DocumentDetails). Lucide icons and Tailwind.
    - Tests: every page shows the nav, unknown route redirects, no nav link to `/documents/:id`.
    - _Requirements: 12.1, 12.3_
    - _Depends on: 8.2_
  - [x] 8.4 Implement token entry for authenticated backends
    - A settings dialog opened from `NavBar` stores the bearer token in `sessionStorage` only (never in `VITE_*` variables, because a Pages bundle is public). A 401 `AUTH_REQUIRED` response (already mapped by task 8.1) shows an "authentication required" message that opens the dialog.
    - Tests: token stored and cleared, never written to `localStorage`, 401 shows the message.
    - _Requirements: 15.6, 15.7, 12.5_
    - _Depends on: 8.3_
  - [x] 8.5 Implement the Dashboard shell with service health
    - The Dashboard shows `getHealth()` per-service badges with loading and error states. Count tiles are added by task 18.5.
    - Tests: healthy, degraded and error rendering with retry.
    - _Requirements: 12.1, 12.5, 12.6, 13.1_
    - _Depends on: 8.3_
  - [x] 8.6 Add the source-scan tests for the API module rule
    - A Vitest test scans `frontend/src` and fails if `axios` (any import or use) or `fetch(` appears outside `services/api.ts`, if `XMLHttpRequest` or `EventSource` appears anywhere, or if an `<img src=` uses the Backend URL or a path starting with `/api` (page images are fetched as blobs).
    - _Requirements: 12.2, 12.9_
    - _Depends on: 8.1, 8.4, 8.5_

- [x] 9. Foundation documentation
  - [x] 9.1 Write the README skeleton
    - Sections: project description, prerequisites (pinned Python, Node, Ollama, Docker or Qdrant local mode), installation and run instructions in PowerShell (`.\.venv\Scripts\python.exe`, not `Activate.ps1`; `curl.exe` for multipart; quote the path with a space; line-ending note), and a link to each `docs/` file.
    - _Requirements: 16.4, 16.5_
    - _Depends on: 3.1, 3.2, 4.2_
  - [x] 9.2 Write the initial `docs/architecture.md`
    - Component diagram, pipeline flow and communication table (design 1), the hardware minimums recorded by the spikes (Req 21.1). The Transition_Table section is added by task 11.5.
    - _Requirements: 16.4, 21.1_
    - _Depends on: 2.2, 3.3_
  - [x] 9.3 Add the documentation structure test
    - `tests/unit/test_docs.py` with a `REQUIRED_DOCS` list (README.md, docs/architecture.md, docs/licenses.md, docs/decisions.md, docs/traceability.md, docs/spikes/README.md and `docs/spikes/{environment,paddleocr,pypdfium2-license,pypdfium2-encrypted-pdf,paddleocr-connectivity,display-copy,model-tag,qdrant-mode,embedding,combined-env}.md`) that must exist and be non-empty, plus a check that each spike file contains a `Result` and a `Decision` heading. Each later docs task appends its file in the same commit; task 59.5 completes the list.
    - _Requirements: 16.4, 20.16_
    - _Depends on: 2.3, 3.1, 9.1, 9.2_
  - [x] 9.4 Update the traceability matrix and spike results for Phase 1
    - Fill `docs/traceability.md` rows owned by Phase 1 with the real test ids and run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 1`. Update `docs/spikes/README.md` with the final status of the spikes and the decisions presented for approval.
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 3.4, 3.5, 3.6, 4.3, 4.6, 5.8, 5.9, 6.3, 6.5, 7.3, 8.6, 9.3_

- [x] 10. Checkpoint - Phase 1 complete (Foundation and UI)
  - Stop and ask the user for approval. Run the full backend and frontend suites and `npm run build` (all exit 0, zero failed, zero skipped). Confirm `check_traceability.py --phase 1` passes and every Phase 1 spike result is recorded (`docs/spikes/README.md`).
  - Present the results and record the explicit approval (`Checkpoint 10: APPROVED <date>`) or the requested changes in `docs/decisions.md`. No Phase 2 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 2.1, 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 6.1, 6.2, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 9.1, 9.2, 9.3, 9.4_

### Phase 2: OCR Engine (upload, preprocessing, OCR, jobs, Retry, results display)

- [x] 11. Document status state machine
  - [x] 11.1 Implement the status enum, Transition_Table and `can_transition`
    - In `app/services/status_service.py` define the six uppercase `Status` values and the constant `TRANSITIONS` exactly as design 7.3 (PENDING to PROCESSING; PROCESSING to COMPLETED, FAILED, NEEDS_REVIEW; NEEDS_REVIEW to APPROVED, PROCESSING, FAILED; FAILED to PROCESSING; COMPLETED to PROCESSING, NEEDS_REVIEW; APPROVED to PROCESSING) and `can_transition(current, target)`. `ocr_failed`, `reviewed`, `indexed` and `escalated` are not statuses (Req 14.14).
    - Tests (unit): the table equals the 11-edge set above, every self-transition is rejected, the former values are not members.
    - _Requirements: 14.10, 14.14_
    - _Depends on: Phase gate: 10_
  - [x] 11.2 Implement `StatusTransitionService`
    - `transition(session, document_id, target, *, actor, reason, job_id, failed_stage, last_error, review_reason, escalated, details)` validates with `can_transition`, performs a compare-and-set `UPDATE ... WHERE status = :current` and applies the side effects of design 7.3: entering PROCESSING clears `failed_stage`, `last_error`, `review_reason` and `escalated`; FAILED requires and sets `failed_stage` and `last_error` and clears `review_reason`; NEEDS_REVIEW requires a `review_reason` from the five permitted values, sets it with `escalated=true` and clears `failed_stage` and `last_error`; COMPLETED clears all three; APPROVED clears `failed_stage` and `last_error` and retains `review_reason` and `escalated`; `updated_at` always. It writes one `audit_log` row per accepted change in the caller's transaction. The row keeps the cleared values (Req 14.11), the `review_reason` for a transition into NEEDS_REVIEW and the `failed_stage` for a transition into FAILED (Req 14.15). A rejected change leaves the status unchanged, logs the document id, current status and rejected target, writes no audit row and raises `InvalidTransitionError` (HTTP 409, message names the current status). A lost race is rejected the same way.
    - Tests (integration, migrated DB): accepted change writes exactly one audit row; rejected writes none and logs; FAILED without `failed_stage` or `last_error` raises; NEEDS_REVIEW without a valid `review_reason` raises; side effects per target; cleared values kept in the audit row for FAILED to PROCESSING and NEEDS_REVIEW to PROCESSING; APPROVED retains `review_reason`; lost compare-and-set.
    - _Requirements: 14.2, 14.9, 14.10, 14.11, 14.12, 14.14, 14.15_
    - _Depends on: 11.1, Phase gate: 10_
  - [x] 11.3 Add the status-writer source-scan test
    - `tests/unit/test_status_single_writer.py` fails if `status=` is assigned to a `Document`, or `UPDATE documents SET status` appears, outside `status_service.py`, and fails if `documents_repo` exposes a status setter.
    - _Requirements: 14.8, 14.10, 14.12_
    - _Depends on: 11.2, Phase gate: 10_
  - [x] 11.4 Write property test for the transition table
    - **Property 41: Document status changes only through the Transition_Table**
    - **Validates: Requirements 14.2, 14.10, 14.11, 14.12, 14.14, 14.15, 4.9, 6.3**
    - Cover all 36 (current, target) pairs including self-transitions. The 409 and no-job half for `/ocr`, `/retry` and `/extract` is exercised by tasks 16.18 and 25.4.
    - _Depends on: 11.2, Phase gate: 10_
  - [x] 11.5 Document the Transition_Table and test it against the code
    - Add the Transition_Table section to `docs/architecture.md` (table, state diagram, trigger table of design 7.3). `tests/unit/test_transition_docs.py` parses the docs table and asserts it equals `TRANSITIONS`.
    - _Requirements: 14.10, 14.12, 16.4_
    - _Depends on: 11.1, Phase gate: 10_

- [x] 12. Stage interfaces, fakes and providers
  - [x] 12.1 Define the eight stage modules with their Protocols and result types
    - Under `app/services/ai/` create `ocr.py` (`OcrEngine`), `classify.py` (`Classifier`), `extract.py` (`Extractor`, `ExtractionOutcome`), `validate.py` (`Validator`, `DuplicateLookup`), `embed.py` (`Embedder`), `retrieve.py` (`Retriever`, `VectorStore` with `upsert`, `search`, `delete_document`, `set_document_type`, plus `VectorPoint`, `VectorHit`, `SearchHit`), `rag.py` (`RagGenerator`) and `agent.py` (`WorkflowAgent`, `DocumentState`). Each module holds its Protocol and later its implementations; no stage is defined inside another stage's module. `ollama_client.py` is a shared helper, not a stage.
    - Tests (unit): each Protocol is importable and a minimal class satisfies it structurally.
    - _Requirements: 19.1, 19.2_
    - _Depends on: Phase gate: 10_
  - [x] 12.2 Create the shared fakes and synthetic fixtures (single owner of all fakes)
    - `backend/tests/fixtures/fakes.py`: `FakeOcrEngine` (scripted per page, including failure, timeout and delay), `FakeOllamaClient` (scripted responses or exceptions, records calls), `InMemoryVectorStore` (satisfies `VectorStore`, can be told to fail), `FakeEmbedder` (deterministic hash vectors, can fail), `FakeDuplicateLookup`, and a fake for each remaining stage. Add synthetic fixture files (small PDF, PNG, sample OCR text, valid and invalid lenient and strict JSON). Synthetic data only (OI-04).
    - Tests (unit): each fake satisfies its Protocol, failure injection works, `InMemoryVectorStore` upsert and delete-by-document behave.
    - _Requirements: 19.2, 19.3, 20.4_
    - _Depends on: 12.1, Phase gate: 10_
  - [x] 12.3 Implement stage providers, the `Stages` bundle and the bootstrap package
    - In `dependencies.py` add one `get_<stage>` provider per stage reading `app.state`, plus a `Stages` dataclass that `create_app(stages=...)` accepts, so tests swap any single stage through `app.dependency_overrides` or the bundle. Create `app/bootstrap/__init__.py` with `register_all` (task 6.1 contract) and the convention: one module per singleton (`ocr`, `jobs`, `ollama`, `embedder`, `vectors`, `warmup`), each exposing `register(app, settings)`.
    - Tests (API): overriding one provider changes only that stage; the bootstrap package discovers a module added by a test.
    - _Requirements: 19.2, 19.3_
    - _Depends on: 12.1, Phase gate: 10_
  - [x] 12.4 Add the modularity architecture tests
    - `tests/unit/test_stage_modules.py`: one module per stage under `services/ai`, no stage class defined in another stage's module, and no import cycles between stage modules (AST import graph).
    - _Requirements: 19.1_
    - _Depends on: 12.1, Phase gate: 10_

- [x] 13. PDF inspection, rendering and preprocessing
  - [x] 13.1 Implement PDF inspection with pypdfium2 from the recorded spike results
    - Read `docs/spikes/pypdfium2-license.md` (task 1.3) and `docs/spikes/pypdfium2-encrypted-pdf.md` (task 1.8) first. Add `pypdfium2`, `pillow` and `opencv-python-headless` to `requirements.txt` at the pinned versions with `docs/licenses.md` rows, only if the license spike recorded an accepted result. In `services/preprocessing/render.py` add `PDFIUM_LOCK` (RLock) and `inspect_pdf(path)` returning `page_count` or raising `PdfEncrypted` or `PdfCorrupt` (also for zero pages). The rule that separates the two lives in one function `classify_pdfium_error` that implements exactly the rule recorded in the encrypted-PDF spike (exception type, message or code), with no check taken from memory. A PDF that cannot be classified as encrypted is rejected as corrupt, never accepted. Documents are always closed.
    - Tests (unit): the real encrypted fixture from spike 1.8 raises `PdfEncrypted`; a truncated file raises `PdfCorrupt`; a valid generated PDF returns its count; the lock is held during the call; a test reads the spike file and fails if it records no rule.
    - _Requirements: 1.9, 1.10, 3.1, 16.8, 20.16_
    - _Depends on: 1.3, 1.8, 12.2, Phase gate: 10_
  - [x] 13.2 Implement page rendering and image loading
    - `render.py`: `render_page(pdf, index)` at 300 DPI with the long side capped at `MAX_RENDER_SIDE_PX`, pages rendered one at a time in order from page 1 and closed after use, and `load_image(path)` loading JPG or PNG as one page. Every page is rasterized and any embedded text layer is ignored (OI-22).
    - Tests (unit): N pages give N images in order; oversized pages respect the cap; a PDF with a text layer is still rendered as an image.
    - _Requirements: 3.1, 3.6_
    - _Depends on: 13.1, Phase gate: 10_
  - [x] 13.3 Implement the preprocessing steps and the two page variants
    - Read `docs/spikes/display-copy.md` (task 1.10) first; this task implements its recorded decision. `services/preprocessing/steps.py`: pure functions for grayscale, resize (long side at most `OCR_MAX_SIDE_PX`, default 2600, never upscaled), contrast (CLAHE), denoise, deskew and threshold, plus `preprocess_page(rendered, settings)` returning `PageImages(ocr, display)` as in design 4.3.1. The skew angle is estimated once. The OCR-input image is grayscale, resize, contrast, denoise, deskew, threshold in exactly that order (Req 3.2). The display image uses contrast and deskew only, keeps the page colors and is never binarized (Req 3.7). If the spike decided "serve the OCR-input image as the display image", `display` is the OCR image, `PageImageStore.resolve("display")` falls back to `<page>_ocr.png`, and the Req 3 amendment is recorded in `docs/decisions.md`.
    - Tests (unit): each step on a synthetic image; a spy test that asserts the call order grayscale, resize, contrast, denoise, deskew, threshold; no upscaling and the 2600 cap; the display image has more than two distinct gray levels for a gradient page while the OCR image has at most two.
    - _Requirements: 3.2, 3.7, 3.11, 24.1_
    - _Depends on: 1.10, 12.2, Phase gate: 10_
  - [x] 13.4 Implement per-page processing, image storage and failure recording
    - Process each page: render or load, preprocess, and write `DATA_DIR/processed/<doc_id>/<page>_ocr.png` and `<page>_display.png` (page is 1-based) through a `PageImageStore` that encodes and parses document, page and variant from the path and resolves paths only under `DATA_DIR/processed`. Per `docs/spikes/display-copy.md` (task 1.10), this storage layout is final only with that result recorded. The Preprocessor opens `DATA_DIR/uploads` read-only and writes nowhere else, so the original upload stays byte-for-byte unchanged (Req 3.10). A page failure records the page number and error as an `ocr_results` row with `status='failed'` and `error_details`, keeps the other pages' images and continues. If every page fails, the stage reports "no page could be processed" with `failed_stage='preprocessing'` as a stage result (the runner sets FAILED, task 16.7).
    - Tests (integration with fakes): both variants written per page with the documented names; original hash unchanged before and after; partial failure keeps other images and rows; total failure result; name round trip (document, page and variant recovered); path escape rejected.
    - _Requirements: 3.3, 3.4, 3.5, 3.10_
    - _Depends on: 1.10, 12.1, 13.2, 13.3, Phase gate: 10_
  - [x] 13.5 Write property test for page rendering order and count
    - **Property 6: Page rendering preserves order and count**
    - **Validates: Requirements 3.1, 3.2, 3.3**
    - _Depends on: 13.4, Phase gate: 10_
  - [x] 13.6 Write property test for partial and total page failure
    - **Property 7: Partial page failures never abort a document; total failure does**
    - **Validates: Requirements 3.4, 3.5**
    - _Depends on: 13.4, Phase gate: 10_

- [x] 14. OCR engine
  - [x] 14.1 Implement the OCR timeout runner
    - `app/services/ocr_timeout.py` `run_with_timeout(fn, timeout_s)`: the soft thread timeout by default (the page is marked failed and the engine lock stays held until the stuck call returns), and with `OCR_ISOLATE_PROCESS=true` a spawned subprocess terminated at the timeout (OI-46). Which default ships is the decision recorded in `docs/spikes/paddleocr.md` (task 1.2).
    - Tests (unit): a slow function times out at the limit in both modes; a fast one returns; exceptions propagate typed.
    - _Requirements: 4.1, 4.4_
    - _Depends on: 1.2, Phase gate: 10_
  - [x] 14.2 Implement `PaddleOcrEngine`
    - Add `paddlepaddle` and `paddleocr` at the versions proven in `docs/spikes/paddleocr.md` and `docs/spikes/combined-env.md` (with `docs/licenses.md` rows). Construct the engine once (module `app/bootstrap/ocr.py`) using the connectivity-check setting recorded in `docs/spikes/paddleocr-connectivity.md` (task 1.9), never an assumed name. Lazy-import PaddleOCR, guard calls with a lock, and implement `parse_paddle_result` for the installed major version (3.x or 2.x per spike 1.2) returning text, boxes with confidence and elapsed milliseconds. Errors return a failed `OcrPageResult`.
    - Tests: unit tests of `parse_paddle_result` against recorded 3.x and 2.x samples; engine failure mapping; the app starts without PaddleOCR importable (lazy import). A `live` test that fails, not skips, if PaddleOCR is missing.
    - _Requirements: 4.1, 4.2, 18.8_
    - _Depends on: 1.2, 1.7, 1.9, 12.3, 14.1, Phase gate: 10_
  - [x] 14.3 Implement the OCR orchestration service
    - For each processed page call the engine through the timeout runner (`OCR_PAGE_TIMEOUT_S`, default 30 s), store exactly one `ocr_results` row per page (success, success with empty text as `completed`, or `failed` with the reason), keep the rows of other pages, retain bounding boxes when returned, and report the stage result: continue if at least one page succeeded, or `failed_stage='ocr'` with `last_error` if every page failed. Status changes are made by the runner, not here.
    - Tests (integration with `FakeOcrEngine`): mixed outcomes, empty-text page, timeout page, all failed; every page of a PDF with a text layer is sent to the engine (Req 3.6, OI-22).
    - _Requirements: 4.1, 4.3, 4.4, 4.5, 4.6, 3.6_
    - _Depends on: 13.4, 14.2, Phase gate: 10_
  - [x] 14.4 Write property test for OCR aggregation
    - **Property 8: OCR per-page outcomes aggregate correctly**
    - **Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6**
    - _Depends on: 14.3, Phase gate: 10_

- [x] 15. Document upload
  - [x] 15.1 Implement the resource gate and the queue gate
    - `app/services/resource_gate.py` using `psutil` (add with a `docs/decisions.md` entry). Resource rule: reject with `INSUFFICIENT_RESOURCES` (503, message names the resource) when `psutil.disk_usage(DATA_DIR).free < MIN_FREE_DISK_GB` or `psutil.virtual_memory().total < MIN_TOTAL_RAM_GB` (installed RAM, never instantaneous free RAM). Queue rule: reject with `QUEUE_FULL` (HTTP 429) when the number of jobs with status `queued` is at or above `MAX_QUEUED_JOBS` (default 20); the message states that the processing queue is full, names `MAX_QUEUED_JOBS` with its current value and asks the user to retry later. The gate runs before any bytes are streamed and a rejection stores no file and creates no documents row and no job. Trigger endpoints (`/ocr`, `/extract`, `/retry`) are not subject to the queue gate. Probes and the queue count are injectable.
    - Tests (unit): each resource below its minimum, free RAM ignored, the error text names the resource; the queue at `MAX_QUEUED_JOBS` minus 1 accepted and at the limit rejected with 429, the message names the limit and asks to retry later, `running` jobs are not counted.
    - _Requirements: 1.12, 21.5, 23.1, 23.7, 19.5_
    - _Depends on: Phase gate: 10_
  - [x] 15.2 Write property test for the resource gate
    - **Property 30: Upload is gated by free disk and total installed RAM without affecting existing documents**
    - **Validates: Requirements 21.5**
    - _Depends on: 15.1, Phase gate: 10_
  - [x] 15.3 Implement upload security helpers
    - `core/security.py` additions: `sanitize_filename` (basename, strip `..`, separators and control characters, max 255, display only), `sniff_mime` from magic bytes (`%PDF-`, `FF D8 FF`, `89 50 4E 47 0D 0A 1A 0A`), `EXT_TO_MIME`, `new_storage_name(ext)` (server-generated uuid) and a streaming SHA-256 hasher.
    - Tests (unit): sanitizer cases (separators, `..`, non-ASCII, control characters, 300 characters), sniffing per type, mismatch, hash determinism.
    - _Requirements: 1.1, 1.3, 1.5, 22.3, 22.4_
    - _Depends on: Phase gate: 10_
  - [x] 15.4 Implement streaming upload receipt and validation
    - In `upload_service.py` implement `stream_to_temp` (1 MiB chunks into `DATA_DIR/tmp`, counts bytes, hashes, aborts at `MAX_UPLOAD_MB` with `FILE_TOO_LARGE` stating the limit, deletes the temp file) and the check order of design 14.3 up to the PDF checks: empty file, extension, size, empty, sniff versus extension, then for PDFs `inspect_pdf` mapped to `PDF_ENCRYPTED` and `PDF_CORRUPT` per `docs/spikes/pypdfium2-encrypted-pdf.md`, and the page limit `PDF_TOO_MANY_PAGES` stating the limit and the count found. Every rejection leaves no file and no row. Add `python-multipart` with a `docs/decisions.md` entry.
    - Tests (validation): each rejection code and message, oversize stops reading at the limit (counted bytes), temp file removed, page limit from `MAX_PDF_PAGES`.
    - _Requirements: 1.1, 1.3, 1.4, 1.7, 1.9, 1.10, 22.8_
    - _Depends on: 1.8, 13.1, 15.3, Phase gate: 10_
  - [x] 15.5 Implement upload persistence, deduplication and rollback
    - Continue `store_upload`: if the hash exists return the existing record flagged duplicate and delete the temp file; otherwise move the file atomically to `DATA_DIR/uploads/<uuid>.<ext>` and insert the row (status PENDING, relative `file_path`, `page_count`, sanitized display name). On `IntegrityError` from a concurrent same-hash upload remove the stored file and return the existing record as a duplicate. On any other failure remove the stored file and raise `UploadFailed`. Job enqueue is injected and wired by task 16.9.
    - Tests (integration): duplicate returns the same record; a simulated insert race returns a duplicate, never an error; an injected DB failure leaves no file and no row (Req 1.8); the storage name contains none of the user filename.
    - _Requirements: 1.2, 1.5, 1.6, 1.8, 22.3, 22.4_
    - _Depends on: 15.4, Phase gate: 10_
  - [x] 15.6 Implement `POST /api/documents/upload`
    - In `routes_documents.py` accept multipart, call the resource and queue gate first, return 201 with `UploadResult` (`DocumentRecord` plus `duplicate:false`) or 200 with `duplicate:true`, mapping every error code of design 14.4. The router uses `require_auth`. The `curl.exe -F` example goes into `docs/api.md` (task 19.2).
    - Tests (API and validation): 201, 200 duplicate, 400/413/422/429/503 bodies with the envelope, response status PENDING, auth required when a token is configured.
    - _Requirements: 1.2, 1.3, 1.4, 1.6, 1.7, 1.9, 1.10, 1.12, 21.5, 23.7_
    - _Depends on: 12.3, 15.1, 15.5, Phase gate: 10_
  - [x] 15.7 Write property test for the upload acceptance rule
    - **Property 1: Upload acceptance matches the type and emptiness rule exactly**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.7**
    - _Depends on: 15.6, Phase gate: 10_
  - [x] 15.8 Write property test for identical content
    - **Property 2: Identical file content always yields the same document**
    - **Validates: Requirements 1.5, 1.6**
    - Include concurrent attempts with threads against a file-backed test database.
    - _Depends on: 15.6, Phase gate: 10_
  - [x] 15.9 Write property test for upload limits and PDF integrity
    - **Property 40: Upload limits and PDF integrity are enforced before any storage**
    - **Validates: Requirements 1.4, 1.9, 1.10, 22.8**
    - _Depends on: 15.6, Phase gate: 10_
  - [x] 15.10 Write property test for filename sanitization
    - **Property 32: Filename sanitization never leaks user input into the storage path**
    - **Validates: Requirements 22.3, 22.4**
    - _Depends on: 15.5, Phase gate: 10_
  - [x] 15.11 Write property test for the full-queue rejection
    - **Property 57: A full queue rejects uploads with HTTP 429 and stores nothing**
    - **Validates: Requirements 1.12, 23.7, 24.1**
    - For any number of queued jobs relative to `MAX_QUEUED_JOBS` and any acceptable file: 429 `QUEUE_FULL` if and only if the count has reached the limit, the message names the limit, and a rejected upload leaves no file, no `documents` row and no job.
    - _Depends on: 15.6, Phase gate: 10_

- [x] 16. Background jobs, the pipeline runner and Retry
  - [x] 16.1 Implement the job service
    - `job_service.py`: `create_and_enqueue(document_id, start_stage)` inserts a `queued` job (the partial unique index allows one active job per document; a second raises `CONFLICT`), `get`, `list_for_document` (newest first), progress and heartbeat updates. The queue count feeds the gate of task 15.1.
    - Tests (integration): create, one-active-job rule, listing order, progress JSON shape `{stage: {status, attempts, started_at, finished_at, error, pages_done, pages_total}}`.
    - _Requirements: 14.5, 21.3, 23.1_
    - _Depends on: Phase gate: 10_
  - [x] 16.2 Implement the single escalation decision function
    - In `services/ai/agent.py` add the pure `decide_escalation(state, threshold)` of design 7.3 returning `(escalate, review_reason)`. The first matching row wins, so each escalation has exactly one reason: OCR text absent gives `(True, "empty_text")`; type None or unclassified gives `(True, "unclassified")`; a non-NULL confidence below the threshold gives `(True, "low_confidence")`; extraction status None, invalid or failed gives `(True, "extraction_invalid")`; any failing rule gives `(True, "validation_failed")`; otherwise `(False, None)`. `review_reason` is None exactly when `escalate` is False. `index_status` is not an input: an indexing failure is a technical failure that ends in FAILED before the decision step, and empty OCR text is already `empty_text`. Technical failures are never inputs. This is the only escalation logic; the runner and the validation service call it, and no stage module sets status.
    - Tests (unit): every branch and precedence pair, a NULL confidence skips the threshold rule, threshold boundaries 0.00, 0.80 and 1.00, a reason is never None when escalate is True.
    - _Requirements: 5.4, 5.5, 5.7, 6.7, 7.6, 14.3, 14.4, 14.8, 14.9, 14.13_
    - _Depends on: 12.1, Phase gate: 10_
  - [x] 16.3 Write property test for the escalation decision
    - **Property 16: The escalation decision function is the single source of the review decision and its reason**
    - **Validates: Requirements 7.6, 14.3, 14.4, 14.8, 14.9, 14.13**
    - Include that no stage module writes `documents.status` (the task 11.3 scan) and that `review_reason` is None exactly when the first element is False.
    - _Depends on: 16.2, Phase gate: 10_
  - [x] 16.4 Implement the JobRunner worker pool and claim
    - `services/job_runner.py`: a `ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS)`; `enqueue(job_id)` submits only the id. `claim` re-reads state, skips a job whose Document was deleted or is being deleted (a `DeletionRegistry` lock shared with the delete service), marks the job `running` with `started_at`, `heartbeat_at` and `deadline_at = now + JOB_BUDGET_S`, and moves the Document PENDING to PROCESSING through `StatusTransitionService`. That is the only transition made at claim time: every trigger endpoint (`/ocr`, `/extract`, `/retry`) has already moved its Document to PROCESSING in the request transaction, so a re-run Document is PROCESSING while its job is `queued` (design 3.5). Each stage attempt opens its own `session_scope()` (Req 23.2). The runner is a singleton created in `app/bootstrap/jobs.py`. Jobs beyond the pool size stay queued and a newly uploaded Document stays PENDING.
    - Tests (integration): at most `MAX_CONCURRENT_JOBS` jobs run at once (barrier fake), queued uploads keep the Document PENDING, a queued re-run Document is already PROCESSING, a deleted document is skipped without writes, worker sessions differ from the request session.
    - _Requirements: 23.1, 23.2, 21.3_
    - _Depends on: 11.2, 12.3, 16.1, Phase gate: 10_
  - [x] 16.5 Implement the stage executor with retries, timeouts, heartbeat and the job budget
    - `_run_stage_with_retry`: per attempt timeout is `min(stage timeout, remaining budget)` (OCR 30 s per page, classification 60 s, extraction 120 s, indexing `INDEX_TIMEOUT_S`). Transient errors and timeouts are retried up to `STAGE_MAX_RETRIES` (3) times with 1 s, 2 s, 4 s backoff capped by the budget; results that are not errors (failed OCR page, invalid extraction, failing rule, uncertain classification) are recorded and not retried. `JOB_BUDGET_S` (10 min) is checked before every stage and attempt; exceeding it ends the run with a budget error. The executor updates `heartbeat_at` and `current_stage` on every attempt and page, and fences every stage write: it first checks that the job is still `running` and discards its result otherwise. A terminal failure sets FAILED with `failed_stage` and `last_error` through the transition service and records the job error. Sleep and clock are injectable.
    - Tests (integration, injected clock): initial attempt plus 3 retries then FAILED with the stage name; a recovered retry continues; budget exceeded fails with a budget message; the uploaded file is kept; a fenced write after the job was failed is discarded.
    - _Requirements: 14.5, 21.4, 4.4, 6.7_
    - _Depends on: 16.4, Phase gate: 10_
  - [x] 16.6 Implement the downstream reset step
    - `services/reset_service.py` `reset_downstream(session, document_id, keep_page_images=False)`: delete the Document's `ocr_results`, `extraction_records`, `validation_results`, `document_chunks` (FTS rows go through triggers), Qdrant vectors through the `VectorStore`, processed images (unless `keep_page_images`) and `data/extracted` files, then set `index_status='not_indexed'`. `review_records` and the original upload are kept. It runs at the start of a `preprocessing` run (full reset) and at the start of an `ocr` Retry run (`keep_page_images=True`), after the transition to PROCESSING, so a failed reset ends in FAILED rather than a half-reset COMPLETED document.
    - Tests (integration with `InMemoryVectorStore`): every downstream artifact is gone, reviews and the upload remain, page images remain only with `keep_page_images=True`, a vector-store failure ends FAILED with `failed_stage='preprocessing'`.
    - _Requirements: 23.6, 23.10, 9.8_
    - _Depends on: 12.2, 16.4, Phase gate: 10_
  - [x] 16.7 Implement the stage plan, `resume_plan` and the end-of-run decision
    - Define the stage order of design 3.5: `preprocessing`, `ocr`, `indexing`, `classification`, `extraction`, `validation`, then the decision step, and `resume_plan(start_stage)` returning the list from `start_stage` onward. Triggers: upload and `POST /ocr` start at `preprocessing`; `POST /extract` starts at `extraction`; `POST /retry` starts at the stored `failed_stage` (task 16.17). Stage bodies register through modules in `app/services/stages/` (`preprocessing.py`, `ocr.py` now; `classification.py`, `extraction.py`, `validation.py`, `indexing.py` in later phases), so a later task adds its own module. The runner executes the registered stages from `start_stage`, records stage progress per stage and page, maps a terminal stage result to FAILED (`failed_stage` `preprocessing` or `ocr`), and ends by calling `decide_escalation` and transitioning PROCESSING to COMPLETED or to NEEDS_REVIEW with `review_reason` and `escalated`. A finished job ends `succeeded` in both cases. Until classification lands, a finished run ends NEEDS_REVIEW with `review_reason=unclassified` (or `empty_text`), which is the function's correct output for a document with no type.
    - Tests (integration with fakes): upload to terminal status with one `ocr_results` row per page; total preprocessing failure and total OCR failure end FAILED with the right `failed_stage` and no `review_reason`; at least one good page continues; `resume_plan` returns the documented suffix for each of the six stage names; NEEDS_REVIEW leaves `failed_stage` and `last_error` NULL and the job `succeeded`.
    - _Requirements: 3.5, 4.6, 14.1, 14.8, 14.9, 14.13, 21.3, 23.10_
    - _Depends on: 13.4, 14.3, 16.2, 16.5, 16.6, Phase gate: 10_
  - [x] 16.8 Implement the startup sweep
    - `JobRunner.startup_sweep()` runs in the lifespan before the pool starts, in one pass (design 3.5, scenarios 1a and 1b): (1) a `queued` job whose Document is PENDING stays queued and is submitted to the pool again, its Document stays PENDING (OI-54 b); (2) every other unfinished job (`running`, or `queued` with a Document that a trigger already moved to PROCESSING) is set to `failed` with "Interrupted by backend restart" and its Document moves PROCESSING to FAILED with `failed_stage` equal to the job's `current_stage` (or its `start_stage` when no stage had started) and a `last_error` describing the interruption; (3) every Document still PROCESSING without any unfinished job moves to FAILED with `failed_stage` equal to the last stage in `stage_progress` (or `preprocessing` when none). Each transition writes an audit row. The sweep uses only the PROCESSING to FAILED transition, never PENDING to FAILED; Documents in any other status are untouched. Every swept Document is accepted by `POST /retry` (task 16.18).
    - Tests (integration): each status and job-state combination (PROCESSING with a running job, with a queued job, with no job; PENDING with a queued job; COMPLETED, APPROVED, NEEDS_REVIEW and FAILED untouched); every change goes through `StatusTransitionService`; a swept Document is retried successfully with a fake.
    - _Requirements: 23.3, 23.8, 14.10, 14.15_
    - _Depends on: 16.4, 16.7, Phase gate: 10_
  - [x] 16.9 Wire job enqueue into the upload path
    - `upload_service` calls `job_service.create_and_enqueue(doc.id, 'preprocessing')` after the insert (rolling back the stored file and row if that fails) and the upload route returns without waiting for the job.
    - Tests (API with fakes): upload then poll `GET /api/documents/{id}` until a terminal status; the response status is PENDING or PROCESSING; a failed enqueue leaves no file and no row.
    - _Requirements: 21.3, 1.2, 1.8_
    - _Depends on: 15.5, 15.6, 16.7, Phase gate: 10_
  - [x] 16.10 Implement `POST /api/documents/{id}/ocr` and the job endpoints
    - `POST /api/documents/{id}/ocr` checks existence (404) and `can_transition(current, PROCESSING)` (409 naming the current status, no job created), then in one transaction moves the Document to PROCESSING through `StatusTransitionService` (clearing `failed_stage`, `last_error`, `review_reason`; the audit row keeps them) and inserts a `queued` job with `start_stage='preprocessing'`, and returns `202 {job_id, status:"PROCESSING", job_status:"queued"}` without waiting. An active job gives 409. `GET /api/jobs/{job_id}` returns one job. `GET /api/documents/{id}/jobs` lists a Document's jobs newest first (404 for an unknown document). The path of the OCR trigger follows design 12.3 (OI-14 stays open in requirements.md).
    - Tests (API): 202 without waiting for a slow fake stage, the Document is PROCESSING while the job is queued, 404, 409 for a PROCESSING document and for an active job (no job, no change), jobs list order.
    - _Requirements: 4.8, 4.9, 14.11, 23.1, 23.6_
    - _Depends on: 15.6, 16.1, 16.4, 16.7, Phase gate: 10_
  - [x] 16.11 Write property test for bounded retries and the budget
    - **Property 28: Stage retries and the overall budget are bounded and converge to FAILED**
    - **Validates: Requirements 14.5, 21.4, 23.1**
    - _Depends on: 16.5, 16.7, Phase gate: 10_
  - [x] 16.12 Write property test for the startup sweep
    - **Property 44: Startup sweep leaves no stale PROCESSING document and no unfinished job that is not safely queued**
    - **Validates: Requirements 23.3, 23.8, 14.10**
    - _Depends on: 16.8, 16.18, Phase gate: 10_
  - [x] 16.13 Write property test for upload response independence
    - **Property 29: Upload response time is independent of pipeline processing time**
    - **Validates: Requirements 21.3, 1.2**
    - _Depends on: 16.9, Phase gate: 10_
  - [x] 16.14 Write property test for the OCR re-run reset
    - **Property 48: Re-running OCR resets downstream data completely**
    - **Validates: Requirements 23.6, 9.8**
    - _Depends on: 16.6, 16.7, Phase gate: 10_
  - [x] 16.15 Add the background-load responsiveness test
    - An integration test runs fake slow stages while it measures `GET /api/health` and `GET /api/documents` latency over repeated calls with generous thresholds (for example 1 s and 3 s at the 95th percentile, using fakes so it is stable). Real-hardware numbers are measured manually in task 59.1.
    - _Requirements: 21.2, 21.6_
    - _Depends on: 16.9, 17.1, Phase gate: 10_
  - [x] 16.16 Implement the `JobWatchdog` for stuck jobs
    - `services/job_watchdog.py`, started by `JobRunner.start()` and waking every 30 s: it selects `running` jobs whose `deadline_at` has passed or whose `heartbeat_at` is older than `STUCK_JOB_S` (default 120 s). For each it marks the job `failed` ("exceeded the 10-minute budget" or "no progress"), moves the Document PROCESSING to FAILED with `failed_stage` equal to the job's `current_stage` and an audit row, and relies on the fencing of task 16.5 so the late worker's writes are discarded. A thread that never returns keeps its pool slot (OI-46 limitation, documented); the startup sweep repairs the state after a restart. Clock and interval are injectable.
    - Tests (integration, injected clock): a running job past its deadline and one with a stale heartbeat are failed and their Documents become FAILED with the running stage; a healthy job is untouched; a late worker write is discarded; the failed Document is accepted by `POST /retry` with a fresh budget; `STUCK_JOB_S` is read from settings.
    - _Requirements: 14.5, 21.4, 23.8_
    - _Depends on: 16.5, 16.8, Phase gate: 10_
  - [x] 16.17 Implement Retry resumption (`retry_service`)
    - `services/retry_service.py` `start_retry(session, document_id)`: 404 if absent; 409 `CONFLICT` naming the current status when the status is not FAILED (including NEEDS_REVIEW) and 409 defensively when `failed_stage` is empty or unknown; otherwise, in one transaction, `StatusTransitionService` FAILED to PROCESSING (clears `failed_stage` and `last_error`, kept in the audit row) and one `queued` job with `start_stage = failed_stage`. The worker runs `resume_plan(start_stage)` with a fresh `JOB_BUDGET_S`: it never calls a stage module earlier than `failed_stage`, reuses the stored results of earlier stages unchanged, and replaces only the data of the failed stage and later stages (design 3.5.1 table). In this phase `preprocessing` resets everything derived and `ocr` resets from `ocr_results` onward but keeps page images (`reset_downstream(keep_page_images=True)`); `classification`, `extraction`, `validation` and `indexing` are added by tasks 23.4, 24.7, 31.5 and 39.2. After the last stage `decide_escalation` runs on the stored snapshot, so a resumed run ends COMPLETED, NEEDS_REVIEW with the matching `review_reason`, or FAILED with a new `failed_stage` and `last_error`, after which another Retry is accepted (Req 23.13).
    - Tests (integration with fakes, `preprocessing` and `ocr`): resume at `ocr` makes zero preprocessing calls and reuses the stored images; resume at `preprocessing` runs everything; a second failure sets the new `failed_stage` and a further Retry is accepted; PENDING, PROCESSING, COMPLETED, NEEDS_REVIEW and APPROVED give 409 naming the status with no job and no change; an unknown id gives 404.
    - _Requirements: 23.8, 23.9, 23.10, 23.13, 14.11_
    - _Depends on: 11.2, 16.6, 16.7, Phase gate: 10_
  - [x] 16.18 Implement `POST /api/documents/{id}/retry`
    - Add the route (no body) to `routes_documents.py`: 202 `{job_id, status:"PROCESSING", job_status:"queued"}` for a FAILED Document, 404 for an unknown id, 409 `CONFLICT` for any status other than FAILED (the message names the current status), each rejection creating no job and changing nothing. It requires `require_auth` and is not subject to the upload queue gate.
    - Tests (API): 202 without waiting for a slow fake; the Document is PROCESSING with `failed_stage` and `last_error` cleared and the audit row holding the cleared values; 404; 409 for each of the five other statuses with the status named; a Document FAILED by the sweep and one FAILED by the watchdog are both accepted; the response shape equals the `/ocr` response.
    - _Requirements: 23.8, 23.9, 14.11, 4.9_
    - _Depends on: 16.10, 16.17, Phase gate: 10_
  - [x] 16.19 Write the Phase 2 recovery scenario tests (design 23)
    - Table-driven integration and API tests with fakes, one per scenario row that exists in this phase: 1a startup sweep of a `running` job, of a queued job on a PROCESSING Document and of a job-less PROCESSING Document (FAILED, retryable); 1b a queued job on a PENDING Document is re-queued and stays PENDING; 4a OCR where every page fails (`failed_stage` is `preprocessing` when no page rendered, otherwise `ocr`; the original is kept; Retry resumes there); 4b some pages failed (the run continues and failed pages show their error); 6 queue full (429, nothing stored); 7a stuck job (watchdog); 7b stage timeout on every attempt ends FAILED with that stage; 8 delete while PROCESSING (409, nothing removed); 9 Retry on a non-FAILED status (409 naming the status). Each case asserts the resulting status and fields and that every observed `audit_log` transition is a member of `TRANSITIONS`.
    - _Requirements: 23.14, 23.3, 23.5, 23.7, 23.8, 23.9, 4.6, 21.4_
    - _Depends on: 15.11, 16.9, 16.12, 16.16, 16.18, 17.5, Phase gate: 10_

- [x] 17. Document listing, detail, deletion, dashboard statistics and page images
  - [x] 17.1 Implement `GET /api/documents` and `GET /api/documents/{id}`
    - List sorted by `uploaded_at` descending (empty list when none). Detail returns metadata including `status`, `failed_stage`, `last_error`, `review_reason`, `escalated`, `index_status`, plus `jobs`, `ocr_results` sorted ascending by page (bounding boxes only when `include_boxes=true`), the latest extraction, validation results and the latest review, with `null` or `[]` when absent. 404 envelope for an unknown id. Responses within 2 s on fixtures.
    - Tests (API): empty list, ordering, detail with and without sub-records, boxes omitted by default, 404.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 4.7_
    - _Depends on: 16.18, Phase gate: 10_
  - [x] 17.2 Write property test for listing and not-found
    - **Property 3: Document listing is always sorted and reflects existence**
    - **Validates: Requirements 2.1, 2.2, 2.5**
    - _Depends on: 17.1, 17.5, Phase gate: 10_
  - [x] 17.3 Write property test for detail sub-records
    - **Property 4: Document detail reflects presence of sub-records accurately**
    - **Validates: Requirements 2.3, 2.4**
    - _Depends on: 17.1, Phase gate: 10_
  - [x] 17.4 Write property test for OCR result ordering
    - **Property 9: OCR results are returned and displayed in ascending page order with failure indicators**
    - **Validates: Requirements 4.7**
    - Backend ordering and failed-page flags; the view half is the example component test of task 18.4.
    - _Depends on: 17.1, Phase gate: 10_
  - [x] 17.5 Implement ordered document deletion and `DELETE /api/documents/{id}`
    - `document_service.delete_document`: under the `DeletionRegistry` lock and a `BEGIN IMMEDIATE` read, return 409 `CONFLICT` with nothing modified when the status is PROCESSING and 404 when absent. Otherwise delete vectors first, then files under `uploads`, `processed` and `extracted`, then the database row last (cascade removes every child and the FTS rows through triggers). A failure returns `DELETE_PARTIAL_FAILURE` naming each failed part, keeps the row and allows a repeat. A queued job is removed by the cascade.
    - Tests (integration and API): success then 404 on GET and absence from the list; each part failing in turn; the retry succeeds; PROCESSING gives 409 and changes nothing.
    - _Requirements: 2.5, 2.6, 2.7, 2.8, 23.5_
    - _Depends on: 12.2, 16.4, 17.1, Phase gate: 10_
  - [x] 17.6 Write property test for the delete invariant
    - **Property 5: Deleting a document leaves no trace of it and no effect on others (invariant)**
    - **Validates: Requirements 2.6, 2.7, 20.9**
    - Discover tables with `inspect(engine).get_table_names()`, select every table with a `document_id` column, seed two documents in each plus chunks, FTS rows, fake vectors and files, delete one, and assert zero rows, FTS entries, vectors and files for it and byte-identical data for the other. A second assertion fails if such a table lacks `ON DELETE CASCADE`. Tasks 37.4 and 44.1 re-run it after the FTS and chat tables exist.
    - _Depends on: 17.5, Phase gate: 10_
  - [x] 17.7 Write property test for deleting a PROCESSING document
    - **Property 46: Deleting a PROCESSING document is rejected and changes nothing**
    - **Validates: Requirements 23.5, 2.6**
    - Include the race: a delete that wins before the worker claims a queued job makes the worker skip it without writes.
    - _Depends on: 17.5, Phase gate: 10_
  - [x] 17.8 Implement `GET /api/dashboard/stats`
    - `routes_dashboard.py` returns counts for all six statuses (zero-filled), per document type (including unclassified and none, zero-filled) and the number awaiting review (NEEDS_REVIEW). NEEDS_REVIEW is not counted as an error.
    - Tests (API): an empty database gives all zeros; mixed data.
    - _Requirements: 12.4, 12.7_
    - _Depends on: Phase gate: 10_
  - [x] 17.9 Write property test for dashboard counts
    - **Property 25: Dashboard counts are a correct, complete tally**
    - **Validates: Requirements 12.4, 12.7**
    - _Depends on: 17.8, Phase gate: 10_
  - [x] 17.10 Implement `GET /api/documents/{id}/pages/{page}/image`
    - Add the route with the optional query parameter `variant` (`display` by default, or `ocr`; `display` is also accepted explicitly). It returns the Display_Image by default and the OCR_Input_Image for `?variant=ocr`, resolved through `PageImageStore` (task 13.4) from the database record and `resolve_under_data_dir` only, never from user input. 404 with a message naming the missing item when the Document does not exist, the page is outside the Document's pages, or the requested file was not produced (for example the page failed preprocessing); 422 identifying `variant` as invalid for any other value. When `docs/spikes/display-copy.md` decided "not needed", `resolve("display")` falls back to the OCR image and the contract is unchanged. The route requires `require_auth`; the Frontend fetches it as a blob (task 18.1).
    - Tests (API and validation): default returns the display file, `variant=display` the same, `variant=ocr` the OCR file, `variant=other` gives 422 naming `variant`; 404 for an unknown Document, page 0, a page beyond the last page and a failed page; `..` and encoded separators never read outside `DATA_DIR/processed`; 401 without a token when one is configured.
    - _Requirements: 3.8, 3.9, 12.9, 22.1, 22.3_
    - _Depends on: 1.10, 13.4, 17.5, Phase gate: 10_
  - [x] 17.11 Write property test for page images and the original upload
    - **Property 56: Page images keep the original unchanged and the display copy is never binarized**
    - **Validates: Requirements 3.3, 3.7, 3.8, 3.9, 3.10**
    - For any uploaded PDF or image and any page: the original in `data/uploads` is byte-for-byte unchanged after preprocessing; the OCR-input and display images exist only as `data/processed/<doc_id>/<page>_ocr.png` and `<page>_display.png`; the display image has more than two distinct gray levels whenever the rendered page does while the OCR image is binarized; the endpoint returns display by default and with `?variant=display`, the OCR image with `?variant=ocr`, a validation error naming `variant` for other values and 404 naming the missing item. If the display-copy spike chose a single image, the property asserts the fallback recorded there.
    - _Depends on: 17.10, Phase gate: 10_

- [x] 18. Frontend: documents, details and dashboard counts
  - [x] 18.1 Add document, job, retry, page-image and stats functions to `api.ts`
    - `uploadDocument` (multipart), `listDocuments`, `getDocument(id, {includeBoxes})`, `deleteDocument` (409 surfaced as `ApiError`), `triggerOcr`, `retryDocument` (POST `/retry`, returns `JobAccepted`), `getJob`, `listDocumentJobs`, `getDashboardStats`, and `fetchPageImage(id, page, {variant})` that fetches `GET /api/documents/{id}/pages/{page}/image` as a blob with the bearer header and returns an object URL (display by default, `variant: 'ocr'` adds `?variant=ocr`). Matching types (`DocumentRecord` with `failed_stage`, `last_error`, `review_reason`, `escalated`, `index_status`; `JobAccepted`; `JobStatus`).
    - Tests (mocked fetch): path, method and error mapping per call, the 202 body, 409 for retry, 429 for upload, the image request carries the bearer header and the `variant` query only when requested, an object URL is returned.
    - _Requirements: 12.2, 12.9, 4.8, 23.8, 3.8_
    - _Depends on: Phase gate: 10_
  - [x] 18.2 Implement the `usePolling` hook
    - Poll `getDocument` every `getPollIntervalMs()` (task 8.1: `VITE_POLL_INTERVAL_MS`, default 2000 ms; no literal interval in the hook) while the status is PENDING or PROCESSING; stop for COMPLETED, FAILED, NEEDS_REVIEW and APPROVED and on unmount. Expose the latest document with its `jobs`. Resuming after a Retry or extract trigger starts the hook again.
    - Tests (fake timers): the default interval is 2000 ms and an overridden interval is used; starts for PENDING and PROCESSING, stops for each of the other four statuses, stops on unmount, continues after one failed poll.
    - _Requirements: 12.8, 24.1, 24.4_
    - _Depends on: 18.1, Phase gate: 10_
  - [x] 18.3 Implement the Documents page
    - `UploadDropzone` (client-side extension hint), `DocumentTable`, `StatusBadge` for all six statuses, delete with confirmation and a clear message for 409, a duplicate notice, rejection messages by error code (type, size with the limit, pages with the limit and count found, encrypted, corrupt, insufficient resources, and for 429 queue full naming `MAX_QUEUED_JOBS` with a retry-later hint), and list polling at `getPollIntervalMs()` only while any visible document is PENDING or PROCESSING.
    - Tests: upload success, duplicate notice, each rejection message including 429, delete confirm, 409 message, error banner with retry.
    - _Requirements: 1.2, 1.3, 1.4, 1.6, 1.9, 1.10, 1.12, 2.1, 12.5, 12.6, 12.8_
    - _Depends on: 18.1, 18.2, Phase gate: 10_
  - [x] 18.4 Implement `DocumentDetails` with failure, review-reason, Retry and page-image display
    - `OcrPageViewer` shows each page's text in ascending page order with a failure indicator and reason for failed pages, and the page's Display_Image fetched through `fetchPageImage` and shown from the object URL (never a Backend URL in an `img src`; the URL is revoked on unmount). `JobStatusPanel` shows `failed_stage`, `last_error` and the job status for FAILED documents and `review_reason` with the job status for NEEDS_REVIEW documents, the review reason styled as information and not as an error (Req 12.11), plus the job list from `listDocumentJobs`. While the status is FAILED a Retry control calls `retryDocument` and resumes polling (Req 12.10); a 409 shows the backend message. A "Run OCR again" button calls `triggerOcr`, starts polling and shows a message on 409.
    - Tests: ascending order with scrambled input; failed-page indicator; `failed_stage` and `last_error` for FAILED; `review_reason` as information (no error styling) for NEEDS_REVIEW; the Retry control only for FAILED, calling `retryDocument` then polling; 409 message; the image is fetched through `api.ts` only; polling stops on a terminal status; the rerun button.
    - _Requirements: 4.7, 4.8, 12.8, 12.9, 12.10, 12.11, 18.4_
    - _Depends on: 18.1, 18.2, Phase gate: 10_
  - [x] 18.5 Add Dashboard count tiles
    - Show counts per status (all six), per type and awaiting review from `getDashboardStats`, `0` for empty categories and an empty-state message when no documents exist.
    - Tests: zero-count state with message, populated state.
    - _Requirements: 12.4, 12.7_
    - _Depends on: 18.1, Phase gate: 10_

- [x] 19. Phase 2 documentation and traceability
  - [x] 19.1 Write the initial `docs/database.md`
    - ERD, the six Blueprint tables, additions (`processing_jobs`, `audit_log`, new `documents` columns), constraints, relative `file_path`, cascade and deletion order. Add the file to the docs test list.
    - _Requirements: 16.4_
    - _Depends on: Phase gate: 10_
  - [x] 19.2 Write the initial `docs/api.md`
    - Upload (including the 429 `QUEUE_FULL` and 503 `INSUFFICIENT_RESOURCES` bodies), list, detail, delete (409 while PROCESSING), `ocr`, `retry` (202, 404, 409 naming the status), jobs, the page image endpoint with `?variant=ocr`, dashboard stats, health, the error envelope and codes, the Req 24 settings table with defaults, and the Phase 2 recovery scenarios, with PowerShell examples (`Invoke-RestMethod`, `curl.exe -F`) and the bearer-token header. Add the file to the docs test list.
    - _Requirements: 16.4_
    - _Depends on: 15.6, 16.10, 16.18, 17.1, 17.5, 17.8, 17.10, 19.1, Phase gate: 10_
  - [x] 19.3 Update the traceability matrix and spike results for Phase 2
    - Fill the `docs/traceability.md` rows owned by Phase 2 and run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 2`. Update `docs/spikes/README.md` with the Phase 2 spike outcomes as applied (pypdfium2 license row, encrypted-PDF rule, connectivity setting, display-copy decision) and list the open decisions for the user.
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 11.3, 11.4, 11.5, 12.4, 13.5, 13.6, 14.4, 15.2, 15.7, 15.8, 15.9, 15.10, 15.11, 16.3, 16.11, 16.13, 16.14, 16.15, 16.19, 17.2, 17.3, 17.4, 17.6, 17.7, 17.9, 17.11, 18.3, 18.4, 18.5, 19.2, Phase gate: 10_

- [x] 20. Checkpoint - Phase 2 complete (upload, preprocessing, OCR, jobs, Retry, startup sweep, settings)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped), including the Phase 2 recovery scenario tests (task 16.19) and the settings tests (tasks 4.1, 4.6, 8.1). Run `check_traceability.py --phase 2` and confirm the Phase 2 spike results are recorded.
  - Present the results and record `Checkpoint 20: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 3 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 11.1, 11.2, 11.3, 11.4, 11.5, 12.1, 12.2, 12.3, 12.4, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 14.1, 14.2, 14.3, 14.4, 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7, 15.8, 15.9, 15.10, 15.11, 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.10, 16.11, 16.12, 16.13, 16.14, 16.15, 16.16, 16.17, 16.18, 16.19, 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7, 17.8, 17.9, 17.10, 17.11, 18.1, 18.2, 18.3, 18.4, 18.5, 19.1, 19.2, 19.3_

### Phase 3: AI Classification and Extraction

- [x] 21. Ollama integration
  - [x] 21.1 Implement `OllamaClient`
    - `services/ai/ollama_client.py` (shared singleton created in `app/bootstrap/ollama.py`; pooled httpx client; `httpx` is already a dependency). `generate_json(prompt, timeout_s)` posts to `/api/generate` with `stream:false`, `format:"json"`, `keep_alive`, `options:{num_ctx, temperature:0}` and `think` only when `OLLAMA_THINK` is not None, and returns the raw string so callers can store it. `health(timeout_s=2.0)`. Map `httpx.TimeoutException` and `httpx.RequestError` to a typed `LlmUnavailable`. Only `OLLAMA_BASE_URL` is used. Never log prompts or responses. The model tag, `num_ctx` and thinking behavior come from `docs/spikes/model-tag.md` (task 1.4).
    - Tests (httpx `MockTransport`): the request body contains `num_ctx`, `temperature 0`, `keep_alive` and `format`; `think` omitted when None; success, timeout, connection refused, health true and false. A `live` test that fails if Ollama is down.
    - _Requirements: 5.6, 6.8, 6.10, 11.5, 13.3, 18.3_
    - _Depends on: 1.4, Phase gate: 20_
  - [x] 21.2 Wire the Ollama health probe and the non-blocking warm-up
    - Register the real probe with `health_service`. `app/bootstrap/warmup.py` starts a daemon thread that sends a one-token generate call (with `keep_alive`), logs and never raises, and never blocks startup or health; a failure is retried on first use.
    - Tests: health shows `ollama` available or unavailable with a fake client; a failing warm-up does not stop startup.
    - _Requirements: 13.1, 13.3, 21.2_
    - _Depends on: 21.1, Phase gate: 20_

- [x] 22. Prompts and extraction schemas
  - [x] 22.1 Implement the prompt registry
    - `services/ai/prompts/*.jinja2` (classify, extract_invoice, extract_receipt, extract_contract, rag_answer) and a `PromptRegistry` (add `jinja2` with a `docs/decisions.md` entry). Classification asks for `document_type` and `confidence`; extraction may ask for a `field_confidence` map; `rag_answer` numbers context from 1. Long OCR text is truncated to fit `OLLAMA_NUM_CTX` minus an output budget and the truncation is reported to the caller for `error_details` (OI-24).
    - Tests (unit): rendering per template, truncation boundary, 1-based numbering.
    - _Requirements: 5.1, 6.1, 11.1, 19.5_
    - _Depends on: Phase gate: 20_
  - [x] 22.2 Implement the invoice schemas and shared extraction helpers
    - `schemas/invoice.py`: `LenientLineItem`, `InvoiceLenient` (nullable or `str | float | int` fields, `extra="allow"`), the Strict `InvoiceSchema` and `LineItem` (design 6.3), and a shared `json_default` encoder for Decimal and date. Strict models serialize with `model_dump(mode="json")`.
    - Tests (unit): lenient accepts invalid dates, numeric strings and unknown keys; strict rejects them with field names.
    - _Requirements: 6.4, 6.5_
    - _Depends on: Phase gate: 20_
  - [x] 22.3 Implement the receipt and contract schemas and `schema_for`
    - `schemas/receipt.py` (the Strict model requires `document_number`), `schemas/contract.py`, each with its Lenient model, and `schema_for(document_type)` and `lenient_for(document_type)` lookups.
    - Tests (unit): exactly one Strict and one Lenient model per type, the receipt Strict schema requires `document_number`, an unknown type raises.
    - _Requirements: 6.4_
    - _Depends on: 22.2, Phase gate: 20_
  - [x] 22.4 Write property test for strict schema round trip
    - **Property 12: Strict extraction schemas round-trip through JSON**
    - **Validates: Requirements 20.6, 6.4**
    - Build the Hypothesis strategies (`invoice_strategy`, `receipt_strategy`, `contract_strategy`, `lenient_extraction_strategy`) in `tests/fixtures/strategies.py`.
    - _Depends on: 22.3, Phase gate: 20_

- [x] 23. Document classification
  - [x] 23.1 Implement `OllamaClassifier`
    - In `services/ai/classify.py`: empty OCR text returns unclassified without calling the LLM; otherwise one call with a single repair re-prompt when the output is not a JSON object; a type outside {invoice, receipt, contract} becomes `unclassified`; confidence is clamped to 0.00..1.00. It returns a `ClassificationResult` only: it never sets status and applies no threshold. A response that cannot be parsed after the repair, and transport errors, are raised as technical errors for the runner's retry (Req 5.6).
    - Tests (unit with `FakeOllamaClient`): each branch, the repair path, clamping, the LLM never called for empty text, unparsable output raises a technical error.
    - _Requirements: 5.1, 5.2, 5.5, 5.6, 5.7_
    - _Depends on: 21.1, 22.1, Phase gate: 20_
  - [x] 23.2 Persist classification
    - Store `document_type` and `classification_confidence` on the document before extraction through `documents_repo`. A reviewer override (tasks 25.2, 32.3) sets confidence to NULL. Low confidence keeps the assigned type and confidence.
    - Tests (integration): values stored, low confidence keeps type and confidence, NULL after an override.
    - _Requirements: 5.3, 5.4_
    - _Depends on: 23.1, Phase gate: 20_
  - [x] 23.3 Add the classification stage to the pipeline plan
    - `app/services/stages/classification.py`: after OCR, classify and persist, then report the result to the runner. Uncertainty (empty text, unclassified or out-of-set type, confidence below `CONFIDENCE_THRESHOLD`) skips extraction and validation and lets `decide_escalation` finish the run: NEEDS_REVIEW with `review_reason` `empty_text`, `unclassified` or `low_confidence`, `failed_stage` and `last_error` NULL, the classification job `succeeded` and the `review_reason` written in the audit entry (Req 5.4, 5.5, 5.7, 5.9, 5.10). A technical failure after the automatic retries (Ollama unreachable, error, 60 s timeout, unparsable response) ends FAILED with `failed_stage='classification'` and `last_error`, the job `failed` and no `review_reason` (Req 5.6). No stage sets status.
    - Tests (integration with fakes): high confidence continues; low confidence, unclassified and empty text each end NEEDS_REVIEW with the right reason and no error fields; unreachable Ollama and an unparsable response after 3 retries end FAILED with `failed_stage='classification'`; the audit rows carry `review_reason` or `failed_stage`.
    - _Requirements: 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 14.7_
    - _Depends on: 23.2, Phase gate: 20_
  - [x] 23.4 Extend Retry to resume at classification
    - Add `classification` to `retry_service` (task 16.17): a FAILED Document with `failed_stage='classification'` reuses the stored OCR results and page images, runs classification and continues through the plan. A resumed classification that finds low confidence, an out-of-set type or empty text ends NEEDS_REVIEW with the matching `review_reason`, never FAILED (Req 23.11); a repeated technical failure ends FAILED again and Retry stays available.
    - Tests (integration with fakes): zero OCR and preprocessing calls on resume; each uncertain outcome ends NEEDS_REVIEW; success continues to extraction; a second failure keeps `failed_stage='classification'` and a third Retry is accepted.
    - _Requirements: 23.10, 23.11, 23.13, 5.6_
    - _Depends on: 23.3, Phase gate: 20_
  - [x] 23.5 Write property test for classification outcomes
    - **Property 10: Classification uncertainty is a review reason, and only a technical failure is an error**
    - **Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 14.9**
    - _Depends on: 23.3, Phase gate: 20_

- [x] 24. Structured extraction
  - [x] 24.1 Implement `OllamaExtractor` with lenient parsing
    - In `services/ai/extract.py`: render the type's prompt, call the LLM (`EXTRACT_TIMEOUT_S`), strip a leading reasoning block, parse a JSON object leniently, allow at most one repair re-prompt, and return `ExtractionOutcome` with `raw_output`, the parsed dict (not coerced), `extraction_status` (`succeeded` only if `Strict.model_validate` passes, `invalid` if an object fails it, `failed` if no object could be parsed) and `error_details`. Transport errors propagate to the runner. No paid or remote API is called.
    - Tests (unit with fakes): strictly valid, invalid dates preserved, non-JSON output, repair success, reasoning block stripped.
    - _Requirements: 6.1, 6.5, 6.6, 6.7, 6.10_
    - _Depends on: 21.1, 22.1, 22.3, Phase gate: 20_
  - [x] 24.2 Extend the extraction repository with latest and round-trip support
    - `latest(document_id)` (by `created_at`, ties by `rowid`), `create` for every attempt, `extracted_json` and `raw_output` never updated after creation, Decimal and date values survive the JSON encoder.
    - Tests (integration): several attempts return the latest; immutability.
    - _Requirements: 6.6, 8.10_
    - _Depends on: Phase gate: 20_
  - [x] 24.3 Write property test for extraction record round trip
    - **Property 13: Extraction records round-trip through storage, lenient or strict**
    - **Validates: Requirements 20.7, 6.5, 6.6**
    - _Depends on: 22.4, 24.2, Phase gate: 20_
  - [x] 24.4 Write property test for lenient storage
    - **Property 42: Lenient storage never loses model output**
    - **Validates: Requirements 6.5, 6.6, 6.7**
    - _Depends on: 22.4, 24.1, 24.2, Phase gate: 20_
  - [x] 24.5 Implement the extraction service
    - `extraction_service.py`: the stage body. Store one `extraction_records` row per attempt; write `DATA_DIR/extracted/<document_id>.json` only when `extraction_status='succeeded'` and keep the record if only the file save fails, recording that on the job (Req 6.9); store a `failed` record with error details when the LLM is unavailable on every attempt (Req 6.8).
    - Tests (integration): each outcome, no file on invalid or failed, the record kept on a file-save failure.
    - _Requirements: 6.5, 6.6, 6.7, 6.8, 6.9_
    - _Depends on: 24.1, 24.2, Phase gate: 20_
  - [x] 24.6 Add the extraction stage to the pipeline plan
    - `app/services/stages/extraction.py`: after classification when the type is extractable, run the extraction service body. Invalid or unparsable output ends NEEDS_REVIEW with `review_reason=extraction_invalid` through `decide_escalation`, with the error details on the job and no `failed_stage` or `last_error` (Req 6.7). An unreachable LLM or a 120 s timeout on every attempt ends FAILED with `failed_stage='extraction'` (Req 6.8). A `start_stage='extraction'` job runs extraction, validation (once task 31.5 lands) and the decision only.
    - Tests (integration with fakes): valid, invalid, non-JSON and timeout paths and the extraction-only start.
    - _Requirements: 6.1, 6.7, 6.8, 14.7_
    - _Depends on: 23.3, 24.5, Phase gate: 20_
  - [x] 24.7 Extend Retry to resume at extraction
    - Add `extraction` to `retry_service`: reuse everything up to classification, run extraction (a new `extraction_records` row; earlier rows are history), validation when registered, and the decision.
    - Tests (integration with fakes): zero OCR and classification calls on resume; a new extraction row; NEEDS_REVIEW or COMPLETED or a new FAILED per the fake outcome.
    - _Requirements: 23.10, 23.13, 6.8_
    - _Depends on: 23.4, 24.6, Phase gate: 20_

- [x] 25. Extract endpoint and the document_type override
  - [x] 25.1 Implement `POST /api/documents/{id}/extract`
    - Add the route to `routes_documents.py` with the optional-body `ExtractRequest`. Validate existence (404), eligibility (422 `DOCUMENT_NOT_ELIGIBLE` for an unclassified or non-extractable effective type, no extraction record and no job) and `can_transition(current, PROCESSING)` (409). In one transaction move the Document to PROCESSING and insert one `queued` job with `start_stage='extraction'`, then return `202 {job_id, status, job_status}` without waiting. 404, 409 and 422 create no job and no record (Req 6.2, 6.3).
    - Tests (API): 202 immediately with a slow fake, 404, 422, 409, no job created on each rejection.
    - _Requirements: 6.1, 6.2, 6.3, 4.9_
    - _Depends on: 24.5, Phase gate: 20_
  - [x] 25.2 Implement the `document_type` override from NEEDS_REVIEW
    - `ExtractRequest.document_type` is `Literal["invoice","receipt","contract"] | None`. Fixed check order (design 6.2.1): 1 Document exists (404); 2 value in the set (422 identifying `document_type`); 3 an override requires status NEEDS_REVIEW (409 naming the current status); 4 effective type extractable and PROCESSING permitted (422 or 409). Checks 1 to 4 change nothing and create no job. When they pass, ONE database transaction: set `documents.document_type` to the override and `classification_confidence` to NULL; write one audit entry (Document id, previous type, new type, source `"reviewer override"`, timestamp; `reason='reviewer override'`, `details.event='document_type_override'`); move NEEDS_REVIEW to PROCESSING through `StatusTransitionService`, which clears `review_reason` and keeps the previous value in that transition's audit entry (Req 6.14); insert the `queued` job with `start_stage='extraction'`. The Extractor uses the Extraction_Schema of the override type. An extract request without an override on a NEEDS_REVIEW Document of a valid type is a normal re-extraction with the same transition.
    - Tests (API and integration): override accepted only from NEEDS_REVIEW, a 409 from each of the other five statuses naming the status, an invalid value gives 422 naming `document_type`, each rejection leaves data and jobs unchanged, the success transaction writes the override audit row plus the transition audit row and clears `review_reason`, an injected failure inside the transaction rolls everything back, the extraction uses the override type's schema.
    - _Requirements: 6.11, 6.12, 6.13, 6.14, 14.11_
    - _Depends on: 25.1, Phase gate: 20_
  - [x] 25.3 Write property test for extraction outcomes
    - **Property 11: Extraction outcome is a deterministic function of eligibility and LLM output**
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 6.9**
    - _Depends on: 24.6, 25.1, Phase gate: 20_
  - [x] 25.4 Write property test for trigger endpoints
    - **Property 45: Trigger endpoints answer 202 immediately and create exactly one job**
    - **Validates: Requirements 4.8, 4.9, 6.1, 23.1, 23.8**
    - Covers `/ocr`, `/extract` and `/retry`, and completes the endpoint half of Property 41: no job is created when PROCESSING is not a permitted target.
    - _Depends on: 25.1, Phase gate: 20_
  - [x] 25.5 Write property test for the override rules
    - **Property 54: A document_type override on extract is accepted only from NEEDS_REVIEW and is fully recorded**
    - **Validates: Requirements 6.11, 6.12, 6.13, 6.14, 14.11**
    - Requirement 8.15 (the Review_Center control that sends the override) is covered by the Frontend tests of task 33.3.
    - _Depends on: 25.2, Phase gate: 20_

- [x] 26. Phase 3 integration and recovery scenario tests
  - [x] 26.1 Write the classification and extraction pipeline integration tests
    - Happy path through extraction; low confidence, unclassified and empty text each ending NEEDS_REVIEW; extraction schema failure; LLM timeout ending FAILED; a re-extraction on a NEEDS_REVIEW document that keeps the older extraction row.
    - _Requirements: 5.4, 5.5, 6.7, 6.8, 20.1_
    - _Depends on: 24.6, 24.7, Phase gate: 20_
  - [x] 26.2 Write the first-milestone end-to-end test with fakes
    - One API integration test with fakes for the heavy stages and the real SQLite and job runner proves the Blueprint's first milestone: upload, the Document leaves PENDING by polling `GET /api/documents/{id}`, OCR results come back in page order, the page image endpoint returns a display image, the data survives an application restart (a new app on the same database file), and `GET /api/health` reports Ollama `available` with the fake client.
    - _Requirements: 4.6, 4.7, 13.1, 21.3, 20.1_
    - _Depends on: 21.2, Phase gate: 20_
  - [x] 26.3 Write the Phase 3 recovery scenario tests (design 23)
    - Table-driven tests with fakes: scenario 2 classification technical failure (FAILED `failed_stage=classification`, OCR data kept) then Retry reaching COMPLETED or NEEDS_REVIEW; scenario 3a extraction technical failure (FAILED `failed_stage=extraction` with a `failed` extraction row) then Retry creating a new row; scenario 3b invalid extraction ending NEEDS_REVIEW with `extraction_invalid`, then a re-extract moving NEEDS_REVIEW to PROCESSING; scenario 9 an extract override outside NEEDS_REVIEW (409 naming the status, no change). Each case asserts the resulting status and fields and that every observed `audit_log` transition is in `TRANSITIONS` (rows with `details.event='document_type_override'` are excluded because they are not transitions).
    - _Requirements: 23.14, 23.8, 23.10, 23.11, 6.7, 6.8, 6.12_
    - _Depends on: 23.4, 24.7, 25.2, 26.1, Phase gate: 20_

- [x] 27. Frontend: classification and extraction display
  - [x] 27.1 Add extraction types and `extractDocument` to `api.ts`
    - `extractDocument(id, {documentType?})` returns `JobAccepted` and sends the override only when supplied; types for extraction records (`extraction_status`, `raw_output`, `error_details`).
    - Tests (mocked fetch): the 202 body, the override in the request body, 409 and 422 mapping.
    - _Requirements: 12.2, 6.1, 6.11_
    - _Depends on: Phase gate: 20_
  - [x] 27.2 Show type, confidence and extracted fields on `DocumentDetails`
    - Display document type, classification confidence, extraction status and error, the extracted JSON as stored, the `review_reason` as information, and an "Extract" button that calls the endpoint, shows the 202 job and starts polling, with a message on 409 or 422.
    - Tests: succeeded and failed extraction rendering, button states, the 409 message, an error banner with retry, polling resumes after the trigger.
    - _Requirements: 6.1, 12.5, 12.6, 12.8, 12.11_
    - _Depends on: 27.1, Phase gate: 20_

- [x] 28. Phase 3 documentation and traceability
  - [x] 28.1 Update docs for Phase 3
    - `docs/api.md` (extract, the override and its 409 and 422 rules, 202 shape), `docs/licenses.md` (Qwen model and Jinja2 rows), `docs/decisions.md` (OI-24 limitation: long documents may exceed the model context and are truncated, recorded in `error_details`), `docs/architecture.md` (job and status flow, review reason versus error, lenient versus strict). Add changed files to the docs test list.
    - _Requirements: 16.4, 17.3, 21.1_
    - _Depends on: 24.7, 25.2, Phase gate: 20_
  - [x] 28.2 Update the traceability matrix and spike results for Phase 3
    - Fill the Phase 3 rows of `docs/traceability.md`, run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 3`, and update `docs/spikes/README.md` with the model tag, license and measured RAM as used by the Ollama integration.
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 22.4, 23.5, 24.3, 24.4, 25.3, 25.4, 25.5, 26.2, 26.3, 27.2, 28.1, Phase gate: 20_

- [x] 29. Checkpoint - Phase 3 complete (classification, extraction, override)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped), including the Phase 3 recovery scenario tests (task 26.3). Run `check_traceability.py --phase 3` and confirm the Phase 3 spike results (model tag and license) are recorded.
  - Present the results and record `Checkpoint 29: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 4 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 21.1, 21.2, 22.1, 22.2, 22.3, 22.4, 23.1, 23.2, 23.3, 23.4, 23.5, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7, 25.1, 25.2, 25.3, 25.4, 25.5, 26.1, 26.2, 26.3, 27.1, 27.2, 28.1, 28.2_

### Phase 4: Validation and Review

- [ ] 30. Deterministic validation rules
  - [~] 30.1 Implement the parsing helpers
    - In `services/ai/validate.py`: `parse_date` (ISO 8601 and `DD/MM/YYYY`, real calendar dates only) and `parse_money` (str or number; trims whitespace and thousands separators; rejects NaN and infinity; `Decimal`). No LLM use anywhere in this module.
    - Tests (unit): valid and invalid dates (31/02/2024), money strings, NaN, rounding.
    - _Requirements: 7.3, 7.9_
    - _Depends on: Phase gate: 29_
  - [~] 30.2 Implement `RuleBasedValidator`, the required-fields rule and the date rule
    - `RuleBasedValidator(duplicates: DuplicateLookup)` with the per-type rule lists of design 7.1, running every rule even when one raises (a rule that cannot run records fail with `details` naming the field, at most 1,000 characters). `required_fields` derives the required fields from the Strict schema (`is_required()`); `date_validity` checks every date field. It validates the lenient dict and returns results without writing status or database rows.
    - Tests (unit with `FakeDuplicateLookup`): missing and empty fields, trimmed empties, bad dates, a raising rule does not stop the others.
    - _Requirements: 7.1, 7.3, 7.5, 7.8, 7.9_
    - _Depends on: 30.1, Phase gate: 29_
  - [~] 30.3 Implement the numeric-validity and total-consistency rules
    - `numeric_validity`: every monetary field parses and lies within 0.00 to 999,999,999.99. `total_consistency` (invoice): `sum(line amounts) + tax == total` within 0.01 using `Decimal`; a mismatch records expected, found and difference (found minus expected), each rounded to 2 decimals.
    - Tests (unit): in-range and out-of-range, tolerance edge, mismatch details format, unparseable inputs fail with the field named.
    - _Requirements: 7.3, 7.7, 7.8_
    - _Depends on: 30.2, Phase gate: 29_
  - [~] 30.4 Implement the duplicate rule and `SqlDuplicateLookup`
    - Normalized keys (trim, casefold, collapse spaces, amounts quantized to 0.01): invoice (vendor_name, invoice_number, total_amount), receipt (merchant_name, document_number, total_amount), contract (sorted party names, effective_date). `SqlDuplicateLookup` is a repository adapter that loads the latest extraction JSON of earlier-uploaded Documents of the same type (ordered by `(uploaded_at, id)`) and compares in Python, flagging only the later Document. An unparseable key field reports fail with the field named.
    - Tests (integration): an earlier document makes the later one fail and not the reverse, a different type does not match, normalization equalities.
    - _Requirements: 7.3, 7.4, 7.8, 7.9_
    - _Depends on: 30.3, Phase gate: 29_
  - [~] 30.5 Write property test for the validation rules
    - **Property 14: Each validation rule's pass/fail matches its specification on lenient data**
    - **Validates: Requirements 7.3, 7.4, 7.5, 7.7, 7.8**
    - _Depends on: 30.4, Phase gate: 29_

- [ ] 31. Validation service, endpoint and pipeline stage
  - [~] 31.1 Implement the validation service and the input selection
    - `validation_service.py` with `select_validation_input(session, document_id)`: the `corrected_json` of the latest `review_records` row (by `reviewed_at`) whose `corrected_json` is not NULL; otherwise the `extracted_json` of the latest `extraction_records` row (by `created_at`, ties by `rowid`) whose `extracted_json` is not NULL; otherwise raise a `CONFLICT` with the message "no extraction available" (Req 7.10, 7.11). The selection ignores `extraction_status`, so an `invalid` extraction with stored JSON is validated like any other. Then run the Validator, replace the Document's `validation_results` in one transaction and compute the `DocumentState`. When a rule fails and `can_transition(current, NEEDS_REVIEW)` is true (for example COMPLETED), call `decide_escalation` and `StatusTransitionService`; otherwise store the results and leave the status unchanged without a rejected-transition log. The OI-53 risk (an older review taking precedence over a newer extraction) is implemented as written and recorded in `docs/decisions.md`.
    - Tests (integration): the precedence cases (review newer than extraction, extraction newer than review, null `corrected_json` skipped, null `extracted_json` skipped), no input gives 409 "no extraction available" and creates no `validation_results` row, results replaced, COMPLETED to NEEDS_REVIEW on a failing rule, APPROVED unchanged.
    - _Requirements: 7.1, 7.5, 7.6, 7.10, 7.11, 14.8_
    - _Depends on: 30.4, Phase gate: 29_
  - [~] 31.2 Implement `POST /api/documents/{id}/validate`
    - Returns the rule results synchronously (within 5 s on fixtures); 404 for an unknown id creating no records; 409 `CONFLICT` with the message "no extraction available" when neither a review `corrected_json` nor an extraction `extracted_json` exists, creating no `validation_results` row and leaving all data unchanged.
    - Tests (API and validation): 404 creates nothing, a repeat run returns identical results, the 409 message text.
    - _Requirements: 7.1, 7.2, 7.11_
    - _Depends on: 31.1, Phase gate: 29_
  - [~] 31.3 Write property test for the validation input selection
    - **Property 55: Validation input is the latest non-null corrected JSON, else the latest extraction, else 409**
    - **Validates: Requirements 7.10, 7.11**
    - _Depends on: 31.2, Phase gate: 29_
  - [~] 31.4 Write property test for validation idempotence
    - **Property 15: Validation is idempotent and deterministic**
    - **Validates: Requirements 20.8, 7.9**
    - Include that repeated runs leave exactly one result row per rule.
    - _Depends on: 30.4, 31.2, Phase gate: 29_
  - [~] 31.5 Add the validation stage to the pipeline plan and to Retry
    - `app/services/stages/validation.py`: after extraction, run the Validator on the lenient data and store the results; the end-of-run `decide_escalation` routes any failure to NEEDS_REVIEW (`validation_failed`) and all-pass to COMPLETED (once indexing is in the plan). Extend `retry_service` to resume at `validation` (reuses everything up to extraction, replaces only `validation_results`). Used by both start stages.
    - Tests (integration with fakes): all pass, one rule fails, extraction invalid skips validation but still escalates with `extraction_invalid`, Retry at `validation` makes zero calls to earlier stages.
    - _Requirements: 7.6, 14.7, 23.10_
    - _Depends on: 31.1, Phase gate: 29_

- [ ] 32. Human review backend
  - [~] 32.1 Implement the review request schemas
    - `schemas/review.py`: `ReviewSubmission` (`reviewer_status` Literal approved/corrected, `corrected_json` optional dict, `document_type` Literal invoice/receipt/contract optional, `acknowledgements` list of `{rule, reason}` with a non-empty reason) and the constant `NON_DATA_RULES = {"duplicate"}`.
    - Tests (validation): a missing or invalid `reviewer_status` names that field; an empty reason is rejected.
    - _Requirements: 8.3, 8.7, 8.12, 8.13_
    - _Depends on: Phase gate: 29_
  - [~] 32.2 Implement review validation
    - `review_service.py` validation phase, in this order: 404 for an unknown document; 409 `CONFLICT` whose message names the current status when the status is not NEEDS_REVIEW (PENDING, PROCESSING, COMPLETED, FAILED, APPROVED), before any body validation, storing no `review_records` row and leaving the Document unchanged (Req 8.14); `reviewer_status` check; the override is allowed only when the type is unclassified (otherwise a `document_type` field error) and only from the set (Req 8.11); the effective JSON is `corrected_json` or the latest `extracted_json` (none gives a `corrected_json` field error); the Strict schema of the effective type validates it with each failing field and reason in the 422 (Req 8.5); the Validator re-runs on the effective JSON; each acknowledgement must name a failing non-data rule with a reason (data rules, unknown rules and empty reasons are rejected, Req 8.13).
    - Tests (integration): every rejection stores nothing and leaves the status unchanged; the 409 message names each of the five statuses; a stale-tab case sends an invalid body on a COMPLETED document and still gets 409.
    - _Requirements: 8.4, 8.5, 8.6, 8.7, 8.11, 8.13, 8.14_
    - _Depends on: 30.4, 32.1, Phase gate: 29_
  - [~] 32.3 Implement review persistence and the approval decision
    - In one transaction insert one `review_records` row (with the override and acknowledgements), replace `validation_results` with the re-run, and on an override set `documents.document_type` and `classification_confidence = NULL`. `extraction_records.extracted_json` stays byte-for-byte unchanged (Req 8.10). After commit move NEEDS_REVIEW to APPROVED through `StatusTransitionService` only when every failing rule is an acknowledged non-data rule (`review_reason` is retained); otherwise keep NEEDS_REVIEW and return the remaining failures. After an override call `VectorStore.set_document_type` best effort (failure is logged). Nothing is re-indexed.
    - Tests (integration): approved with an acknowledged duplicate, remaining failures keep NEEDS_REVIEW, the original JSON unchanged, an unclassified document needs the override plus `corrected_json`.
    - _Requirements: 8.3, 8.8, 8.9, 8.10, 8.11, 8.12_
    - _Depends on: 31.1, 32.2, Phase gate: 29_
  - [~] 32.4 Implement `POST /api/documents/{id}/review` and `GET /api/review-queue`
    - Add `routes_review.py`. The queue lists NEEDS_REVIEW documents oldest first, 50 per page, with `review_reason` and `escalated`. 200 with remaining failures, 404, 409 naming the status, 422 with the envelope.
    - Tests (API): queue paging and order, each status code, the 409 body.
    - _Requirements: 8.1, 8.3, 8.5, 8.14_
    - _Depends on: 32.3, Phase gate: 29_
  - [~] 32.5 Write property test for review submission
    - **Property 17: Review submission outcome is a deterministic function of its inputs**
    - **Validates: Requirements 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.12, 8.13, 8.14**
    - _Depends on: 32.4, Phase gate: 29_
  - [~] 32.6 Write property test for approval requiring strict validity
    - **Property 43: Approval requires strict validity**
    - **Validates: Requirements 8.4, 8.5, 8.8, 8.11**
    - _Depends on: 32.4, Phase gate: 29_
  - [~] 32.7 Write property test that a review reason is never an error
    - **Property 50: A review reason is never an error, and an error is never a review reason**
    - **Validates: Requirements 5.4, 5.5, 5.7, 5.9, 5.10, 6.7, 7.6, 14.9, 14.14**
    - Generate pipeline outcomes (empty or present OCR text, classifier outcomes, extraction outcomes, validation outcomes, a technical failure at any registered stage) and reviewer and Retry action sequences; assert the field rules of design 7.3 hold in every reachable state. Task 39.5 extends the generator with the indexing stage.
    - _Depends on: 31.5, 32.4, Phase gate: 29_
  - [~] 32.8 Write the Phase 4 recovery scenario tests (design 23)
    - Table-driven tests with fakes: scenario 3b completed (an `extraction_invalid` Document corrected through `POST /review` reaches APPROVED, or is re-extracted NEEDS_REVIEW to PROCESSING); a `validation_failed` run and a `POST /validate` that moves COMPLETED to NEEDS_REVIEW; scenario 9 `POST /review` on a Document that is not NEEDS_REVIEW (409 naming the status, nothing stored). Each case asserts the resulting status and fields and that every observed `audit_log` transition is in `TRANSITIONS`.
    - _Requirements: 23.14, 8.14, 7.6, 6.7_
    - _Depends on: 31.5, 32.4, Phase gate: 29_

- [ ] 33. Frontend: Review Center
  - [~] 33.1 Add review and validation functions to `api.ts`
    - `validateDocument` (409 "no extraction available" surfaced as `ApiError`), `submitReview` (with override and acknowledgements; 409 surfaced with the current status), `getReviewQueue(page)`. Page images keep using `fetchPageImage` from task 18.1. Types `ReviewSubmission` and `ReviewResponse`.
    - Tests (mocked fetch): paths, 422 field mapping, the 409 messages.
    - _Requirements: 12.2, 7.11, 8.14_
    - _Depends on: Phase gate: 29_
  - [~] 33.2 Implement `ValidationIssueList` and `ExtractionFieldForm`
    - Editable fields per type with inline per-field errors from the 422 envelope, a `document_type` override select shown only for unclassified documents, and an acknowledgement control (rule plus reason) shown only for non-data failures such as `duplicate`, with errors rendered next to it. `field_confidence` is shown as information only.
    - Tests: field errors, override visibility, acknowledgement error display.
    - _Requirements: 8.5, 8.11, 8.12, 8.13, 12.3_
    - _Depends on: 33.1, Phase gate: 29_
  - [~] 33.3 Implement the document-type selector with the extract control (Req 8.15)
    - `DocumentTypeSelector.tsx`: while a Document is NEEDS_REVIEW with `review_reason` `low_confidence`, `unclassified` or `empty_text`, show a selection from {invoice, receipt, contract} and an "Extract as this type" control that calls `extractDocument(id, {documentType})`, then shows the job progress by polling at `getPollIntervalMs()` (Req 12.8). It is hidden for `extraction_invalid` and `validation_failed`, where a plain re-extract or review applies. A 409 or 422 shows the backend message.
    - Tests: shown for the three reasons and hidden for the two others; the request carries the chosen type; polling starts after the 202; 409 and 422 messages; no error styling for the review reason.
    - _Requirements: 8.15, 6.11, 12.8, 12.11_
    - _Depends on: 33.1, Phase gate: 29_
  - [~] 33.4 Implement the `ReviewCenter` page
    - A paged queue (50 per page, oldest first) and a side-by-side view of the extracted fields, the validation failures, the `review_reason`, and the Display_Image of the source page fetched as a blob through `fetchPageImage` (never a Backend URL in an `img src`, Req 12.9). Approve and correct actions with the loading and error rules, and the `DocumentTypeSelector`. The view appears within the loading limits (2 seconds proposed, Req 8.2).
    - Tests: queue order and paging, empty queue, side-by-side content, remaining failures after submit, the 409 message, the image requested through `api.ts` only.
    - _Requirements: 8.1, 8.2, 8.3, 8.9, 12.5, 12.6, 12.9_
    - _Depends on: 33.2, 33.3, Phase gate: 29_
  - [~] 33.5 Show validation and review state on `DocumentDetails`
    - Validation results, the latest review, a "Validate" button (409 message shown) and a link to the Review Center when the status is NEEDS_REVIEW.
    - Tests: rendering with and without a review, validate button states, the "no extraction available" message.
    - _Requirements: 2.3, 7.1, 7.11, 8.1_
    - _Depends on: 33.2, Phase gate: 29_

- [ ] 34. Phase 4 documentation and traceability
  - [~] 34.1 Update docs for Phase 4
    - `docs/api.md` (validate with the input precedence and 409, review with 409 naming the status, review-queue, error codes), `docs/database.md` (validation and review tables, status field rules, acknowledgements), `docs/architecture.md` (validation and review flow, lenient versus strict, escalation, OI-53 risk). Add changed files to the docs test list.
    - _Requirements: 16.4_
    - _Depends on: 31.2, 32.4, Phase gate: 29_
  - [~] 34.2 Update the traceability matrix and spike results for Phase 4
    - Fill the Phase 4 rows of `docs/traceability.md`, run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 4`, and update `docs/spikes/README.md` (no new spike in this phase; state that explicitly).
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 30.5, 31.3, 31.4, 32.5, 32.6, 32.7, 32.8, 33.4, 33.5, 34.1, Phase gate: 29_

- [~] 35. Checkpoint - Phase 4 complete (validation and review)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped), including the Phase 4 recovery scenario tests (task 32.8). Run `check_traceability.py --phase 4`.
  - Present the results and record `Checkpoint 35: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 5 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 30.1, 30.2, 30.3, 30.4, 30.5, 31.1, 31.2, 31.3, 31.4, 31.5, 32.1, 32.2, 32.3, 32.4, 32.5, 32.6, 32.7, 32.8, 33.1, 33.2, 33.3, 33.4, 33.5, 34.1, 34.2_

### Phase 5: Document Search (embeddings, Qdrant, chunking, indexing, keyword, semantic, hybrid)

- [ ] 36. Embeddings and the vector store
  - [~] 36.1 Implement `SentenceTransformerEmbedder`
    - Add `sentence-transformers` (version and license in `docs/licenses.md`). In `services/ai/embed.py` lazy-load the model chosen in `docs/spikes/embedding.md` (task 1.6), expose `embed(texts)` and `dim`, log a warning when a chunk exceeds the model's `max_seq_length` (OI-45), run locally only, and raise a typed error naming the embedding component on failure. Create it once in `app/bootstrap/embedder.py`.
    - Tests (unit with a fake model): dimension, batch order, truncation warning, failure mapping. A `live` test with the real model that fails if it is missing.
    - _Requirements: 9.4, 18.1, 18.4_
    - _Depends on: 1.6, Phase gate: 35_
  - [~] 36.2 Implement `QdrantVectorStore`
    - Add `qdrant-client` (version and license in `docs/licenses.md`). In `services/ai/retrieve.py` implement the `VectorStore` Protocol in the mode recorded in `docs/spikes/qdrant-mode.md` (task 1.5; `QDRANT_URL` server mode or `QDRANT_LOCAL_PATH` local mode): create collection `documind_chunks` with cosine distance and `embedder.dim`; `upsert` points with deterministic ids `uuid5(NAMESPACE, f"{document_id}:{chunk_index}")` and payload `{document_id, page_number, chunk_index, document_type, chunk_text}`; `delete_document` by `document_id` filter; `set_document_type`; `search` with the 5 s `VECTOR_TIMEOUT_S` and an optional `must_not` filter on a set of document ids; `health`; typed error mapping. Create it once in `app/bootstrap/vectors.py`.
    - Tests: unit tests for payload shape, id determinism, the filter and error mapping with a stubbed client; the contract test of task 36.5.
    - _Requirements: 9.5, 10.2, 10.8_
    - _Depends on: 1.5, 36.1, Phase gate: 35_
  - [~] 36.3 Extend `InMemoryVectorStore` with cosine search and filtering
    - Extend the fake in `tests/fixtures/fakes.py` only (single owner, task 12.2): cosine similarity search, payload filter by `document_id`, a `must_not` document-id filter, `set_document_type`, ordered top-k and failure injection for the new methods.
    - Tests (unit): similarity ordering, delete by document, exclusion filter, failure injection.
    - _Requirements: 9.5, 10.2, 10.12, 20.4_
    - _Depends on: Phase gate: 35_
  - [~] 36.4 Wire the Qdrant health probe, singleton and warm-up
    - Register the real Qdrant probe with `health_service` and extend `app/bootstrap/warmup.py` to embed one dummy sentence and touch the collection. Qdrant and Ollama ports stay bound to loopback in every documented command.
    - Tests: health shows `vector_store` available or unavailable with the fake; a warm-up failure does not block startup.
    - _Requirements: 13.1, 13.3, 15.8_
    - _Depends on: 36.1, 36.2, Phase gate: 35_
  - [~] 36.5 Add the `VectorStore` contract tests
    - One parametrized contract suite (upsert, search ordering, delete by document, exclusion filter, set document type, failure behavior) runs against `InMemoryVectorStore` and against `QdrantVectorStore` in embedded local mode (no service needed, so it is in the default suite). If spike 1.5 chose server mode, the real-store run carries the `live` marker and fails if Qdrant is down.
    - _Requirements: 9.5, 10.2, 20.1_
    - _Depends on: 36.2, 36.3, Phase gate: 35_

- [ ] 37. Chunking, chunk storage and the keyword index
  - [~] 37.1 Implement the chunker
    - `services/chunking.py`: split per page on blank lines and sentence ends, hard-cut only a sentence longer than `CHUNK_MAX_CHARS` (setting, default 500), no overlap, never span pages, `chunk_index` from 0 increasing by 1 in reading order across the Document, each chunk 1 to `CHUNK_MAX_CHARS` characters. Only OCR text is chunked (Req 9.1).
    - Tests (unit): boundaries, a long sentence, an empty page, multi-page indices, a non-default `CHUNK_MAX_CHARS`.
    - _Requirements: 9.1_
    - _Depends on: Phase gate: 35_
  - [~] 37.2 Write property test for chunking
    - **Property 18: Chunking respects size, ordering, and page attribution**
    - **Validates: Requirements 9.1, 9.3**
    - Include that changing corrected or extracted values does not change the chunks produced from the same OCR text.
    - _Depends on: 37.1, 38.1, Phase gate: 35_
  - [~] 37.3 Extend the `document_chunks` repository
    - Bulk insert, delete by document, delete by ids, list by document ordered by `chunk_index`, and a transactional `replace_chunks(session, document_id, chunks)` that deletes the old rows and inserts the new ones in the caller's transaction.
    - Tests (integration): bulk insert, uniqueness, replace atomicity (an injected failure rolls back to the previous rows).
    - _Requirements: 9.3, 9.8_
    - _Depends on: Phase gate: 35_
  - [~] 37.4 Add the FTS5 migration
    - Alembic migration (explicit SQL) that first checks `sqlite_compileoption_used('ENABLE_FTS5')` and fails with a clear message, then creates `chunks_fts` (`content='document_chunks'`, `content_rowid='id'`, `unicode61`) and the insert, delete and update triggers of design 8.3. If `docs/spikes/embedding.md` (task 1.6) found FTS5 missing, implement the recorded fallback instead and justify it in `docs/decisions.md`. Re-run the Property 5 test (task 17.6) so its schema discovery covers the FTS table.
    - Tests (integration): inserted chunks are searchable, a cascade delete removes FTS rows through the triggers, the migration is part of the test template database.
    - _Requirements: 10.1, 22.7, 2.6_
    - _Depends on: 1.6, 37.3, Phase gate: 35_
  - [~] 37.5 Implement query escaping and the FTS5 keyword retriever
    - In `services/ai/retrieve.py`: `fts_query(user_query)` extracts `\w+` tokens (at most 32), quotes each and joins with ` OR ` (no tokens returns None, which yields an empty result list); `keyword_search` runs `bm25(chunks_fts)` with a bound parameter and returns higher-is-better scores (`-bm25`) with the top 50 candidates. It reads only `document_chunks` and `chunks_fts`: it never consults `index_status`, the Vector_Store or the Embedding_Model (Req 10.11).
    - Tests (unit and integration): quotes, asterisks, parentheses, colons, hyphens, carets, AND, OR, NOT, NEAR and non-ASCII never raise; ranking by relevance; the query is a bound parameter.
    - _Requirements: 10.1, 10.9, 10.11, 22.7_
    - _Depends on: 36.2, 37.4, Phase gate: 35_
  - [~] 37.6 Write property test for keyword query escaping
    - **Property 47: Keyword query escaping never raises and never changes query structure**
    - **Validates: Requirements 10.9, 10.7**
    - _Depends on: 37.5, Phase gate: 35_

- [ ] 38. Indexer (SQLite first, then embeddings, then Qdrant)
  - [~] 38.1 Implement the indexing happy path in the required order
    - `services/indexing_service.py` (the Indexer) reads OCR text only and writes in this fixed order (design 9.4): (1) chunk in memory; (2) ONE SQLite transaction that replaces `document_chunks` and the FTS rows (via the triggers), then COMMIT, before any embedding or vector write (Req 9.3); (3) generate one embedding per chunk with the local Embedding_Model (Req 9.4); (4) in Qdrant delete all points whose payload `document_id` equals the Document id, then upsert one point per chunk with deterministic ids `uuid5(NAMESPACE, f"{document_id}:{chunk_index}")` and payload `{document_id, page_number, chunk_index, document_type, chunk_text}` (`unclassified` until classified); (5) set `index_status='indexed'` last, only after the upsert succeeded (Req 9.10).
    - Tests (integration with `FakeEmbedder` and `InMemoryVectorStore`): chunks and FTS rows exist before the first embedding call (an ordering spy); one vector per chunk with the payload; only OCR text is used; `index_status` set last.
    - _Requirements: 9.1, 9.3, 9.4, 9.5, 9.10_
    - _Depends on: 36.1, 36.3, 37.1, 37.3, 37.4, Phase gate: 35_
  - [~] 38.2 Implement indexing failure handling with failure-injection tests
    - Empty OCR text creates zero chunks, records "no text available" and sets `index_status='failed'` without failing the Document (classification then yields NEEDS_REVIEW `empty_text`, Req 9.2). An embedding failure for any chunk writes no vector in that attempt, keeps the committed chunks and FTS rows, and sets `index_status='failed'` (Req 9.7). A Qdrant unavailable or rejecting write keeps the committed chunks and FTS rows and sets `index_status='failed'` (Req 9.6). A failure of chunking or of the SQLite transaction rolls back and leaves the previous chunks, FTS rows and vectors unchanged. In every case the Document stays retrievable relationally and keyword search keeps working.
    - Tests (failure injection with the fakes, one test per row of the design 9.4 failure table): chunking error, SQLite transaction error, embedding error on one chunk, Qdrant down, Qdrant rejecting the upsert, empty text; each asserts chunk rows, FTS rows, vectors, `index_status` and that keyword search still returns the chunks.
    - _Requirements: 9.2, 9.6, 9.7, 10.11_
    - _Depends on: 38.1, Phase gate: 35_
  - [~] 38.3 Implement re-index semantics
    - A re-index whose SQLite transaction fails before COMMIT rolls back and keeps the previous chunks, FTS rows and vectors unchanged (Req 9.9). A re-index whose transaction committed but whose vector write failed leaves the new chunks and FTS rows, sets `index_status='failed'`, and leaves the old vectors possibly stale until the indexing Retry reconciles them. A successful re-index leaves no chunk, FTS row or vector from the previous run (Req 9.8).
    - Tests (integration, injected faults at each step): success replaces everything; failure before COMMIT preserves the previous index; failure after COMMIT leaves `index_status='failed'` and the new chunks.
    - _Requirements: 9.8, 9.9_
    - _Depends on: 38.2, Phase gate: 35_
  - [~] 38.4 Record indexing failures on the document and job
    - On a terminal indexing error (after the retries of task 16.5) set `failed_stage='indexing'`, `last_error` and `index_status='failed'`, record the error on the job, and let the runner move the Document to FAILED. The committed chunks stay.
    - Tests (integration): FAILED with `failed_stage='indexing'` and the previous data retained after the retries; the audit row carries `failed_stage`.
    - _Requirements: 9.6, 9.7, 14.5, 14.15_
    - _Depends on: 38.3, Phase gate: 35_
  - [~] 38.5 Write property test for indexing
    - **Property 19: Indexing writes chunks first and leaves the document safely queryable on failure**
    - **Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.10**
    - _Depends on: 38.4, Phase gate: 35_
  - [~] 38.6 Write property test for re-indexing
    - **Property 20: Re-indexing replaces chunks atomically and never leaves stale chunks or vectors after success**
    - **Validates: Requirements 9.8, 9.9, 9.11**
    - _Depends on: 38.4, 39.2, Phase gate: 35_

- [ ] 39. Indexing in the pipeline, indexing Retry and the chunks endpoint
  - [~] 39.1 Add the indexing stage to the pipeline plan
    - `app/services/stages/indexing.py`: run indexing right after OCR whenever OCR text exists, independent of classification, validation or review (a NEEDS_REVIEW document is indexed too), with `INDEX_TIMEOUT_S` and the retries of task 16.5. The plan order is preprocessing, ocr, indexing, classification, extraction, validation. After a successful classification or an override, call `VectorStore.set_document_type` best effort. A terminal indexing failure ends FAILED with `failed_stage='indexing'`; the "no text available" outcome for empty OCR text is a stage note, not a failure.
    - Tests (integration with fakes): indexing precedes classification; it runs for unclassified documents; retries then FAILED with `failed_stage='indexing'`; an empty-text document ends NEEDS_REVIEW `empty_text` with `index_status='failed'` and no `failed_stage`; the Phase 3 and 4 pipeline tests still pass with indexing registered.
    - _Requirements: 14.1, 9.1, 9.2, 14.7_
    - _Depends on: 38.4, Phase gate: 35_
  - [~] 39.2 Implement the indexing Retry (reuse the stored chunks)
    - Add `indexing` to `retry_service`: a FAILED Document with `failed_stage='indexing'` runs `index_document(document_id, reuse_chunks=True)`: load the stored `document_chunks` (create them from the stored OCR text only when none are stored), re-embed them, delete the Document's points by `document_id`, upsert one point per chunk with the deterministic ids, set `index_status='indexed'` (Req 9.11). It makes zero calls to OCR, classification or extraction for results that already exist, then runs the stages of the plan that never ran (classification, extraction, validation) and the decision step, so the final status comes from `decide_escalation` (Req 23.12, design 3.5.1). A repeated Vector_Store or embedding failure ends FAILED again with `failed_stage='indexing'` and the stored chunks unchanged.
    - Tests (integration with fakes, failure injection): the stored chunk ids, texts and `chunk_index` values are unchanged after the Retry; zero OCR calls; the Qdrant collection holds exactly one vector per stored chunk and none stale; a second failure keeps the chunks and allows another Retry; no stored chunks plus stored OCR text creates chunks.
    - _Requirements: 9.11, 23.10, 23.12, 23.13_
    - _Depends on: 39.1, Phase gate: 35_
  - [~] 39.3 Write property test for the indexing Retry
    - **Property 52: Indexing Retry reuses the stored chunks and repeats no earlier stage**
    - **Validates: Requirements 9.11, 23.10, 23.12, 23.13**
    - _Depends on: 39.2, Phase gate: 35_
  - [~] 39.4 Write property test for Retry across all stages
    - **Property 51: Retry resumes at the failed stage and repeats no earlier stage**
    - **Validates: Requirements 5.6, 23.8, 23.9, 23.10, 23.11, 23.13, 14.11**
    - For `failed_stage` in preprocessing, ocr, indexing, classification, extraction and validation (including a failure set by the startup sweep and by the watchdog): 202, FAILED to PROCESSING with the fields cleared and kept in the audit row, a job with that `start_stage`, zero calls to any earlier stage module, earlier data unchanged, an end in COMPLETED, NEEDS_REVIEW with the matching reason (a resumed classification never ends FAILED for uncertainty) or FAILED again; and 404 or 409 naming the status for a missing or non-FAILED Document with no job and no change.
    - _Depends on: 39.2, Phase gate: 35_
  - [~] 39.5 Extend Property 50 with the indexing stage
    - Extend the generator of the Property 50 test (task 32.7) with an injected technical failure and an empty-text outcome at the indexing stage, and re-run it. Property 50 itself keeps its single test task (32.7); this task only widens its inputs.
    - _Requirements: 14.9, 14.14, 9.2_
    - _Depends on: 39.1, Phase gate: 35_
  - [~] 39.6 Implement `GET /api/documents/{id}/chunks`
    - Returns the Document's chunks in `chunk_index` order; 404 for an unknown document. Add the route to `routes_documents.py`.
    - Tests (API): ordering, 404.
    - _Requirements: 9.3_
    - _Depends on: 37.3, Phase gate: 35_
  - [~] 39.7 Write the full-pipeline integration tests
    - Fakes for every stage: a clean invoice reaches COMPLETED with `index_status='indexed'`; a failing rule reaches NEEDS_REVIEW with the document already indexed; an OCR re-run resets and re-indexes; a review does not change chunks.
    - _Requirements: 9.1, 14.13, 23.6, 20.1_
    - _Depends on: 39.1, Phase gate: 35_
  - [~] 39.8 Write the Phase 5 recovery scenario tests (design 23)
    - Scenario 5: an indexing failure (embedding error, and Qdrant down) after 3 retries ends FAILED with `failed_stage=indexing`, `index_status=failed`, chunks and FTS rows kept; keyword search still returns them; semantic and hybrid search exclude the Document; `POST /retry` after Qdrant recovers reuses the chunks, sets `index_status=indexed` and ends COMPLETED or NEEDS_REVIEW. Plus an empty-text Document (NEEDS_REVIEW `empty_text` with `index_status=failed`, no `failed_stage`). Each case asserts that every observed `audit_log` transition is in `TRANSITIONS`.
    - _Requirements: 23.14, 9.6, 9.7, 9.11, 10.11, 10.12, 23.12_
    - _Depends on: 39.2, Phase gate: 35_

- [ ] 40. Search service
  - [~] 40.1 Implement the scoring functions
    - Pure functions in `retrieve.py`: semantic `(s+1)/2` clamped to 0..1; keyword `-bm25` min-max normalized over the candidate set (1.0 for all when equal); hybrid `0.5 * keyword_norm + 0.5 * semantic` with 0 for a chunk absent from one retriever; ties broken by `(document_id, chunk_index)`; top 50 candidates per retriever and top 10 results.
    - Tests (unit): each formula, an equal-score set, an absent component, determinism.
    - _Requirements: 10.1, 10.2, 10.3_
    - _Depends on: 37.5, Phase gate: 35_
  - [~] 40.2 Implement `HybridRetriever` with the index-status rules
    - `HybridRetriever(keyword, vectors, embedder)` in `retrieve.py` serves keyword, semantic and hybrid modes (the `Retriever` Protocol). Keyword mode reads SQLite only and never calls the Vector_Store or the Embedding_Model, so it works while Qdrant is down and for `index_status=failed` Documents (Req 10.11). Semantic and hybrid modes read the ids of Documents with `index_status='failed'` from SQLite and pass them to the Vector_Store as a `must_not` filter on `document_id`; hybrid still includes the keyword results of those Documents with a semantic component of 0 (Req 10.12, OI-54 a). A Vector_Store error or `VECTOR_TIMEOUT_S` timeout in semantic or hybrid mode raises `SearchUnavailable` with no partial results.
    - Tests (integration with fakes): each mode; failure gives no partial results; an empty candidate set gives an empty list; keyword results are identical with Qdrant up or down; a failed-index Document never appears in semantic results and appears in hybrid only through its keyword score.
    - _Requirements: 10.1, 10.2, 10.3, 10.7, 10.8, 10.11, 10.12_
    - _Depends on: 36.4, 40.1, Phase gate: 35_
  - [~] 40.3 Implement `search_service` and `POST /api/search`
    - `search_service.py` calls `HybridRetriever` and adds nothing else. `SearchRequest` (`query` 1..1000, whitespace-only rejected by a validator, `mode` Literal keyword, semantic, hybrid). Results carry `document_id`, `page_number >= 1`, `chunk_index >= 0`, `chunk_text`, `score`. Add `routes_search.py` with 200, 422 and 503 `SEARCH_UNAVAILABLE`.
    - Tests (API and validation): each mode, whitespace-only and 1,001-character queries, an invalid and a missing mode.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6_
    - _Depends on: 40.2, Phase gate: 35_
  - [~] 40.4 Add the explicitly required search tests
    - Named tests for Req 10.7 (a query that matches nothing returns a successful empty list), Req 10.8 (the Vector_Store unavailable or slower than 5 s returns the unavailable error and no partial results, for semantic and hybrid), Req 10.9 (special-character queries never raise) and Req 10.11 (keyword search still works with the Vector_Store down), and list them in the matrix for Req 10.10.
    - _Requirements: 10.7, 10.8, 10.9, 10.10, 10.11_
    - _Depends on: 36.3, 40.3, Phase gate: 35_
  - [~] 40.5 Write property test for search ranking and shape
    - **Property 21: Search ranks, caps, normalizes, and shapes results correctly per mode**
    - **Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.7**
    - _Depends on: 40.3, Phase gate: 35_
  - [~] 40.6 Write property test for search input validation
    - **Property 22: Search input validation rejects invalid queries without side effects**
    - **Validates: Requirements 10.5, 10.6**
    - _Depends on: 40.3, Phase gate: 35_
  - [~] 40.7 Write property test for keyword independence and failed-index exclusion
    - **Property 53: Keyword search is independent of vectors and index status; semantic and hybrid search exclude failed-index documents**
    - **Validates: Requirements 10.1, 10.11, 10.12**
    - _Depends on: 38.2, 40.3, Phase gate: 35_

- [ ] 41. Frontend: search
  - [~] 41.1 Add `search` and `getChunks` to `api.ts`
    - Types `SearchRequest`, `SearchResult`, `ChunkRecord`.
    - Tests (mocked fetch): paths, 422 and 503 mapping.
    - _Requirements: 12.2_
    - _Depends on: Phase gate: 35_
  - [~] 41.2 Implement `SearchPanel` on the Documents page
    - Query box, mode selector, results with a link to the document and page number, an empty state, validation error display and an error with retry.
    - Tests: mode selection, results, an empty result, 422 and 503 display.
    - _Requirements: 10.1, 10.5, 10.6, 10.7, 12.5_
    - _Depends on: 41.1, Phase gate: 35_

- [ ] 42. Phase 5 documentation and traceability
  - [~] 42.1 Update docs for Phase 5
    - `docs/api.md` (search, chunks, 503 code, indexing Retry), `docs/database.md` (chunks, FTS5 migration and triggers, `index_status`), `docs/licenses.md` (embedding model, qdrant-client), `docs/architecture.md` (indexing order and failure table, search flow, hybrid scoring, the Qdrant mode decision, the OI-45 embedding length note). Add changed files to the docs test list.
    - _Requirements: 16.4, 17.3_
    - _Depends on: 39.2, 39.6, 40.3, Phase gate: 35_
  - [~] 42.2 Update the traceability matrix and spike results for Phase 5
    - Fill the Phase 5 rows of `docs/traceability.md`, run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 5`, and update `docs/spikes/README.md` with the embedding model, the Qdrant mode and the truncation decision as applied.
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 36.5, 37.2, 37.6, 38.5, 38.6, 39.3, 39.4, 39.5, 39.7, 39.8, 40.4, 40.5, 40.6, 40.7, 41.2, 42.1, Phase gate: 35_

- [~] 43. Checkpoint - Phase 5 complete (indexing and search)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped), including the failure-injection indexing tests and the Phase 5 recovery scenario tests (task 39.8). Run `check_traceability.py --phase 5` and confirm the embedding and Qdrant spike results are recorded and applied.
  - Present the results and record `Checkpoint 43: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 6 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 36.1, 36.2, 36.3, 36.4, 36.5, 37.1, 37.2, 37.3, 37.4, 37.5, 37.6, 38.1, 38.2, 38.3, 38.4, 38.5, 38.6, 39.1, 39.2, 39.3, 39.4, 39.5, 39.6, 39.7, 39.8, 40.1, 40.2, 40.3, 40.4, 40.5, 40.6, 40.7, 41.1, 41.2, 42.1, 42.2_

### Phase 6: RAG and Chat

- [ ] 44. Chat persistence
  - [~] 44.1 Add the chat tables, migration and repositories
    - Models and an Alembic migration (after the FTS5 migration, keeping one head) for `chat_conversations`, `chat_messages` and `chat_citations` (a citation stores `original_filename`; FKs cascade, and citations cascade on document delete). Repositories create a message pair with citations and list history chronologically. Re-run the Property 5 test (task 17.6) so its schema discovery covers the new tables and add seed rows for them.
    - Tests (integration): create and list, cascade on document delete, history order.
    - _Requirements: 11.3, 11.6, 2.6_
    - _Depends on: Phase gate: 43_

- [ ] 45. RAG generation
  - [~] 45.1 Implement the RAG generator
    - `services/ai/rag.py` (`OllamaRag`): build the 1-based numbered-context prompt (`[1] (doc, page) text`), call Ollama within `CHAT_TIMEOUT_S` (default 60), parse `{answer, used_context}`. The canonical refusal text is `The documents do not contain the answer.` It uses only the retrieved chunks as context and no external API.
    - Tests (unit with `FakeOllamaClient`): prompt numbering from 1, parsing, malformed JSON handling, a timeout maps to `LlmUnavailable`.
    - _Requirements: 11.1, 11.3, 11.8_
    - _Depends on: Phase gate: 43_
  - [~] 45.2 Implement citation mapping
    - `map_citations(used, retrieved, names)`: 1-based numbers; out-of-range numbers (0, negative, too large) are ignored and never wrapped; deduplicated by `(document_id, page_number)` in first-claim order; at most 5. The service returns the refusal with an empty list when no chunks were retrieved, the answer equals the refusal phrase after trim and casefold, or no claimed number is valid.
    - Tests (unit): each rule, 0 and negative numbers, duplicates and same-page chunks, the 5-citation cap.
    - _Requirements: 11.3, 11.4_
    - _Depends on: 45.1, Phase gate: 43_
  - [~] 45.3 Write property test for citations
    - **Property 23: RAG citations are 1-based, match claimed usage, are deduplicated, and never exceed 5**
    - **Validates: Requirements 11.3, 11.4**
    - _Depends on: 45.2, Phase gate: 43_

- [ ] 46. Chat endpoints
  - [~] 46.1 Implement the RAG service
    - `rag_service.py`: validate the question (1..2000, whitespace-only rejected) before any LLM call; retrieve up to 5 chunks through `HybridRetriever` (hybrid mode); no chunks gives the refusal with no LLM call; generate, map citations, and store the message pair and citations only on success; any LLM failure or timeout returns `LLM_UNAVAILABLE` with no partial answer and stores nothing.
    - Tests (integration with fakes): the no-chunks refusal makes zero LLM calls, success stores messages and citations, a failure leaves the history unchanged.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.8_
    - _Depends on: 44.1, 45.2, Phase gate: 43_
  - [~] 46.2 Implement `POST /api/chat`
    - `routes_chat.py` with `ChatRequest` (question 1..2000), synchronous within `CHAT_TIMEOUT_S`, 200 `{answer, citations}`, 422 for invalid questions, 502 `LLM_UNAVAILABLE`.
    - Tests (API and validation): empty, whitespace-only and 2,001-character questions never call the LLM.
    - _Requirements: 11.1, 11.2, 11.5_
    - _Depends on: 46.1, Phase gate: 43_
  - [~] 46.3 Implement `GET /api/chat/history`
    - Conversations and messages in chronological order with their citations (same router file as task 46.2).
    - Tests (API): order, citation fields.
    - _Requirements: 11.6_
    - _Depends on: 44.1, 46.2, Phase gate: 43_
  - [~] 46.4 Write property test for chat input validation
    - **Property 24: Chat input validation rejects invalid questions without invoking the LLM**
    - **Validates: Requirements 11.2, 11.5**
    - _Depends on: 46.2, Phase gate: 43_
  - [~] 46.5 Write the chat integration tests
    - The no-chunks refusal, an LLM timeout leaves the history unchanged, an answer with no valid citation becomes the refusal, the 5-citation cap with duplicates removed, and the Local_LLM is the only generation backend.
    - _Requirements: 11.3, 11.4, 11.5, 11.8, 20.1_
    - _Depends on: 46.3, Phase gate: 43_

- [ ] 47. Frontend: chat
  - [~] 47.1 Add `chat` and `getChatHistory` to `api.ts`
    - `chat` uses a per-call timeout override of `VITE_CHAT_TIMEOUT_MS` (default `CHAT_TIMEOUT_S` + 10 s, so the backend error arrives before the browser aborts). Types `ChatRequest`, `ChatResponse`, `Citation`.
    - Tests (mocked fetch, fake timers): chat uses the longer timeout while other calls keep 30 s.
    - _Requirements: 11.1, 12.2, 12.5_
    - _Depends on: Phase gate: 43_
  - [~] 47.2 Implement the Chat page and `useChat`
    - Chronological messages (each question and answer a separate message), an input with length-limit feedback, loading and error with retry, history loaded on mount.
    - Tests: message order, length-limit feedback, an error keeps the messages, retry.
    - _Requirements: 11.6, 12.5, 12.6_
    - _Depends on: 47.1, Phase gate: 43_
  - [~] 47.3 Implement `CitationList` with navigation to the cited page
    - Selecting a citation navigates to `/documents/:id?page=N` (N is 1-based). `DocumentDetails` reads the `page` query parameter, shows that page's text and Display_Image (through `fetchPageImage`) and highlights it.
    - Tests: the citation list under each answer, the navigation target, the page highlighted.
    - _Requirements: 11.3, 11.7, 12.9_
    - _Depends on: 47.2, Phase gate: 43_

- [ ] 48. Phase 6 documentation and traceability
  - [~] 48.1 Update docs for Phase 6
    - `docs/api.md` (chat, history, the 502 code, `CHAT_TIMEOUT_S`), `docs/database.md` (chat tables), `docs/architecture.md` (RAG flow, grounded refusal, 1-based citations, the Ollama request-queueing limitation). Add changed files to the docs test list.
    - _Requirements: 16.4_
    - _Depends on: 46.3, Phase gate: 43_
  - [~] 48.2 Update the traceability matrix and spike results for Phase 6
    - Fill the Phase 6 rows of `docs/traceability.md`, run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 6`, and update `docs/spikes/README.md` (no new spike in this phase; state that explicitly, and note the measured `OLLAMA_NUM_PARALLEL` finding from `docs/spikes/model-tag.md`).
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 44.1, 45.3, 46.4, 46.5, 47.3, 48.1, Phase gate: 43_

- [~] 49. Checkpoint - Phase 6 complete (RAG and chat)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped) and `check_traceability.py --phase 6`.
  - Present the results and record `Checkpoint 49: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 7 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 44.1, 45.1, 45.2, 45.3, 46.1, 46.2, 46.3, 46.4, 46.5, 47.1, 47.2, 47.3, 48.1, 48.2_

### Phase 7: AI Workflow Agent

- [ ] 50. Workflow agent
  - [~] 50.1 Implement `SimpleAgent.next_stage`
    - In `services/ai/agent.py` add the pure `next_stage(state)` choosing the next pending stage from document type, classification outcome, validation status and pending needs; indexing is scheduled as soon as OCR text exists regardless of other outcomes; extraction and validation are skipped for unclassified or low-confidence documents (Req 14.1). It reuses `decide_escalation` and contains no stage logic.
    - Tests (unit): each state gives the expected next stage within the 2 s selection budget.
    - _Requirements: 14.1, 14.3, 14.4, 14.7_
    - _Depends on: Phase gate: 49_
  - [~] 50.2 Implement `agent_runner`
    - `services/agent_runner.py` executes the stage chosen by `next_stage` through the injected stage modules, using the retry, timeout and budget behavior of task 16.5 (one retry mechanism only), one audit row per accepted transition (written by `StatusTransitionService`, with `review_reason` or `failed_stage` as required by Req 14.15), and escalation applied within 5 s.
    - Tests (integration with fakes): a stage failure after 3 retries sets FAILED and audits it with `failed_stage`; an escalation audits the `review_reason`; the timing with a generous threshold.
    - _Requirements: 14.2, 14.3, 14.4, 14.5, 14.15_
    - _Depends on: 50.1, Phase gate: 49_
  - [~] 50.3 Switch the job runner to agent-driven stage selection
    - Replace the fixed `resume_plan` order with agent decisions while keeping `resume_plan` semantics for Retry. All existing pipeline integration tests (tasks 16.7, 26.1, 31.5, 39.7) and all recovery scenario tests (16.19, 26.3, 32.8, 39.8) must pass unchanged.
    - Tests: the full existing integration suite plus one test that the stage order equals the previous plan.
    - _Requirements: 14.1, 14.7, 23.10_
    - _Depends on: 50.2, Phase gate: 49_
  - [~] 50.4 Add the agent-does-not-duplicate-logic test
    - An AST test that `agent.py` and `agent_runner.py` contain no OCR, LLM-call, validation-rule or chunking logic and import the stage modules instead (Req 14.7).
    - _Requirements: 14.7_
    - _Depends on: 50.2, Phase gate: 49_
  - [~] 50.5 Write property test for stage selection
    - **Property 27: Workflow stage selection and indexing independence follow document state**
    - **Validates: Requirements 14.1, 14.2, 14.7**
    - _Depends on: 50.3, Phase gate: 49_
  - [~] 50.6 Record the LangGraph decision
    - The default is not to adopt LangGraph (`SimpleAgent` meets Req 14.1 to 14.5). Record the outcome in `docs/decisions.md`. If adopted, add a version, license and justification entry in `docs/decisions.md` and `docs/licenses.md` and implement `LangGraphAgent` behind the same Protocol with the same tests.
    - _Requirements: 14.6, 19.5_
    - _Depends on: 50.3, Phase gate: 49_

- [ ] 51. Cross-cutting modularity, privacy, validation and recovery tests
  - [~] 51.1 Write the stage-swap test
    - **Property 37: Swapping one pipeline stage for a fake leaves the other seven unaffected**
    - **Validates: Requirements 19.2, 19.3**
    - Include a `RuleBasedValidator` built with a fake `DuplicateLookup`.
    - _Depends on: 50.3, Phase gate: 49_
  - [~] 51.2 Write the no-outbound-content test
    - **Property 34: No outbound call carries document content to a non-local host**
    - **Validates: Requirements 18.1, 18.3, 18.8**
    - Patch httpx and sockets to record every destination during a full fake pipeline run and a chat call, and assert the offline environment flags (including the PaddleOCR setting of `docs/spikes/paddleocr-connectivity.md`) are set before the model libraries are imported.
    - _Depends on: 50.3, Phase gate: 49_
  - [~] 51.3 Write the no-remote-fallback test
    - **Property 35: A failed local component stops processing without a remote fallback**
    - **Validates: Requirements 18.4, 6.10, 11.8**
    - _Depends on: 50.3, Phase gate: 49_
  - [~] 51.4 Write the cross-endpoint schema validation test
    - **Property 31: Request schema validation rejects malformed requests without side effects**
    - **Validates: Requirements 22.1, 22.2**
    - Enumerate every route from `app.routes` (upload, list, detail, delete, ocr, retry, extract, validate, review, review-queue, jobs, page image, chunks, search, chat, chat history, dashboard stats) with malformed bodies, queries and path parameters.
    - _Depends on: Phase gate: 49_
  - [~] 51.5 Verify every transition used by the recovery scenarios against the Transition_Table
    - A table-driven test built from design 23 (rows 1a, 1b, 2, 3a, 3b, 4a, 4b, 5, 6, 7a, 7b, 8, 9) that asserts every row has a scenario test in tasks 16.19, 26.3, 32.8 and 39.8, runs each scenario with fakes, collects every `audit_log` transition (excluding `details.event='document_type_override'` entries, which are not transitions), and asserts each is a member of `TRANSITIONS`, that no transition to PENDING and no PENDING to FAILED occurs, and that the table in `docs/architecture.md` still equals `TRANSITIONS`.
    - _Requirements: 23.14, 14.10, 14.12_
    - _Depends on: 50.3, Phase gate: 49_

- [ ] 52. Frontend: escalation visibility
  - [~] 52.1 Show the escalated flag and review reason in the Review Center and Documents list
    - A badge for documents with `escalated=true` using the API field, with the `review_reason` shown as information, in the queue and in the list.
    - Tests: the badge appears only when escalated, the reason text is shown for each of the five reasons, no error styling.
    - _Requirements: 14.3, 14.4, 12.11_
    - _Depends on: Phase gate: 49_

- [ ] 53. Phase 7 documentation and traceability
  - [~] 53.1 Update docs for Phase 7
    - `docs/architecture.md` (agent decision table, retry policy, escalation, the verified recovery scenarios), `docs/database.md` (`audit_log`, `processing_jobs`, `escalated`), `docs/api.md` (escalated flag, audit behavior). Add changed files to the docs test list.
    - _Requirements: 16.4, 14.10_
    - _Depends on: 50.3, 51.5, Phase gate: 49_
  - [~] 53.2 Update the traceability matrix and spike results for Phase 7
    - Fill the Phase 7 rows of `docs/traceability.md`, run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 7`, and update `docs/spikes/README.md` with the OI-46 OCR timeout outcome as exercised.
    - _Requirements: 20.13, 20.15, 20.16_
    - _Depends on: 50.4, 50.5, 50.6, 51.1, 51.2, 51.3, 51.4, 51.5, 52.1, 53.1, Phase gate: 49_

- [~] 54. Checkpoint - Phase 7 complete (workflow agent)
  - Stop and ask the user for approval. Run the full backend and frontend suites (all exit 0, zero failed, zero skipped), including the recovery scenario matrix (task 51.5) and `check_traceability.py --phase 7`.
  - Present the results and record `Checkpoint 54: APPROVED <date>` or the requested changes in `docs/decisions.md`. No Phase 8 task may start until this is recorded.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 50.1, 50.2, 50.3, 50.4, 50.5, 50.6, 51.1, 51.2, 51.3, 51.4, 51.5, 52.1, 53.1, 53.2_

### Phase 8: Deployment and Evaluation

- [ ] 55. Security and secrets checks
  - [~] 55.1 Write the secrets-in-repository test
    - Scan `git ls-files` for private-key and token patterns, assert `.env` is untracked and both `.env.example` files hold placeholders or documented defaults only, and assert no `.env.example` exists at the repository root.
    - _Requirements: 18.5, 18.6, 20.1_
    - _Depends on: Phase gate: 54_

- [ ] 56. Docker and Compose deployment
  - [~] 56.1 Write `deployment/Dockerfile.backend`
    - A slim Python image on the version pinned in `docs/spikes/combined-env.md`, `opencv-python-headless`, `libgomp1` for Paddle, installs `requirements.txt`, a non-root user, and Uvicorn on port 8000 with `--workers 1` (the job runner and locks are in-process).
    - Tests: covered by the static tests of task 56.3.
    - _Requirements: 15.1, 18.8_
    - _Depends on: 1.7, Phase gate: 54_
  - [~] 56.2 Write `deployment/docker-compose.yml`
    - Services Backend and Qdrant (the pinned tag from `docs/spikes/qdrant-mode.md`; Qdrant may instead run in local mode and then Compose starts only the Backend). Ports are published only as `127.0.0.1:<port>:<port>`. Host-native Ollama by default through `OLLAMA_BASE_URL=http://host.docker.internal:11434` with `extra_hosts`, an optional `ollama` profile (`docker compose --profile ollama up`), named volumes for SQLite and uploads (`documind_data`), Qdrant storage and the model cache, `env_file` for `../backend/.env`, `HF_HUB_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` and `QDRANT__TELEMETRY_DISABLED`. A failing service leaves the others running (Compose reports its name and a non-zero exit). PowerShell: `cd deployment; docker compose up`.
    - Tests: covered by tasks 56.3 and 56.4.
    - _Requirements: 15.1, 15.2, 15.3, 15.8, 15.10, 18.8_
    - _Depends on: 1.5, 56.1, Phase gate: 54_
  - [~] 56.3 Write static tests for the Compose and Docker files
    - In the default suite (no Docker needed): parse as text and assert every published port starts with `127.0.0.1:`; the `backend` and `qdrant` services exist; the `ollama` service has `profiles: ["ollama"]`; named volumes are used and the database and `data` are not bind-mounted; the offline and telemetry variables are set; no secret values; the Dockerfile installs headless OpenCV, runs as non-root and uses `--workers 1`.
    - _Requirements: 15.1, 15.8, 15.10, 18.6, 18.8_
    - _Depends on: 56.2, Phase gate: 54_
  - [~] 56.4 Write the Docker smoke script `deployment/scripts/smoke.ps1`
    - A PowerShell script, run from the `deployment` directory (quote the workspace path). Steps: (1) `docker version`, exit code 2 with a pointer to the manual steps when Docker is missing; (2) `docker compose config` must exit 0 and the resolved ports must be loopback-only; (3) `docker compose up -d` (with `--profile ollama` when requested) and every started service reported running within 120 s (Req 15.2); (4) poll `GET http://127.0.0.1:8000/api/health` every 2 s for at most 120 s and require a response with a status for backend, database, ollama and vector_store (an overall `degraded` is acceptable when host Ollama is not running); (5) loopback-only binding: find a non-loopback IPv4 address of the host (`Get-NetIPAddress`, excluding 127.0.0.0/8 and 169.254.0.0/16) and attempt `TcpClient.Connect(<address>, 6333)` with a 3 s timeout, and the same for 11434 when Ollama is containerized or running, requiring refusal or timeout and also confirming `127.0.0.1:6333` accepts a connection; the step records "not testable on this machine" with the reason when no non-loopback address exists and never reports a pass for a check it could not perform; (6) `docker compose down` in a `finally` block. It appends a dated section (date, OS, Docker and Compose versions, profiles, commands, per-step results) to `docs/spikes/docker-smoke.md` and never overwrites earlier sections.
    - Record in `docs/decisions.md` that the script is not in the Req 19.4 allow-list (D-LAYOUT-SMOKE of task 2.2) and that requirements.md must be amended. Update the layout test constant `SMOKE_EXCEPTION` check (task 3.6) so it finds the file.
    - Tests: static tests that the script contains each of the six steps, the `finally` block, the 120 s and 3 s limits and the exit code 2 path; the real run is task 56.6.
    - _Requirements: 15.12, 15.13, 15.2, 15.8, 19.4_
    - _Depends on: 56.2, Phase gate: 54_
  - [~] 56.5 Add the `live`-marker wrapper for the smoke script
    - `backend/tests/live/test_docker_smoke.py` with `@pytest.mark.live` runs `powershell -File deployment\scripts\smoke.ps1` through `subprocess`, asserts exit code 0 and that a new dated section with all six step results was appended to `docs/spikes/docker-smoke.md`. It fails (never skips) with a message when Docker is missing. It runs only with `pytest -m live`.
    - _Requirements: 15.12, 20.12_
    - _Depends on: 56.4, Phase gate: 54_
  - [~] 56.6 Run the smoke test and record the results
    - On this machine run `powershell -File deployment\scripts\smoke.ps1` and then `cd backend; .\.venv\Scripts\python.exe -m pytest -m live tests/live/test_docker_smoke.py`. Record the date, environment, commands and results in `docs/spikes/docker-smoke.md`. Where Docker is unavailable (see `docs/spikes/qdrant-mode.md`), write the "Manual verification" section in the same file with the exact steps (build and start the Backend natively, run Qdrant in local mode or from a binary bound to 127.0.0.1, request `/api/health`, run the step-5 connection attempts against the host address, and from a second LAN device `Test-NetConnection <host-lan-ip> -Port 6333`, expecting `TcpTestSucceeded: False`) and the results of performing them, with the date. No skip, skipif, xfail or importorskip is used for this case (Req 15.13, 20.11).
    - _Requirements: 15.12, 15.13, 20.11_
    - _Depends on: 56.4, 56.5, Phase gate: 54_
  - [~] 56.7 Implement `backend/scripts/download_models.py`
    - A one-time setup script that downloads the embedding model and the PaddleOCR models with `OFFLINE_MODE=false` set explicitly, and refuses to run under `OFFLINE_MODE=true` without the explicit override. Runtime never downloads models (Req 18.8). Document `cd backend; .\.venv\Scripts\python.exe scripts\download_models.py`.
    - Tests (unit): the script clears the offline flags only inside its own process and refuses to run otherwise.
    - _Requirements: 18.8_
    - _Depends on: Phase gate: 54_

- [ ] 57. Optional Cloudflare publication (documentation only)
  - [~] 57.1 Confirm the static frontend build
    - `npm run build` produces a static `dist` with no server runtime; `VITE_API_BASE_URL` is read at build time (changing the backend URL requires a rebuild and redeploy).
    - Tests (Vitest): a build-config test asserts no server entry and no token `VITE_*` variable is read.
    - _Requirements: 15.4, 15.6_
    - _Depends on: Phase gate: 54_
  - [~] 57.2 Write `deployment/README.md`
    - Compose usage and profiles, Windows named-volume notes (WAL and Qdrant on bind mounts), the native-backend alternative, and an "Optional remote access" section that makes clear Cloudflare is never required (Req 15.14): Pages deploy (`cd frontend; npm run build; npx wrangler pages deploy dist`), the Tunnel setup (outbound only, HTTPS fixes mixed content, `CORS_ALLOWED_ORIGINS` must list the exact Pages origin), the opt-in content-transit exception (Req 18.3), a named Tunnel needs a domain, a quick tunnel URL changes on every start so the frontend must be rebuilt, Cloudflare Access may need a payment method (OI-44, conflicts with Req 17.1), run the Tunnel only with `REMOTE_MODE=true`, and the optional forward-only Worker (Req 15.9). Nothing in the default setup, tests or smoke script installs or calls `wrangler`. Add the `wrangler` entry to `docs/decisions.md` (documentation-only) and the free-tier limits to `docs/licenses.md`.
    - _Requirements: 15.4, 15.5, 15.9, 15.14, 17.3, 18.3, 19.5_
    - _Depends on: 56.2, 57.1, Phase gate: 54_

- [ ] 58. Evaluation harness
  - [~] 58.1 Implement the metrics module
    - `backend/scripts/metrics.py`: character error rate and word error rate by Levenshtein distance (unclamped, 0.0 or greater, may exceed 1.0) and per-field precision, recall and F1 in [0.0, 1.0] by exact match.
    - Tests (unit): known pairs, empty inputs, values above 1.0.
    - _Requirements: 16.1_
    - _Depends on: Phase gate: 54_
  - [~] 58.2 Write property test for metrics
    - **Property 38: OCR and extraction evaluation metrics are computed correctly**
    - **Validates: Requirements 16.1**
    - _Depends on: 58.1, Phase gate: 54_
  - [~] 58.3 Implement `backend/scripts/evaluate.py`
    - Read documents and ground-truth labels from `data/evaluation`, run the pipeline, compute the metrics and write `docs/evaluation.md` with the OCR metrics, the extraction metrics, the number of documents and the run date and time (overwrite). Abort naming the missing directory or the unlabeled documents and leave any existing report unchanged. Synthetic or anonymized samples only (OI-04). PowerShell: `cd backend; .\.venv\Scripts\python.exe scripts\evaluate.py`.
    - Tests (unit with temporary directories): report content, overwrite, abort on a missing directory, on zero documents and on an unlabeled document.
    - _Requirements: 16.1, 16.2, 16.3_
    - _Depends on: 58.1, Phase gate: 54_
  - [~] 58.4 Create the initial `docs/evaluation.md`
    - A non-empty file describing the dataset layout, the ground-truth format, the metrics and how to run `evaluate.py`; each run overwrites it.
    - _Requirements: 16.2, 16.4_
    - _Depends on: 58.3, Phase gate: 54_

- [ ] 59. Final documentation and license
  - [~] 59.1 Add the latency measurement script and the manual performance record
    - `backend/scripts/measure_latency.py` measures the 95th-percentile latency of `GET /api/health` and `GET /api/documents` while real OCR and LLM jobs run (PowerShell: `.\.venv\Scripts\python.exe scripts\measure_latency.py`) and writes the results with the machine specs to `docs/spikes/performance.md`, together with the real upload, search, delete and health timings.
    - Tests (unit): percentile computation and report formatting.
    - _Requirements: 21.2, 21.6_
    - _Depends on: Phase gate: 54_
  - [~] 59.2 Complete the README
    - Project description, prerequisites, installation steps, run instructions (PowerShell, `.\.venv\Scripts\python.exe`, `curl.exe`), test commands (the default suite and `-m live`), the optional Cloudflare section with the Req 18.3 exception, and a link to every file under `docs/`.
    - _Requirements: 16.4, 16.5, 18.3_
    - _Depends on: 56.3, 56.4, 57.2, 58.3, Phase gate: 54_
  - [~] 59.3 Finalize the architecture, API and database docs
    - Bring `docs/architecture.md`, `docs/api.md` and `docs/database.md` up to date with the implemented system: every endpoint (including the page image, `retry`, `ocr` and `GET /api/documents/{id}/jobs`), the error envelope and codes, the Transition_Table, the settings table, the deliberate departures list, and the Compose and port-binding facts.
    - _Requirements: 16.4, 14.10, 24.2_
    - _Depends on: 56.2, 57.2, Phase gate: 54_
  - [~] 59.4 Add the LICENSE file
    - The full MIT license text, consistent with the decision in `docs/licenses.md` and with the pypdfium2 license result of `docs/spikes/pypdfium2-license.md` (task 1.3). If that spike recorded an incompatibility, stop and ask the user before writing it.
    - _Requirements: 16.6, 17.6_
    - _Depends on: 1.3, Phase gate: 54_
  - [~] 59.5 Complete the documentation checks
    - Extend `tests/unit/test_docs.py`: README, `docs/architecture.md`, `docs/api.md`, `docs/database.md`, `docs/evaluation.md`, `docs/licenses.md`, `docs/decisions.md`, `docs/traceability.md`, `docs/spikes/README.md`, every spike file (including `docs/spikes/docker-smoke.md` and `docs/spikes/performance.md`) and `LICENSE` exist and are non-empty; the README has the required sections and links to each `docs/` file and mentions the Cloudflare exception; LICENSE contains the MIT text; `docs/licenses.md` has a row for every runtime dependency and none is AGPL; `docs/decisions.md` has a `Checkpoint N: APPROVED` line for every checkpoint before the current one.
    - _Requirements: 16.4, 16.5, 16.6, 16.8, 17.6, 20.15_
    - _Depends on: 56.6, 58.4, 59.1, 59.2, 59.3, 59.4, Phase gate: 54_

- [ ] 60. Traceability completeness
  - [~] 60.1 Complete the traceability matrix and its completeness check
    - Fill every remaining row of `docs/traceability.md` (Phase 8 and any gaps) and add a test that every criterion in `requirements.md` maps to at least one existing test id (backend ids from `pytest --collect-only -q`, frontend ids from the `*.test.ts(x)` files), that no row is marked planned or TBD, and that a live-only test is the only mapping only for criteria that need a live service (Req 15.12, 15.13). Run `.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 8`. Update `docs/spikes/README.md` with the final status of every spike including `docker-smoke.md`.
    - _Requirements: 20.13, 20.1, 20.16_
    - _Depends on: 55.1, 56.3, 56.5, 56.7, 57.1, 58.2, 59.5, Phase gate: 54_

- [~] 61. Final checkpoint - Phase 8 complete (full suite and release readiness)
  - Stop and ask the user for approval. Run the full backend and frontend suites and `npm run build` (all exit 0, zero failed, zero skipped). Run the explicit live tests once with Ollama, Qdrant and the models available (`cd backend; .\.venv\Scripts\python.exe -m pytest -m live`, which includes the Docker smoke wrapper) and the smoke script, and confirm `docs/spikes/docker-smoke.md` holds the results. Confirm `check_traceability.py --phase 8` passes and every `docs/licenses.md` row is accepted.
  - Present the results and record `Checkpoint 61: APPROVED <date>` or the requested changes in `docs/decisions.md`.
  - Ensure all tests pass, ask the user if questions arise.
  - _Depends on: 55.1, 56.1, 56.2, 56.3, 56.4, 56.5, 56.6, 56.7, 57.1, 57.2, 58.1, 58.2, 58.3, 58.4, 59.1, 59.2, 59.3, 59.4, 59.5, 60.1_

## Notes

- Every task is required. Tests are not optional: there are no `*` markers, each implementation sub-task includes its tests, each correctness property is its own sub-task, and a task is complete only when it is implemented, tested and verified with zero failed and zero skipped tests (Req 20.2, 20.10, 20.11). Live tests fail when a service is missing and run only with the `live` marker (Req 20.12).
- Each task cites granular requirement numbers (Requirement 14 uses the current numbering: 14.8 decision function, 14.9 review reasons, 14.10 Transition_Table, 14.11 clearing, 14.12 rejection and docs, 14.13 COMPLETED, 14.14 removed values, 14.15 audit). Property tasks cite the design property number (1 to 58) and the requirements it validates.
- Property coverage: every property 1 to 58 has exactly one task. Property 5 is re-run by tasks 37.4 and 44.1; Property 50 is widened by task 39.5 and Property 41 is completed by task 25.4.
- Spike results used: `pypdfium2-license.md` (13.1, 59.4), `pypdfium2-encrypted-pdf.md` (13.1, 15.4), `paddleocr-connectivity.md` (4.2, 14.2, 51.2), `display-copy.md` (13.3, 13.4, 17.10), `paddleocr.md` (14.1, 14.2), `model-tag.md` (21.1), `qdrant-mode.md` (36.2, 56.2), `embedding.md` (36.1, 37.4), `combined-env.md` (3.1, 56.1), `docker-smoke.md` (56.4, 56.6).
- Fakes (task 12.2) make every default test independent of PaddleOCR, Ollama and Qdrant. `docs/traceability.md` is created in task 3.5, updated by each task and phase, and checked at every checkpoint.
- Not included because they are not coding tasks: the demo video, user acceptance testing and the manual Cloudflare deployment. The optional Cloudflare Worker is documented in task 57.2 and never implemented or required.
- Task Dependency Graph: waves 0 to 15 are Phase 1 (checkpoint 10 in wave 15), waves 16 to 30 are Phase 2 (checkpoint 20 in wave 30), waves 31 to 40 are Phase 3 (checkpoint 29 in wave 40), waves 41 to 50 are Phase 4 (checkpoint 35 in wave 50), waves 51 to 61 are Phase 5 (checkpoint 43 in wave 61), waves 62 to 69 are Phase 6 (checkpoint 49 in wave 69), waves 70 to 76 are Phase 7 (checkpoint 54 in wave 76), waves 77 to 84 are Phase 8 (checkpoint 61 in wave 84). Within a phase a task sits in the first wave after the last wave of its same-phase prerequisites, and tasks that edit the same file sit in different waves.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "1.4", "1.5", "1.6"] },
    { "id": 2, "tasks": ["1.7", "1.8", "1.9", "1.10"] },
    { "id": 3, "tasks": ["2.1", "2.2", "2.3"] },
    { "id": 4, "tasks": ["3.1", "3.2"] },
    { "id": 5, "tasks": ["3.3", "3.4", "3.5", "4.1", "8.1"] },
    { "id": 6, "tasks": ["3.6", "4.2", "4.4", "5.1", "8.2", "9.2"] },
    { "id": 7, "tasks": ["4.3", "4.5", "4.6", "5.2", "7.1", "8.3", "9.1"] },
    { "id": 8, "tasks": ["5.3", "6.1", "8.4", "8.5", "9.3"] },
    { "id": 9, "tasks": ["5.4", "6.2", "6.4", "8.6"] },
    { "id": 10, "tasks": ["5.5", "6.3", "6.5", "7.2"] },
    { "id": 11, "tasks": ["5.6", "7.3"] },
    { "id": 12, "tasks": ["5.7"] },
    { "id": 13, "tasks": ["5.8", "5.9"] },
    { "id": 14, "tasks": ["9.4"] },
    { "id": 15, "tasks": ["10"] },
    { "id": 16, "tasks": ["11.1", "12.1", "14.1", "15.1", "15.3", "16.1", "18.1", "19.1"] },
    { "id": 17, "tasks": ["11.2", "11.5", "12.2", "12.3", "12.4", "15.2", "16.2", "17.8", "18.2", "18.5"] },
    { "id": 18, "tasks": ["11.3", "11.4", "13.1", "13.3", "14.2", "16.3", "16.4", "17.9", "18.3", "18.4"] },
    { "id": 19, "tasks": ["13.2", "15.4", "16.5", "16.6"] },
    { "id": 20, "tasks": ["13.4", "15.5"] },
    { "id": 21, "tasks": ["13.5", "13.6", "14.3", "15.6", "15.10"] },
    { "id": 22, "tasks": ["14.4", "15.7", "15.8", "15.9", "15.11", "16.7"] },
    { "id": 23, "tasks": ["16.8", "16.9", "16.10", "16.11", "16.14", "16.17"] },
    { "id": 24, "tasks": ["16.13", "16.16", "16.18"] },
    { "id": 25, "tasks": ["16.12", "17.1"] },
    { "id": 26, "tasks": ["16.15", "17.3", "17.4", "17.5"] },
    { "id": 27, "tasks": ["16.19", "17.2", "17.6", "17.7", "17.10"] },
    { "id": 28, "tasks": ["17.11", "19.2"] },
    { "id": 29, "tasks": ["19.3"] },
    { "id": 30, "tasks": ["20"] },
    { "id": 31, "tasks": ["21.1", "22.1", "22.2", "24.2", "27.1"] },
    { "id": 32, "tasks": ["21.2", "22.3", "23.1", "27.2"] },
    { "id": 33, "tasks": ["22.4", "23.2", "24.1", "26.2"] },
    { "id": 34, "tasks": ["23.3", "24.3", "24.4", "24.5"] },
    { "id": 35, "tasks": ["23.4", "23.5", "24.6", "25.1"] },
    { "id": 36, "tasks": ["24.7", "25.2", "25.3", "25.4"] },
    { "id": 37, "tasks": ["25.5", "26.1", "28.1"] },
    { "id": 38, "tasks": ["26.3"] },
    { "id": 39, "tasks": ["28.2"] },
    { "id": 40, "tasks": ["29"] },
    { "id": 41, "tasks": ["30.1", "32.1", "33.1"] },
    { "id": 42, "tasks": ["30.2", "33.2", "33.3"] },
    { "id": 43, "tasks": ["30.3", "33.4", "33.5"] },
    { "id": 44, "tasks": ["30.4"] },
    { "id": 45, "tasks": ["30.5", "31.1", "32.2"] },
    { "id": 46, "tasks": ["31.2", "31.5", "32.3"] },
    { "id": 47, "tasks": ["31.3", "31.4", "32.4"] },
    { "id": 48, "tasks": ["32.5", "32.6", "32.7", "32.8", "34.1"] },
    { "id": 49, "tasks": ["34.2"] },
    { "id": 50, "tasks": ["35"] },
    { "id": 51, "tasks": ["36.1", "36.3", "37.1", "37.3", "41.1"] },
    { "id": 52, "tasks": ["36.2", "37.4", "39.6", "41.2"] },
    { "id": 53, "tasks": ["36.4", "36.5", "37.5", "38.1"] },
    { "id": 54, "tasks": ["37.2", "37.6", "38.2", "40.1"] },
    { "id": 55, "tasks": ["38.3", "40.2"] },
    { "id": 56, "tasks": ["38.4", "40.3"] },
    { "id": 57, "tasks": ["38.5", "39.1", "40.4", "40.5", "40.6", "40.7"] },
    { "id": 58, "tasks": ["39.2", "39.5", "39.7"] },
    { "id": 59, "tasks": ["38.6", "39.3", "39.4", "39.8", "42.1"] },
    { "id": 60, "tasks": ["42.2"] },
    { "id": 61, "tasks": ["43"] },
    { "id": 62, "tasks": ["44.1", "45.1", "47.1"] },
    { "id": 63, "tasks": ["45.2", "47.2"] },
    { "id": 64, "tasks": ["45.3", "46.1", "47.3"] },
    { "id": 65, "tasks": ["46.2"] },
    { "id": 66, "tasks": ["46.3", "46.4"] },
    { "id": 67, "tasks": ["46.5", "48.1"] },
    { "id": 68, "tasks": ["48.2"] },
    { "id": 69, "tasks": ["49"] },
    { "id": 70, "tasks": ["50.1", "51.4", "52.1"] },
    { "id": 71, "tasks": ["50.2"] },
    { "id": 72, "tasks": ["50.3", "50.4"] },
    { "id": 73, "tasks": ["50.5", "50.6", "51.1", "51.2", "51.3", "51.5"] },
    { "id": 74, "tasks": ["53.1"] },
    { "id": 75, "tasks": ["53.2"] },
    { "id": 76, "tasks": ["54"] },
    { "id": 77, "tasks": ["55.1", "56.1", "56.7", "57.1", "58.1", "59.1", "59.4"] },
    { "id": 78, "tasks": ["56.2", "58.2", "58.3"] },
    { "id": 79, "tasks": ["56.3", "56.4", "57.2", "58.4"] },
    { "id": 80, "tasks": ["56.5", "59.2", "59.3"] },
    { "id": 81, "tasks": ["56.6"] },
    { "id": 82, "tasks": ["59.5"] },
    { "id": 83, "tasks": ["60.1"] },
    { "id": 84, "tasks": ["61"] }
  ]
}
```
