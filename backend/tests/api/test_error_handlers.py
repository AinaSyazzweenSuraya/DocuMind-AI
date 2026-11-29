"""Error taxonomy and handlers (design 12.2, 14.4; task 4.5)."""
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core import errors as E
from app.core.errors import AppError, register_exception_handlers

CASES = [
    (E.ValidationAppError, "VALIDATION_ERROR", 422),
    (E.NotFoundError, "NOT_FOUND", 404),
    (E.UnsupportedFileTypeError, "UNSUPPORTED_FILE_TYPE", 400),
    (E.EmptyFileError, "EMPTY_FILE", 400),
    (E.FileTooLargeError, "FILE_TOO_LARGE", 413),
    (E.PdfTooManyPagesError, "PDF_TOO_MANY_PAGES", 422),
    (E.PdfEncryptedError, "PDF_ENCRYPTED", 422),
    (E.PdfCorruptError, "PDF_CORRUPT", 422),
    (E.InsufficientResourcesError, "INSUFFICIENT_RESOURCES", 503),
    (E.QueueFullError, "QUEUE_FULL", 429),
    (E.ConflictError, "CONFLICT", 409),
    (E.DocumentNotEligibleError, "DOCUMENT_NOT_ELIGIBLE", 422),
    (E.UpstreamUnavailableError, "UPSTREAM_UNAVAILABLE", 502),
    (E.LlmUnavailableError, "LLM_UNAVAILABLE", 502),
    (E.SearchUnavailableError, "SEARCH_UNAVAILABLE", 503),
    (E.AuthRequiredError, "AUTH_REQUIRED", 401),
    (E.DeletePartialFailureError, "DELETE_PARTIAL_FAILURE", 500),
    (E.InternalError, "INTERNAL_ERROR", 500),
]


class Item(BaseModel):
    name: str = Field(min_length=1)
    qty: int


class Nested(BaseModel):
    item: Item


def make_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/raise/{idx}")
    def raise_case(idx: int):
        raise CASES[idx][0]()

    @app.get("/fields")
    def with_fields():
        raise E.ValidationAppError(fields={"query": "must not be empty"})

    @app.get("/conflict")
    def conflict():
        raise E.ConflictError.for_status("PROCESSING", "Cannot delete")

    @app.post("/items")
    def items(item: Item):
        return item

    @app.post("/nested")
    def nested(n: Nested):
        return n

    @app.get("/q")
    def q(limit: int):
        return limit

    @app.get("/http")
    def http():
        raise HTTPException(status_code=403, detail="C:\\secret\\path.py")

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret C:\\Users\\x\\app.py")

    return app


@pytest.fixture()
def client():
    return TestClient(make_app(), raise_server_exceptions=False)


def assert_envelope(body, code):
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert set(body["error"]) <= {"code", "message", "fields"}


@pytest.mark.parametrize("idx", range(len(CASES)))
def test_every_code_and_status(client, idx):
    _, code, status = CASES[idx]
    r = client.get(f"/raise/{idx}")
    assert r.status_code == status
    assert_envelope(r.json(), code)
    assert "fields" not in r.json()["error"]


def test_all_taxonomy_codes_covered_and_no_quota():
    codes = {c for _, c, _ in CASES}
    assert "QUOTA_EXHAUSTED" not in codes
    assert len(codes) == 18
    assert issubclass(E.LlmUnavailableError, AppError)


def test_queue_full_message_names_setting(client):
    idx = [c for _, c, _ in CASES].index("QUEUE_FULL")
    msg = client.get(f"/raise/{idx}").json()["error"]["message"]
    assert "queue is full" in msg and "MAX_QUEUED_JOBS" in msg and "retry later" in msg


def test_conflict_names_current_status(client):
    r = client.get("/conflict")
    assert r.status_code == 409
    assert "PROCESSING" in r.json()["error"]["message"]


def test_app_error_fields_included(client):
    r = client.get("/fields")
    assert r.json()["error"]["fields"] == {"query": "must not be empty"}


def test_validation_one_entry_per_invalid_field(client):
    r = client.post("/items", json={"name": "", "qty": "x"})
    assert r.status_code == 422
    body = r.json()
    assert_envelope(body, "VALIDATION_ERROR")
    assert set(body["error"]["fields"]) == {"name", "qty"}
    assert all(isinstance(v, str) and v for v in body["error"]["fields"].values())


def test_validation_nested_dotted_location_without_body(client):
    r = client.post("/nested", json={"item": {"name": "a"}})
    assert set(r.json()["error"]["fields"]) == {"item.qty"}


def test_validation_query_param_and_missing_body(client):
    r = client.get("/q", params={"limit": "abc"})
    assert r.status_code == 422
    assert set(r.json()["error"]["fields"]) == {"query.limit"}
    r = client.post("/items")
    assert r.status_code == 422
    assert_envelope(r.json(), "VALIDATION_ERROR")
    assert r.json()["error"]["fields"]


def test_route_not_found_and_method_not_allowed(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert_envelope(r.json(), "NOT_FOUND")
    r = client.delete("/items")
    assert r.status_code == 405
    assert_envelope(r.json(), "VALIDATION_ERROR")


def test_http_exception_detail_not_leaked(client):
    r = client.get("/http")
    assert r.status_code == 403
    assert "secret" not in r.text


def test_unhandled_exception_envelope_no_traceback_or_paths(client, capsys):
    r = client.get("/boom")
    assert r.status_code == 500
    assert_envelope(r.json(), "INTERNAL_ERROR")
    for leak in ("Traceback", "RuntimeError", "secret", "C:\\", ".py", "File "):
        assert leak not in r.text


def test_unhandled_exception_stack_logged_server_side(client):
    import logging

    records = []

    class H(logging.Handler):
        def emit(self, record):
            records.append(record)

    lg = logging.getLogger("documind")
    h = H()
    lg.addHandler(h)
    try:
        client.get("/boom")
    finally:
        lg.removeHandler(h)
    rec = [r for r in records if r.getMessage() == "unhandled_exception"]
    assert rec and "RuntimeError" in rec[0].fields["stack"]
