"""Live classify + extract pipeline test. Fails, never skips, when Ollama or PaddleOCR is missing.

Run: pytest tests/live/test_classify_extract_live.py -m live -s
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.models.document import Document
from app.repositories import documents_repo, extraction_records_repo, jobs_repo
from app.services import job_service
from app.services.ai.classify import OllamaClassifier
from app.services.ai.extract import OllamaExtractor
from app.services.ai.ollama_client import OllamaClient
from app.services.ai.paddle_ocr import PaddleOcrEngine
from app.services.ai.prompts.registry import PromptRegistry
from app.services.job_runner import JobRunner
from app.services.pipeline import make_executor
from app.services.stages.base import StageDeps

pytestmark = pytest.mark.live

LINES = [
    "ACME SUPPLIES SDN BHD",
    "INVOICE",
    "Invoice No: INV-2024-0042",
    "Date: 2024-03-15",
    "Widget A  2 x 10.00  20.00",
    "Widget B  1 x 30.00  30.00",
    "Total: 50.00",
]


def _invoice_png(path):
    image = Image.new("RGB", (1100, 700), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    for i, line in enumerate(LINES):
        draw.text((40, 30 + i * 90), line, fill="black", font=font)
    image.save(path)


def test_real_pipeline_classifies_and_extracts_invoice(test_db, tmp_path):
    client = OllamaClient("http://127.0.0.1:11434", "qwen3:4b-instruct", num_ctx=8192, think=False)
    assert client.health(timeout_s=2.0), "Ollama is not reachable at http://127.0.0.1:11434"
    (tmp_path / "uploads").mkdir(parents=True)
    png = tmp_path / "uploads" / "invoice.png"
    _invoice_png(png)
    with test_db.session_factory() as s:
        d = documents_repo.create(
            s, original_filename="invoice.png", file_path="uploads/invoice.png", file_hash="live",
            mime_type="image/png", file_size=png.stat().st_size, page_count=1,
        )
        job = job_service.create_and_enqueue(s, d.id, "preprocessing")
        s.commit()
        doc_id, job_id = d.id, job.id

    settings = SimpleNamespace(
        DATA_DIR=tmp_path, OCR_MAX_SIDE_PX=2600, OCR_ENGINE="paddleocr", OCR_PAGE_TIMEOUT_S=180,
        MAX_CONCURRENT_JOBS=1, JOB_BUDGET_S=900, STAGE_MAX_RETRIES=0, CONFIDENCE_THRESHOLD=0.7,
        OLLAMA_MODEL="qwen3:4b-instruct", EXTRACT_TIMEOUT_S=300,
    )
    prompts = PromptRegistry(num_ctx=8192)
    deps = StageDeps(
        ocr_engine=lambda: PaddleOcrEngine(lang="en", isolate_process=True),
        classifier=lambda: OllamaClassifier(client, prompts),
        extractor=lambda: OllamaExtractor(client, prompts),
    )
    runner = JobRunner(test_db.session_factory, settings, executor=make_executor(settings, deps))
    try:
        runner.enqueue(job_id).result(900)
    finally:
        runner.shutdown(wait=True)
        client.close()

    with test_db.session_factory() as s:
        doc = s.get(Document, doc_id)
        job = jobs_repo.get(s, job_id)
        rows = extraction_records_repo.list_by_document(s, doc_id)
        report = {
            "document_type": doc.document_type, "confidence": doc.classification_confidence,
            "status": doc.status, "review_reason": doc.review_reason, "last_error": doc.last_error,
            "extraction_status": [r.extraction_status for r in rows],
            "extracted_json": [r.extracted_json for r in rows], "raw_output": [r.raw_output for r in rows],
        }
    print("LIVE RESULT:", json.dumps(report, indent=2, default=str))
    assert report["document_type"] == "invoice", report
    assert rows and rows[0].raw_output, report
