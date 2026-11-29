"""GET /api/documents and GET /api/documents/{id} (task 17.1)."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.ocr_result import OcrResult
from app.models.processing_job import ProcessingJob
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from tests.fixtures.db import new_test_db


def _client(tmp_path, db):
    app = create_app(
        Settings(
            _env_file=None, DATABASE_URL="sqlite:///:memory:", OLLAMA_BASE_URL="http://localhost:11434",
            OLLAMA_MODEL="m", EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173",
            QDRANT_LOCAL_PATH=tmp_path / "q", DATA_DIR=tmp_path,
        )
    )
    c = TestClient(app)
    c.__enter__()
    app.state.session_factory = db.session_factory
    return c


def _doc(s, n, minutes=0, **kw):
    s.add(Document(id=f"d{n}", original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}",
                   mime_type="application/pdf", file_size=1,
                   uploaded_at=datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=minutes), **kw))


def test_empty_list(tmp_path):
    c = _client(tmp_path, new_test_db())
    assert c.get("/api/documents").json() == []


def test_list_newest_first_and_hides_internal_fields(tmp_path):
    db = new_test_db()
    with db.session_factory() as s:
        _doc(s, 1, 0)
        _doc(s, 2, 10)
        _doc(s, 3, 5)
        s.commit()
    body = _client(tmp_path, db).get("/api/documents").json()
    assert [d["id"] for d in body] == ["d2", "d3", "d1"]
    assert "file_path" not in body[0] and "file_hash" not in body[0]
    assert body[0]["escalated"] is False


def test_detail_without_sub_records(tmp_path):
    db = new_test_db()
    with db.session_factory() as s:
        _doc(s, 1)
        s.commit()
    r = _client(tmp_path, db).get("/api/documents/d1")
    assert r.status_code == 200
    b = r.json()
    assert b["jobs"] == [] and b["ocr_results"] == [] and b["validation_results"] == []
    assert b["extraction"] is None and b["review"] is None
    assert "file_path" not in b and "file_hash" not in b


def test_detail_with_sub_records_sorted_and_boxes_flag(tmp_path):
    db = new_test_db()
    with db.session_factory() as s:
        _doc(s, 1, status="FAILED", failed_stage="ocr", last_error="boom")
        s.flush()
        for page, status, err in ((3, "completed", None), (1, "failed", "bad page"), (2, "completed", None)):
            s.add(OcrResult(id=f"o{page}", document_id="d1", page_number=page, ocr_engine="e", status=status,
                            extracted_text="" if err else f"t{page}", error_details=err,
                            bounding_boxes=[{"box": [[0, 0]] * 4, "text": "x", "confidence": 0.9}]))
        s.add(ProcessingJob(id="j1", document_id="d1", start_stage="preprocessing", status="failed"))
        s.add(ExtractionRecord(id="x1", document_id="d1", document_type="invoice", extracted_json={"a": 1},
                               extraction_model="m", extraction_status="succeeded"))
        s.add(ValidationResult(id="v1", document_id="d1", validation_rule="r", result="pass", details="ok"))
        s.add(ReviewRecord(id="r1", document_id="d1", reviewer_status="approved"))
        s.commit()
    c = _client(tmp_path, db)
    b = c.get("/api/documents/d1").json()
    assert [p["page_number"] for p in b["ocr_results"]] == [1, 2, 3]
    assert b["ocr_results"][0]["status"] == "failed" and b["ocr_results"][0]["error"] == "bad page"
    assert all("bounding_boxes" not in p for p in b["ocr_results"])
    assert b["failed_stage"] == "ocr" and b["last_error"] == "boom"
    assert [j["id"] for j in b["jobs"]] == ["j1"]
    assert b["extraction"]["extracted_json"] == {"a": 1}
    assert b["validation_results"][0]["validation_rule"] == "r"
    assert b["review"]["reviewer_status"] == "approved"
    with_boxes = c.get("/api/documents/d1?include_boxes=true").json()
    assert with_boxes["ocr_results"][0]["bounding_boxes"][0]["text"] == "x"


def test_detail_404_envelope(tmp_path):
    r = _client(tmp_path, new_test_db()).get("/api/documents/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
