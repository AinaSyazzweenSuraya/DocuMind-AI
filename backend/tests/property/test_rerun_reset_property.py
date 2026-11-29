"""Property 48: re-running OCR resets downstream data completely (task 16.14)."""
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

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
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import InMemoryVectorStore

pytestmark = pytest.mark.property


def _counts(s, doc_id):
    return (
        len(ocr_results_repo.list_by_document(s, doc_id)),
        len(extraction_records_repo.list_by_document(s, doc_id)),
        len(validation_results_repo.list_by_document(s, doc_id)),
        len(document_chunks_repo.list_by_document(s, doc_id)),
    )


# Feature: documind-ai, Property 48: Re-running OCR resets downstream data completely
# **Validates: Requirements 23.6, 9.8**
@settings(max_examples=100, deadline=None)
@given(
    pages=st.integers(1, 4),
    extractions=st.integers(1, 3),
    validations=st.integers(1, 4),
    chunks=st.integers(1, 5),
    vectors=st.integers(1, 5),
    reviews=st.integers(0, 2),
    keep_images=st.booleans(),
    new_text=st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=0x24F), max_size=20),
)
def test_rerun_resets_downstream_completely(pages, extractions, validations, chunks, vectors, reviews, keep_images, new_text):
    db = new_test_db()
    vs = InMemoryVectorStore()
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        with db.session_factory() as s:
            def make(name):
                d = documents_repo.create(
                    s, original_filename=name, file_path=f"uploads/{name}", file_hash=name,
                    mime_type="application/pdf", file_size=1,
                )
                for p in range(1, pages + 1):
                    ocr_results_repo.upsert_page(
                        s, document_id=d.id, page_number=p, ocr_engine="fake", status="completed", extracted_text="old"
                    )
                for _ in range(extractions):
                    extraction_records_repo.create(
                        s, document_id=d.id, document_type="invoice", extraction_model="m",
                        extraction_status="succeeded", extracted_json={},
                    )
                validation_results_repo.replace_for_document(
                    s, d.id, [{"validation_rule": f"r{i}", "result": "pass", "details": "d"} for i in range(validations)]
                )
                document_chunks_repo.bulk_insert(
                    s, d.id, [{"page_number": 1, "chunk_text": f"c{i}", "chunk_index": i} for i in range(chunks)]
                )
                vs.upsert([VectorPoint(f"{d.id}-{i}", [1.0, 0.0], {"document_id": d.id}) for i in range(vectors)])
                documents_repo.set_index_status(s, d.id, "indexed")
                (data / "processed" / d.id).mkdir(parents=True)
                (data / "processed" / d.id / "1_ocr.png").write_bytes(b"png")
                (data / "extracted").mkdir(exist_ok=True)
                (data / "extracted" / f"{d.id}.json").write_text("{}")
                return d

            d, other = make("a.pdf"), make("b.pdf")
            for _ in range(reviews):
                review_records_repo.create(s, document_id=d.id, reviewer_status="approved")
            (data / "uploads").mkdir()
            (data / "uploads" / "a.pdf").write_bytes(b"orig")
            s.commit()
            other_counts = _counts(s, other.id)

            reset_downstream(s, d.id, keep_page_images=keep_images, vector_store=vs, data_dir=data)
            # new OCR results are stored after the reset
            for p in range(1, pages + 1):
                ocr_results_repo.upsert_page(
                    s, document_id=d.id, page_number=p, ocr_engine="fake", status="completed", extracted_text=new_text
                )
            s.commit()

            ocr = ocr_results_repo.list_by_document(s, d.id)
            assert [r.page_number for r in ocr] == list(range(1, pages + 1))
            assert all(r.extracted_text == new_text for r in ocr)
            assert _counts(s, d.id)[1:] == (0, 0, 0)
            assert not any(p.payload.get("document_id") == d.id for p in vs.points.values())
            assert documents_repo.get(s, d.id).index_status == "not_indexed"
            # other documents, reviews and the original upload are untouched
            assert _counts(s, other.id) == other_counts
            assert sum(1 for p in vs.points.values() if p.payload.get("document_id") == other.id) == vectors
            assert (review_records_repo.latest(s, d.id) is not None) == (reviews > 0)
            assert (data / "uploads" / "a.pdf").read_bytes() == b"orig"
            assert (data / "processed" / d.id).exists() is keep_images
            assert not (data / "extracted" / f"{d.id}.json").exists()
            assert (data / "extracted" / f"{other.id}.json").exists()
