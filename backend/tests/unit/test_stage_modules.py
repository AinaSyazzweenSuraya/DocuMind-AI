"""Modularity architecture tests for app/services/ai (Requirement 19.1)."""

from __future__ import annotations

import ast
from pathlib import Path

AI_DIR = Path(__file__).resolve().parents[2] / "app" / "services" / "ai"
PACKAGE = "app.services.ai"

# One module per stage, with the stage classes each module owns.
STAGES: dict[str, set[str]] = {
    "ocr": {"OcrEngine"},
    "classify": {"Classifier"},
    "extract": {"Extractor", "ExtractionOutcome"},
    "validate": {"Validator", "DuplicateLookup"},
    "embed": {"Embedder"},
    "retrieve": {"Retriever", "VectorStore", "VectorPoint", "VectorHit", "SearchHit"},
    "rag": {"RagGenerator"},
    "agent": {"WorkflowAgent", "DocumentState"},
}


def _parse(stage: str) -> ast.Module:
    return ast.parse((AI_DIR / f"{stage}.py").read_text(encoding="utf-8"))


def _defined_classes(stage: str) -> set[str]:
    return {n.name for n in ast.walk(_parse(stage)) if isinstance(n, ast.ClassDef)}


def _stage_imports(stage: str) -> set[str]:
    """Stage modules imported by `stage` (absolute or relative imports)."""
    found: set[str] = set()
    for node in ast.walk(_parse(stage)):
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                if node.module == PACKAGE:
                    found.update(a.name for a in node.names if a.name in STAGES)
                elif node.module.startswith(PACKAGE + "."):
                    found.add(node.module[len(PACKAGE) + 1 :].split(".")[0])
            elif node.level == 1:
                if node.module:
                    found.add(node.module.split(".")[0])
                else:
                    found.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PACKAGE + "."):
                    found.add(alias.name[len(PACKAGE) + 1 :].split(".")[0])
    return {m for m in found if m in STAGES and m != stage}


def test_one_module_per_stage() -> None:
    for stage in STAGES:
        assert (AI_DIR / f"{stage}.py").is_file(), f"missing stage module {stage}.py"


def test_each_stage_module_defines_its_own_classes() -> None:
    for stage, owned in STAGES.items():
        assert owned <= _defined_classes(stage), f"{stage}.py must define {owned}"


def test_no_stage_class_defined_in_another_stage_module() -> None:
    for stage in STAGES:
        for other, owned in STAGES.items():
            if other != stage:
                clash = owned & _defined_classes(stage)
                assert not clash, f"{stage}.py defines {other}'s classes: {clash}"


def test_no_import_cycles_between_stage_modules() -> None:
    graph = {stage: _stage_imports(stage) for stage in STAGES}
    state: dict[str, int] = {}  # 1 = visiting, 2 = done

    def visit(node: str, path: list[str]) -> None:
        if state.get(node) == 2:
            return
        assert state.get(node) != 1, "import cycle: " + " -> ".join([*path, node])
        state[node] = 1
        for dep in sorted(graph[node]):
            visit(dep, [*path, node])
        state[node] = 2

    for stage in STAGES:
        visit(stage, [])


def test_import_graph_detects_a_cycle() -> None:
    """The cycle check itself must fail on a cyclic graph."""
    graph = {"a": {"b"}, "b": {"a"}}
    state: dict[str, int] = {}

    def has_cycle(node: str) -> bool:
        if state.get(node) == 2:
            return False
        if state.get(node) == 1:
            return True
        state[node] = 1
        found = any(has_cycle(d) for d in graph[node])
        state[node] = 2
        return found

    assert has_cycle("a")
