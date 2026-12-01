# Performance record

Manual measurements from `backend/scripts/measure_latency.py` (nearest-rank p95).

## Run 2026-12-01 09:36

### Machine

- OS: Windows 10 (10.0.26300)
- Machine: AMD64
- Processor: Intel64 Family 6 Model 186 Stepping 3, GenuineIntel
- Logical CPU cores: 12
- Python: 3.11.9
- Physical CPU cores: 10
- Total RAM: 31.7 GB

- Base URL: http://127.0.0.1:8000
- Load document: invoice3.pdf

### 95th-percentile latency under OCR and LLM load (Req 21.2)

| Endpoint | Samples | min ms | p50 ms | p95 ms | max ms | Limit | Result |
|---|---|---|---|---|---|---|---|
| GET /api/health | 50 | 190.6 | 372.7 | 476.0 | 627.7 | 1 s | PASS |
| GET /api/documents | 50 | 4.9 | 13.5 | 24.3 | 31.1 | 3 s | PASS |

Idle `GET /api/health` after processing: 20 samples, p95 450.9 ms.

### Single-shot timings (Req 21.3 to 21.6)

| Operation | Time ms | Limit | Result |
|---|---|---|---|
| Upload response | 276.5 | 5 s | PASS |
| Search (hybrid) | 58.1 | 3 s | PASS |
| Delete document | 151.4 | 30 s | PASS |

### Notes

- Final document status: FAILED.
- Search: HTTP 200, 6 results.
- Delete: HTTP 204.

### Method

- Backend: `uvicorn app.main:app` on 127.0.0.1:8000 with a fresh database, `DATA_DIR` and embedded Qdrant folder under `%TEMP%`, `alembic upgrade head` first, default timeouts and `JOB_BUDGET_S=600`. Real PaddleOCR (CPU), Ollama `qwen3:4b-instruct` (100% CPU, context 8192) and the `all-MiniLM-L6-v2` embedder. No API token was used.
- Load: one synthetic 3-page invoice PDF (generated image pages, no real data), uploaded once. 50 `GET /api/health` and 50 `GET /api/documents` samples were taken sequentially (0.5 s apart) while the job ran, then 20 idle health samples, one hybrid search and one delete.
- Percentile: nearest-rank, rank = ceil(0.95 x n).
- Search limit: Req 21 allows 2 s for keyword or semantic search and 3 s for hybrid; the hybrid limit (3 s) is applied because the measured mode was hybrid.

### Comparison with Req 21 thresholds

| Requirement | Measured | Limit | Result |
|---|---|---|---|
| 21.2 health p95 under load | 476.0 ms | 1 s | PASS |
| 21.2 documents list p95 under load | 24.3 ms | 3 s | PASS |
| Upload response | 276.5 ms | 5 s | PASS |
| Hybrid search | 58.1 ms | 3 s | PASS |
| Delete | 151.4 ms | 30 s | PASS |

### Observations

- The 3-page job reached extraction, where all three attempts failed (`LlmUnavailableError` after about 120 s twice, then `StageTimeout`), so the document ended `FAILED` at extraction. A trivial Ollama call on the same model took 4.9 s, so the model was reachable; the structured extraction prompt exceeded the 120 s `EXTRACT_TIMEOUT_S` on this CPU-only machine. OCR, LLM classification and extraction attempts kept the CPU busy for the whole sampling window, so the load was real, but a successful extraction was not obtained. Search still returned 6 results (indexed OCR text).
- Idle health p95 (450.9 ms) is close to the under-load p95, so the health latency comes from its dependency probes, not from the job load.

## OI-46: 20-page OCR

Synthetic 20-page PDF (dense text pages, 1240x1754 px at 150 dpi, about 3.5 MB), same server session.

| Stage | Result |
|---|---|
| Upload response | 211 ms (HTTP 201) |
| Preprocessing | 20 of 20 pages in 52.0 s (about 2.6 s per page) |
| OCR | 19 of 20 pages in 548.0 s, then failed: "Job budget of 600 s exceeded" |
| OCR per page | about 27 to 30 s per page (548 s / 19 = 28.8 s) |
| Total until terminal state | 601.4 s, document `FAILED` at `ocr` |
| Per-page timeouts | none (OCR_PAGE_TIMEOUT_S=30 was not hit; page time is close to it) |

