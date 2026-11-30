"""Property 31 (task 51.4): malformed requests are rejected on every route without side effects."""
from __future__ import annotations

import json

import pytest
from alembic import command as alembic_command
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text

from app.config import Settings
from app.db.session import create_db_engine
from app.main import create_app
from app.models.document import Document
from tests.fixtures.db import make_alembic_config
from tests.fixtures.fakes import (
    FakeClassifier, FakeEmbedder, FakeExtractor, FakeOcrEngine, FakeRagGenerator, FakeValidator,
    InMemoryVectorStore, make_pdf_bytes, pipeline_stages,
)

DOC = "{doc}"
UNKNOWN = "no-such-document"
# Routes with no request input beyond identifiers: only an unsupported method or an unknown id is malformed.
_NO_INPUT_405 = {"case": "unsupported method", "method": "PUT", "status": {405}}


def _c(name, method, path, status, field=None, **kw):
    return {"case": name, "method": method, "path": path, "status": set(status), "field": field, **kw}


_ID = "/api/documents/{document_id}"
# (METHOD, route path template) -> malformed-input cases. Every route of the app must appear here.
TABLE: dict[tuple[str, str], list[dict]] = {
    ("POST", "/api/documents/upload"): [
        _c("no file part", "POST", "/api/documents/upload", range(400, 500)),
        _c("unsupported extension", "POST", "/api/documents/upload", range(400, 500),
           files={"file": ("x.exe", b"MZ\x00\x00", "application/octet-stream")}),
        _c("empty file", "POST", "/api/documents/upload", range(400, 500),
           files={"file": ("x.pdf", b"", "application/pdf")}),
        _c("extension/content mismatch", "POST", "/api/documents/upload", range(400, 500),
           files={"file": ("x.png", make_pdf_bytes(1), "image/png")}),
        _c("corrupt pdf", "POST", "/api/documents/upload", range(400, 500),
           files={"file": ("x.pdf", b"%PDF-1.4 garbage", "application/pdf")}),
    ],
    ("GET", "/api/documents"): [_c("unsupported method", "PUT", "/api/documents", {405})],
    ("GET", _ID): [
        _c("bad include_boxes", "GET", f"/api/documents/{DOC}", {422}, "include_boxes", params={"include_boxes": "maybe"}),
        _c("unknown id", "GET", f"/api/documents/{UNKNOWN}", {404}),
    ],
    ("DELETE", _ID): [_c("unknown id", "DELETE", f"/api/documents/{UNKNOWN}", {404})],
    ("POST", _ID + "/ocr"): [_c("unknown id", "POST", f"/api/documents/{UNKNOWN}/ocr", {404})],
    ("POST", _ID + "/retry"): [_c("unknown id", "POST", f"/api/documents/{UNKNOWN}/retry", {404})],
    ("POST", _ID + "/validate"): [_c("unknown id", "POST", f"/api/documents/{UNKNOWN}/validate", {404})],
    ("POST", _ID + "/extract"): [
        _c("bad type value", "POST", f"/api/documents/{DOC}/extract", {422}, "document_type", json={"document_type": "memo"}),
        _c("numeric type", "POST", f"/api/documents/{DOC}/extract", {422}, "document_type", json={"document_type": 5}),
        _c("not json", "POST", f"/api/documents/{DOC}/extract", {422}, content=b"{nope",
           headers={"content-type": "application/json"}),
        _c("json array", "POST", f"/api/documents/{DOC}/extract", {422}, json=[1, 2]),
        _c("unknown id", "POST", f"/api/documents/{UNKNOWN}/extract", {404}),
    ],
    ("POST", _ID + "/review"): [
        _c("missing reviewer_status", "POST", f"/api/documents/{DOC}/review", {422}, "reviewer_status", json={}),
        _c("bad reviewer_status", "POST", f"/api/documents/{DOC}/review", {422}, "reviewer_status",
           json={"reviewer_status": "maybe"}),
        _c("bad document_type", "POST", f"/api/documents/{DOC}/review", {422}, "document_type",
           json={"reviewer_status": "approved", "document_type": "memo"}),
        _c("corrected_json not object", "POST", f"/api/documents/{DOC}/review", {422}, "corrected_json",
           json={"reviewer_status": "corrected", "corrected_json": [1]}),
        _c("blank acknowledgement reason", "POST", f"/api/documents/{DOC}/review", {422}, None,
           json={"reviewer_status": "approved", "acknowledgements": [{"rule": "duplicate", "reason": "  "}]}),
        _c("extra field", "POST", f"/api/documents/{DOC}/review", {422}, "surprise",
           json={"reviewer_status": "approved", "surprise": 1}),
        _c("not json", "POST", f"/api/documents/{DOC}/review", {422}, "body", content=b"{nope",
           headers={"content-type": "application/json"}),
        _c("json array", "POST", f"/api/documents/{DOC}/review", {422}, "body", json=[1]),
        _c("unknown id", "POST", f"/api/documents/{UNKNOWN}/review", {404}, json={}),
    ],
    ("GET", _ID + "/pages/{page}/image"): [
        _c("non-integer page", "GET", f"/api/documents/{DOC}/pages/abc/image", {422}, "page"),
        _c("fractional page", "GET", f"/api/documents/{DOC}/pages/1.5/image", {422}, "page"),
        _c("bad variant", "GET", f"/api/documents/{DOC}/pages/1/image", {422}, "variant", params={"variant": "huge"}),
        _c("page out of range", "GET", f"/api/documents/{DOC}/pages/0/image", {404}),
        _c("unknown id", "GET", f"/api/documents/{UNKNOWN}/pages/1/image", {404}),
    ],
    ("GET", _ID + "/chunks"): [_c("unknown id", "GET", f"/api/documents/{UNKNOWN}/chunks", {404})],
    ("GET", _ID + "/jobs"): [_c("unknown id", "GET", f"/api/documents/{UNKNOWN}/jobs", {404})],
    ("GET", "/api/jobs/{job_id}"): [_c("unknown id", "GET", "/api/jobs/no-such-job", {404})],
    ("GET", "/api/review-queue"): [_c("unsupported method", "PUT", "/api/review-queue", {405})],
    ("GET", "/api/dashboard/stats"): [_c("unsupported method", "PUT", "/api/dashboard/stats", {405})],
    ("GET", "/api/health"): [_c("unsupported method", "PUT", "/api/health", {405})],
    ("GET", "/api/chat/history"): [_c("unknown conversation", "GET", "/api/chat/history", {404},
                                      params={"conversation_id": "nope"})],
    ("POST", "/api/chat"): [
        _c("missing question", "POST", "/api/chat", {422}, "question", json={}),
        _c("numeric question", "POST", "/api/chat", {422}, "question", json={"question": 5}),
        _c("empty question", "POST", "/api/chat", {422}, "question", json={"question": ""}),
        _c("question too long", "POST", "/api/chat", {422}, "question", json={"question": "a" * 2001}),
        _c("numeric conversation_id", "POST", "/api/chat", {422}, "conversation_id",
           json={"question": "hi", "conversation_id": 7}),
        _c("not json", "POST", "/api/chat", {422}, content=b"{nope", headers={"content-type": "application/json"}),
    ],
    ("POST", "/api/search"): [
        _c("missing mode", "POST", "/api/search", {422}, "mode", json={"query": "x"}),
        _c("bad mode", "POST", "/api/search", {422}, "mode", json={"query": "x", "mode": "fuzzy"}),
        _c("missing query", "POST", "/api/search", {422}, "query", json={"mode": "keyword"}),
        _c("empty query", "POST", "/api/search", {422}, "query", json={"query": "", "mode": "keyword"}),
        _c("numeric query", "POST", "/api/search", {422}, "query", json={"query": 3, "mode": "hybrid"}),
        _c("not json", "POST", "/api/search", {422}, content=b"{nope", headers={"content-type": "application/json"}),
    ],
}
# Wrong-method probes for the no-input routes that only have 404 cases are covered by the generic 405 test.

