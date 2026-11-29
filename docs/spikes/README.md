# Phase 1 spikes: index

Date column is the file's last-modified date. Status "Done" means measured or verified and the decision is recorded in the file.

## Spikes

| File | Task | Requirement / open item | Status | Decision recorded | Date |
|---|---|---|---|---|---|
| [environment.md](environment.md) | 1.1 | OI-47 | Done | Workspace path has a space, so quote every path. Git initialized in task 1.1. First commit after task 3.3. `.gitattributes` sets LF, and CRLF for `*.ps1`. | 2026-11-27 |
| [paddleocr.md](paddleocr.md) | 1.2 | OI-46, Req 21.1 | Done | PaddleOCR 3.x works on Windows with two required settings. Use `OCR_ISOLATE_PROCESS` (process isolation), default on. | 2026-11-27 |
| [pypdfium2-license.md](pypdfium2-license.md) | 1.3 | OI-48, D-PDFIUM-LICENSE, Req 17.6 | Done | Compatible, no AGPL. pypdfium2 is `Apache-2.0 OR BSD-3-Clause`, PDFium is BSD-3-Clause, build packaging is MIT. Keep license notices. | 2026-11-27 |
| [model-tag.md](model-tag.md) | 1.4 | Ollama model tag, license, RAM | Done (some items marked "to confirm") | `OLLAMA_MODEL=qwen3:4b-instruct` (Qwen3-4B-Instruct-2507, Q4_K_M, 2.5 GB), Apache-2.0. Runs on CPU only. | 2026-11-27 |
| [qdrant-mode.md](qdrant-mode.md) | 1.5 | D-26, D-26b, OI-52 | Done, D-26b pending | Embedded local mode (`QDRANT_LOCAL_PATH`) is the default, verified working. Docker Desktop eligibility is pending. | 2026-11-27 |
| [embedding.md](embedding.md) | 1.6 | OI-45, OI-20 | Done | SQLite FTS5 works, so no `rank-bm25`. Model all-MiniLM-L6-v2. `CHUNK_MAX_CHARS` lowered from 1000 to 500. | 2026-11-27 |
| [combined-env.md](combined-env.md) | 1.7 | Dependency set, RAM thresholds | Done | Python 3.11.9 and a pinned dependency set. Depend only on `opencv-contrib-python` 4.10.0.84. Import torch before paddle. `MIN_TOTAL_RAM_GB` 8, 16 recommended. | 2026-11-27 |
| [pypdfium2-encrypted-pdf.md](pypdfium2-encrypted-pdf.md) | 1.8 | OI-50, Req 1.10 | Done | `PdfiumError` with `err_code == 4` means encrypted. Any other error means corrupt. Match on `err_code`, never on message text. Open with no password. | 2026-11-27 |
| [paddleocr-connectivity.md](paddleocr-connectivity.md) | 1.9 | OI-49, Property 34 | Done | Set env var `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` before importing paddleocr or paddlex. No constructor parameter exists. | 2026-11-27 |
| [display-copy.md](display-copy.md) | 1.10 | OI-51, Req 3.3, 3.7 to 3.11 | Done | Keep a separate display copy. Write `<page>_ocr.png` (binarized) and `<page>_display.png` (contrast and deskew, colors kept). Requirements unchanged. | 2026-11-27 |
| docker-smoke.md | 56.6 | OI-52 | Pending until task 56.6 (deferred by user decision) | Not written yet. Docker is deferred. | n/a |

## Final status (task 9.4)
- All nine Phase 1 spikes (1.2 to 1.10) and the environment note are Done. Each file has Result and Decision headings, checked by `backend/tests/unit/test_docs.py`.
- Open items: D-26b (Docker Desktop eligibility, needed only when Docker is used) and `docker-smoke.md`, which task 56.6 writes in Phase 8.
- `docs/traceability.md` has 106 rows owned by Phase 1: 49 verified, 57 deferred to the phase that implements them (status `deferred: phase N`).

## Decisions needing user approval at checkpoint 10

| # | Decision | Value | Source | State |
|---|---|---|---|---|
| 1 | Python version | 3.11.9 | combined-env.md | Approve |
| 2 | Model tag and license | `qwen3:4b-instruct`, Apache-2.0 | model-tag.md | Approve |
| 3 | Qdrant mode | Embedded local | qdrant-mode.md | Decided by user |
| 4 | Docker | Deferred to task 56.6 | qdrant-mode.md | Decided by user |
| 5 | Docker Desktop eligibility (D-26b) | Not assumed | qdrant-mode.md | Pending, needed only when Docker is used |
| 6 | Embedding model and chunk size | all-MiniLM-L6-v2, `CHUNK_MAX_CHARS` 500 | embedding.md | Decided by user |
| 7 | RAM thresholds | `MIN_TOTAL_RAM_GB` 8, 16 recommended | model-tag.md, combined-env.md | Decided by user |
| 8 | pypdfium2 license | `Apache-2.0 OR BSD-3-Clause`; project is MIT | pypdfium2-license.md | Approve |
| 9 | PaddleOCR connectivity setting | `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` | paddleocr-connectivity.md | Approve |
| 10 | Encrypted-PDF rule | `err_code == 4` is encrypted, otherwise corrupt | pypdfium2-encrypted-pdf.md | Approve |
| 11 | Display-copy decision | Keep separate OCR and display copies | display-copy.md | Approve |
| 12 | Import order | Import torch before paddle (Windows DLL clash) | combined-env.md | Approve |
| 13 | OpenCV package conflict | Only `opencv-contrib-python` 4.10.0.84, no `opencv-python-headless` | combined-env.md | Approve |
| 14 | Frontend HTTP client | Axios (MIT), used only inside `frontend/src/services/api.ts` (D-AXIOS) | decisions.md | Decided by user |

"Decided by user" rows (3, 4, 6, 7, 14) are recorded decisions: Qdrant embedded local, Docker deferred, `CHUNK_MAX_CHARS` 500, `MIN_TOTAL_RAM_GB` 8 (16 recommended), Axios. Rows marked "Approve" and row 5 need the user's answer at checkpoint 10.

## Throwaway scripts kept here

- `combined_env_spike.py` (task 1.7)
- `paddleocr_spike.py` (task 1.2)
- `paddleocr_connectivity_spike.py` (task 1.9)
- `run_connectivity_spike.ps1` (task 1.9)

These are evidence only and are not part of the application.

## Throwaway virtual environments

`backend/.venv-spike*` are git-ignored. They can be deleted after Phase 1.
