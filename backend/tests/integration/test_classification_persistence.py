"""Persisting classification results through documents_repo (task 23.2)."""
from app.repositories import documents_repo as repo


def _mk(session):
    return repo.create(
        session, original_filename="f.pdf", file_path="uploads/f.pdf", file_hash="h",
        mime_type="application/pdf", file_size=10,
    )


def test_values_stored(test_db):
    with test_db.session_factory() as s:
        d = _mk(s)
        s.commit()
        repo.set_classification(s, d.id, "invoice", 0.93)
        s.commit()
    with test_db.session_factory() as s:
        got = repo.get(s, d.id)
        assert (got.document_type, got.classification_confidence) == ("invoice", 0.93)


def test_low_confidence_keeps_type_and_confidence(test_db):
    with test_db.session_factory() as s:
        d = _mk(s)
        s.commit()
        repo.set_classification(s, d.id, "receipt", 0.2)
        s.commit()
    with test_db.session_factory() as s:
        got = repo.get(s, d.id)
        assert (got.document_type, got.classification_confidence) == ("receipt", 0.2)


def test_reviewer_override_sets_confidence_null(test_db):
    with test_db.session_factory() as s:
        d = _mk(s)
        s.commit()
        repo.set_classification(s, d.id, "receipt", 0.4)
        repo.set_classification(s, d.id, "contract", None)
        s.commit()
    with test_db.session_factory() as s:
        got = repo.get(s, d.id)
        assert (got.document_type, got.classification_confidence) == ("contract", None)
