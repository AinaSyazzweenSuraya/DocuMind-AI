# Phase 1 spikes: index

Date column is the file's last-modified date. Status "Done" means measured or verified and the decision is recorded in the file.

## Spikes

| File | Task | Requirement / open item | Status | Decision recorded | Date |
|---|---|---|---|---|---|
| [environment.md](environment.md) | 1.1 | OI-47 | Done | Workspace path has a space, so quote every path. Git initialized in task 1.1. First commit after task 3.3. `.gitattributes` sets LF, and CRLF for `*.ps1`. | 2026-11-27 |
| [paddleocr.md](paddleocr.md) | 1.2 | OI-46, Req 21.1 | Done | PaddleOCR 3.x works on Windows with two required settings. Use `OCR_ISOLATE_PROCESS` (process isolation), default on. | 2026-11-27 |
| [pypdfium2-license.md](pypdfium2-license.md) | 1.3 | OI-48, D-PDFIUM-LICENSE, Req 17.6 | Done | Compatible, no AGPL. pypdfium2 is `Apache-2.0 OR BSD-3-Clause`, PDFium is BSD-3-Clause, build packaging is MIT. Keep license notices. | 2026-11-27 |
| [model-tag.md](model-tag.md) | 1.4 | Ollama model tag, license, RAM | Done (some items marked "to confirm") | `OLLAMA_MODEL=qwen3:4b-instruct` (Qwen3-4B-Instruct-2507, Q4_K_M, 2.5 GB), Apache-2.0. Runs on CPU only. | 2026-11-27 |
| [qdrant-mode.md](qdrant-mode.md) | 1.5 | D-26, D-26b, OI-52 | Done, D-26b closed | Embedded local mode (`QDRANT_LOCAL_PATH`) is the default, verified working. Docker Desktop eligibility was confirmed on 2026-11-30 (personal/portfolio, free use). | 2026-11-27 |
| [embedding.md](embedding.md) | 1.6 | OI-45, OI-20 | Done | SQLite FTS5 works, so no `rank-bm25`. Model all-MiniLM-L6-v2. `CHUNK_MAX_CHARS` lowered from 1000 to 500. | 2026-11-27 |
| [combined-env.md](combined-env.md) | 1.7 | Dependency set, RAM thresholds | Done | Python 3.11.9 and a pinned dependency set. Depend only on `opencv-contrib-python` 4.10.0.84. Import torch before paddle. `MIN_TOTAL_RAM_GB` 8, 16 recommended. | 2026-11-27 |
| [pypdfium2-encrypted-pdf.md](pypdfium2-encrypted-pdf.md) | 1.8 | OI-50, Req 1.10 | Done | `PdfiumError` with `err_code == 4` means encrypted. Any other error means corrupt. Match on `err_code`, never on message text. Open with no password. | 2026-11-27 |
| [paddleocr-connectivity.md](paddleocr-connectivity.md) | 1.9 | OI-49, Property 34 | Done | Set env var `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` before importing paddleocr or paddlex. No constructor parameter exists. | 2026-11-27 |
| [display-copy.md](display-copy.md) | 1.10 | OI-51, Req 3.3, 3.7 to 3.11 | Done | Keep a separate display copy. Write `<page>_ocr.png` (binarized) and `<page>_display.png` (contrast and deskew, colors kept). Requirements unchanged. | 2026-11-27 |
| [docker-smoke.md](docker-smoke.md) | 56.6 | OI-52 | Done | Task 56.6 run 2026-12-01 with DOCUMIND_QDRANT_PORT=6335 (6333 and 6334 held by another project): smoke.ps1 steps 1 to 6 PASS, live wrapper 1 passed. Model download and second-LAN-device check not performed. See docker-smoke.md. | 2026-12-01 |

## Final status (task 9.4)
- All nine Phase 1 spikes (1.2 to 1.10) and the environment note are Done. Each file has Result and Decision headings, checked by `backend/tests/unit/test_docs.py`.
- Open items: the second-LAN-device check from `docker-smoke.md` (task 56.6 ran 2026-12-01 and passed with DOCUMIND_QDRANT_PORT=6335).
- `docs/traceability.md` has 106 rows owned by Phase 1: 49 verified, 57 deferred to the phase that implements them (status `deferred: phase N`).

## Decisions needing user approval at checkpoint 10

