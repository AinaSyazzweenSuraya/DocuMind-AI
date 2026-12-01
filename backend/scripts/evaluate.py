"""Evaluation harness (Req 16.1-16.3, design 15.6).

Reads documents and ground-truth labels from ``data/evaluation`` (repo root, gitignored),
runs the pipeline, computes CER/WER and per-field precision/recall/F1, and writes
``docs/evaluation.md``. Use synthetic or anonymized samples only (OI-04).

Layout: ``<name>.pdf|png|jpg|jpeg`` next to ``<name>.json`` containing
``{"document_type": str, "text": str, "fields": {name: value}}``.

Run (PowerShell): ``cd backend; .\\.venv\\Scripts\\python.exe scripts\\evaluate.py``

Aborts with a non-zero exit code, naming the missing directory or the unlabeled
documents, and leaves any existing report unchanged (the report is written to a
temporary file and swapped in only on success).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))

from metrics import aggregate_field_metrics, cer, wer  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "evaluation"
DEFAULT_REPORT = REPO_ROOT / "docs" / "evaluation.md"
DOCUMENT_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg")
_LABEL_KEYS = ("document_type", "text", "fields")
# Extractor metadata that is not an extraction-schema field; labels never contain it.
NON_SCHEMA_KEYS = frozenset({"field_confidence"})


class EvaluationAbort(Exception):
    """The evaluation cannot run; the message names the cause."""


@dataclass(frozen=True)
class PipelineOutput:
    text: str
    fields: Mapping[str, Any] = field(default_factory=dict)
    document_type: str | None = None


PipelineRunner = Callable[[Path], PipelineOutput]


@dataclass(frozen=True)
class Sample:
    document: Path
    label: dict[str, Any]


def load_samples(data_dir: Path) -> list[Sample]:
    """Pair every document with its label file; abort on a missing directory,
    zero documents, or any unlabeled (or malformed-label) document."""
    if not data_dir.is_dir():
        raise EvaluationAbort(f"Evaluation directory not found: {data_dir}")
    documents = sorted(p for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() in DOCUMENT_SUFFIXES)
    if not documents:
        raise EvaluationAbort(f"No documents found in evaluation directory: {data_dir}")
    samples: list[Sample] = []
    problems: list[str] = []
    for doc in documents:
        label_path = doc.with_suffix(".json")
        if not label_path.is_file():
            problems.append(f"{doc.name} (no label file {label_path.name})")
            continue
        try:
            label = json.loads(label_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{doc.name} (unreadable label {label_path.name}: {exc})")
            continue
        if not isinstance(label, dict) or any(k not in label for k in _LABEL_KEYS) \
                or not isinstance(label["text"], str) or not isinstance(label["fields"], dict):
            problems.append(f"{doc.name} (label {label_path.name} needs document_type, text, fields)")
            continue
        samples.append(Sample(doc, label))
    if problems:
        raise EvaluationAbort("Unlabeled documents: " + "; ".join(problems))
    return samples


def compute_report_data(samples: list[Sample], runner: PipelineRunner) -> dict[str, Any]:
    cers: list[float] = []
    wers: list[float] = []
    pairs: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    type_hits = 0
    for sample in samples:
        try:
            out = runner(sample.document)
        except Exception as exc:  # noqa: BLE001 - name the document, then abort
            raise EvaluationAbort(f"Pipeline failed on {sample.document.name}: {exc}") from exc
        cers.append(cer(sample.label["text"], out.text))
        wers.append(wer(sample.label["text"], out.text))
        predicted = {k: v for k, v in out.fields.items() if k not in NON_SCHEMA_KEYS}
        pairs.append((predicted, sample.label["fields"]))
        type_hits += int(out.document_type == sample.label["document_type"])
    n = len(samples)
    return {
        "documents": n,
        "cer": sum(cers) / n,
        "wer": sum(wers) / n,
        "type_accuracy": type_hits / n,
        "fields": aggregate_field_metrics(pairs),
    }


_STATIC_SECTIONS = [
    "",
    "## Dataset layout",
    "",
    "The evaluation set lives in `data/evaluation/` at the repository root. The folder is gitignored,",
    "so the documents are never committed. Each document is a `<name>.pdf`, `<name>.png`, `<name>.jpg`",
    "or `<name>.jpeg` file with a label file `<name>.json` next to it. A document without a label",
    "aborts the run.",
    "",
    "## Ground-truth format",
    "",
    "Each `<name>.json` holds one object:",
    "",
    "```json",
    '{"document_type": "invoice", "text": "<exact text on the page>", "fields": {"invoice_number": "INV-1"}}',
    "```",
    "",
    "- `document_type`: `invoice`, `receipt` or `contract`.",
    "- `text`: the reference text for CER and WER.",
    "- `fields`: expected extraction values, keyed by the extraction schema field names.",
    "",
    "## Metric definitions",
    "",
    "- CER: Levenshtein distance over characters divided by the reference length, averaged over documents.",
    "- WER: the same over whitespace-separated words.",
    "- Document type accuracy: the share of documents whose classified type equals `document_type`.",
    "- Field precision: correct fields divided by predicted (non-empty) fields.",
    "- Field recall: correct fields divided by expected (non-empty) fields.",
    "- Field F1: the harmonic mean of precision and recall.",
    "- Support: the number of documents where the field is expected (non-empty in the label).",
    "- A field is correct only on an exact match. `null` and blank values count as empty.",
    "",
    "## How to run",
    "",
    "```powershell",
    "cd backend",
    ".\\.venv\\Scripts\\python.exe scripts\\evaluate.py",
    "```",
    "",
    "The run needs PaddleOCR and a running Ollama with the configured model. A missing directory,",
    "no documents, an unlabeled document or a pipeline error aborts the run and leaves this file",
    "unchanged. Each successful run overwrites this file.",
    "",
    "## Data policy",
    "",
    "Only synthetic or anonymized documents are used (OI-04). No real personal data is stored.",
    "",
    "## Limitations",
    "",
    "- The set is small and synthetic, so the numbers carry wide uncertainty.",
    "- Documents use clean printed fonts and are not representative of real scans.",
    "- The measurements come from CPU-only hardware.",
]


def render_report(data: dict[str, Any], run_at: datetime) -> str:
    lines = [
        "# Evaluation",
        "",
        f"- Run date and time: {run_at.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Number of documents: {data['documents']}",
        "- Data: synthetic or anonymized samples only (OI-04)",
        "",
        "## OCR metrics",
        "",
        "Mean over documents. CER and WER are not clamped and can exceed 1.0.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| CER | {data['cer']:.4f} |",
        f"| WER | {data['wer']:.4f} |",
        "",
        "## Extraction metrics",
        "",
        f"Document type accuracy: {data['type_accuracy']:.4f}",
        "",
        "| Field | Precision | Recall | F1 | Support |",
        "|---|---|---|---|---|",
    ]
    for name, m in data["fields"].items():
        lines.append(f"| {name} | {m['precision']:.4f} | {m['recall']:.4f} | {m['f1']:.4f} | {m['support']} |")
    if not data["fields"]:
        lines.append("| (no fields) | 0.0000 | 0.0000 | 0.0000 | 0 |")
    lines.extend(_STATIC_SECTIONS)
    return "\n".join(lines) + "\n"


def write_report_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def evaluate(
    data_dir: Path = DEFAULT_DATA_DIR,
    report_path: Path = DEFAULT_REPORT,
    runner: PipelineRunner | None = None,
    now: Callable[[], datetime] = datetime.now,
) -> Path:
    """Run the evaluation and write the report. Raises EvaluationAbort without touching the report."""
    samples = load_samples(data_dir)
    data = compute_report_data(samples, runner if runner is not None else build_real_runner())
    write_report_atomic(report_path, render_report(data, now()))
    return report_path


def build_real_runner() -> PipelineRunner:
    """Real pipeline: render/load pages, preprocess, OCR, classify, extract.

    Reuses the app's preprocessing steps, OCR engine bootstrap, classifier and extractor.
    Needs PaddleOCR and Ollama; never used by the unit tests.
    """
    backend_dir = Path(__file__).resolve().parents[1]
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from app.bootstrap.ollama import build_ollama_client
    from app.bootstrap.ocr import build_ocr_engine
    from app.config import get_settings
    from app.services.ai.classify import OllamaClassifier
    from app.services.ai.extract import OllamaExtractor
    from app.services.ai.prompts.registry import PromptRegistry
    from app.services.preprocessing.render import load_image, render_pdf_pages
    from app.services.preprocessing.steps import preprocess_page

    settings = get_settings()
    engine = build_ocr_engine(settings)
    client = build_ollama_client(settings)
    prompts = PromptRegistry(num_ctx=settings.OLLAMA_NUM_CTX)
    classifier = OllamaClassifier(client, prompts)
    extractor = OllamaExtractor(client, prompts)

    def run(document: Path) -> PipelineOutput:
        pages = render_pdf_pages(document) if document.suffix.lower() == ".pdf" else iter([load_image(document)])
        texts: list[str] = []
        with tempfile.TemporaryDirectory(prefix="documind-eval-") as tmp:
            for number, rendered in enumerate(pages, 1):
                image_path = Path(tmp) / f"{number}.png"
                preprocess_page(rendered, settings).ocr.save(image_path)
                result = engine.extract_text(image_path, number, float(settings.OCR_PAGE_TIMEOUT_S))
                if result.status == "succeeded":
                    texts.append(result.text)
        text = "\n\n".join(texts)
        classified = classifier.classify(text, float(settings.CLASSIFY_TIMEOUT_S))
        outcome = extractor.extract(text, classified.document_type, float(settings.EXTRACT_TIMEOUT_S))
        return PipelineOutput(text, outcome.data or {}, classified.document_type)

    return run


def main(argv: list[str] | None = None) -> int:
    try:
        path = evaluate()
    except EvaluationAbort as exc:
        print(f"Evaluation aborted: {exc}", file=sys.stderr)
        return 1
    print(f"Report written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
