"""Extraction service (task 24.5): each outcome, file rules, record kept on file-save failure."""
import json

import pytest

from app.core.errors import LlmUnavailableError
from app.repositories import documents_repo, extraction_records_repo, jobs_repo
from app.services import extraction_service
from app.services.ai.extract import OllamaExtractor
from app.services.ai.prompts.registry import PromptRegistry
from app.services.extraction_service import record_unavailable, run_extraction
from tests.fixtures.fakes import FakeOllamaClient

VALID = {"vendor_name": "Acme", "invoice_number": "A-1", "invoice_date": "2024-03-01", "total_amount": "10.50"}


def _setup(s):
    d = documents_repo.create(
        s, original_filename="f.pdf", file_path="u/1.pdf", file_hash="h1", mime_type="application/pdf", file_size=1
    )
    j = jobs_repo.create(s, document_id=d.id, start_stage="extraction")
    s.commit()
    return d.id, j.id


def _run(s, doc_id, job_id, responses, tmp_path):
    ex = OllamaExtractor(FakeOllamaClient(responses), PromptRegistry(8192))
    res = run_extraction(
        s, document_id=doc_id, text="Invoice", document_type="invoice", extractor=ex, model="m",
        data_dir=tmp_path, timeout_s=120, job_id=job_id,
    )
    s.commit()
    return res


def _file(tmp_path, doc_id):
    return tmp_path / "extracted" / f"{doc_id}.json"


def test_succeeded_stores_record_and_file(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        res = _run(s, doc_id, job_id, [VALID], tmp_path)
        assert (res.status, res.file_saved) == ("succeeded", True)
        rec = extraction_records_repo.latest(s, doc_id)
        assert rec.extraction_status == "succeeded" and rec.extracted_json == VALID and rec.raw_output
    assert json.loads(_file(tmp_path, doc_id).read_text(encoding="utf-8")) == VALID


def test_invalid_stores_record_without_file(test_db, tmp_path):
    bad = {**VALID, "invoice_date": "31/02/2024"}
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        res = _run(s, doc_id, job_id, [bad], tmp_path)
        rec = extraction_records_repo.latest(s, doc_id)
        assert res.status == "invalid" and rec.extracted_json == bad and rec.error_details
    assert not _file(tmp_path, doc_id).exists()


def test_non_json_stores_failed_record_with_raw_output_and_no_file(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        res = _run(s, doc_id, job_id, ["not json"], tmp_path)
        rec = extraction_records_repo.latest(s, doc_id)
        assert res.status == "failed" and rec.extracted_json is None and rec.raw_output == "not json"
    assert not _file(tmp_path, doc_id).exists()


def test_each_attempt_adds_a_row(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        _run(s, doc_id, job_id, ["x"], tmp_path)
        _run(s, doc_id, job_id, [VALID], tmp_path)
        assert [r.extraction_status for r in extraction_records_repo.list_by_document(s, doc_id)] == [
            "failed", "succeeded",
        ]


def test_llm_unavailable_raises_then_failed_record_stored(test_db, tmp_path):
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        with pytest.raises(LlmUnavailableError):
            _run(s, doc_id, job_id, [LlmUnavailableError("timed out")], tmp_path)
        assert extraction_records_repo.latest(s, doc_id) is None
        res = record_unavailable(s, document_id=doc_id, document_type="invoice", model="m", error="timed out")
        s.commit()
        rec = extraction_records_repo.latest(s, doc_id)
        assert res.status == "failed" and rec.extraction_status == "failed"
        assert rec.error_details == "timed out" and rec.extracted_json is None
    assert not _file(tmp_path, doc_id).exists()


def test_file_save_failure_keeps_record_and_notes_it_on_job(test_db, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(extraction_service, "save_extracted_file", boom)
    with test_db.session_factory() as s:
        doc_id, job_id = _setup(s)
        res = _run(s, doc_id, job_id, [VALID], tmp_path)
        assert res.status == "succeeded" and not res.file_saved and "disk full" in res.file_error
        assert extraction_records_repo.latest(s, doc_id).extraction_status == "succeeded"
        assert "disk full" in jobs_repo.get(s, job_id).error_details
    assert not _file(tmp_path, doc_id).exists()
