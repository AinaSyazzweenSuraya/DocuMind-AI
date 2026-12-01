# Deployment

DocuMind AI is local-first. The default setup runs entirely on your machine: the backend, Qdrant and Ollama stay on `127.0.0.1` and no cloud service is needed. Everything in the "Optional remote access" section is opt-in and not used by default.

Files in this folder:

- `docker-compose.yml`: Backend + Qdrant, with an optional Ollama container.
- `Dockerfile.backend`: backend image (build context `../backend`). Models are not baked into the image.
- `scripts/smoke.ps1`: smoke check of a running stack.

## Compose usage

Run all commands from `deployment` in PowerShell.

```powershell
cd deployment
Copy-Item ..\backend\.env.example ..\backend\.env   # edit it; OLLAMA_MODEL is required
docker compose run --rm backend alembic upgrade head # once, and after upgrades; the app never migrates silently
docker compose up                                    # Backend + Qdrant, Ollama on the host
```

`backend/.env` is optional for `docker compose config`; the `environment:` block in the compose file overrides the container paths and the Qdrant settings. Secrets such as `API_AUTH_TOKEN` go only in `backend/.env`, never in the compose file.

### One-time model download

Models are not baked into the image and the container runs offline (`OFFLINE_MODE=true`). Download them once into the `model_cache` volume:

```powershell
docker compose run --rm backend python scripts/download_models.py --allow-online
```

Native equivalent:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\download_models.py --allow-online
```

### Profiles

| Profile | Command | Effect |
|---|---|---|
| (default) | `docker compose up` | Backend and Qdrant. The backend reaches the host-native Ollama at `http://host.docker.internal:11434`. |
| `ollama` | `docker compose --profile ollama up` | Also starts an Ollama container. |

With the `ollama` profile, point the backend at the container before `up`, then pull the model once:

```powershell
$env:DOCUMIND_OLLAMA_URL = "http://ollama:11434"
docker compose --profile ollama up -d
docker compose exec ollama ollama pull <OLLAMA_MODEL>
```

All published ports (8000, 6333, 11434) are bound to `127.0.0.1` only. Do not change them to `0.0.0.0` and do not expose Ollama, Qdrant or the backend to the internet.

If another local project already holds `127.0.0.1:6333`, set `$env:DOCUMIND_QDRANT_PORT = "6334"` before `docker compose up` and `scripts\smoke.ps1`; the default stays 6333 and the binding stays on `127.0.0.1`.

A failing service does not stop the others; Compose prints the service name and exit code.

### Smoke check

```powershell
.\scripts\smoke.ps1
```

(see `scripts/smoke.ps1` for its parameters).

### Volumes and Windows

| Volume | Holds |
|---|---|
| `documind_data` | SQLite database (WAL mode) and uploaded files |
| `qdrant_storage` | Qdrant collections |
| `model_cache` | Embedding and OCR models |
| `ollama_models` | Ollama models (`ollama` profile only) |

On Windows with Docker Desktop, keep the SQLite database and Qdrant storage in these named volumes, which live in the Linux VM. Do not replace them with bind mounts of Windows folders (for example `C:\...:/app/data`): SQLite WAL needs shared-memory and file-locking behaviour that Windows bind mounts do not reliably provide, and Qdrant is slow and can corrupt data on them. If you do need files on the host, copy them out with `docker compose cp` instead.

## Native-backend alternative

Docker is not required. Run the backend in a virtualenv with embedded Qdrant (`QDRANT_LOCAL_PATH`, and no `QDRANT_URL`) and Ollama installed on the host:

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Set exactly one of `QDRANT_URL` or `QDRANT_LOCAL_PATH` in `backend/.env`. Run a single worker process (the app uses embedded Qdrant and an in-process job pool). Start the frontend with `cd frontend; npm run dev`.

## CPU-only hardware

Defaults are raised for machines without a GPU (D-CPU-TIMEOUTS): `EXTRACT_TIMEOUT_S=300`, `JOB_BUDGET_S=1800`, `OCR_PAGE_TIMEOUT_S=60`, `STUCK_JOB_S=720`. Measured limits (`docs/spikes/performance.md`):

- A typical OCR page takes about 27 s; a very dense page (about 47 lines) takes about 105 s, above `OCR_PAGE_TIMEOUT_S`.
- `qwen3:4b` decodes at about 5.4 tokens/s, so extraction of a document with very many line items can exceed the job budget.

Raise the timeouts in `backend/.env` for such documents, or use a smaller or faster model.

## Optional remote access

**Not used by default. Not tested by this project. Cloudflare is never required** (Req 15.14): the application, Compose stack, tests and smoke script work fully without it, and none of them installs or calls `wrangler`. Use this path only if you want to reach your own machine from another device and accept the trade-offs below. Only free-tier services are mentioned. Free-tier limits are listed in `docs/licenses.md` and must be verified at the time you use them.

### Content-transit exception (Req 18.3)

When you use a Tunnel, the document content, extracted data and chat text you view or send from the remote frontend travel through Cloudflare's network on their way to your machine. That is an exception to the "your documents never leave your machine" default, and it applies only while you opt in. Leave this section alone if that is not acceptable.

### Rules

- The backend, Ollama and Qdrant stay local. Never publish Ollama (11434) or Qdrant (6333). Only the backend port is ever tunnelled.
- Run the Tunnel only with `REMOTE_MODE=true` in `backend/.env`. The backend refuses to start with `REMOTE_MODE=true` unless `API_AUTH_TOKEN` is set, and requests must carry that bearer token. Use a long random token.
- `CORS_ALLOWED_ORIGINS` must list the exact origin of the frontend (scheme and host, for example `https://documind.pages.dev`), comma-separated, with no `*`.
- A Tunnel is outbound only: `cloudflared` opens a connection from your machine to Cloudflare, so you open no inbound port and change no router or firewall setting.
- The Tunnel provides HTTPS. A frontend served over HTTPS cannot call an `http://` backend (mixed content), so the Tunnel's HTTPS URL is what fixes that.

### Frontend on Cloudflare Pages

```powershell
cd frontend
npm run build
npx wrangler pages deploy dist
```

`wrangler` is documentation-only (D-WRANGLER). It is not a project dependency; `npx` fetches it only when you run this command. Set `VITE_API_BASE_URL` to the backend URL (the Tunnel's HTTPS URL) before `npm run build`; Vite reads it at build time, so changing it later needs a new build.

### Tunnel setup

1. Set `REMOTE_MODE=true`, `API_AUTH_TOKEN` and `CORS_ALLOWED_ORIGINS` (the exact Pages origin) in `backend/.env`, then start the backend.
2. Install `cloudflared` and point it at `http://127.0.0.1:8000` only.
   - Quick tunnel: `cloudflared tunnel --url http://127.0.0.1:8000`. It needs no domain, but the `trycloudflare.com` URL changes on every start, so the frontend must be rebuilt and redeployed with the new URL each time.
   - Named tunnel: a stable URL, but it requires a domain you control on Cloudflare.
3. Stop the Tunnel when you are done.

### Cloudflare Access

Cloudflare Access could add an extra login in front of the Tunnel, but it may require a payment method on file even on the free plan (OI-44). That conflicts with the "free only, no payment" requirement (Req 17.1), so this project does not use it. Bearer-token auth (`API_AUTH_TOKEN`) is the supported protection.

### Optional forward-only Worker (Req 15.9)

A Cloudflare Worker may be used only as a thin forwarder that passes requests to the Tunnel URL unchanged. It must not store, log or transform document data, it must not run OCR or LLM workloads, and it adds no logic. It is optional and is not part of the default setup.
