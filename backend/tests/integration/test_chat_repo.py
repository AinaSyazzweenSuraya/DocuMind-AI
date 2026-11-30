"""Chat tables, migration 0009 and chat_repo (task 44.1)."""
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.db.session import Base
from app.repositories import chat_repo, documents_repo
TABLES = {"chat_conversations", "chat_messages", "chat_citations"}
def _doc(s, n=1):
    return documents_repo.create(
        s, original_filename=f"f{n}.pdf", file_path=f"u/{n}.pdf", file_hash=f"h{n}", mime_type="application/pdf", file_size=1
    )
def _cit(doc, page=1):
    return {"document_id": doc.id, "original_filename": doc.original_filename, "page_number": page}
def test_migration_matches_model(test_db):
    def inc(o, n, t, r, cmp):  # noqa: ANN001
        if t == "table":
            return n in TABLES
        return getattr(getattr(o, "table", None), "name", None) in TABLES
    with test_db.engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"include_object": inc}), Base.metadata)
    assert diff == []
def test_create_and_list(test_db):
    with test_db.session_factory() as s:
        d1, d2 = _doc(s, 1), _doc(s, 2)
        conv = chat_repo.create_conversation(s)
        user, asst = chat_repo.add_message_pair(s, conv.id, "q?", "a.", [_cit(d1, 2), _cit(d2, 3)])
        s.commit()
        hist = chat_repo.list_history(s, conv.id)
        assert [(m.role, m.content) for m, _ in hist] == [("user", "q?"), ("assistant", "a.")]
        assert hist[0][1] == []
        assert [(c.original_filename, c.page_number) for c in hist[1][1]] == [("f1.pdf", 2), ("f2.pdf", 3)]
        assert chat_repo.latest_conversation(s).id == conv.id
def test_history_is_chronological_across_pairs(test_db):
    with test_db.session_factory() as s:
        conv = chat_repo.create_conversation(s)
        for i in range(3):
            chat_repo.add_message_pair(s, conv.id, f"q{i}", f"a{i}")
        s.commit()
        assert [m.content for m in chat_repo.list_messages(s, conv.id)] == ["q0", "a0", "q1", "a1", "q2", "a2"]
def test_document_delete_cascades_to_citations_only(test_db):
    with test_db.session_factory() as s:
        d1, d2 = _doc(s, 1), _doc(s, 2)
        conv = chat_repo.create_conversation(s)
        _, asst = chat_repo.add_message_pair(s, conv.id, "q", "a", [_cit(d1), _cit(d2)])
        s.commit()
        s.execute(text("DELETE FROM documents WHERE id = :i"), {"i": d1.id})
        s.commit()
        assert [c.document_id for c in chat_repo.list_citations(s, asst.id)] == [d2.id]
        assert len(chat_repo.list_messages(s, conv.id)) == 2
def test_constraints(test_db):
    with test_db.session_factory() as s:
        d = _doc(s)
        conv = chat_repo.create_conversation(s)
        s.commit()
        with pytest.raises(IntegrityError):
            s.execute(
                text("INSERT INTO chat_messages (id, conversation_id, role, content, created_at)"
                     " VALUES ('m', :c, 'system', 'x', '2025-01-01')"),
                {"c": conv.id},
            )
        s.rollback()
        _, asst = chat_repo.add_message_pair(s, conv.id, "q", "a")
        with pytest.raises(IntegrityError):
            chat_repo.add_message_pair(s, conv.id, "q", "a", [_cit(d, 0)])