Result: FAIL for a 20-page document on this machine with default settings. Per-page OCR stayed under the 30 s page timeout, but about 29 s per page makes 20 pages need roughly 580 s of OCR plus 52 s of preprocessing, which exceeds `JOB_BUDGET_S=600`. The run was stopped by the budget, not by the 25-minute cap. Classification and extraction were therefore not reached for this document.

## Limitations

- Single run on one machine (Intel Core i5-1335U, 10 cores, 31.7 GB RAM, no discrete GPU, Windows); no repetition or warm-up exclusion.
- The load was one document at a time (`MAX_CONCURRENT_JOBS=1`). The sampling loop is sequential, not concurrent clients.
- Synthetic pages are denser than a typical invoice, which likely makes OCR slower than real documents.
- The 3-page run ended in an extraction failure, so full-pipeline timing for a successful job was not measured.
- 20-page OCR was measured before the job budget stopped it; the remaining page time is an extrapolation.
- No bearer token was set or recorded.

## Re-run with raised CPU defaults (2026-12-01)

Defaults after D-CPU-TIMEOUTS (`docs/decisions.md`): `EXTRACT_TIMEOUT_S=300`, `JOB_BUDGET_S=1800`, `OCR_PAGE_TIMEOUT_S=60`, `STUCK_JOB_S=720`. None of these variables was set, so the code defaults applied. `MAX_CONCURRENT_JOBS` was at its default (1).

### Method

- Same machine as above (Intel Core i5-1335U, 31.7 GB RAM, no GPU, Windows). Trend Micro real-time scanning (`NTRTScan`) was active.
- Backend: `uvicorn app.main:app` on 127.0.0.1:8000, configured through environment variables only (no `.env`). The database, `DATA_DIR` and `QDRANT_LOCAL_PATH` were in a fresh folder under `%TEMP%`, and `alembic upgrade head` ran first. Real PaddleOCR (CPU, `OCR_ISOLATE_PROCESS=true`), Ollama `qwen3:4b-instruct` (100% CPU, context 8192) and `sentence-transformers/all-MiniLM-L6-v2` were used.
- Documents (synthetic, generated with Pillow, no real data), run one after the other:
  - (a) a 3-page invoice (1240x1754 px at 150 dpi, 372 KB, header, 15 line items per page, totals on page 3);
  - (b) a 20-page dense text PDF (1240x1754 px at 150 dpi, about 47 lines of 12 words per page, 7.8 MB).
- Times come from the job `created_at` and `finished_at` and from each stage's `started_at` and `finished_at` in `stage_progress` (UTC). For a retried stage, `started_at` is the start of the last attempt.

### (a) 3-page invoice

| Stage | Result | Time |
|---|---|---|
| Upload response | HTTP 201 | 125 ms |
| Claim to preprocessing start | first job of the session | 40.4 s |
| Preprocessing | 3 of 3 pages | 4.7 s |
| OCR | 3 of 3 pages succeeded (27.3 s, 24.3 s, 26.6 s per page) | 111.9 s |
| Indexing | succeeded | 0.4 s |
| Classification | succeeded, `invoice`, 1 attempt | 64.3 s |
| Extraction | failed: 4 attempts, each `LlmUnavailableError: The language model timed out.` after 300.0 s (02:15:27 to 02:35:34) | about 1207 s |
| Total (job created to finished) | `FAILED` at `extraction` | 1428.7 s |

Result: FAIL. The structured extraction call to `qwen3:4b-instruct` did not return within 300 s on any attempt. The OCR text was about 900 characters per page. The watchdog did not fire during the 300 s calls (`STUCK_JOB_S=720`), and the job budget (1800 s) was not reached.

### (b) 20-page OCR (OI-46)

| Stage | Result | Time |
|---|---|---|
| Upload response | HTTP 201 | 187 ms |
| Preprocessing | 20 of 20 pages (about 3.1 s per page) | 61.7 s |
| OCR | 0 of 20 pages: every page timed out (19 recorded as "OCR timed out after 62 s", 1 as "after 60.0 s"); stage error "OCR failed for every page" | 1238.5 s (about 61.9 s per page) |
| Indexing, classification, extraction | not reached | none |
| Total (job created to finished) | `FAILED` at `ocr` | 1300.2 s |

Result: FAIL. The job budget no longer stopped the run (1300 s of 1800 s were used), but every dense page exceeded the 60 s page timeout. After each timeout the OCR worker was killed and respawned. The server log shows 14 OCR model loads in the session. These pages are denser than the pages of the first run (7.8 MB against about 3.5 MB, at the same pixel size), so the per-page times of the two runs are not directly comparable. On the same server, the invoice pages took 24 to 27 s each.