_IGNORED_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("schemaprop")
    url = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    eng = create_db_engine(url, 5000)
    with eng.connect() as conn:
        alembic_command.upgrade(make_alembic_config(conn), "head")
        conn.commit()
    eng.dispose()
    settings_ = Settings(
        _env_file=None, DATABASE_URL=url, OLLAMA_BASE_URL="http://localhost:11434", OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e", CORS_ALLOWED_ORIGINS="http://localhost:5173", QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path, MIN_FREE_DISK_GB=0.001, MIN_TOTAL_RAM_GB=0.001,
    )
    ocr, classifier, extractor, validator = FakeOcrEngine(default_text="hi"), FakeClassifier(), FakeExtractor(), FakeValidator()
    stages = pipeline_stages(ocr, classifier=classifier, extractor=extractor, validator=validator)
    embedder, rag = FakeEmbedder(), FakeRagGenerator("ok [1]")
    stages.vector_store, stages.embedder, stages.rag = InMemoryVectorStore(), embedder, rag
    fakes = [ocr, classifier, extractor, validator, embedder, rag]
    app = create_app(settings_, stages=stages)
    with TestClient(app, raise_server_exceptions=False) as c:
        with app.state.session_factory() as s:
            s.add(Document(
                id="doc-review", original_filename="r.pdf", file_path="uploads/r.pdf", file_hash="h-review",
                mime_type="application/pdf", file_size=1, status="NEEDS_REVIEW", document_type="invoice",
                review_reason="low_confidence", page_count=1,
            ))
            s.commit()
        yield app, c, fakes, tmp_path
        app.state.jobs.shutdown(wait=True)


