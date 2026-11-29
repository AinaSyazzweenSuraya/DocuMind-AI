# Spike OI-48: pypdfium2 and PDFium licensing (D-PDFIUM-LICENSE)

**Result (verified): COMPATIBLE. No AGPL (Req 17.6). No action needed for the MIT `LICENSE` or a public GitHub repository, provided license notices are kept (see Obligations).** No user question is required.

## Result
COMPATIBLE. No AGPL component (Req 17.6). The MIT `LICENSE` and a public GitHub repository need no action, provided the license notices are kept. See Verified facts and Compatibility.
## Verified facts

| Item | Value | Evidence |
|---|---|---|
| pypdfium2 version | **5.15.2** (latest on PyPI at spike time) | `pip show pypdfium2`; `pypdfium2/version.json` (`5.15.2`); https://pypi.org/pypi/pypdfium2/json (`info.version`) |
| Bundled PDFium | build **159.0.8149** (`origin: sourcebuild-toolchained`), `pypdfium2_raw/pdfium.dll` (Windows wheel) | `pypdfium2_raw/version.json` |
| Install env | Python 3.14.3, Windows, throwaway venv `backend/.venv-spike-pdfium` | `pip install pypdfium2` succeeded, no dependencies (`Requires:` empty) |
| pypdfium2 license (SPDX) | **`Apache-2.0 OR BSD-3-Clause`** (user's choice) | METADATA `License: BSD-3-Clause, Apache-2.0, dependency licenses`; `License-File: LICENSES/Apache-2.0.txt`, `LICENSES/BSD-3-Clause.txt`; README "Licensing": "available by the terms and conditions of Apache-2.0 / BSD-3-Clause". PyPI `license_expression` is empty, so the SPDX expression is read from README, not PyPI. |
| pypdfium2 docs/examples | CC-BY-4.0 (documentation only, not shipped code) | README; `LICENSES/CC-BY-4.0.txt` |
| PDFium binary license (SPDX) | **BSD-3-Clause** (BSD-style, "Copyright 2014 The PDFium Authors"), with an Apache-2.0 text included | `BUILD_LICENSES/pdfium.txt` (BSD-3 text, ends with `#include ./SHARED/Apache-2.0.txt`); README: PDFium is under "a BSD-style license" |
| PDFium binaries packaging | MIT (Benoit Blanchon, pdfium-binaries build scripts) | `BUILD_LICENSES/pdfium-binaries.txt` |
| Bundled third-party notices | abseil (Apache-2.0), agg23, dragonbox (Apache-2.0 LLVM / Boost), fast_float, freetype, harfbuzz, highway, icu, lcms, libjpeg_turbo (IJG/BSD), libopenjpeg, libpng, libtiff, simdutf, zlib; V8/XFA-only: bigint, fdlibm, fp16, inspector_protocol, strongtalk, v8; other platforms only: llvm-libc, catapult, cpu_features, libunwind (Android), brotli, libyuv, musl, libgcc/libstdc++ (musl builds) | `pypdfium2-5.15.2.dist-info/licenses/BUILD_LICENSES/**` (shipped inside the wheel) |

## URLs

- pypdfium2: https://github.com/pypdfium2-team/pypdfium2 , https://pypi.org/project/pypdfium2/
- PDFium: https://pdfium.googlesource.com/pdfium/+/refs/heads/main/LICENSE
- pdfium-binaries: https://github.com/bblanchon/pdfium-binaries (LICENSE: MIT)

## AGPL check (Req 17.6)

Searched all files under `dist-info/licenses` for "AGPL" and "Affero". The only hits are in `BUILD_LICENSES/cibw_musl/libgcc_and_libstdc++.txt` (lines 627-634). That file is the GPLv3 text with the GCC Runtime Library Exception, whose section 13 mentions the GNU Affero GPL. It applies only to musl Linux builds, not to the Windows wheel, and the library is covered by the runtime exception. No component is licensed AGPL. For contrast, PyMuPDF (the replaced library, OI-29) is AGPL or commercial.

## Compatibility

- **MIT `LICENSE` (D-MIT):** compatible. Apache-2.0 / BSD-3-Clause / MIT are permissive. pypdfium2 is used as a dependency, not copied into this repository, so the project license stays MIT.
- **Public GitHub repository:** compatible. Nothing is vendored: `pypdfium2` is installed from PyPI via `requirements`. If a wheel or Docker image bundling the DLL is distributed, the notices must ship with it.
- **Docker image / release (later tasks):** `pip install` of the wheel keeps `dist-info/licenses/**` in the image, which satisfies the "ship PDFium and dependency licenses with binary distributions" statement in the pypdfium2 README.

## Obligations

1. Keep the copyright and BSD-3-Clause / Apache-2.0 notices when redistributing binaries (do not strip `dist-info/licenses`).
2. Do not use the names of Google or contributors to endorse the product (BSD-3 clause 3).
3. Add a row to `docs/licenses.md` (Req 16.8): `pypdfium2 5.15.2 | Apache-2.0 OR BSD-3-Clause | PDFium 159.0.8149 BSD-3-Clause (+ bundled notices)`.
4. Pin `pypdfium2==5.15.2` (or a verified later version); re-run this check when upgrading, because bundled notices change per PDFium build.

## Limits

This is an engineering reading of license files and metadata, not legal advice. The PDFium upstream LICENSE URL was fetched but the shipped copy in the wheel (`BUILD_LICENSES/pdfium.txt`) is the evidence used.

## Fixtures (OI-04)

Synthetic text-only PDFs, generated with pypdfium2 5.15.2 by a throwaway script (deleted):

- `backend/tests/fixtures/sample_3_pages.pdf` (3 pages)
- `backend/tests/fixtures/sample_5_pages.pdf` (5 pages)

Both reopened with pypdfium2; page counts 3 and 5, text extraction returns the synthetic lines ("Page 1 of N", "Invoice 0000 Example Corp test data only"). No real personal data.
## Decision
Keep the project license MIT, pin `pypdfium2==5.15.2` (or a verified later version), add the `docs/licenses.md` row, and keep `dist-info/licenses` when redistributing. See Obligations.
