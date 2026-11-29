# Spike 1.7: combined Python environment (OCR + embedder + PDF + Qdrant)

Venv: `backend/.venv-spike-combined` (reused from the cancelled attempt; no new downloads or installs in this run). Script: `docs/spikes/combined_env_spike.py`.

## Result
The combined environment works. The direct-dependency set below installs together, `pip check` reports no broken requirements, imports succeed, the OCR smoke test reads the synthetic image, the embedder returns shape (1, 384), and peak RSS is 0.78 GB. Details are in Check results and RAM.
## Environment

- Python 3.11.9, Windows, CPU only
- torch installed from the CPU index (`--index-url https://download.pytorch.org/whl/cpu` for torch only)
- `pip check`: no broken requirements

## Working direct-dependency set (basis for `backend/requirements.txt`)

```
paddlepaddle==3.3.1
paddleocr==3.7.0
torch==2.15.0          # +cpu build, from https://download.pytorch.org/whl/cpu
sentence-transformers==6.3.0
pypdfium2==5.15.2
qdrant-client==1.20.0
numpy==2.3.5
psutil==7.2.2
```

Resolved notable transitives: paddlex 3.7.2, transformers 5.24.1, tokenizers 0.23.3, huggingface_hub 2.5.0, opencv-contrib-python 4.10.0.84, protobuf 7.36.2.

`opencv-python-headless` is left out of the list on purpose (see conflicts).

## Conflicting pins

- **OpenCV**: `paddleocr 3.7.0` requires `paddlex[ocr-core]`, which pins `opencv-contrib-python==4.10.0.84` (non-headless). Installing `opencv-python-headless` as well (5.1.0.95 was installed here) puts two distributions into the same `cv2` package directory. `pip check` does not flag it. The one installed last wins: `import cv2` reported 4.10.0 (contrib). Do not list both.
  - Decision for requirements.txt: depend only on what paddlex pins (opencv-contrib-python 4.10.0.84).
  - Docker (Linux): the non-headless wheel needs `libgl1` and `libglib2.0-0` in the image. Alternative not tested: after install, swap to `opencv-contrib-python-headless==4.10.0.84` (same version, no GUI libs).
- **Import order (Windows)**: importing `paddle` before `torch` fails with `OSError: [WinError 127] ... torch\lib\shm.dll` (DLL clash). Importing `torch` first works. The backend must import torch (or `sentence_transformers`) before paddle/paddleocr, for example at the top of the app entry point. Not checked on Linux.

## Check results

With `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True` and `HF_HUB_OFFLINE=1`, one process:

- Import check (`torch, paddle, cv2, pypdfium2, qdrant_client, numpy, sentence_transformers, paddleocr`): ok
- OCR (PP-OCRv5_mobile_det + en_PP-OCRv5_mobile_rec, `enable_mkldnn=False`, synthetic PNG "INVOICE 12345 Total RM 99.50"): `['INVOICE 12345 Total RM 99.5C']` (one character wrong on a rendered Hershey font; acceptable for a smoke test)
- Embedding (all-MiniLM-L6-v2 from cache): shape (1, 384)

## RAM

- Peak process RSS (psutil, sampled every 50 ms): 0.78 GB; peak working set 0.79 GB; private bytes 1.12 GB at end
- This is one small page. Large or multi-page scans will raise OCR memory.
- Peak concurrent estimate with Ollama qwen3:4b-instruct (3.9 GB loaded): about 5 GB for models, about 8 GB including FastAPI app, embedded Qdrant and OS/browser headroom.

## User decisions

- MIN_TOTAL_RAM_GB stays **8** (minimum).
- **16 GB recommended** for running OCR and the local LLM together.
## Decision
Use the working direct-dependency set for `backend/requirements.txt` and depend only on the OpenCV build that paddlex pins. Import torch before paddle. `MIN_TOTAL_RAM_GB` stays 8 with 16 GB recommended. See Conflicting pins and User decisions.
