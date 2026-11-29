"""Property 39: SQL-metacharacter values never corrupt a query (Req 22.7, 10.9)."""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

from app.models.document import Document
from app.models.review_record import ReviewRecord
from app.models.validation_result import ValidationResult
from app.repositories import documents_repo, review_records_repo, validation_results_repo
from tests.fixtures.db import new_test_db

pytestmark = pytest.mark.property

_FRAGMENTS = st.sampled_from(
    [
        "'", '"', "%", "_", ";", "--", "/*", "*/", "\\", "OR 1=1", "' OR '1'='1", "'; DROP TABLE documents;--",
        "\u00e9\u4e2d\u6587\U0001F600", "\n", "\t", "[", "]", "?", ":name", "%s", "{}",
    ]
)
_PLAIN = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"), max_size=30
)
meta_text = st.lists(st.one_of(_FRAGMENTS, _PLAIN), min_size=1, max_size=6).map("".join)

SENTINEL_ID = "sentinel-id"
SENTINEL_HASH = "sentinel-hash"
SENTINEL_NAME = "sentinel'; DROP TABLE documents;--.pdf"


def _snapshot(doc: Document) -> tuple:
    return (
        doc.id, doc.original_filename, doc.file_path, doc.file_hash, doc.mime_type,
        doc.file_size, doc.status, doc.uploaded_at,
    )


# Feature: documind-ai, Property 39: SQL-metacharacter values never corrupt a query
@settings(max_examples=100, deadline=None)
@given(
    filenames=st.lists(meta_text, min_size=1, max_size=3),
    id_text=meta_text,
    hash_text=meta_text,
    corrected=meta_text,
    reason=meta_text,
    details=meta_text,
)
def test_sql_metacharacter_values_round_trip(filenames, id_text, hash_text, corrected, reason, details):
    db = new_test_db()
    try:
        with db.session_factory() as s:
            documents_repo.create(
                s, original_filename=SENTINEL_NAME, file_path="uploads/sentinel.pdf",
                file_hash=SENTINEL_HASH, mime_type="application/pdf", file_size=1, id=SENTINEL_ID,
            )
            s.commit()
            before = _snapshot(documents_repo.get(s, SENTINEL_ID))

        with db.session_factory() as s:
            docs = []
            for i, name in enumerate(filenames):
                docs.append(
                    documents_repo.create(
                        s, original_filename=name, file_path=f"uploads/{i}.pdf",
                        file_hash=f"{hash_text}#{i}", mime_type="application/pdf", file_size=10 + i,
                        id=f"{id_text}#{i}",
                    )
                )
            target = docs[0]
            review_records_repo.create(
                s, document_id=target.id, reviewer_status="corrected",
                corrected_json={"field": corrected, corrected: [corrected]},
                acknowledgements=[{"rule": reason, "reason": reason}], reviewer_id=reason,
            )
            validation_results_repo.replace_for_document(
                s, target.id,
                [{"validation_rule": details, "result": "fail", "details": details[:1000]}],
            )
            s.commit()

        with db.session_factory() as s:
            for i, name in enumerate(filenames):
                got = documents_repo.get(s, f"{id_text}#{i}")
                assert got is not None and got.original_filename == name
                assert got.file_hash == f"{hash_text}#{i}"
                by_hash = documents_repo.get_by_hash(s, f"{hash_text}#{i}")
                assert by_hash is not None and by_hash.id == f"{id_text}#{i}"
            listed = documents_repo.list_by_uploaded_desc(s)
            assert len(listed) == len(filenames) + 1
            assert sorted(d.original_filename for d in listed) == sorted([*filenames, SENTINEL_NAME])
            assert s.scalar(select(func.count()).select_from(Document)) == len(filenames) + 1

            rec = review_records_repo.latest(s, target_id := f"{id_text}#0")
            assert rec is not None
            assert rec.corrected_json == {"field": corrected, corrected: [corrected]}
            assert rec.acknowledgements == [{"rule": reason, "reason": reason}]
            assert rec.reviewer_id == reason
            assert s.scalar(select(func.count()).select_from(ReviewRecord)) == 1

            vr = validation_results_repo.list_by_document(s, target_id)
            assert len(vr) == 1
            assert vr[0].validation_rule == details and vr[0].details == details[:1000]
            assert s.scalar(select(func.count()).select_from(ValidationResult)) == 1

            # The sentinel row is unchanged and has no related rows.
            assert _snapshot(documents_repo.get(s, SENTINEL_ID)) == before
            assert documents_repo.get_by_hash(s, SENTINEL_HASH).id == SENTINEL_ID
            assert review_records_repo.latest(s, SENTINEL_ID) is None
            assert validation_results_repo.list_by_document(s, SENTINEL_ID) == []
    finally:
        db.engine.dispose()
