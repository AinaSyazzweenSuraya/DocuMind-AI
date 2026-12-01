# Third-party licenses (Req 16.8, 17.3, 17.4)

Project license: MIT (D-MIT), public GitHub repository. Nothing below is vendored into the repository. Components are installed from PyPI, npm, Hugging Face or Ollama at setup time.

Later tasks add or update rows. Planned dependencies get their exact version when they are pinned (tasks 3.1 and 3.2) and every new dependency gets a row before merge.

## How to read the table

- **Verified**: confirmed in a spike file under `docs/spikes/` (the file is named in the Source column).
- **Recorded**: stated in a spike file but not independently checked there.
- **To verify**: from general knowledge of public package metadata. Not checked in any spike. Confirm against the package metadata or license file when the version is pinned.
- This is an engineering reading, not legal advice.
- Free-tier limits: "none" means the component is local, with no usage quota or fee.

## Runtime and Phase 0 components (versions verified in spikes)

| Component | Version | License id | License URL | Free-tier limits | Status | MIT and public GitHub repo | Source / notes |
|---|---|---|---|---|---|---|---|
| Python | 3.11 (3.11.9 in the combined env) | PSF-2.0 (to verify) | https://docs.python.org/3/license.html | none | Accepted | Compatible. Interpreter, not redistributed. | `paddleocr.md`, `combined-env.md`. 3.11 is pinned because paddlepaddle wheels do not target 3.14. License id to verify. |
| paddlepaddle | 3.3.1 | Apache-2.0 (to verify) | https://github.com/PaddlePaddle/Paddle/blob/develop/LICENSE | none | Accepted | Compatible (permissive), installed from PyPI. License id to verify. | `paddleocr.md`, `combined-env.md`. Needs `enable_mkldnn=False` on Windows CPU. |
| paddleocr | 3.7.0 | Apache-2.0 (to verify) | https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE | none. Local use only, no remote OCR. | Accepted | Compatible (permissive). License id to verify. | `paddleocr.md`, `paddleocr-connectivity.md`. Offline after models are cached (`PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`, models pre-seeded). |
| paddlex (pulled by paddleocr) | 3.7.2 | Apache-2.0 (to verify) | https://github.com/PaddlePaddle/PaddleX/blob/release/3.0/LICENSE | none | Accepted | Compatible (permissive). License id to verify. | `paddleocr.md`, `combined-env.md`. |
| PP-OCRv5_mobile_det and en_PP-OCRv5_mobile_rec (OCR models) | as downloaded by paddlex 3.7.2 | to verify | to verify (model cards) | none (12.3 MB download, from Hugging Face by default) | Accepted for local use. License to verify. | To verify before any model file is redistributed. Models are downloaded at setup, not stored in the repository. | `paddleocr.md`. Spike does not record a model license. |
| opencv-contrib-python (pulled by paddlex) | 4.10.0.84 | MIT for the wheel packaging, OpenCV itself Apache-2.0 (to verify) | https://github.com/opencv/opencv-python/blob/4.x/LICENSE.txt | none | Accepted | Likely compatible. The wheel bundles third-party libraries (for example FFmpeg, Qt) with their own licenses. To verify before a binary or Docker image is distributed. | `combined-env.md`. Do not also install `opencv-python-headless`. |
| Pillow (pulled by paddlex, pinned directly) | 13.0.0 | MIT-CMU (HPND) (to verify) | https://github.com/python-pillow/Pillow/blob/main/LICENSE | none | Accepted | Compatible (permissive). License id to verify. | `paddleocr.md` (pulled in with paddleocr 3.7.0), task 14.2. Used for image handling and the live OCR test image. |
| torch | 2.15.0+cpu (CPU build, installed and pinned, task 36.1) | BSD-3-Clause (to verify) | https://github.com/pytorch/pytorch/blob/main/LICENSE | none | Accepted | Compatible (permissive). License id to verify. | `combined-env.md`, `embedding.md`. Installed from https://download.pytorch.org/whl/cpu. Import torch before paddle on Windows. |
| sentence-transformers | 6.3.0 (installed and pinned, task 36.1) | Apache-2.0 (to verify) | https://github.com/huggingface/sentence-transformers/blob/main/LICENSE | none | Accepted | Compatible (permissive). License id to verify. | `combined-env.md`, `embedding.md`. |
| all-MiniLM-L6-v2 (embedding model, cached locally, loaded offline in task 36.1) | `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, about 90 MB | Apache-2.0 (recorded, to verify on the model card) | https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2 | none (Hugging Face download, first load needs network; offline after caching) | Accepted | Compatible if the Apache-2.0 record is confirmed. Downloaded at setup, not stored in the repository. | `embedding.md` says "confirm on the model card". Not confirmed yet. |
| pypdfium2 | 5.15.2 | Apache-2.0 OR BSD-3-Clause | https://github.com/pypdfium2-team/pypdfium2 (license files in the wheel under `LICENSES/`) | none | Accepted (verified) | Compatible with MIT and a public repo. Not vendored. Not AGPL (Req 17.6). | `pypdfium2-license.md` (OI-48, D-PDFIUM-LICENSE). Docs and examples are CC-BY-4.0, not shipped code. |
| PDFium (bundled in pypdfium2) | build 159.0.8149 | BSD-3-Clause (BSD-style, with an Apache-2.0 text included) | https://pdfium.googlesource.com/pdfium/+/refs/heads/main/LICENSE | none | Accepted (verified) | Compatible. Keep copyright notices when redistributing binaries (do not strip `dist-info/licenses`). Do not use Google or contributor names to endorse the product. | `pypdfium2-license.md`. Packaging by pdfium-binaries is MIT. Bundled third-party notices (abseil, freetype, libjpeg_turbo, zlib and others) ship inside the wheel. Re-run the check when upgrading. Encrypted and corrupt PDF handling: `pypdfium2-encrypted-pdf.md`. |
| qdrant-client | 1.20.0 (installed and pinned, task 36.2) | Apache-2.0 (recorded in spike, not re-verified) | https://github.com/qdrant/qdrant-client/blob/master/LICENSE | none in embedded local mode | Accepted | Compatible if the Apache-2.0 record holds. To verify. | `qdrant-mode.md`, `combined-env.md`. Spike installed 1.20.0 on Python 3.14.3 and the combined env on 3.11. |
| Qdrant (server, embedded local mode used) | server v1.20.2 recorded for server mode, not pulled or run | Apache-2.0 (recorded in spike, not re-verified) | https://github.com/qdrant/qdrant/blob/master/LICENSE | none for self-hosted local mode. Qdrant Cloud was not evaluated. | Accepted in embedded local mode (`QDRANT_LOCAL_PATH`). Server mode deferred. | Compatible if the Apache-2.0 record holds. To verify. | `qdrant-mode.md`. User decision: embedded local mode, Docker deferred. Server telemetry set to disabled via `QDRANT__TELEMETRY_DISABLED=true` only if server mode is used. |
| numpy | 2.3.5 | BSD-3-Clause (to verify) | https://github.com/numpy/numpy/blob/main/LICENSE.txt | none | Accepted | Compatible (permissive). License id to verify. | `combined-env.md`. |
| psutil | 7.2.2 | BSD-3-Clause (to verify) | https://github.com/giampaolo/psutil/blob/master/LICENSE | none | Accepted | Compatible (permissive). License id to verify. | `combined-env.md`. |
| Jinja2 | 3.1.6 | BSD-3-Clause | https://github.com/pallets/jinja/blob/main/LICENSE.txt | none | Accepted | Compatible (permissive). Prompt templates (task 22.1). Pulls in MarkupSafe (BSD-3-Clause). | `.venv`. |
| Ollama | 0.40.16 | MIT (to verify) | https://github.com/ollama/ollama/blob/main/LICENSE | none, runs locally | Accepted | Compatible. Installed separately by the user, not bundled. | `model-tag.md`. Native on the host by default. |
| qwen3:4b-instruct (Qwen3-4B-Instruct-2507, Q4_K_M, 2.5 GB) | Ollama tag `qwen3:4b-instruct`, id 0edcdef34593 | Apache-2.0 | https://www.apache.org/licenses/LICENSE-2.0 (model card: https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) | none, runs locally. No GPU required. | Accepted | Compatible. Pulled by the user, not stored in the repository. | `model-tag.md`. License text read from `ollama show --license`. The model-card URL was not fetched. |
| SQLite (with FTS5) | 3.50.4 (bundled with Python 3.14.3 in the spike). Check the bundled version on Python 3.11 and in Docker. | Public domain (to verify) | https://www.sqlite.org/copyright.html | none | Accepted | Compatible. Ships with Python. | `embedding.md`. FTS5 works, so the `rank-bm25` fallback is not needed. |

## Planned Phase 1 dependencies (not yet pinned)

Version: pinned in task 3.1 (backend) or 3.2 (frontend). License ids come from general knowledge of public package metadata, not from a spike. All are marked **to verify** when the version is pinned. All are accepted in principle and none is vendored.

| Component | Version | License id (to verify) | License URL (to verify) | Free-tier limits | Status | MIT and public GitHub repo |
|---|---|---|---|---|---|---|
| fastapi | 0.165.0 | MIT | https://github.com/fastapi/fastapi/blob/master/LICENSE | none | Accepted in principle | Compatible |
| uvicorn | 0.54.0 | BSD-3-Clause | https://github.com/encode/uvicorn/blob/master/LICENSE.md | none | Accepted in principle | Compatible |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic/blob/main/LICENSE | none | Accepted in principle | Compatible |
| pydantic-settings | 2.16.3 | MIT | https://github.com/pydantic/pydantic-settings/blob/main/LICENSE | none | Accepted in principle | Compatible |
| python-multipart | 0.0.34 | Apache-2.0 (checked in installed package metadata, License-Expression) | https://github.com/Kludex/python-multipart/blob/master/LICENSE.txt | none | Accepted in principle | Compatible |
| sqlalchemy | 2.1.9 | MIT | https://github.com/sqlalchemy/sqlalchemy/blob/main/LICENSE | none | Accepted in principle | Compatible |
| alembic | 1.20.1 | MIT | https://github.com/sqlalchemy/alembic/blob/main/LICENSE | none | Accepted in principle | Compatible |
| httpx | 0.29.0 | BSD-3-Clause | https://github.com/encode/httpx/blob/master/LICENSE.md | none | Accepted in principle | Compatible |
| pytest | 9.2.0 | MIT | https://github.com/pytest-dev/pytest/blob/main/LICENSE | none | Accepted in principle (dev only) | Compatible |
| hypothesis | 6.170.17 | MPL-2.0 | https://github.com/HypothesisWorks/hypothesis/blob/master/LICENSE.txt | none | Accepted in principle (dev only) | Likely compatible. File-level copyleft applies only to modified Hypothesis files. Used as an unmodified dev dependency, not redistributed. To verify. |
| React | 19.3.1 | MIT | https://github.com/facebook/react/blob/main/LICENSE | none | Accepted in principle | Compatible |
| react-dom | 19.3.1 | MIT (checked in 
ode_modules/react-dom/package.json) | https://github.com/facebook/react/blob/main/LICENSE | none | Accepted in principle | Compatible |
| Vite | 8.4.0 | MIT | https://github.com/vitejs/vite/blob/main/LICENSE | none | Accepted in principle | Compatible |
| TypeScript | 7.0.2 | Apache-2.0 | https://github.com/microsoft/TypeScript/blob/main/LICENSE.txt | none | Accepted in principle | Compatible |
| Tailwind CSS | 4.3.5 | MIT | https://github.com/tailwindlabs/tailwindcss/blob/main/LICENSE | none | Accepted in principle | Compatible |
| lucide-react | 1.82.0 | ISC | https://github.com/lucide-icons/lucide/blob/main/LICENSE | none | Accepted in principle | Compatible |
| react-router-dom | 7.18.7 | MIT | https://github.com/remix-run/react-router/blob/main/LICENSE.md | none | Accepted in principle | Compatible |
| axios | 1.21.1 | MIT | https://github.com/axios/axios/blob/v1.x/LICENSE | none | Accepted in principle | Compatible |
| vitest | 5.1.2 | MIT | https://github.com/vitest-dev/vitest/blob/main/LICENSE | none | Accepted in principle (dev only) | Compatible |
| React Testing Library (`@testing-library/react`) | 16.3.3 | MIT | https://github.com/testing-library/react-testing-library/blob/main/LICENSE | none | Accepted in principle (dev only) | Compatible |
| jsdom | 29.1.1 | MIT | https://github.com/jsdom/jsdom/blob/main/Readme.md | none | Accepted in principle (dev only) | Compatible |

## Deferred and optional services

| Component | Version | License / terms | URL | Free-tier limits | Status | MIT and public GitHub repo |
|---|---|---|---|---|---|---|
| Docker Desktop | Docker 29.2.1, Compose v5.0.2 (engine verified by the task 56.6 smoke run, 2026-12-01) | Docker Subscription Service Agreement (not an open-source license) | https://www.docker.com/pricing/faq/ | Free only for personal use, education, non-commercial open source, and companies under 250 employees and under US $10M revenue (per the FAQ checked in the spike). Terms can change. | **Accepted** (eligible for free use: personal/portfolio, confirmed by the user on 2026-11-30; D-26b closed). Not a core dependency: the native app uses embedded Qdrant. Docker is used only by the optional Compose stack. | Not applicable. Nothing in the repository requires it. Optional server-mode and Compose paths are the only users. `qdrant-mode.md`. |
| Cloudflare services (Pages, optional Worker, Access, tunnel) | not used now | Cloudflare terms of service | https://www.cloudflare.com/ | Free plan, as documented 2026-11 (verify current limits before relying on them). Pages: 500 builds per month, 1 build at a time, 20,000 files per site, 25 MiB per file, 100 custom domains per project, 100 projects per account ([Pages limits](https://developers.cloudflare.com/pages/platform/limits/)). Quick Tunnel and named Tunnel limits, Worker request quotas and Cloudflare Access terms: not confirmed here, verify on Cloudflare's pages. Access may require a payment method (OI-44). | **Optional. Not used by default.** Documented only in `deployment/README.md` (Optional remote access). wrangler is documentation-only (D-WRANGLER). | Not applicable. Nothing in the repository requires it (Req 15.14). |

## Open verification items

- Confirm the license ids marked "to verify" against package metadata or license files when each version is pinned.
- Confirm Qdrant and qdrant-client Apache-2.0 against the upstream LICENSE files.
- Confirm the all-MiniLM-L6-v2 license on its model card.
- Find and record the license of the PP-OCRv5 mobile detection and recognition models.
- Check third-party libraries bundled in the opencv-contrib-python wheel before distributing a binary or Docker image.
- Re-run the pypdfium2 license check whenever pypdfium2 or its bundled PDFium build changes.
