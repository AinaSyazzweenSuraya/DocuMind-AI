# DocuMind AI

DocuMind AI is a local-first intelligent document processing application. It uses a React + TypeScript frontend, a FastAPI backend, SQLite for metadata, embedded Qdrant for vector search, Ollama for the local LLM, and PaddleOCR for OCR. It is free to run and uses no paid APIs.

## Current status

Phase 1 (foundation) is in progress. Later phases are planned.

## Prerequisites

- Python 3.11, pinned as described in [docs/spikes/combined-env.md](docs/spikes/combined-env.md)
- Node.js LTS (found during setup: `v24.13.1`)
- Ollama with the `qwen3:4b-instruct` model, per [docs/spikes/model-tag.md](docs/spikes/model-tag.md)
- Qdrant in embedded local mode. No Docker is needed; Docker is deferred (see D-DOCKER-DEFER in [docs/decisions.md](docs/decisions.md))
- RAM: 8 GB minimum, 16 GB recommended

## Installation and run (PowerShell)

Backend:

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # then edit .env
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (in a second terminal):

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev   # http://localhost:5173
```

Health check:

```powershell
curl.exe http://127.0.0.1:8000/api/health
```

## Tests

```powershell
# backend (from backend/)
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -m live   # live tests (need Ollama etc.)

# frontend (from frontend/)
npm run test -- --run
npm run build
```

## Notes

- Call `.\.venv\Scripts\python.exe` directly instead of using `Activate.ps1`.
- Use `curl.exe` (not the `curl` alias) for multipart uploads.
- Quote paths: the workspace path contains a space.
- Line endings are managed by `.gitattributes`.

## Documentation

- [docs/architecture.md](docs/architecture.md) (planned, task 9.2)
- [docs/licenses.md](docs/licenses.md)
- [docs/decisions.md](docs/decisions.md)
- [docs/traceability.md](docs/traceability.md)
- [docs/database.md](docs/database.md)
- [docs/api.md](docs/api.md)
- [docs/spikes/README.md](docs/spikes/README.md)