| # | Decision | Value | Source | State |
|---|---|---|---|---|
| 1 | Python version | 3.11.9 | combined-env.md | Approve |
| 2 | Model tag and license | `qwen3:4b-instruct`, Apache-2.0 | model-tag.md | Approve |
| 3 | Qdrant mode | Embedded local | qdrant-mode.md | Decided by user |
| 4 | Docker | Deferred to task 56.6 | qdrant-mode.md | Decided by user |
| 5 | Docker Desktop eligibility (D-26b) | Confirmed by the user 2026-11-30 (personal/portfolio, free use) | qdrant-mode.md | Closed |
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

## Phase 2 outcomes (task 19.3)
Phase 1 spike decisions were applied as follows. No Phase 1 decision changed.
| Spike | Applied in Phase 2 |
|---|---|
| pypdfium2 license (OI-48, D-PDFIUM-LICENSE) | pypdfium2 5.15.2 is pinned in `backend/requirements.txt` and recorded in `docs/licenses.md` (`Apache-2.0 OR BSD-3-Clause`). `test_cost_license_policy.py` and `test_dependency_register.py` check it. |
| Encrypted-PDF rule (OI-50, D-PDF-ERR) | `classify_pdfium_error` matches `err_code == 4` as encrypted and anything else as corrupt, never message text. PDFs are opened with no password. Tests: `tests/unit/test_pdf_inspection.py`, `tests/unit/test_upload_validation.py::test_encrypted_and_corrupt_pdfs`. |
| PaddleOCR connectivity setting (OI-49, D-PADDLE-OFFLINE) | `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` is set before paddleocr is imported (`test_env_example_and_offline.py::test_paddle_flag_equals_spike_record`). |
| Display copy (OI-51, D-DISPLAY) | The preprocessor writes `<page>_ocr.png` (binarized) and `<page>_display.png` (contrast and deskew only). Tests: `test_preprocessing_steps.py`, `test_page_processing.py`, `test_page_images_property.py`. |
| PaddleOCR live run | The live test `tests/live/test_paddle_ocr_live.py` passed in `backend\.venv` with paddlepaddle 3.3.1 and paddleocr 3.7.0. It is marked `live` and deselected by default. |
| `OCR_ISOLATE_PROCESS` | The default is now `true` per D-PADDLE (D-PHASE2-DEPS), so OCR runs in an isolated process and the 30 s per-page limit is enforced by terminating it. |
| pypdfium2 and faulthandler | pypdfium2 prints an access-violation trace at import under pytest's faulthandler. It is harmless. `backend/pytest.ini` has `-p no:faulthandler` in `addopts` (D-FAULTHANDLER), alongside `-m "not live"`. |
## Traceability after Phase 2
- All rows owned by Phase 2 and all Phase 1 rows marked `deferred: phase 2` have real test ids. `check_traceability.py --phase 2` exits 0.
- Rows whose behaviour arrives later are deferred to the phase that implements it: 5.4, 5.5, 5.7, 6.3, 6.7 and 14.4 to phase 3; 7.6 and 14.3 to phase 4; 9.8, 14.13 and 23.14 to phase 5; 14.1 to phase 7; 21.6 to phase 8 (manual measurement, task 59.1). Where Phase 2 already tests part of the behaviour (for example `decide_escalation`), those ids are listed on the deferred row.
## Open decisions for the user (checkpoint 20)
| # | Decision | Value | State |
|---|---|---|---|
| 1 | `OCR_ISOLATE_PROCESS` default | `true` (D-PADDLE) | Approved earlier, confirm |
| 2 | `-p no:faulthandler` in `pytest.ini` | D-FAULTHANDLER | Approve |
| 3 | Phase 2 rows deferred to later phases | See the list above | Approve |
| 4 | D-26b Docker Desktop eligibility and `docker-smoke.md` | D-26b closed 2026-11-30. docker-smoke.md was written by task 56.6 (2026-12-01, all six smoke steps PASS on port 6335) | Closed |

## Phase 3 outcomes (task 28.2)
The Ollama integration uses the model from `model-tag.md`: `OLLAMA_MODEL=qwen3:4b-instruct` (Qwen3-4B-Instruct-2507, Q4_K_M, about 2.5 GB, Apache-2.0, CPU only). No Phase 1 decision changed.
| Item | Outcome |
|---|---|
| Live Ollama run (`qwen3:4b-instruct`) | The synthetic invoice was classified as `invoice` with confidence 1.0. Extraction succeeded after fixing a mismatch between the field names in the prompt and the strict schema. The prompt field lists are now rendered from the strict schemas (`test_prompt_registry.py::test_extract_fields_match_strict_schema`). |
| `OLLAMA_NUM_CTX` | The default is now 8192 per D-MODEL. |
| Observation: possible hallucination | The model returned currency `"USD"`, which is not in the document text. Strict validation does not catch this, because `"USD"` is a valid value. Phase 4 validation and review handle it. |
## Traceability after Phase 3
- All rows owned by Phase 3 and all rows marked `deferred: phase 3` (5.3, 5.4, 5.5, 5.7, 5.9, 6.3, 6.5, 6.6, 6.7, 6.10, 6.13, 14.4) have real test ids. `check_traceability.py --phase 3` exits 0.
- Rows owned by Phase 3 whose behaviour arrives later are deferred: 8.10 to phase 4 (review), 11.1 and 11.5 to phase 6 (chat), 14.7 to phase 7 (workflow agent).

