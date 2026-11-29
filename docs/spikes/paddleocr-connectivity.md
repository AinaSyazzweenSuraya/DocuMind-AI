# Spike 1.9: PaddleOCR model-source connectivity check (OI-49)

## Result

A setting exists. It is an environment variable only; there is no `PaddleOCR(...)` constructor parameter for it.

| Item | Value |
|---|---|
| Environment | `backend\.venv-spike`, Python 3.11, Windows, paddlepaddle 3.3.1, paddleocr 3.7.0, paddlex 3.7.2 |
| Setting name | `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` (name verified in source, see below) |
| Value | `True` (exact string) |
| When to set | Before `import paddleocr` / `import paddlex`; `paddlex/utils/flags.py` reads it once at import time |

Source evidence (`.venv-spike\Lib\site-packages\paddlex`):

- `utils/flags.py:73`: `DISABLE_MODEL_SOURCE_CHECK = os.environ.get("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", False)`.
- `inference/utils/official_models.py:892-905` (`_build_hosters`): when the flag is truthy, hosters are built without calling `is_available()`. Otherwise each hoster's `is_available()` does `requests.head(healthcheck_url)` against huggingface.co, aistudio.baidu.com, modelscope.cn and paddle-model-ecology.bj.bcebos.com (`official_models.py:726-736`).
- `_build_hosters` runs only through `_get_hosters()`, which is called only when the model directory is missing from the cache (`official_models.py:930-976`).

Caveats for tasks 4.2 and 14.2:

1. The flag is the raw string, not parsed as a boolean. Any non-empty value, including `False` and `0`, disables the check. `apply_offline_env` must set exactly `"True"` and must never write `0`/`False` to mean "enabled".
2. The setting only skips the health check. It does not stop downloads. If a model is missing from the cache, paddlex still tries to download it (see the "set, cache miss" row). Zero outbound connections therefore also requires the models to be pre-seeded in `%USERPROFILE%\.paddlex\official_models` (or `PADDLE_PDX_CACHE_HOME`) and passed by name: `PP-OCRv5_mobile_det` and `en_PP-OCRv5_mobile_rec`.
3. Other paddlex variables seen in source (`utils/flags.py`): `PADDLE_PDX_MODEL_SOURCE` (default `huggingface`; one of `huggingface`, `aistudio`, `modelscope`, `bos`) only orders the hosters, `PADDLE_PDX_HUGGING_FACE_ENDPOINT` (default `https://huggingface.co`), `PADDLE_PDX_CACHE_HOME` (default `~\.paddlex`). Not needed once the models are cached. `apply_offline_env` should still set `HF_HUB_OFFLINE=1` as a belt-and-braces measure, as noted in `paddleocr.md`.
4. Telemetry: a grep of `paddlex`, `paddleocr` and `paddle` for `telemetry|sentry|analytics` found nothing. The only `requests.*` calls are in model download (`official_models.py`, `utils/download.py`), the optional serving/doc-VLM paths and `paddleocr/_api_client` (hosted API client, not used by local `PaddleOCR(...)`). No usage reporting was observed in the socket recordings.

## Method

`docs/spikes/paddleocr_connectivity_spike.py` monkeypatches `socket.socket.connect`, `socket.socket.connect_ex`, `socket.create_connection` and `socket.getaddrinfo` in-process, then constructs `PaddleOCR(lang="en", text_detection_model_name="PP-OCRv5_mobile_det", text_recognition_model_name="en_PP-OCRv5_mobile_rec", use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, enable_mkldnn=False)` and calls `predict` on one image. Loopback addresses are excluded from the count. In `miss` mode `PADDLE_PDX_CACHE_HOME` points to an empty temp dir and every non-loopback attempt is recorded and then refused, so nothing is downloaded.

Commands (from `docs\spikes`; `docs/spikes/run_connectivity_spike.ps1` runs all four):

```powershell
$py = "d:\DocuMind AI\backend\.venv-spike\Scripts\python.exe"
& $py paddleocr_connectivity_spike.py set          # setting = True, models cached
& $py paddleocr_connectivity_spike.py unset        # setting absent, models cached
& $py paddleocr_connectivity_spike.py set miss     # setting = True, cache empty
& $py paddleocr_connectivity_spike.py unset miss   # setting absent, cache empty
```

## Evidence

| Scenario | Non-loopback socket events | Outcome |
|---|---|---|
| set, models cached | **0** | init + OCR OK, text `Invoice 12345 Total 1,250.00` |
| unset, models cached | **0** | same; no check log line, because hosters are never built when the cache hits |
| set, cache miss | 12 (`create_connection huggingface.co:443`, getaddrinfo aistudio, git.aistudio, modelscope.cn x8, bcebos) | log "Connectivity check ... skipped", then download attempted from every hoster in turn; failed because the spike refused the connections |
| unset, cache miss | 4 getaddrinfo (huggingface.co, aistudio.baidu.com, modelscope.cn, paddle-model-ecology.bj.bcebos.com) | log "Checking connectivity to the model hosters"; "No available model hosting platforms detected" |

## What this means for Property 34 and the tasks

- With models cached, init and one OCR call open zero outbound connections, with or without the setting (paddlex 3.7.2). The setting is still the documented switch and protects against any path that builds hosters (for example a model file deleted from the cache). Tasks 4.2 (`apply_offline_env`) and 14.2 use exactly `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`, set before the first paddleocr import.
- The Property 34 network test must therefore cover: (a) with the setting and a pre-seeded cache, init plus one `predict` records zero non-loopback `connect`/`create_connection`/`getaddrinfo` events; (b) the models are passed by explicit name so no pipeline default (server models) triggers a download; (c) the setting is not a download guard, so a missing model is a failure to surface (not a silent download) and the test should assert it raises or is refused under a blocking socket.
## Decision
`apply_offline_env` sets `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` to exactly `True` before importing paddleocr and also sets `HF_HUB_OFFLINE=1`. The models `PP-OCRv5_mobile_det` and `en_PP-OCRv5_mobile_rec` must be pre-seeded in the cache, because the setting only skips the health check. See the caveats under Result.
