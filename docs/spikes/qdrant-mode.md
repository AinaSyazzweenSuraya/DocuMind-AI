# Spike 1.5: Docker Desktop eligibility and Qdrant mode

Covers D-26 (Qdrant mode), D-26b (Docker Desktop eligibility), OI-52 (Docker for the task 56.6 smoke test).

## Result
Embedded `QdrantClient(path=...)` local mode works (create, upsert, search, filter, reopen). The Docker engine is not running and Docker Desktop eligibility is unconfirmed, so server mode was not tested. See Findings.
## Findings

| Check | Result |
|---|---|
| `docker --version` | Docker version 29.2.1, build a5c7197 (client installed, context `desktop-linux`) |
| `docker info` | Server unreachable: `open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`. The Docker Desktop engine is not running. |
| Qdrant container on loopback (`-p 127.0.0.1:6333:6333`) | **Not tested**: no Docker daemon. Docker Desktop was not started or installed, because eligibility is unconfirmed. |
| Container reaches Ollama via `host.docker.internal` | **Not tested** (same reason). Host Ollama 0.40.16 is running on `127.0.0.1:11434`. Ollama's binding was not changed. |
| Embedded `QdrantClient(path=...)` local mode | **Works.** qdrant-client 1.20.0 on Python 3.14.3 (Windows, throwaway venv `backend\.venv-spike-qdrant`): create collection (4-dim, cosine), upsert 3 points, search (top hit id 1, score 1.0), payload-filtered search, close, reopen from the same path (3 points persisted). Temp dir deleted. |

## D-26b: Docker Desktop eligibility

Status: **CLOSED 2026-11-30.** The user confirmed eligibility for free Docker Desktop use (personal/portfolio).

Summary of the terms, from the [Docker pricing FAQ](https://www.docker.com/pricing/faq/) (checked during this spike; the Docker Subscription Service Agreement governs):

- Docker Desktop is free only for personal use, education, non-commercial open source projects, and commercial use by companies with fewer than 250 employees AND less than US $10,000,000 annual revenue.
- Larger commercial organizations need a paid subscription (Pro, Team, or Business). Government entities need a subscription.
- Docker Engine itself (Moby) is open source and separate from Docker Desktop.

The user must confirm which case applies before Docker Desktop is used for this project.

## D-26: Qdrant mode

- **Recommendation: embedded local mode (`QDRANT_LOCAL_PATH`)** as the default. Docker is installed but its engine is not running, and eligibility is pending. Local mode was verified working and needs no Docker.
- Server mode (`QDRANT_URL`) stays supported as the alternative. **The user decides at checkpoint 10**, after the D-26b answer.
- Local-mode caveats to keep in the design: one process may open the path at a time (matches the single Uvicorn worker, §8.7), and the client must be closed on shutdown. Qdrant documents local mode as intended for testing and small data. The corpus here is small.

## Qdrant facts

- Latest server release at the time of the spike: **v1.20.2** (published 2026-11-16, [GitHub release](https://github.com/qdrant/qdrant/releases/tag/v1.20.2)).
- Pinned image tag for server mode: `qdrant/qdrant:v1.20.2`. Never use `latest`. The tag was not pulled or run in this spike.
- Python client: `qdrant-client==1.20.0` (installed OK on Python 3.14.3).
- License: Apache-2.0 (server and client).
- Telemetry: set `QDRANT__TELEMETRY_DISABLED=true` on the server container. Embedded local mode runs no server and sends no server telemetry.
- Loopback binding for server mode: publish as `-p 127.0.0.1:6333:6333` (and 6334 only if gRPC is needed). To be verified once Docker is available.
- Planned command (untested):
  `docker run --rm -d --name qdrant-spike -e QDRANT__TELEMETRY_DISABLED=true -p 127.0.0.1:6333:6333 qdrant/qdrant:v1.20.2`, then `Invoke-RestMethod http://127.0.0.1:6333/healthz`, then `docker stop qdrant-spike`.

## OI-52: Docker for the task 56.6 smoke test

Docker is **not available now** (engine not running, eligibility pending). Task 56.6 must not depend on Docker: run its Qdrant smoke test in local mode. A server-mode smoke test is optional and runs only if the user confirms eligibility and the Docker engine is running. If server mode is chosen, the loopback and `host.docker.internal` checks above must be done first.

## Cleanup

No containers were created. The temp dir was deleted. The throwaway venv `backend\.venv-spike-qdrant` remains and can be deleted. It is not meant to be committed.
## Decision
Recommendation: embedded local mode (`QDRANT_LOCAL_PATH`) as the default. The user decides between local and server mode at checkpoint 10, after the D-26b eligibility answer. Task 56.6 must not depend on Docker. See D-26 and OI-52.