### Comparison with the first run

| Item | First run (old defaults) | Re-run (raised defaults) |
|---|---|---|
| 3-page invoice | `FAILED` at extraction, attempts about 120 s each | `FAILED` at extraction, 4 attempts of 300 s each, total 1428.7 s |
| 20-page OCR | `FAILED` at ocr, budget of 600 s exceeded at page 19 (about 28.8 s per page) | `FAILED` at ocr, all 20 pages timed out at 60 s, total 1300.2 s |

No further tuning was done. Both documents were deleted through the API (HTTP 204 each) before the server was stopped, and the temporary folder was removed.

### Limitations of the re-run

- Single run, no repetition. Antivirus real-time scanning was active.
- The 20-page document differs from the one in the first run (denser text, larger file), so it does not isolate the effect of the raised page timeout.
- The extraction failure shows that a 300 s per-call limit is still too short for `qwen3:4b-instruct` on this CPU with this prompt. The cause inside Ollama (prompt evaluation against generation length) was not measured.

## Diagnosis (2026-12-01): extraction timeout and OCR page timeouts

Diagnosis only, no code changed. Tools and logs were kept under `%TEMP%\dm_diag` and `%TEMP%\dm_rerun_tools`.

### Extraction (hypothesis A, unbounded generation: not confirmed)

The real prompt was built with `PromptRegistry(num_ctx=8192).extract("invoice", text)` from synthetic 3-page invoice text (45 line items, 3341 characters, 1633 prompt tokens). It was sent to `/api/generate` with the body `OllamaClient._payload` produces, streaming enabled.

| Run | `num_predict` | Time to first token | Generation | Result |
|---|---|---|---|---|
| 1 (prompt not cached) | none | 167.9 s | observation stopped at 180 s | only 182 characters of valid JSON by then |
| 2 (prompt cached) | 1024 | 0.5 s | 5.4 tokens/s | stopped by the cap after 190 s, `eval_count` 1024, `done_reason` "length" |

- The output is valid, well-formed JSON with no trailing whitespace and no repetition. The model is writing a real entry for each line item.
- 1024 tokens covered only about 7 of the 45 line items, so the full object needs roughly 6000 to 7000 tokens, about 20 minutes at 5.4 tokens/s. The cause is long, legitimate output plus slow CPU decoding, not a runaway generation.
- Uncached prompt evaluation took about 168 s for 1633 tokens (about 10 tokens/s). A cached prompt took 0.24 s.
- `num_predict` at the registry budget (1024) would not help. It would stop the output mid-object, the lenient parse would fail, and the document would end as `failed` after a repair attempt. It would also give a wrong result for an invoice this long, so `ollama_client.py` was left unchanged.
- Single-page extraction worked in earlier phases because those documents had few line items, so the output was short.

Options for the owner (not applied): keep the 300 s limit and extract line items in per-page chunks, raise `EXTRACT_TIMEOUT_S` and `JOB_BUDGET_S` for this hardware, or use a faster model or GPU. A larger `num_predict` only caps the damage and does not shorten the run.

### OCR (every dense page above 60 s)

Reading `ocr_worker.py`, `paddle_ocr.py` and `ocr_stage.py` shows the worker is started in `prepare()` before the page loop. The per-page timer starts after the request is sent, and a respawn after a timeout happens in `run()` before the timer starts. The restart does not count against the next page.

Direct timing with one persistent worker (isolated process, 200 s limit, same synthetic pages as the re-run, one worker startup of 34.4 s):

| Page | Text lines | Time per page |
|---|---|---|
| Invoice page, typical density | 31 | 27.1 s, 27.0 s |
| Dense text page | 47 | 105.5 s, 105.3 s |

Cause: genuine page complexity on this CPU. The dense page takes about 105 s every time, which is above the 60 s limit, and a typical page takes about 27 s. The worker restart is not a bug and there was no sign of interference. Pages 2 to 20 of the failed run each took about 60.3 s, which is the timeout plus a small overhead.

Options for the owner (not applied): `OCR_PAGE_TIMEOUT_S` of about 150 s or more for dense pages on this hardware, or a smaller render resolution for OCR.


## Phase 8 end-to-end verification (2026-12-01)

Checkpoint 61, part 1. Live run of the native backend with real PaddleOCR, Ollama `qwen3:4b-instruct` and the local embedder. Synthetic data only. Nothing outside loopback was contacted.

### Method

