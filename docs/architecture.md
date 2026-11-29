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

## Transition_Table

Placeholder. The status Transition_Table is added by task 11.5.
