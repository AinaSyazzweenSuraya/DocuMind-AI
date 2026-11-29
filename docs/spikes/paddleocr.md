# Spike 1.2: PaddleOCR on Windows (API version, resources, timing)

Date-run on the dev machine; throwaway venv `backend\.venv-spike` (git-ignore it). Script: `docs/spikes/paddleocr_spike.py`. Synthetic Pillow PNG only. No remote OCR used.

## Result
PaddleOCR 3.7.0 with paddlepaddle 3.3.1 works on Windows CPU under Python 3.11, with `enable_mkldnn=False` and the mobile models. See the Verdict section for details.
## Verdict: WORKS, with two required settings

- **Pinned Python: 3.11** (`py -3.11`, `C:\Users\Aina\AppData\Local\Programs\Python\Python311`). Installed interpreters: 3.14.3 (default `python`) and 3.11. 3.14 was not tried; paddlepaddle wheels target 3.9 to 3.13 at best, so use 3.11 for the backend venv.
- **Working versions:** paddlepaddle **3.3.1**, paddleocr **3.7.0** (pulls paddlex 3.7.2, numpy 2.3.5, opencv-contrib-python 4.10.0.84, pillow 13.0.0, shapely 2.2.0, pyclipper 1.4.0).
- **Required: `enable_mkldnn=False`.** With defaults on Windows CPU, `predict()` crashes: `NotImplementedError: (Unimplemented) ConvertPirAttribute2RuntimeAttribute not support [pir::ArrayAttribute<pir::DoubleAttribute>] ... onednn_instruction.cc`. Disabling oneDNN fixes it (cost: slower CPU inference).
- **Required: choose the mobile models** (see timing). Default models are far too slow on CPU.

## API: PaddleOCR 3.x (not 2.x)

Constructor: `PaddleOCR(lang="en", use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, enable_mkldnn=False, text_detection_model_name="PP-OCRv5_mobile_det", text_recognition_model_name="en_PP-OCRv5_mobile_rec")`.
Call `ocr.predict(path_or_ndarray)` (the 2.x `ocr.ocr(img, cls=True)` returning `[[box, (text, score)]]` is gone/deprecated).

Result shape: `predict()` returns a `list` with one `paddlex...OCRResult` per input image (dict-like, `r["key"]`). Keys: `input_path, page_index, doc_preprocessor_res, dt_polys, model_settings, text_det_params, text_type, text_rec_score_thresh, return_word_box, rec_texts, rec_scores, rec_polys, vis_fonts, textline_orientation_angles, rec_boxes`.

Fields `parse_paddle_result` (task 14.2) should use, as parallel sequences of equal length N (one entry per text line):
- `rec_texts`: `list[str]`
- `rec_scores`: `list[float]` (0..1, e.g. 0.9988)
- `rec_polys`: `list[np.ndarray]` each (4,2) int array of corner points
- `rec_boxes`: `np.ndarray` (N,4) int `[x_min, y_min, x_max, y_max]`

Empty page: expect N=0 lists. Adapter should convert numpy types to plain Python (`float`, `int`, `.tolist()`) and be tolerant of missing keys. Sample output on the test image: 4 of 4 lines read exactly, scores 0.998+.

## Models, languages, offline

- Cache dir: `%USERPROFILE%\.paddlex\official_models`. Downloaded automatically on first construction (hosted via HuggingFace Hub, about 7 s on this connection).
- First-run download size: default PP-OCRv6 medium det 59.4 MB + rec 73.3 MB = **132.7 MB**. Mobile set (PP-OCRv5_mobile_det 4.7 MB + en_PP-OCRv5_mobile_rec 7.6 MB) = **12.3 MB**.
- Languages: English first (`lang="en"`), OI-21 other languages via other `lang` values / rec models, each downloading its own rec model.
- Offline after download: confirmed. With `HF_HUB_OFFLINE=1` and the cache present the mobile pipeline initialised and ran without network. Also set `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` to skip the connectivity check. Pre-seed the cache for air-gapped installs.

## Resources (Req 21.1)

- Machine: Intel Core i5-1335U, 10 cores / 12 threads, 31.7 GB RAM. Other spikes were running concurrently, so timings are pessimistic.
- venv disk size: **~865 MB** (paddlepaddle + deps).
- Peak RSS: medium models ~**597 MB**; mobile models ~**401 MB**. Model init: 20 to 45 s medium (first run includes download), mobile a few seconds to ~10 s.
- Recommended minimum: 4 GB free RAM for OCR worker, 1.5 GB disk for venv + models.

## Timing: 20 pages (OI-46)

Image: 1240x800, 4 text lines, no mkldnn.

| Models | Per page | 20 pages | min / max |
|---|---|---|---|
| PP-OCRv6 medium (default) | **59.6 s** | 1193 s | 42.8 s / 94.9 s |
| PP-OCRv5 mobile | **~3.5 s** (idle), 5.5 s (under parallel load) | 110.7 s | n/a |

## Decision on OI-46: use OCR_ISOLATE_PROCESS (process isolation), default on

Inference is a native, GIL-holding C++ call inside `predictor.run()`. A thread-based soft timeout cannot interrupt it: the page would keep running (and holding ~400 to 600 MB) after the timeout fires. Per-page time is also highly variable (3.4 s to 5 s for the mobile set, 43 s to 95 s for the medium set), so a stuck page cannot be told apart from a slow one. Therefore:
- Run OCR in a separate process (`multiprocessing` spawn, one long-lived worker; the model init cost is paid once), and enforce the per-page timeout by killing and respawning the worker.
- Keep the soft thread timeout only as a fallback for tests or when `OCR_ISOLATE_PROCESS=false`.
- Default to the mobile models; make the model names configurable.

## Open items

- Python 3.14 not tested with paddlepaddle; stay on 3.11.
- The mkldnn crash may be fixed in later paddlepaddle releases; recheck on upgrade. Re-run the 20-page timing on a real scanned page (more text lines) since the synthetic page has only 4 lines.
