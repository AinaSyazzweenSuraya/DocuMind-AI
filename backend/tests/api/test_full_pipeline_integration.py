"""Full pipeline through the real API with fakes for every stage (task 39.7; Req 9.1, 14.13, 23.6, 20.1).

Upload -> preprocessing -> OCR -> indexing -> classification -> extraction -> validation -> decision,
then search, review (no re-index), OCR re-run (reset + re-index) and delete (chunks, FTS, vectors).
"""
import io
import json
import time

import pypdfium2 as pdfium
import pytest
from alembic import command as alembic_command
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from app.repositories import document_chunks_repo
from app.services.ai.classify import ClassificationResult
from app.services.ai.validate import ValidationRuleResult
from tests.fixtures.db import make_alembic_config
from app.services.ai.extract import ExtractionOutcome
from tests.fixtures.fakes import FakeClassifier, FakeExtractor, FakeOcrEngine, FakeValidator, pipeline_stages

INVOICE = {
    "invoice_number": "INV-1", "invoice_date": "2024-01-31", "vendor_name": "Acme",
    "total_amount": "10.00", "currency": "USD",
}

TERMINAL = {"NEEDS_REVIEW", "COMPLETED", "FAILED"}
OLD_TEXT = "alpha invoice total due"
NEW_TEXT = "zeta receipt coffee beans"


def _pdf(pages=1):
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.fixture
def build(tmp_path):
    made = []

    def _build(validator=None):
        url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
        eng = create_db_engine(url, 5000)
        with eng.connect() as conn:
            alembic_command.upgrade(make_alembic_config(conn), "head")
            conn.commit()
        eng.dispose()
        settings = Settings(
            _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
            DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
        )
        ocr = FakeOcrEngine(default_text=OLD_TEXT)
        stages = pipeline_stages(
            ocr, classifier=FakeClassifier(ClassificationResult("invoice", 0.9)),
            extractor=FakeExtractor(ExtractionOutcome(json.dumps(INVOICE), dict(INVOICE), "succeeded")),
            validator=validator or FakeValidator(),
        )
        app = create_app(settings, stages=stages)
        c = TestClient(app, raise_server_exceptions=False)
        c.__enter__()
        made.append((c, app))
        return c, app, ocr, stages

    yield _build
    for c, app in made:
        app.state.jobs.shutdown(wait=True)
        c.__exit__(None, None, None)


def _wait(app, doc_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with app.state.session_factory() as s:
            d = s.get(Document, doc_id)
            if d.status in TERMINAL:
                return d.status
        time.sleep(0.05)
    raise AssertionError("document did not reach a terminal status")


def _upload(c, app):
    r = c.post("/api/documents/upload", files={"file": ("a.pdf", _pdf())})
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    return doc_id, _wait(app, doc_id)


def _chunks(app, doc_id):
    with app.state.session_factory() as s:
        return [(c.id, c.chunk_index, c.chunk_text) for c in document_chunks_repo.list_by_document(s, doc_id)]


def _index_status(app, doc_id):
    with app.state.session_factory() as s:
        return s.get(Document, doc_id).index_status


def _fts_rows(app):
    with app.state.session_factory() as s:
        return s.execute(text("SELECT COUNT(*) FROM chunks_fts_docsize")).scalar()


def _search(c, query, mode):
    r = c.post("/api/search", json={"query": query, "mode": mode})
    assert r.status_code == 200, r.text
    return r.json()


def test_clean_invoice_completes_indexed_and_is_found_in_every_mode(build):
    c, app, _, stages = build()
    doc_id, status = _upload(c, app)
    assert status == "COMPLETED"
    assert _index_status(app, doc_id) == "indexed"
    chunks = _chunks(app, doc_id)
    assert chunks and all(OLD_TEXT in t or t in OLD_TEXT for _, _, t in chunks)
    assert len(stages.vector_store.points) == len(chunks)
    for mode in ("keyword", "semantic", "hybrid"):
        hits = _search(c, "invoice", mode)
        assert hits and hits[0]["document_id"] == doc_id and hits[0]["original_filename"] == "a.pdf", mode
    assert _search(c, "zzzqqq", "keyword") == []


def test_failing_rule_needs_review_with_document_already_indexed(build):
    c, app, _, _ = build(FakeValidator([ValidationRuleResult("total_check", False, "bad total")]))
    doc_id, status = _upload(c, app)
    assert status == "NEEDS_REVIEW"
    assert _index_status(app, doc_id) == "indexed"
    assert _chunks(app, doc_id)
    assert _search(c, "invoice", "hybrid")[0]["document_id"] == doc_id


def test_review_approve_does_not_reindex(build):
    c, app, _, stages = build(FakeValidator([ValidationRuleResult("total_check", False, "bad total")]))
    doc_id, status = _upload(c, app)
    assert status == "NEEDS_REVIEW"
    before_chunks = _chunks(app, doc_id)
    before_points = dict(stages.vector_store.points)
    embed_calls = len(stages.embedder.calls)

    r = c.post(f"/api/documents/{doc_id}/review", json={"reviewer_status": "approved"})
    assert r.status_code == 200, r.text

    assert _chunks(app, doc_id) == before_chunks
    assert stages.vector_store.points.keys() == before_points.keys()
    assert all(stages.vector_store.points[k].vector == v.vector for k, v in before_points.items())
    assert len(stages.embedder.calls) == embed_calls
    assert _index_status(app, doc_id) == "indexed"


def test_ocr_rerun_resets_and_reindexes(build):
    c, app, ocr, stages = build(FakeValidator([ValidationRuleResult("total_check", False, "bad")]))
    doc_id, status = _upload(c, app)
    assert status == "NEEDS_REVIEW"
    old_ids = {cid for cid, _, _ in _chunks(app, doc_id)}
    assert _search(c, "invoice", "keyword")

    ocr.default_text = NEW_TEXT
    r = c.post(f"/api/documents/{doc_id}/ocr")
    assert r.status_code == 202, r.text
    assert _wait(app, doc_id) == "NEEDS_REVIEW"

    chunks = _chunks(app, doc_id)
    assert chunks and all("zeta" in t for _, _, t in chunks)
    assert not old_ids & {cid for cid, _, _ in chunks}
    assert _index_status(app, doc_id) == "indexed"
    assert _fts_rows(app) == len(chunks)
    assert {p.payload["chunk_text"] for p in stages.vector_store.points.values()} == {t for _, _, t in chunks}
    assert _search(c, "invoice", "keyword") == []
    assert _search(c, "coffee", "keyword")[0]["document_id"] == doc_id
    assert _search(c, "coffee", "semantic")[0]["document_id"] == doc_id


def test_delete_removes_chunks_fts_rows_and_vectors(build):
    c, app, _, stages = build()
    doc_id, status = _upload(c, app)
    assert status == "COMPLETED"
    assert _chunks(app, doc_id) and _fts_rows(app) > 0 and stages.vector_store.points

    assert c.delete(f"/api/documents/{doc_id}").status_code == 204

    assert _chunks(app, doc_id) == []
    assert _fts_rows(app) == 0
    assert stages.vector_store.points == {}
    for mode in ("keyword", "semantic", "hybrid"):
        assert _search(c, "invoice", mode) == [], mode
