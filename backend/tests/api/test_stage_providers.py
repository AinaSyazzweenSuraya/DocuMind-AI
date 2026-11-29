"""Stage providers and the Stages bundle (task 12.3)."""
import sys
import textwrap

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.config import Settings
from app.dependencies import STAGE_NAMES, Stages, get_classifier, get_ocr
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///:memory:",
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="m",
        EMBEDDING_MODEL="e",
        CORS_ALLOWED_ORIGINS="http://localhost:5173",
        QDRANT_LOCAL_PATH=tmp_path / "q",
        DATA_DIR=tmp_path,
    )


class _Ocr:
    name = "bundle-ocr"


class _Cls:
    name = "bundle-cls"


def _add_probe(app):
    @app.get("/probe")
    def probe(ocr=Depends(get_ocr), cls=Depends(get_classifier)):
        return {"ocr": ocr.name, "cls": cls.name}


def test_bundle_feeds_providers(settings):
    app = create_app(settings, Stages(ocr=_Ocr(), classifier=_Cls()))
    _add_probe(app)
    with TestClient(app) as c:
        assert c.get("/probe").json() == {"ocr": "bundle-ocr", "cls": "bundle-cls"}


def test_override_changes_only_that_stage(settings):
    class Other:
        name = "override-ocr"

    app = create_app(settings, Stages(ocr=_Ocr(), classifier=_Cls()))
    _add_probe(app)
    app.dependency_overrides[get_ocr] = lambda: Other()
    with TestClient(app) as c:
        assert c.get("/probe").json() == {"ocr": "override-ocr", "cls": "bundle-cls"}


def test_unconfigured_stage_gives_envelope_error(settings):
    app = create_app(settings)
    _add_probe(app)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/probe")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"


def test_bootstrap_singleton_used_when_bundle_missing(settings, monkeypatch, tmp_path):
    import importlib

    pkg = importlib.import_module("app.bootstrap")
    (tmp_path / "stage_probe.py").write_text(
        textwrap.dedent(
            """
            class O:
                name = "boot-ocr"

            class C:
                name = "boot-cls"

            def register(app, settings):
                app.state.ocr = O()
                app.state.classifier = C()
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(pkg, "__path__", list(pkg.__path__) + [str(tmp_path)])
    monkeypatch.delitem(sys.modules, "app.bootstrap.stage_probe", raising=False)
    app = create_app(settings)
    _add_probe(app)
    with TestClient(app) as c:
        assert c.get("/probe").json() == {"ocr": "boot-ocr", "cls": "boot-cls"}


def test_stage_names_cover_every_protocol():
    assert {"ocr", "classifier", "extractor", "validator", "embedder", "vector_store", "retriever", "rag", "agent"} <= set(STAGE_NAMES)