- Same machine as above (Intel Core i5-1335U, no GPU, Windows). `uvicorn app.main:app` on 127.0.0.1:8000, configured through environment variables only (no `.env` values were used or changed). The database, `DATA_DIR` and `QDRANT_LOCAL_PATH` were in a fresh folder under `%TEMP%`, and `alembic upgrade head` ran first. Embedded Qdrant, so port 6333 was not used.
- Default timeouts (D-CPU-TIMEOUTS: 300 / 1800 / 60 / 720). Documents ran one at a time. Data: 1 to 2 page documents with 5 to 8 line items, generated with Pillow.
- Stage times come from `stage_progress` (`started_at` to `finished_at`). The first job of a session includes model loading.
- Offline flags were not set by hand; the app set them in the server process (read back from inside it): `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `QDRANT__TELEMETRY_DISABLED=true`, `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`.

### Results (A1 to A8)

| Step | Result | Key numbers |
|---|---|---|
| A1 2-page invoice PDF | PASS: `COMPLETED`, `invoice` (confidence 1.0), all 6 stages succeeded on attempt 1, all totals extracted exactly | preprocessing 5.4 s, OCR 75.9 s (18.5 s and 17.0 s per page), indexing 0.2 s, classification 16.8 s, extraction 105.6 s, validation under 0.1 s; job 239.5 s |
| A2 PNG receipt | PASS: `COMPLETED`, `receipt`, 6 of 6 items and total 28.81 exact | OCR 9.1 s, classification 12.4 s, extraction 72.2 s; job 94.3 s |
| A2 JPG contract | PASS: `COMPLETED`, `contract`, both parties, dates, value 48000 and 3 key terms exact | OCR 16.3 s, classification 8.1 s, extraction 41.7 s; job 67.1 s |
| A3 totals mismatch | PASS: `NEEDS_REVIEW`, `escalated=true`, `review_reason=validation_failed`; `total_consistency` failed ("expected 2693.30, found 2793.30, difference 100.00") | OCR 33.4 s, extraction 81.4 s; job 132.7 s |
| A4 review and correction | PASS: queue listed the document; a wrong type (`total_amount`) gave 422 with the field path, malformed JSON gave 422, and status stayed `NEEDS_REVIEW`; corrected total gave 200 and `APPROVED`; validation rows re-run (all pass); review record stored; audit rows `PENDING>PROCESSING (worker)`, `PROCESSING>NEEDS_REVIEW (worker)`, `NEEDS_REVIEW>APPROVED (reviewer, "review corrected")` | queue empty afterwards |
| A5 search | PASS: keyword `INV-2024-0042` returned `invoice_good.pdf` page 2 first (score 1.0); keyword `Brightway Foods` returned `contract.jpg` page 1; semantic queries ranked `contract.jpg` and `receipt.png` first for the matching topic; hybrid `freight shipping charges` returned `invoice_badtotal.pdf` page 1 first. Every result carried a document and page | 0.2 to 0.6 s per query |
| A6 RAG chat | PASS: "total of INV-2024-0042" answered 2273.83 citing `invoice_good.pdf` page 2; "parties of SA-2024-118" answered both parties citing `contract.jpg` page 1; "capital of France" returned exactly "The documents do not contain the answer." with an empty citation list | 30.1 s, 27.6 s, 23.6 s |
| A7 retry | PASS: with `OLLAMA_BASE_URL` on an unused port and `STAGE_MAX_RETRIES=1`, the document ended `FAILED` at `classification` (2 attempts, `LlmUnavailableError`) after preprocessing, OCR and indexing succeeded. After a restart with the right URL, `POST /retry` returned 202 and a job with `start_stage=classification` ran only classification (8.6 s), extraction (71.9 s) and validation. The 2 OCR rows were not re-created. Audit: `FAILED>PROCESSING (api, "retry")`, then `PROCESSING>NEEDS_REVIEW` | final status `NEEDS_REVIEW` / `validation_failed` (see note) |
| A8 deletion | PASS: 7 documents deleted (HTTP 204 each). Before: 29 `ocr_results`, 68 chunks, 68 FTS rows, 5 extractions, 23 validations, 2 reviews, 2 citations, 7 uploads, 58 processed images, 5 extracted files, 68 Qdrant points. After: all of these 0, including the Qdrant collection (counted after the server stopped) | `chat_messages` (6) and `chat_conversations` (3) remain by design; only citations cascade |

Note on A7: the final `NEEDS_REVIEW` came from the model, not the retry. It read "55.50" as 55.0 in one line item, so `total_consistency` correctly failed (expected 197.64, found 198.14). The reason is a valid `validation_failed`.

### Security checks (B)

| Check | Result |
|---|---|
| Upload over `MAX_UPLOAD_MB` (26 MB `.pdf`) | PASS: 413 `FILE_TOO_LARGE` ("maximum upload size of 25 MB"); no temp file left in `DATA_DIR/tmp` |
| 101-page PDF (hand-built blank pages, 10 KB) | PASS: 422 `PDF_TOO_MANY_PAGES` ("101 pages; the maximum is 100") |
| PNG content named `.pdf` | PASS: 400 `UNSUPPORTED_FILE_TYPE` (content does not match the extension) |
| `.txt` extension | PASS: 400 `UNSUPPORTED_FILE_TYPE` |
| Filename `..\..\evil.pdf` and `../../evil2.pdf` | PASS: stored `original_filename` is `evil.pdf`; the file is `uploads/<uuid>.pdf` under `DATA_DIR`; no `evil*` file anywhere under the temp folders, the backend folder or the repository root |
| Malformed JSON body | PASS: 422 `VALIDATION_ERROR` on `/search`, `/chat`, `/review` and `/extract`. (`/search` and `/chat` name the field by character offset, `"10"`, instead of `body`; cosmetic, not changed.) |
| Document text in logs | PASS: 0 hits for 21 content markers (vendor names, invoice and contract numbers, item names, amounts, the chat question) in 8 server log files. Only event names and job ids were logged |
| Outbound connections | PASS: snapshots of `Get-NetTCPConnection -OwningProcess <server pid>` taken every few seconds during every job showed only loopback: Ollama at `127.0.0.1:11434`, the OCR worker pipe on `127.0.0.1`, and local API clients. The one non-loopback-looking entry (`127.0.0.1:11999 SynSent`) was the deliberate wrong Ollama port in A7. The remote-listener sockets were `0.0.0.0` binds without peers |
| OFFLINE flags in the server process | PASS: read back from inside the process (see Method) |
| Secrets and tracked files | PASS: `git ls-files` lists no `.env`, `.db`, `.sqlite`, `backend/data/`, `.pem` or `.key` file; `tests/unit/test_secrets_in_repo.py` passed (5 passed) |

Observation, no change: the Strict_Schema accepts unknown extra keys in `corrected_json` (an extra `bogus_field` was stored with a 200 response) and only rejects wrong types and missing required fields. The design defines Strict as typed and required, not as forbidding extra keys, so this was left as is. That first submission still failed `total_consistency`, so the document stayed `NEEDS_REVIEW` and a second review record was stored.

### OI-46 re-run: typical-density 20-page PDF (C)

Synthetic 20-page PDF, 1240x1754 px at 150 dpi, about 31 text lines per page, 3.7 MB. Defaults: `OCR_PAGE_TIMEOUT_S=60`, `JOB_BUDGET_S=1800`.

| Stage | Result | Time |
|---|---|---|
| Upload | HTTP 201 | 0.7 s |
| Preprocessing | 20 of 20 pages | 61.0 s |
| OCR | 20 of 20 pages succeeded, no timeouts. Per page 34.4 s to 46.0 s (mean 37.7 s; the first page was the slowest at 46.0 s) | 754.4 s |
| Indexing | succeeded | 47.7 s |
| Classification | succeeded, `unclassified` (the text is a logistics statement without an invoice, receipt or contract shape) | 310.0 s |
| Extraction | not run (no extractable type) | none |
| Total | `NEEDS_REVIEW`, `review_reason=unclassified`, `escalated=true`; no failure, no restart | 1173.1 s of 1800 s |

Result: PASS for OI-46 at typical density. Every page stayed under the 60 s limit (worst page 46.0 s) and the whole job finished within 65% of the budget. Pages here took about 38 s against about 27 s for the earlier invoice pages (more lines, a taller page). The classification call alone took 310 s because the 20-page text is long. A document with a dense 47-line page (about 105 s per page) still exceeds the 60 s limit on this hardware, as recorded above.

### Limitations of this run

- Single run, one machine. Antivirus real-time scanning was active.
- Documents have 1 to 2 pages and 5 to 8 line items by decision, so full-pipeline times for long invoices are not covered (see the 3-page, 45-item failure above).
- The first server attempt of the session was discarded: the launcher script re-ran itself in the OCR worker process (missing `if __name__ == "__main__"` guard in the test launcher, not in the app), which started a second server and marked the first job interrupted. All results above come from the clean restart.