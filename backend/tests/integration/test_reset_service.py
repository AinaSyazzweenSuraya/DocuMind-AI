"""reset_downstream (task 16.6): integration with InMemoryVectorStore and a temp DATA_DIR."""
import pytest
from app.repositories import (
    document_chunks_repo,
    documents_repo,
    extraction_records_repo,
    ocr_results_repo,
    review_records_repo,
    validation_results_repo,
)
from app.services.ai.retrieve import VectorPoint
from app.services.reset_service import reset_downstream
from tests.fixtures.fakes import InMemoryVectorStore


def _seed(s, data_dir, vs):
    d = documents_repo.create(
        s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash="h1", mime_type="application/pdf", file_size=1
    )
    other = documents_repo.create(
        s, original_filename="b.pdf", file_path="uploads/b.pdf", file_hash="h2", mime_type="application/pdf", file_size=1
    )
    for doc in (d, other):
        ocr_results_repo.upsert_page(s, document_id=doc.id, page_number=1, ocr_engine="fake", status="completed", extracted_text="x")
        extraction_records_repo.create(
            s, document_id=doc.id, document_type="invoice", extraction_model="m", extraction_status="succeeded", extracted_json={}
        )
        validation_results_repo.replace_for_document(s, doc.id, [{"validation_rule": "r", "result": "pass", "details": "d"}])
        document_chunks_repo.bulk_insert(s, doc.id, [{"page_number": 1, "chunk_text": "hello", "chunk_index": 0}])
        vs.upsert([VectorPoint(f"p-{doc.id}", [1.0, 0.0], {"document_id": doc.id})])
    review_records_repo.create(s, document_id=d.id, reviewer_status="approved")
    documents_repo.set_index_status(s, d.id, "indexed")
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "a.pdf").write_bytes(b"orig")
    for doc in (d, other):
        (data_dir / "processed" / doc.id).mkdir(parents=True)
        (data_dir / "processed" / doc.id / "1_ocr.png").write_bytes(b"png")
    (data_dir / "extracted").mkdir()
    for doc in (d, other):
        (data_dir / "extracted" / f"{doc.id}.json").write_text("{}")
    s.commit()
    return d, other


def _counts(s, doc_id):
    return (
        len(ocr_results_repo.list_by_document(s, doc_id)),
        len(extraction_records_repo.list_by_document(s, doc_id)),
        len(validation_results_repo.list_by_document(s, doc_id)),
        len(document_chunks_repo.list_by_document(s, doc_id)),
    )


@pytest.mark.parametrize("keep", [False, True])
def test_reset_removes_downstream_and_keeps_reviews_and_upload(test_db, tmp_path, keep):
    vs = InMemoryVectorStore()
    with test_db.session_factory() as s:
        d, other = _seed(s, tmp_path, vs)
        reset_downstream(s, d.id, keep_page_images=keep, vector_store=vs, data_dir=tmp_path)
        s.commit()
        assert _counts(s, d.id) == (0, 0, 0, 0)
        assert _counts(s, other.id) == (1, 1, 1, 1)
        assert set(vs.points) == {f"p-{other.id}"}
        assert documents_repo.get(s, d.id).index_status == "not_indexed"
        assert review_records_repo.latest(s, d.id) is not None
        assert (tmp_path / "uploads" / "a.pdf").read_bytes() == b"orig"
        assert (tmp_path / "processed" / d.id).exists() is keep
        assert (tmp_path / "processed" / other.id / "1_ocr.png").exists()
        assert not (tmp_path / "extracted" / f"{d.id}.json").exists()
        assert (tmp_path / "extracted" / f"{other.id}.json").exists()


def test_vector_store_failure_raises_and_leaves_state_untouched(test_db, tmp_path):
    vs = InMemoryVectorStore()
    with test_db.session_factory() as s:
        d, _ = _seed(s, tmp_path, vs)
        vs.fail_with = RuntimeError("qdrant down")
        with pytest.raises(RuntimeError, match="qdrant down"):
            reset_downstream(s, d.id, vector_store=vs, data_dir=tmp_path)
        s.rollback()
        assert _counts(s, d.id) == (1, 1, 1, 1)
        assert (tmp_path / "processed" / d.id).exists()
