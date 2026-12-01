# DocuMind AI

DocuMind AI is a local-first intelligent document processing platform. You upload an invoice, receipt or contract (PDF or image). The app turns it into searchable, structured, reviewed data and lets you ask questions about your documents, with every answer citing its source pages. Everything runs on your own machine. There are no paid services and no paid APIs.

What it does, end to end:

1. Upload with type, size and page-count checks.
2. PDF rendering with pypdfium2 and image preprocessing.
3. OCR with PaddleOCR (CPU).
4. Classification and structured extraction with a local LLM (Ollama, `qwen3:4b-instruct`).
5. Deterministic rule validation.
6. Human review of documents that need it.
7. Hybrid search: keyword (SQLite FTS5) and semantic (`all-MiniLM-L6-v2` vectors in embedded Qdrant).
8. RAG chat with page citations.
9. A workflow agent that decides, once per run, whether a document is complete or escalated to review, and resumes failed jobs with retry.

## Features

- Upload PDF, PNG and JPEG files (default limits: 25 MB, 100 pages), with a resource gate for disk and RAM and a bounded job queue.
- Always-OCR pipeline: preprocessing, OCR, indexing, classification, extraction, validation, then a decision step.
- Document types: invoice, receipt, contract. Anything else is `unclassified` and goes to review.
- Rules: required fields, date validity, numeric validity, duplicate detection and (invoices) total consistency.
- Review Center: page image next to an editable field form, validation failures, type override and re-extraction.
- Workflow agent: escalation reasons (`low_confidence`, `unclassified`, `empty_text`, `extraction_invalid`, `validation_failed`), per-stage retry with a job budget, and `POST /api/documents/{id}/retry` to resume at the failed stage.
- Keyword, semantic and hybrid search over document pages.
- RAG chat with persisted history and 1-based page citations. Questions outside the documents get a fixed "not in the documents" answer with no citations.
- Dashboard with counts by status and type.
- Optional bearer-token auth (`API_AUTH_TOKEN`). Optional remote access through Cloudflare, off by default (see [Optional remote access](#optional-remote-access-cloudflare)).

## Architecture overview

A React + TypeScript single-page app talks to one FastAPI process over HTTP and polls long jobs. The backend keeps metadata in SQLite (WAL), vectors in embedded Qdrant, and runs OCR, the embedder and a bounded job pool in-process. Ollama runs separately on the same machine. Long operations return `202` with a job id. Chat is synchronous.

```text
Browser (React) -> FastAPI -> SQLite (metadata, FTS5)
                           -> Qdrant (embedded, vectors)
                           -> PaddleOCR (isolated worker process)
                           -> Ollama (qwen3:4b-instruct, 127.0.0.1:11434)
```

Details, diagrams, pipeline flow and deliberate departures: [docs/architecture.md](docs/architecture.md). Endpoints and settings: [docs/api.md](docs/api.md). Tables: [docs/database.md](docs/database.md). Developer handover: [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md).

## Tech stack

| Area | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, React Router, Axios (only in `src/services/api.ts`), Vitest |
| Backend | Python 3.11, FastAPI, SQLAlchemy, Alembic, pydantic settings |
| Storage | SQLite (WAL, FTS5), embedded Qdrant |
| PDF and OCR | pypdfium2, Pillow, OpenCV, PaddleOCR 3.x (CPU) |
| LLM | Ollama with `qwen3:4b-instruct` |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) |
| Tests | pytest, Hypothesis, Vitest, Testing Library |
| Deployment | Optional Docker Compose (backend + Qdrant) |

Dependency licenses: [docs/licenses.md](docs/licenses.md).

## Prerequisites

- Windows with PowerShell (commands below are PowerShell). The project is developed and measured on Windows 10/11.
- Python 3.11 (3.11.9 was used; the pins are in [docs/spikes/combined-env.md](docs/spikes/combined-env.md)).
- Node.js LTS. `frontend/package.json` sets no `engines` field; Node `v24.13.1` was used.
- [Ollama](https://ollama.com), then pull the model once: `ollama pull qwen3:4b-instruct` (see [docs/spikes/model-tag.md](docs/spikes/model-tag.md)).
- RAM: 8 GB minimum, 16 GB recommended (OCR and the LLM together). About 6 GB of free disk for the environment and models. The upload gate refuses uploads below 5 GB free disk or 8 GB total RAM.
- Docker Desktop is optional. It is not needed for the core app.

## Installation

Run these once from a PowerShell prompt. The repository path contains a space, so quote it.

```powershell
cd "d:\DocuMind AI\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# One-time model download (embedding model and PaddleOCR models). This is the only step that needs the internet.
.\.venv\Scripts\python.exe scripts\download_models.py --allow-online

# Configuration (see below), then create the database
Copy-Item .env.example .env
.\.venv\Scripts\alembic.exe upgrade head

cd ..\frontend
npm install
Copy-Item .env.example .env.local
```

`requirements.txt` installs the CPU build of torch from the PyTorch CPU index (see D-PHASE5-DEPS in [docs/decisions.md](docs/decisions.md)). Call `.\.venv\Scripts\python.exe` directly instead of using `Activate.ps1`.

## Configuration

Copy `backend/.env.example` to `backend/.env` and edit it. `.env` is gitignored and holds secrets, so never commit it. `OLLAMA_MODEL` is required and has no default: set `OLLAMA_MODEL=qwen3:4b-instruct`. Set exactly one of `QDRANT_URL` (server mode) or `QDRANT_LOCAL_PATH` (embedded mode, the default). The frontend reads `frontend/.env.local` (`VITE_API_BASE_URL`, `VITE_POLL_INTERVAL_MS`, `VITE_REQUEST_TIMEOUT_MS`, `VITE_CHAT_TIMEOUT_MS`).

| Variable | Default in `.env.example` | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/documind.db` | SQLite database |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Ollama address |
| `OLLAMA_MODEL` | none (required) | LLM tag, `qwen3:4b-instruct` |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Embedder |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Exact origins, never `*` |
| `DATA_DIR` | `./data` | Uploaded files and page images |
| `QDRANT_LOCAL_PATH` / `QDRANT_URL` | `./data/qdrant` / empty | Embedded or server Qdrant (exactly one) |
| `MAX_UPLOAD_MB` / `MAX_PDF_PAGES` | `25` / `100` | Upload limits |
| `MAX_CONCURRENT_JOBS` / `MAX_QUEUED_JOBS` | `1` / `20` | Job pool and queue depth |
| `CONFIDENCE_THRESHOLD` | `0.80` | Below this, classification escalates to review |
| `CHUNK_MAX_CHARS` | `500` | Chunk size (D-CHUNK-500) |
| `OCR_PAGE_TIMEOUT_S` | `60` | Per-page OCR limit |
| `CLASSIFY_TIMEOUT_S` | `60` | Defined but not used (see Known limitations) |
| `EXTRACT_TIMEOUT_S` | `300` | Per extraction call |
| `JOB_BUDGET_S` | `1800` | Total time for one job run |
| `STUCK_JOB_S` | `720` | Watchdog limit for a silent job |
| `CHAT_TIMEOUT_S` | `60` | Chat answer limit |
| `OLLAMA_NUM_CTX` | `8192` | LLM context window |
| `OFFLINE_MODE` | `true` | Blocks model downloads at runtime |
| `API_AUTH_TOKEN` | empty | Bearer token (secret). Required when `REMOTE_MODE=true` |
| `REMOTE_MODE` | `false` | Opt-in remote access, see below |

The timeout defaults are raised for CPU-only machines (D-CPU-TIMEOUTS): `EXTRACT_TIMEOUT_S=300` (was 120), `JOB_BUDGET_S=1800` (was 600), `OCR_PAGE_TIMEOUT_S=60` (was 30), `STUCK_JOB_S=720`. The complete settings table is in [docs/api.md](docs/api.md).

## Running locally

Start Ollama first (`ollama serve`, or the Ollama desktop app). Then, in two terminals:

```powershell
# Terminal 1: backend, from backend/
cd "d:\DocuMind AI\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend, from frontend/
cd "d:\DocuMind AI\frontend"
npm run dev    # http://localhost:5173
```

Run a single backend worker process (the app uses embedded Qdrant and an in-process job pool). Check that it is up:

```powershell
curl.exe http://127.0.0.1:8000/api/health
```

Use `curl.exe`, not the `curl` alias (PowerShell maps `curl` to `Invoke-WebRequest`).

## Docker (optional)

Docker is not required. Compose runs the backend and Qdrant; Ollama stays on the host (or use the `ollama` profile).

```powershell
cd deployment
docker compose up
```

First read [deployment/README.md](deployment/README.md): it covers running migrations, the one-time model download into a volume, profiles, Windows volume rules and the smoke script. All ports are bound to `127.0.0.1`. The Docker smoke status is in [docs/spikes/docker-smoke.md](docs/spikes/docker-smoke.md).

## Testing

```powershell
# Backend, from backend/. The default suite needs no Ollama, PaddleOCR or Qdrant (it uses fakes).
.\.venv\Scripts\python.exe -m pytest -q

# Live tests: real PaddleOCR, Ollama and the embedder. Start Ollama first.
.\.venv\Scripts\python.exe -m pytest -q -m live

# Frontend, from frontend/
npm run test -- --run
npm run build

# Traceability (requirements -> tests), from backend/
.\.venv\Scripts\python.exe scripts\check_traceability.py --phase 8

# Evaluation (CER/WER and field F1) and latency measurement
.\.venv\Scripts\python.exe scripts\evaluate.py
.\.venv\Scripts\python.exe scripts\measure_latency.py --document "path\to\synthetic.pdf"
```

The default backend suite takes tens of minutes on a CPU-only laptop (the last recorded full runs took 18 to 38 minutes; see [docs/decisions.md](docs/decisions.md)). No test may be skipped or marked `xfail`; a test guard enforces this. See [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md) for the test strategy.

`evaluate.py` reads labelled synthetic samples from `data/evaluation` (repo root) and writes [docs/evaluation.md](docs/evaluation.md). `measure_latency.py` needs a running backend, takes `--base-url`, `--document`, `--samples`, `--interval`, `--timeout`, `--max-wait`, `--search-query`, `--keep` and `--output`, and writes [docs/spikes/performance.md](docs/spikes/performance.md). Use synthetic or anonymized documents only.

## Evaluation and performance results

- Evaluation report: [docs/evaluation.md](docs/evaluation.md). The file is produced by `scripts\evaluate.py` from labelled samples. Until you run it, no accuracy figures are claimed here.
- Performance record: [docs/spikes/performance.md](docs/spikes/performance.md). Measured on an Intel Core i5-1335U (10 cores), 31.7 GB RAM, no GPU, Windows, `qwen3:4b-instruct` on CPU:

| Measure | Result |
|---|---|
| `GET /api/health` p95 under OCR and LLM load | 476 ms (limit 1 s), pass |
| `GET /api/documents` p95 under load | 24.3 ms (limit 3 s), pass |
| Upload response | 276.5 ms (limit 5 s), pass |
| Hybrid search | 58.1 ms (limit 3 s), pass |
| Delete | 151.4 ms (limit 30 s), pass |
| OCR, typical invoice page | about 27 s per page |
| OCR, very dense page (about 47 lines) | about 105 s per page |
| LLM generation | about 5.4 tokens/s on CPU |

The Req 21 latency targets pass, so the UI stays responsive while jobs run. Throughput is limited by the CPU: an invoice with very many line items needs thousands of output tokens, which can exceed `EXTRACT_TIMEOUT_S` and the job budget. In the recorded runs a 3-page invoice with 45 line items and a 20-page dense document both ended `FAILED`. Options (not applied): chunked line-item extraction, higher timeouts, a faster model or a GPU. Details and the diagnosis are in the performance record.

## Demo walkthrough

Use a synthetic invoice (never real personal or financial data). The PDFs in `backend/tests/fixtures` are test fixtures; you can also generate a one-page invoice with any tool.

1. Start Ollama, the backend and the frontend as shown above. Open http://localhost:5173. The Dashboard shows zero documents.
2. Documents page: drop the invoice on the upload area (or `curl.exe -F "file=@invoice.pdf" http://127.0.0.1:8000/api/documents/upload`). The upload returns quickly and processing continues in the background.
3. Watch the status: `PENDING`, `PROCESSING` (stage progress for preprocessing, OCR, indexing, classification, extraction, validation), then `COMPLETED` or `NEEDS_REVIEW`. The page polls every 2 s. Expect a few minutes per page on a CPU.
4. Review an escalated document: open the Review page. A document with a wrong total or low confidence shows an "Escalated" badge and a review reason. Compare the page image with the fields, correct a value, and press Save corrections (or Approve). The status becomes `APPROVED`.
5. Search: on the Documents page use the search panel with the keyword, semantic and hybrid modes, for example an invoice number or "cloud hosting agreement". Each hit names its document and page.
6. Chat with citations: open Chat and ask "What is the total on the invoice?". The answer lists the source document and page. Ask something unrelated to see the "not in the documents" answer with no citations.
7. Retry a failed job: if a document ends `FAILED` (for example the LLM was not running), open it and press Retry, or `curl.exe -X POST http://127.0.0.1:8000/api/documents/<id>/retry`. The job resumes at the failed stage.
8. Delete: remove the document from its detail page or with `curl.exe -X DELETE http://127.0.0.1:8000/api/documents/<id>`. Its files, chunks, vectors and chat citations are deleted. The search no longer finds it.

## Optional remote access (Cloudflare)

Cloudflare is never required. The default setup, Compose stack and tests work without it, and nothing installs or calls `wrangler`.

Req 18.3 exception: your documents stay on your machine by default. If you opt in to a Cloudflare Tunnel, the document content, extracted data and chat text you view or send from the remote frontend pass through Cloudflare's network on the way to your machine. Do not use the Tunnel if that is not acceptable.

Rules:

- The backend, Ollama and Qdrant stay local. Only the backend port may be tunnelled, and only with an opt-in Tunnel.
- Set `REMOTE_MODE=true` and a long random `API_AUTH_TOKEN` in `backend/.env`. The backend refuses to start with `REMOTE_MODE=true` and no token. Set `CORS_ALLOWED_ORIGINS` to the exact frontend origin.
- Never publish Ollama (11434) or Qdrant (6333).

Setup steps, the Pages build and the optional forward-only Worker are in [deployment/README.md](deployment/README.md).

## Known limitations

- CPU throughput: measured figures above. Dense pages can exceed `OCR_PAGE_TIMEOUT_S`, and long line-item extraction can exceed `EXTRACT_TIMEOUT_S` and `JOB_BUDGET_S`. Raise them in `backend/.env` for such documents.
- `CLASSIFY_TIMEOUT_S` is defined but unused. Classification is bounded by the remaining job budget and `STUCK_JOB_S`.
- OI-PARALLEL: `OLLAMA_NUM_PARALLEL` is unmeasured.
- OI-53: the validation input is the latest reviewer-corrected data, even if a later re-extraction exists, so validation can run on stale reviewed data.
- OI-24: OCR text longer than the model context is truncated before the call. The cut is recorded in `error_details`, and the tail is not seen by the model.
- The 5 s escalation budget (Req 14.3, 14.4) is measured and logged as a warning when exceeded. It is not enforced (D-ESCALATION-BUDGET).
- Docker smoke: the recorded run on this machine failed at step 1 because Docker Desktop was not available, so the Compose stack is not verified here. See [docs/spikes/docker-smoke.md](docs/spikes/docker-smoke.md).
- `VECTOR_TIMEOUT_S` is not enforced by the Qdrant client in embedded mode (the retriever stops waiting and returns 503).

## Documentation index

| File | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components, pipeline, phases, deliberate departures |
| [docs/api.md](docs/api.md) | Endpoints, error envelope, settings |
| [docs/database.md](docs/database.md) | Tables and migrations |
| [docs/evaluation.md](docs/evaluation.md) | Evaluation report (generated by `scripts\evaluate.py`) |
| [docs/decisions.md](docs/decisions.md) | Decisions, open items, checkpoint approvals |
| [docs/licenses.md](docs/licenses.md) | Dependency licenses and free-tier notes |
| [docs/traceability.md](docs/traceability.md) | Requirement to test mapping |
| [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md) | Developer handover guide |
| [docs/spikes/README.md](docs/spikes/README.md) | Spike index |
| [docs/spikes/environment.md](docs/spikes/environment.md) | Workspace and environment facts |
| [docs/spikes/paddleocr.md](docs/spikes/paddleocr.md) | PaddleOCR on Windows |
| [docs/spikes/pypdfium2-license.md](docs/spikes/pypdfium2-license.md) | pypdfium2 license check |
| [docs/spikes/pypdfium2-encrypted-pdf.md](docs/spikes/pypdfium2-encrypted-pdf.md) | Encrypted and corrupt PDF handling |
| [docs/spikes/paddleocr-connectivity.md](docs/spikes/paddleocr-connectivity.md) | PaddleOCR offline setting |
| [docs/spikes/display-copy.md](docs/spikes/display-copy.md) | Separate display copy of page images |
| [docs/spikes/model-tag.md](docs/spikes/model-tag.md) | LLM model choice |
| [docs/spikes/qdrant-mode.md](docs/spikes/qdrant-mode.md) | Embedded Qdrant decision |
| [docs/spikes/embedding.md](docs/spikes/embedding.md) | Embedding model and chunk size |
| [docs/spikes/combined-env.md](docs/spikes/combined-env.md) | Combined Python environment pins |
| [docs/spikes/docker-smoke.md](docs/spikes/docker-smoke.md) | Docker smoke results |
| [docs/spikes/performance.md](docs/spikes/performance.md) | Latency and throughput measurements |
| [deployment/README.md](deployment/README.md) | Compose, CPU-only notes, optional Cloudflare |
| [LICENSE](LICENSE) | MIT license text |

## License

MIT. See [LICENSE](LICENSE).