## Phase 4 outcomes (task 34.2)
No new spike in Phase 4. No Phase 1 decision changed.
| Item | Outcome |
|---|---|
| OI-53 (still open) | An older review's `corrected_json` takes precedence over a newer re-extraction when `POST /api/documents/{id}/validate` selects its input (Req 7.10). Tested by `test_validation_service.py::test_extraction_newer_than_review_loses_to_review_oi53`. |
| Currency hallucination from Phase 3 | The deterministic rules do not catch an invented value such as currency `"USD"` unless the field is required. Reviewers can correct it in the Review_Center. |
## Traceability after Phase 4
- All rows owned by Phase 4 and all rows marked `deferred: phase 4` (7.5, 7.6, 8.3, 8.10, 8.11, 8.12, 14.3) have real test ids and status `verified`: 7.1 to 7.11, 8.1 to 8.15, 14.3 and 20.8 in total. `check_traceability.py --phase 4` exits 0.
- Backend ids come from `pytest --collect-only -q`. Frontend ids come from `ReviewCenter.test.tsx`, `components/review/*.test.tsx` and `DocumentDetails.test.tsx` under `frontend/src`.
- Rows whose behaviour arrives later keep `deferred: phase N`: 9.3, 9.4, 9.8, 9.10, 10.1, 10.9, 14.13 and 23.14 to phase 5; 11.1 and 11.5 to phase 6; 14.1, 14.7, 18.1 and 18.3 to phase 7; 15.1, 15.8, 16.4 to 16.6, 18.6, 20.1, 20.5 and 21.6 to phase 8.

## Phase 5 outcomes (task 42.2)
No Phase 1 decision changed. The embedding and Qdrant spikes were reused as decided.
| Item | Outcome |
|---|---|
| Embedding model (OI-45, OI-19) | `all-MiniLM-L6-v2` with `CHUNK_MAX_CHARS` 500, as decided in `embedding.md`. Chunks stay within the model input length. `test_embedder.py::test_truncation_warning` covers the truncation case. |
| Qdrant mode (D-26) | Embedded local mode works (`QDRANT_LOCAL_PATH`). Tests: `test_qdrant_vector_store.py` and `test_vector_store_contract.py[qdrant_local]`. |
| Keyword search (OI-20) | SQLite FTS5 is used. `rank-bm25` is not a dependency. |
| Installed packages | torch 2.15.0+cpu and sentence-transformers 6.3.0 were installed into `backend/.venv`. |
| `VECTOR_TIMEOUT_S` | The Qdrant client does not enforce it in local mode. `HybridRetriever` waits at most that long, then answers 503 (`SEARCH_UNAVAILABLE`). The worker thread is not cancelled. Tested by `test_search_endpoint.py::test_vector_store_slower_than_timeout_is_503_without_partial_results`. |
| `VECTOR_WARMUP` | The default is `false` in code and `true` in `.env.example` (`test_vector_warmup.py::test_disabled_by_default`). |
## Traceability after Phase 5
- All rows owned by Phase 5 and all rows marked `deferred: phase 5` have real test ids and status `verified`: 9.1 to 9.11, 10.1 to 10.12, 14.13, 23.12 and 23.14. `check_traceability.py --phase 5` exits 0.
- Backend ids come from `pytest --collect-only -q`. Frontend ids come from `SearchPanel.test.tsx` and `api.test.ts`.
- Rows whose behaviour arrives later keep `deferred: phase N`: 11.1 and 11.5 to phase 6; 14.1, 14.7, 18.1 and 18.3 to phase 7; 15.1, 15.8, 16.4 to 16.6, 18.6, 20.1, 20.5 and 21.6 to phase 8.

## Phase 6 outcomes (task 48.2)
No new spike in Phase 6. No Phase 1 decision changed. Chat uses the model from `model-tag.md` (`OLLAMA_MODEL=qwen3:4b-instruct`) on the same local Ollama client as extraction.

