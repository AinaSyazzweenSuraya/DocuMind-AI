# Evaluation

- Run date and time: 2026-12-01 12:08:58
- Number of documents: 5
- Data: synthetic or anonymized samples only (OI-04)

## OCR metrics

Mean over documents. CER and WER are not clamped and can exceed 1.0.

| Metric | Value |
|---|---|
| CER | 0.0416 |
| WER | 0.0038 |

## Extraction metrics

Document type accuracy: 1.0000

| Field | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| contract_value | 1.0000 | 1.0000 | 1.0000 | 1 |
| currency | 1.0000 | 1.0000 | 1.0000 | 3 |
| document_number | 1.0000 | 1.0000 | 1.0000 | 2 |
| due_date | 1.0000 | 1.0000 | 1.0000 | 3 |
| effective_date | 1.0000 | 1.0000 | 1.0000 | 1 |
| expiration_date | 1.0000 | 1.0000 | 1.0000 | 1 |
| invoice_date | 1.0000 | 1.0000 | 1.0000 | 3 |
| invoice_number | 1.0000 | 1.0000 | 1.0000 | 3 |
| items | 1.0000 | 1.0000 | 1.0000 | 1 |
| key_terms | 1.0000 | 1.0000 | 1.0000 | 1 |
| line_items | 1.0000 | 1.0000 | 1.0000 | 3 |
| merchant_name | 1.0000 | 1.0000 | 1.0000 | 1 |
| parties | 1.0000 | 1.0000 | 1.0000 | 1 |
| payment_method | 1.0000 | 1.0000 | 1.0000 | 1 |
| subtotal | 1.0000 | 1.0000 | 1.0000 | 3 |
| tax_amount | 1.0000 | 1.0000 | 1.0000 | 3 |
| total_amount | 1.0000 | 1.0000 | 1.0000 | 4 |
| transaction_date | 1.0000 | 1.0000 | 1.0000 | 1 |
| vendor_name | 1.0000 | 1.0000 | 1.0000 | 3 |

## Dataset layout

The evaluation set lives in `data/evaluation/` at the repository root. The folder is gitignored,
so the documents are never committed. Each document is a `<name>.pdf`, `<name>.png`, `<name>.jpg`
or `<name>.jpeg` file with a label file `<name>.json` next to it. A document without a label
aborts the run.

## Ground-truth format

Each `<name>.json` holds one object:

```json
{"document_type": "invoice", "text": "<exact text on the page>", "fields": {"invoice_number": "INV-1"}}
```

- `document_type`: `invoice`, `receipt` or `contract`.
- `text`: the reference text for CER and WER.
- `fields`: expected extraction values, keyed by the extraction schema field names.

## Metric definitions

- CER: Levenshtein distance over characters divided by the reference length, averaged over documents.
- WER: the same over whitespace-separated words.
- Document type accuracy: the share of documents whose classified type equals `document_type`.
- Field precision: correct fields divided by predicted (non-empty) fields.
- Field recall: correct fields divided by expected (non-empty) fields.
- Field F1: the harmonic mean of precision and recall.
- Support: the number of documents where the field is expected (non-empty in the label).
- A field is correct only on an exact match. `null` and blank values count as empty.

## How to run

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\evaluate.py
```

The run needs PaddleOCR and a running Ollama with the configured model. A missing directory,
no documents, an unlabeled document or a pipeline error aborts the run and leaves this file
unchanged. Each successful run overwrites this file.

## Data policy

Only synthetic or anonymized documents are used (OI-04). No real personal data is stored.

## Limitations

- The set is small and synthetic, so the numbers carry wide uncertainty.
- Documents use clean printed fonts and are not representative of real scans.
- The measurements come from CPU-only hardware.
