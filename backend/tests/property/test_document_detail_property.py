"""Property 4: document detail reflects presence of sub-records accurately (task 17.3)."""
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from app.config import Settings
from app.main import create_app
from app.models.document import INDEX_STATUSES, Document
from app.models.extraction_record import ExtractionRecord
from app.models.ocr_result import OcrResult
from app.models.processing_job import ProcessingJob
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_BASE = datetime(2025, 1, 1, tzinfo=timezone.utc)
_minutes = st.lists(st.integers(0, 500), max_size=4, unique=True)

_scenario = st.fixed_dictionaries(
    {
        "pages": st.lists(st.integers(1, 8), max_size=5, unique=True),
        "jobs": _minutes,
        "extractions": _minutes,
        "validations": st.integers(0, 4),
        "reviews": _minutes,
        "escalated": st.booleans(),
        "index_status": st.sampled_from(INDEX_STATUSES),
        "failed": st.booleans(),
    }
)


# Feature: documind-ai, Property 4: Document detail reflects presence of sub-records accurately
# **Validates: Requirements 2.3, 2.4**
@settings(max_examples=100, deadline=None)
@given(sc=_scenario)
def test_document_detail_reflects_present_sub_records(sc):
    db = new_test_db()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        extra = {"status": "FAILED", "failed_stage": "ocr", "last_error": "boom"} if sc["failed"] else {}
        with db.session_factory() as s:
            for d in ("d1", "other"):
                s.add(Document(id=d, original_filename=f"{d}.pdf", file_path=f"u/{d}.pdf", file_hash=f"h{d}",
                               mime_type="application/pdf", file_size=1, escalated=int(sc["escalated"]),
                               index_status=sc["index_status"], **(extra if d == "d1" else {})))
            s.flush()
            for d in ("d1", "other"):  # "other" holds noise that must never leak into d1
                for p in sc["pages"]:
                    s.add(OcrResult(id=f"o{d}{p}", document_id=d, page_number=p, ocr_engine="e",
                                    status="completed", extracted_text=f"t{p}",
                                    bounding_boxes=[{"box": [[0, 0]] * 4, "text": "x", "confidence": 0.9}]))
                for m in sc["extractions"]:
                    s.add(ExtractionRecord(id=f"x{d}{m}", document_id=d, document_type="invoice",
                                           extracted_json={"m": m}, extraction_model="m",
                                           extraction_status="succeeded", created_at=_BASE + timedelta(minutes=m)))
                for m in sc["reviews"]:
                    s.add(ReviewRecord(id=f"r{d}{m}", document_id=d, reviewer_status="approved",
                                       reviewed_at=_BASE + timedelta(minutes=m)))
                for m in sc["jobs"]:
                    s.add(ProcessingJob(id=f"j{d}{m}", document_id=d, start_stage="preprocessing",
                                        status="succeeded", created_at=_BASE + timedelta(minutes=m)))
                for i in range(sc["validations"]):
                    s.add(ValidationResult(id=f"v{d}{i}", document_id=d, validation_rule=f"r{i}",
                                           result="pass", details="ok"))
            s.commit()

        app = create_app(
            Settings(
                _env_file=None,
                DATABASE_URL="sqlite:///:memory:",
                OLLAMA_BASE_URL="http://localhost:11434",
                OLLAMA_MODEL="m",
                EMBEDDING_MODEL="e",
                CORS_ALLOWED_ORIGINS="http://localhost:5173",
                QDRANT_LOCAL_PATH=tmp_path / "q",
                DATA_DIR=tmp_path,
            )
        )
        with TestClient(app) as client:
            app.state.session_factory = db.session_factory
            r = client.get("/api/documents/d1")
            r_boxes = client.get("/api/documents/d1?include_boxes=true")

    assert r.status_code == 200
    b = r.json()
    assert [p["page_number"] for p in b["ocr_results"]] == sorted(sc["pages"])
    assert all("bounding_boxes" not in p for p in b["ocr_results"])
    assert {j["id"] for j in b["jobs"]} == {f"jd1{m}" for m in sc["jobs"]}
    assert len(b["validation_results"]) == sc["validations"]
    if sc["extractions"]:
        assert b["extraction"]["id"] == f"xd1{max(sc['extractions'])}"
    else:
        assert b["extraction"] is None
    if sc["reviews"]:
        assert b["review"]["id"] == f"rd1{max(sc['reviews'])}"
    else:
        assert b["review"] is None
    assert b["status"] == ("FAILED" if sc["failed"] else "PENDING")
    assert b["failed_stage"] == ("ocr" if sc["failed"] else None)
    assert b["last_error"] == ("boom" if sc["failed"] else None)
    assert b["escalated"] is sc["escalated"]
    assert b["index_status"] == sc["index_status"]

    bb = r_boxes.json()["ocr_results"]
    assert len(bb) == len(sc["pages"])
    assert all(p["bounding_boxes"][0]["text"] == "x" for p in bb)
