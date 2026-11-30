"""Req 14.7: the Workflow_Agent calls the stage modules and does not duplicate OCR/LLM/validation/chunking logic."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app" / "services"
FILES = {"agent.py": APP / "ai" / "agent.py", "agent_runner.py": APP / "agent_runner.py"}

# Third-party libraries that perform OCR, image handling, LLM/HTTP calls, embedding or vector search.
FORBIDDEN_TOP_LEVEL = {
    "paddleocr", "paddle", "cv2", "pypdfium2", "PIL", "pytesseract", "fitz", "numpy",
    "httpx", "requests", "aiohttp", "urllib3", "ollama", "openai", "langchain", "langgraph",
    "sentence_transformers", "qdrant_client", "torch", "transformers", "jsonschema", "pydantic",
}
# Internal modules that own stage logic; the agent may only reach them through the stage modules/pipeline.
FORBIDDEN_INTERNAL = (
    "app.services.ai.ollama_client", "app.services.ai.classifier", "app.services.ai.extractor",
    "app.services.ai.embedding", "app.services.ai.vector", "app.services.ai.qdrant",
    "app.services.chunking", "app.services.validation_service", "app.services.extraction_service",
    "app.services.indexing_service", "app.services.ocr_worker", "app.services.ocr_timeout",
    "app.services.preprocessing", "app.services.rag_service", "app.services.search_service",
)
# Names of stage operations that must not be defined locally or called directly.
FORBIDDEN_NAME_PARTS = ("ocr", "chunk", "embed", "ollama", "llm", "prompt", "validate", "rule", "qdrant")
FORBIDDEN_CALL_ATTRS = {"generate", "chat", "embed", "embeddings", "post", "get_ocr", "recognize", "upsert"}


def _tree(name: str) -> ast.Module:
    return ast.parse(FILES[name].read_text(encoding="utf-8"))


def _imports(tree: ast.Module) -> list[str]:
    mods: list[str] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.append(n.module)
            mods += [f"{n.module}.{a.name}" for a in n.names]
    return mods


@pytest.mark.parametrize("name", FILES)
def test_no_stage_library_or_internal_imports(name: str) -> None:
    for mod in _imports(_tree(name)):
        assert mod.split(".")[0] not in FORBIDDEN_TOP_LEVEL, f"{name} imports {mod}"
        assert not mod.startswith(FORBIDDEN_INTERNAL), f"{name} imports stage internals {mod}"


@pytest.mark.parametrize("name", FILES)
def test_no_locally_defined_stage_logic(name: str) -> None:
    for n in ast.walk(_tree(name)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            lowered = n.name.lower()
            assert not any(p in lowered for p in FORBIDDEN_NAME_PARTS), f"{name} defines {n.name}"


@pytest.mark.parametrize("name", FILES)
def test_no_direct_stage_calls(name: str) -> None:
    for n in ast.walk(_tree(name)):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                assert f.attr not in FORBIDDEN_CALL_ATTRS, f"{name} calls .{f.attr}()"
            callee = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            assert callee not in {"open", "Image"}, f"{name} calls {callee}()"


def test_agent_is_pure_and_has_no_io_imports() -> None:
    allowed = {"__future__", "dataclasses", "typing"}
    tops = {m.split(".")[0] for m in _imports(_tree("agent.py"))}
    assert tops <= allowed, f"agent.py imports unexpected modules: {tops - allowed}"


def test_agent_runner_delegates_to_stage_modules_and_pipeline() -> None:
    tree = _tree("agent_runner.py")
    imports = set(_imports(tree))
    assert "app.services.stages.base" in imports  # stage bodies come from the stage modules
    assert "app.services.stage_executor" in imports  # retries/timeouts are the executor's
    assert "app.services.ai.agent" in imports
    assert "app.services.pipeline" in imports or "app.services.pipeline" in {
        f"app.services.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "app.services"
        for a in n.names
    }
    called = {
        n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        for n in ast.walk(tree) if isinstance(n, ast.Call)
    }
    assert "get_stage_body" in called  # stage invoked via the injected stage module body
    assert "run_stage_with_retry" in called  # via StageExecutor
    assert "_decide" in called  # single escalation decision owned by the pipeline