def _state(app, data_dir, fakes):
    """All rows of every table, stored files, and fake call counts."""
    with app.state.session_factory() as s:
        tables = [r[0] for r in s.execute(text(
            "select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name"))]
        rows = {t: sorted(map(repr, s.execute(text(f'select * from "{t}"')).fetchall())) for t in tables}
    files = sorted(
        str(p.relative_to(data_dir)) for sub in ("uploads", "processed", "tmp")
        if (data_dir / sub).exists() for p in (data_dir / sub).rglob("*") if p.is_file()
    )
    return rows, files, [len(f.calls) for f in fakes]


def _send(client, case):
    kw = {k: case[k] for k in ("params", "json", "content", "headers", "files") if k in case}
    path = case["path"].replace(DOC, "doc-review")
    return client.request(case["method"], path, **kw)


def _assert_rejected(env, case):
    app, client, fakes, data_dir = env
    before = _state(app, data_dir, fakes)
    r = _send(client, case)
    assert r.status_code in case["status"], (case["case"], r.status_code, r.text)
    if r.status_code != 405:
        err = r.json()["error"]
        assert err["code"] and err["message"]
        if r.status_code == 422 and not case["path"].endswith("/upload"):  # upload uses its own file-error codes
            assert err["code"] == "VALIDATION_ERROR" or err["code"] == "DOCUMENT_NOT_ELIGIBLE", err
            if case.get("field"):
                assert any(case["field"] in k for k in err["fields"]), (case["case"], err)
    assert _state(app, data_dir, fakes) == before, case["case"]


def _flatten(routes, prefix=""):
    """Yield (method, path) for every APIRoute, descending into included routers (newer FastAPI wraps them)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            ctx_prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
            yield from _flatten(inner.routes, prefix + ctx_prefix)
        elif isinstance(route, APIRoute):
            for m in route.methods - {"HEAD", "OPTIONS"}:
                yield m, prefix + route.path


def _api_routes(app):
    return {(m, p) for m, p in _flatten(app.routes) if p not in _IGNORED_PATHS}


def test_every_route_is_in_the_malformed_input_table(env):
    app = env[0]
    routes = _api_routes(app)
    assert routes - set(TABLE) == set(), "routes without malformed-input coverage"
    assert set(TABLE) - routes == set(), "table entries for routes that no longer exist"
    assert all(TABLE[k] for k in TABLE)


_ALL_CASES = [pytest.param(c, id=f"{m} {p} :: {c['case']}") for (m, p), cs in TABLE.items() for c in cs]


# Feature: documind-ai, Property 31: Request schema validation rejects malformed requests without side effects
# **Validates: Requirements 22.1, 22.2**
@pytest.mark.parametrize("case", _ALL_CASES)
def test_malformed_request_rejected_without_side_effects(env, case):
    _assert_rejected(env, case)


# Feature: documind-ai, Property 31: Request schema validation rejects malformed requests without side effects
# **Validates: Requirements 22.1, 22.2**
def test_every_route_rejects_unsupported_methods_without_side_effects(env):
    app, client, fakes, data_dir = env
    before = _state(app, data_dir, fakes)
    for method, path in sorted(TABLE):
        concrete = path.replace("{document_id}", "doc-review").replace("{job_id}", "j").replace("{page}", "1")
        r = client.request("PATCH", concrete)
        assert r.status_code == 405, (method, path, r.status_code)
    assert _state(app, data_dir, fakes) == before


_json_junk = st.one_of(
    st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=20), st.lists(st.integers(), max_size=3),
)
_wrong_value = st.one_of(st.none(), st.booleans(), st.integers(), st.lists(st.integers(), max_size=2),
                         st.dictionaries(st.text(max_size=3), st.integers(), max_size=2))


# Feature: documind-ai, Property 31: Request schema validation rejects malformed requests without side effects
# **Validates: Requirements 22.1, 22.2**
@settings(max_examples=40, deadline=None)
@given(
    target=st.sampled_from(["/api/chat", "/api/search", "/api/documents/doc-review/review"]),
    body=_json_junk,
)
def test_non_object_json_bodies_are_rejected(env, target, body):
    _assert_rejected(env, {"case": f"junk body {body!r}", "method": "POST", "path": target, "status": {422}, "json": body})


# Feature: documind-ai, Property 31: Request schema validation rejects malformed requests without side effects
# **Validates: Requirements 22.1, 22.2**
@settings(max_examples=60, deadline=None)
@given(
    target=st.sampled_from([
        ("/api/chat", "question"), ("/api/search", "query"), ("/api/search", "mode"),
        ("/api/documents/doc-review/review", "reviewer_status"),
    ]),
    value=_wrong_value,
)
def test_wrongly_typed_fields_are_rejected(env, target, value):
    path, field = target
    valid = {"/api/chat": {"question": "q"}, "/api/search": {"query": "q", "mode": "keyword"},
             "/api/documents/doc-review/review": {"reviewer_status": "approved"}}[path]
    body = {**valid, field: value}
    _assert_rejected(env, {"case": f"{field}={value!r}", "method": "POST", "path": path, "status": {422},
                           "field": field, "json": json.loads(json.dumps(body))})
