# Spike 1.6: embedding model and SQLite FTS5

Date measured: spike run on Windows, Python 3.14.3, CPU only.
Venv: `backend/.venv-spike-embed` (throwaway). Scripts: `backend/spikes/embed_trunc.py`, `backend/spikes/embed_lim.py`.

## Result
FTS5 works in the bundled SQLite (`fts5 ok`), so the `rank-bm25` fallback is not needed. `all-MiniLM-L6-v2` truncates 100% of 1,000-char OCR-like chunks and 0% at 500 chars. See FTS5 and Truncation measurement.
## FTS5

`sqlite3` (SQLite 3.50.4 bundled with Python 3.14.3): `create virtual table t using fts5(x)` succeeds, output `fts5 ok`.
FTS5 works, so `chunks_fts` (design §10, OI-20) is used and the `rank-bm25` fallback is not needed (Req 19.5: no new dependency).
Re-check on the Docker image Python in the Compose task.

## Decision

| Setting | Value |
|---|---|
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` |
| `EMBEDDING_DIM` | 384 (read from the embedder at startup, not hard-coded) |
| `CHUNK_MAX_CHARS` | **lower from 1000 to 500** |

## Model facts

| Item | Value |
|---|---|
| Library versions | sentence-transformers 6.3.0, torch 2.15.0+cpu, transformers 5.24.1 |
| Dimension | 384 |
| Size | about 90 MB (safetensors weights, per design table; not re-measured byte-exact) |
| License | Apache-2.0 (design table; confirm on the model card when filling `docs/licenses.md`) |
| Languages | English only in practice. Malay or other languages embed poorly (OI-21) |
| Max input tokens | 256 (`max_seq_length`); longer input is silently truncated |
| CPU speed | about 200 ms per 1,000-char OCR-like chunk in the batch of 50 on this machine, including first-call warm-up |
| Load time | about 5 s |

Alternative checked: `paraphrase-multilingual-MiniLM-L12-v2` (384 dim, covers Malay, about 470 MB). Its max input is only 128 tokens, so 1,000-char OCR text keeps 34% on average. Not chosen while `OCR_LANG` is `en`. If Malay becomes a requirement (OI-21), switch the model and use `CHUNK_MAX_CHARS` of about 250 (128 tokens), then recreate the Qdrant collection.

## Truncation measurement (OI-45)

Input: 1,000 synthetic OCR-like texts of exactly 1,000 characters (invoice header, then line items with quantities, prices, RM amounts and SST, some Malay item names). Tokens counted with the model's own tokenizer, special tokens included.

| Model | Tokens mean (min-max) | Truncation rate at 1,000 chars | Share of chunk embedded |
|---|---|---|---|
| all-MiniLM-L6-v2 (limit 256) | 439 (416-465) | **100%** | 58% |
| paraphrase-multilingual-MiniLM-L12-v2 (limit 128) | 378 (339-415) | 100% | 34% |

Number-heavy text costs about 2.3 characters per token. Truncation rate of all-MiniLM-L6-v2 by chunk length (same texts):

| Chunk chars | OCR-like truncation rate | Max tokens |
|---|---|---|
| 1000 | 100% | 465 |
| 700 | 100% | 329 |
| 600 | 89.5% | 283 |
| **500** | **0%** | 236 |
| 400 | 0% | 190 |

An English prose sample (contract wording) reached at most 199 tokens at 1,000 chars, so prose does not truncate at the current setting. Only dense numeric OCR text does.

## Decision on `CHUNK_MAX_CHARS`

Lower the default from 1000 to **500**. At 1000, every OCR-like invoice chunk loses 42% of its text from the embedding (the keyword index still sees all of it). At 500 the worst case sampled is 236 of 256 tokens, with a margin of about 20 tokens. Cost: about twice as many chunks and vectors, and finer page citations. Update the design §6/§10.2 default and the Req 9.1 / 24 wording when the settings task is done. Only the default changes; the Settings field stays configurable.

## Offline load

After the first download, with `HF_HUB_OFFLINE=1`: `SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')` loads from the cache and encodes (`OFFLINE_OK (1, 384)`). It only logs that it used the cached commit hash. The Docker image must still include the model cache (pre-download at build time) or a volume holding `~/.cache/huggingface`, because the first load needs network.

## Throwaway scripts (removed)

The measurement scripts `backend/spikes/embed_trunc.py` and `embed_lim.py` were deleted in spike 1.7 (outside the allowed layout). Method, for re-running: generate 1,000 synthetic OCR-like invoice texts (invoice header plus lines like `Kertas A4 80gsm  3 x 12.50  RM 1,234.56  SST 6% 12.00`, random seed 1, cut to the chunk limit), tokenize with the model's tokenizer (special tokens included), and report the share above `max_seq_length` 256 and the max token count per limit (1000/700/600/500/400 chars), with a repeated English contract sentence as the prose control. Measured with sentence-transformers 6.3.0.