| Item | Outcome |
|---|---|
| `OLLAMA_NUM_PARALLEL` | Still not measured. `model-tag.md` records only an assumption: on a CPU-only machine parallel requests share cores, so chat during extraction slows both. The default stays 1. A chat request issued during an extraction can wait inside Ollama, and `CHAT_TIMEOUT_S` turns that wait into the Req 11.5 error (see `architecture.md`). Measuring it remains an open item for a later spike. |

## Traceability after Phase 6
- All rows owned by Phase 6 and the two rows marked `deferred: phase 6` (11.1 to 11.8) have real test ids and status `verified`. `check_traceability.py --phase 6` exits 0.
- Backend ids: `test_chat_endpoint.py`, `test_chat_flow_integration.py`, `test_rag_service.py`, `test_chat_repo.py`, `test_ollama_rag.py`, `test_chat_validation_property.py` (Property 24), `test_rag_citations_property.py` (Property 23). Frontend ids: `api.test.ts`, `Chat.test.tsx`, `CitationList.test.tsx`.
- Rows whose behaviour arrives later keep `deferred: phase N`: 14.1, 14.7, 18.1 and 18.3 to phase 7; 15.1, 15.8, 16.4 to 16.6, 18.6, 20.1, 20.5 and 21.6 to phase 8.
## Phase 7 outcomes (task 53.2)
No new spike in Phase 7. No Phase 1 decision changed. Phase 7 added the workflow agent (`SimpleAgent`, `services/agent_runner.py`). LangGraph is not adopted (D-AGENT-LANGGRAPH, Req 14.6, 19.5), so the dependency set is unchanged.
| Item | Outcome |
|---|---|
| OI-46 OCR timeout (D-OCR-WORKER) | The decision from `paddleocr.md` held in Phases 3 to 7. OCR runs in one persistent spawned worker (`OCR_ISOLATE_PROCESS=true`). The model loads once inside the worker, bounded by `STARTUP_TIMEOUT_S = 180`, outside the 30 s `OCR_PAGE_TIMEOUT_S`. A page timeout or crash kills the worker and the next request respawns it. Phase 8 (D-CPU-TIMEOUTS): `OCR_PAGE_TIMEOUT_S` default raised to 60 s and `JOB_BUDGET_S` to 1800 s. Re-run 2026-12-01 (`performance.md`, "Re-run with raised CPU defaults"): a denser synthetic 20-page PDF still ended `FAILED` at `ocr`. All 20 pages timed out at 60 s, each followed by a worker kill and respawn, after 1300.2 s in total; the budget was not reached. |
| Startup vs the stuck-job watchdog | `STARTUP_TIMEOUT_S` (180 s) is longer than `STUCK_JOB_S` (120 s), so `run_ocr` sends stage heartbeats during startup. Tested by `test_ocr_worker.py::test_slow_startup_calls_heartbeat_repeatedly`, `test_ocr_worker.py::test_startup_wait_is_capped_by_remaining_budget`, `test_ocr_stage_prepare.py::test_slow_startup_with_heartbeats_is_not_failed_by_watchdog` and `test_ocr_stage_prepare.py::test_prepare_time_is_not_counted_against_page_timeout`. |
| Page timeout and crash handling | `test_ocr_worker.py::test_page_timeout_kills_worker_and_next_call_respawns`, `test_worker_crash_is_a_worker_error_then_recovers`, `test_startup_timeout_does_not_hang`, `test_ocr_stage.py::test_slow_page_hits_timeout_runner`, and `test_recovery_scenarios_phase2.py::test_4a_every_ocr_page_fails_fails_at_ocr_original_kept_retry_resumes_there`. |
| Real OCR runs | The live test `tests/live/test_paddle_ocr_live.py` (including `test_persistent_worker_is_reused_across_pages_and_documents`) passed at the Phase 2 and Phase 3 checkpoints (see `decisions.md`, Phase 3 approval) and in the later phase verifications that ran live tests. It is marked `live` and deselected by default. No OCR timeout or watchdog failure was recorded in those runs. |
| Phase 7 | The agent calls the same `StageExecutor` and OCR stage as the pipeline. It adds no OCR timeout logic (`test_agent_no_duplicate_logic.py`), so the OI-46 behaviour is unchanged. |
| Not measured | The 20-page timing on a real scanned page with more text lines (open item in `paddleocr.md`) has not been re-run. |
| OI-46 status after Phase 8 verification (2026-12-01) | Closed for typical-density documents: 20 pages ran under the default 60 s page limit and 1800 s budget (754.4 s OCR, 1173 s total). Dense pages (47 lines, about 105 s each) still time out at 60 s, a documented hardware limit; raise `OCR_PAGE_TIMEOUT_S` for such documents. |
## Traceability after Phase 7
- All rows owned by Phase 7 and all rows marked `deferred: phase 7` (14.1, 14.6, 14.7, 18.1, 18.3) have real test ids and status `verified`. `check_traceability.py --phase 7` exits 0.
- Backend ids: `test_simple_agent.py`, `test_agent_stage_order.py`, `test_agent_no_duplicate_logic.py`, `test_agent_runner.py`, `test_workflow_stage_selection_property.py` (Property 27), `test_stage_swap_property.py` (Property 37), `test_no_outbound_content_property.py` (Property 34), `test_no_remote_fallback_property.py` (Property 35), `test_schema_validation_property.py` (Property 31) and `test_recovery_transition_table.py`. Frontend ids: `EscalatedBadge.test.tsx` and `ReviewCenter.test.tsx`.
- Req 14.6 and 19.5 are met by decision: LangGraph is not adopted, and the tests check that the agent imports no orchestration framework and that dependencies stay justified.
- Rows whose behaviour arrives later keep `deferred: phase 8`: 15.1, 15.8, 16.4 to 16.6, 18.6, 20.1, 20.5 and 21.6.
## Final status (task 60.1)
Final status of every spike at the end of Phase 8. This section supersedes the earlier "Pending" and "Open items" wording above.
| File | Final status | Note |
|---|---|---|
| [environment.md](environment.md) | Done | Decision applied: quote every path. |
| [paddleocr.md](paddleocr.md) | Done | Applied as `OCR_ISOLATE_PROCESS` (default on). Phase 8 raised `OCR_PAGE_TIMEOUT_S` to 60 s and `JOB_BUDGET_S` to 1800 s (D-CPU-TIMEOUTS). A typical-density synthetic 20-page PDF (about 31 text lines per page) passed OCR on 2026-12-01: 20 of 20 pages in 754.4 s (35 to 46 s per page, none near the 60 s limit), 1173 s in total against the 1800 s budget. A dense 47-line page (about 105 s) still exceeds the 60 s limit on this CPU-only machine. See `performance.md`, "Phase 8 end-to-end verification". |
| [pypdfium2-license.md](pypdfium2-license.md) | Done | Applied, recorded in `licenses.md`. |
| [model-tag.md](model-tag.md) | Done | `qwen3:4b-instruct` in use. Items marked "to confirm" in that file were not re-measured. |
| [qdrant-mode.md](qdrant-mode.md) | Done | Embedded local mode is the default. Server mode in Compose was run on 2026-12-01 (see `docker-smoke.md`). D-26b (Docker Desktop eligibility) was closed on 2026-11-30: eligible for free use (personal/portfolio), confirmed by the user. |
| [embedding.md](embedding.md) | Done | Applied in Phase 5. |
| [combined-env.md](combined-env.md) | Done | Applied. |
| [pypdfium2-encrypted-pdf.md](pypdfium2-encrypted-pdf.md) | Done | Applied (`err_code == 4`). |
| [paddleocr-connectivity.md](paddleocr-connectivity.md) | Done | Applied (`PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`). |
| [display-copy.md](display-copy.md) | Done | Applied. |
| [docker-smoke.md](docker-smoke.md) | Done with limits | Smoke steps 1 to 6 PASS on 2026-12-01 with `DOCUMIND_QDRANT_PORT=6335` (another project holds 6333 and 6334); live wrapper passed. Not verified: the model download in the container (`download_models.py --allow-online`), a check from a second LAN device (the non-loopback address used was 192.168.127.1, possibly a virtual adapter), and the optional `ollama` profile. The native-path manual steps 1 to 3 and 5 were not performed. |
| [performance.md](performance.md) | Done, limits recorded | Measurement record, not a spike with a decision. Manual measurement for Req 21.6 is in it. |
## Traceability after Phase 8 (task 60.1)
- Every criterion in `requirements.md` maps to at least one existing test id and has status `verified`. No `planned`, `TBD` or `deferred: phase N` row remains. `check_traceability.py --phase 8` exits 0.
- `backend/tests/unit/test_traceability_completeness.py` checks this on every run: backend ids come from `pytest --collect-only -q` (cached per session), frontend ids from the `*.test.ts(x)` files, and a live-only mapping is allowed only for 15.12 and 15.13 (they also have non-live ids).
- `check_traceability.py` now collects with `-m "live or not live"`, so ids of `live` tests (deselected by default) can be listed.
- Rows 20.3 and 20.5 are process criteria. Their tests check what the repository can show: pytest names failing tests and exits non-zero, and `tasks.md` records the done rule and the one-commit-per-feature convention. They do not inspect git history.
