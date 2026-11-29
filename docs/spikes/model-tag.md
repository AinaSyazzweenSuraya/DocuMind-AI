# Spike 1.4: Ollama, Qwen model tag, license, RAM, thinking mode

Measured on the dev machine. Status: measured, except items marked "to confirm".

## Result

| Item | Value |
|---|---|
| Ollama | 0.40.16 (already installed) |
| OLLAMA_MODEL | `qwen3:4b-instruct` (Qwen3-4B-Instruct-2507 build, verified with `ollama show`, id 0edcdef34593) |
| Architecture / params | qwen3, 4.0B, native context 262144 |
| Quantization | Q4_K_M |
| Disk size | 2.5 GB |
| Capabilities (ollama show) | completion, tools, thinking |
| License | Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0 (Qwen model card: https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) |
| Candidate not chosen | `qwen3:4b` (hybrid thinking model, would need `think: false`); other local tags (qwen2.5:7b 4.7 GB, llama3.2:3b, ministral-3:3b) are not Qwen ~4B |

The tag was already present locally (pulled 2 weeks earlier), so no download was needed. The Apache-2.0 text comes from `ollama show --license`. The model-card URL was not fetched.

## Hardware (dev machine)

- Total RAM: 34,029,125,632 bytes (~31.7 GiB, "32 GB class")
- CPU: 13th Gen Intel Core i5-1335U, 10 cores / 12 logical
- GPU: Intel Iris Xe (integrated, ~2 GB shared). Ollama ran 100% CPU. **No GPU required.**
- Disk: C: free 96.6 GB. D: (project drive) free 36.1 GB, used 31.5 GB.

## Measurements

- Speed, CPU only, Q4_K_M, short prompt via `/api/generate` (stream false, eval_count/eval_duration): 7.2 tok/s at num_ctx 4096, 8.1 tok/s at num_ctx 8192. Sample is 13 tokens, so treat as a rough figure.
- Cold load: 10.7 s first call, 4.6 s on a reload with a different num_ctx.
- Loaded memory (`ollama ps`): 3.9 GB at num_ctx 8192, 100% CPU. This is the model weights plus KV cache. Per-process working set was not usable (the runner process was not visible by name).
- Working num_ctx: 8192 loads and runs (3.9 GB). Higher values were not tested. Recommended default 8192. KV cache grows with num_ctx, so re-check before raising it.
- Thinking mode: this tag is the 2507 instruct (non-thinking) build. With `think: false` and with `think: true` on `/api/generate`, the response held the answer only and the `thinking` field was empty in both cases. `think: false` is harmless, so keep sending it as a guard. Not tested: the hybrid `qwen3:4b` tag, `/api/chat`, and a longer or reasoning-heavy prompt.
- OLLAMA_NUM_PARALLEL: not measured. Assumption: on CPU-only, parallel requests share cores, so chat during extraction will slow both. Default to 1 and keep extraction and chat on one queue. To confirm in a later spike.
- Peak concurrent RAM (LLM + OCR + embedder): measured in spike 1.7 (`combined-env.md`). OCR + embedder in one Python process peaked at 0.78 GB RSS / 1.12 GB private bytes (one small synthetic page). With Ollama 3.9 GB: about 5 GB for the models, about 8 GB with app, Qdrant embedded and OS/browser headroom. Multi-page or large scans will push OCR higher.

## Thresholds (user decision, spike 1.7)

- MIN_TOTAL_RAM_GB = 8 (hard minimum). 16 GB recommended for running OCR and the local LLM together; at 8 GB expect swapping under load.
- MIN_FREE_DISK_GB = 10 (2.5 GB model + OCR/embedder models + document storage; revisit after 1.7)
## Decision
Use `qwen3:4b-instruct` with a default `num_ctx` of 8192, keep sending `think: false` as a guard, and default `OLLAMA_NUM_PARALLEL` to 1 (an unmeasured assumption). The RAM thresholds are the user decision in the Thresholds section.
