"""Property test for page images and the original upload (design Property 56, Req 3.3, 3.7-3.10).

Uploads a generated PDF or image through the real endpoint, runs the real preprocessing, then
checks the stored original, the two page files and the image endpoint.
"""
from __future__ import annotations

import io
import itertools
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings, strategies as st
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.models.document import Document
from app.services.preprocessing.page_store import PageImageStore
from app.services.preprocessing.processor import process_document
from app.services.preprocessing.render import load_image, render_pdf_pages
from tests.api.test_documents_upload import FakeJobs
from tests.fixtures.db import new_test_db
from tests.fixtures.fakes import make_pdf_bytes

pytestmark = pytest.mark.property

_counter = itertools.count(1)


@pytest.fixture(scope="module")
def env():
    tmp = Path(tempfile.mkdtemp())
    db = new_test_db()
    app = create_app(
        Settings(
            _env_file=None,
            DATABASE_URL="sqlite:///:memory:",
            OLLAMA_BASE_URL="http://localhost:11434",
            OLLAMA_MODEL="m",
            EMBEDDING_MODEL="e",
            CORS_ALLOWED_ORIGINS="http://localhost:5173",
            QDRANT_LOCAL_PATH=tmp / "q",
            DATA_DIR=tmp,
            MIN_FREE_DISK_GB=0.001,
            MIN_TOTAL_RAM_GB=0.001,
            MAX_QUEUED_JOBS=100000,
        )
    )
    client = TestClient(app)
    client.__enter__()
    app.state.session_factory = db.session_factory
    app.state.jobs = FakeJobs()
    yield client, app, tmp
    client.__exit__(None, None, None)
    shutil.rmtree(tmp, ignore_errors=True)


@st.composite
def uploads(draw):
    """Return (filename, bytes, is_pdf). Image pages vary in levels and color; PDFs in page count."""
    n = next(_counter)
    if draw(st.booleans()):
        pages = draw(st.integers(1, 3))
        return "doc.pdf", make_pdf_bytes(pages) + f"\n%tag {n}\n".encode(), True
    w = draw(st.integers(40, 120))
    h = draw(st.integers(40, 120))
    mode = draw(st.sampled_from(["L", "RGB"]))
    levels = draw(st.integers(2, 64))  # 2 = a pure two-level page
    seed = draw(st.integers(0, 2**32 - 1))
    rng = np.random.default_rng(seed)
    shape = (h, w) if mode == "L" else (h, w, 3)
    arr = (rng.integers(0, levels, size=shape) * (255 // (levels - 1))).astype(np.uint8)
    buf = io.BytesIO()
    info = Image.fromarray(arr).convert(mode)
    from PIL.PngImagePlugin import PngInfo

    meta = PngInfo()
    meta.add_text("tag", str(n))
    info.save(buf, format="PNG", pnginfo=meta)
    return "page.png", buf.getvalue(), False


def _levels(img: Image.Image) -> int:
    return len(np.unique(np.asarray(img.convert("L"))))


# Feature: documind-ai, Property 56: Page images keep the original unchanged and the display copy is never binarized
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(up=uploads())
def test_page_images_original_unchanged_and_display_not_binarized(env, up):
    client, app, data_dir = env
    filename, content, is_pdf = up

    r = client.post("/api/documents/upload", files={"file": (filename, content)})
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    with app.state.session_factory() as s:
        doc = s.get(Document, doc_id)
        rel, page_count = doc.file_path, doc.page_count
    original = data_dir / rel
    assert original.read_bytes() == content

    cfg = app.state.settings
    result = process_document(
        None, document_id=doc_id, source_rel_path=rel, is_pdf=is_pdf,
        page_count=page_count, settings=cfg,
    )
    assert not result.failed_pages
    total = result.pages_total
    assert result.succeeded_pages == list(range(1, total + 1))

    # The original is byte-for-byte unchanged and stays the only file under uploads.
    assert original.read_bytes() == content
    assert [p.name for p in (data_dir / "uploads").iterdir() if p.name == original.name] == [original.name]

    # Only the two named files per page exist under processed/<doc_id>.
    expected = {f"{p}_{v}.png" for p in range(1, total + 1) for v in ("ocr", "display")}
    assert {p.name for p in (data_dir / "processed" / doc_id).iterdir()} == expected

    if is_pdf:
        rendered = list(render_pdf_pages(original))
    else:
        rendered = [load_image(original)]
    assert len(rendered) == total

    store = PageImageStore(data_dir)
    base = f"/api/documents/{doc_id}/pages"
    for page in range(1, total + 1):
        ocr_path = store.resolve(doc_id, page, "ocr")
        display_path = store.resolve(doc_id, page, "display")
        assert ocr_path != display_path
        with Image.open(ocr_path) as ocr_img:
            ocr_vals = set(np.unique(np.asarray(ocr_img.convert("L"))).tolist())
        assert ocr_vals <= {0, 255}
        with Image.open(display_path) as display_img:
            if _levels(rendered[page - 1]) > 2:
                assert _levels(display_img) > 2

        default = client.get(f"{base}/{page}/image")
        assert default.status_code == 200 and default.content == display_path.read_bytes()
        assert client.get(f"{base}/{page}/image?variant=display").content == display_path.read_bytes()
        assert client.get(f"{base}/{page}/image?variant=ocr").content == ocr_path.read_bytes()

    bad = client.get(f"{base}/1/image?variant=other")
    assert bad.status_code == 422 and "variant" in bad.text
    assert client.get(f"{base}/{total + 1}/image").status_code == 404
    assert client.get(f"{base}/0/image").status_code == 404
    assert client.get(f"/api/documents/missing-{doc_id}/pages/1/image").status_code == 404
