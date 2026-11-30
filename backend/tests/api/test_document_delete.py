"""DELETE /api/documents/{id} (task 17.5; design 8.4)."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.models.document import Document
from app.models.processing_job import ProcessingJob
from app.services import document_service, job_service
from tests.api.test_ocr_and_job_endpoints import _pdf, _set_status, _uploaded, ctx  # noqa: F401
from tests.fixtures.fakes import FakeEmbedder, FakeOcrEngine


class RecordingVectors:
    def __init__(self):
        self.deleted: list[str] = []
        self.fail = False
        self.points = []

    def upsert(self, points):
        self.points.extend(points)

    def delete_document(self, document_id):
        if self.fail:
            raise RuntimeError("vector store down")
        self.deleted.append(document_id)


def _build(ctx, vectors):  # noqa: F811
    c, factory = ctx(FakeOcrEngine(default_text="hi"))
    c.app.state.stages = SimpleNamespace(
        ocr=c.app.state.stages.ocr, classifier=c.app.state.stages.classifier, vector_store=vectors,
        embedder=FakeEmbedder(),
    )
    doc_id = _uploaded(c, factory)
    data = Path(c.app.state.settings.DATA_DIR)
    (data / "extracted").mkdir(exist_ok=True)
    (data / "extracted" / f"{doc_id}.json").write_text("{}", encoding="utf-8")
    with factory() as s:
        upload = data / s.get(Document, doc_id).file_path
    vectors.deleted.clear()  # the pipeline's own reset also calls the store
    return c, factory, doc_id, data, upload


def test_delete_success_removes_everything_then_404(ctx):  # noqa: F811
    vectors = RecordingVectors()
    c, factory, doc_id, data, upload = _build(ctx, vectors)
    assert upload.exists() and (data / "processed" / doc_id).exists()
    assert c.delete(f"/api/documents/{doc_id}").status_code == 204
    assert vectors.deleted == [doc_id]
    assert not upload.exists()
    assert not (data / "processed" / doc_id).exists()
    assert not (data / "extracted" / f"{doc_id}.json").exists()
    assert c.get(f"/api/documents/{doc_id}").status_code == 404
    assert doc_id not in [d["id"] for d in c.get("/api/documents").json()]
    assert c.delete(f"/api/documents/{doc_id}").status_code == 404


def test_delete_removes_queued_job_via_cascade(ctx):  # noqa: F811
    c, factory, doc_id, *_ = _build(ctx, RecordingVectors())
    with factory() as s:
        job_service.create_and_enqueue(s, doc_id, "ocr")
        s.commit()
        assert s.query(ProcessingJob).filter_by(document_id=doc_id, status="queued").count() == 1
    assert c.delete(f"/api/documents/{doc_id}").status_code == 204
    with factory() as s:
        assert s.query(ProcessingJob).filter_by(document_id=doc_id).count() == 0


@pytest.mark.parametrize("part", ["vectors", "uploads", "processed", "extracted"])
def test_each_part_failing_keeps_row_then_retry_succeeds(ctx, monkeypatch, part):  # noqa: F811
    vectors = RecordingVectors()
    c, factory, doc_id, data, upload = _build(ctx, vectors)
    if part == "vectors":
        vectors.fail = True
    else:
        def boom(*a, **k):
            raise OSError("disk locked")

        monkeypatch.setattr(document_service, f"_remove_{'upload' if part == 'uploads' else part}", boom)
    r = c.delete(f"/api/documents/{doc_id}")
    assert r.status_code == 500
    err = r.json()["error"]
    assert err["code"] == "DELETE_PARTIAL_FAILURE"
    assert list(err["fields"]) == [part]
    assert str(data) not in r.text
    with factory() as s:
        assert s.get(Document, doc_id) is not None
    assert c.get(f"/api/documents/{doc_id}").status_code == 200

    vectors.fail = False
    monkeypatch.undo()
    assert c.delete(f"/api/documents/{doc_id}").status_code == 204
    assert c.get(f"/api/documents/{doc_id}").status_code == 404
    assert not upload.exists()


def test_delete_processing_is_409_and_changes_nothing(ctx):  # noqa: F811
    vectors = RecordingVectors()
    c, factory, doc_id, data, upload = _build(ctx, vectors)
    _set_status(factory, doc_id, "PROCESSING")
    r = c.delete(f"/api/documents/{doc_id}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT" and "PROCESSING" in r.text
    assert vectors.deleted == []
    assert upload.exists() and (data / "processed" / doc_id).exists()
    assert (data / "extracted" / f"{doc_id}.json").exists()
    with factory() as s:
        assert s.get(Document, doc_id).status == "PROCESSING"


def test_delete_unknown_is_404(ctx):  # noqa: F811
    c, _ = ctx(FakeOcrEngine())
    assert c.delete("/api/documents/nope").status_code == 404
