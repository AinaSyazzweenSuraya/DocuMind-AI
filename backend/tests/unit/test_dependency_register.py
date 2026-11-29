"""Dependency register test (Req 19.5).

Every dependency in backend/requirements.txt and frontend/package.json that is
not in the Blueprint list has a row in the docs/decisions.md dependency table.
Selected components also need a docs/licenses.md row.

**Validates: Requirements 19.5, 16.8**
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

# Blueprint dependencies (requirements.md Dependencies table) plus their direct
# runtime installs (paddlepaddle, torch, numpy, opencv builds).
BLUEPRINT_BACKEND = {
    "fastapi", "uvicorn", "pydantic", "sqlalchemy", "paddleocr", "paddlepaddle",
    "paddlex", "opencv-python", "opencv-python-headless", "opencv-contrib-python",
    "pillow", "pypdfium2", "sentence-transformers", "torch", "numpy",
    "qdrant-client", "rank-bm25", "langchain", "langgraph", "ollama",
}
# Test runner of the stack (Requirement 20); not a runtime dependency.
BACKEND_TOOLING = {"pytest"}

BLUEPRINT_FRONTEND = {"react", "react-dom", "typescript", "vite", "tailwindcss", "lucide-react"}
FRONTEND_TOOLING = {
    "@tailwindcss/vite", "@testing-library/dom", "@testing-library/jest-dom",
    "typescript", "vite", "@vitejs/plugin-react",
}

# Register names that differ from the package name.
REGISTER_ALIASES = {"@testing-library/react": "React Testing Library"}

LICENSE_ROWS_REQUIRED = ("paddlepaddle", "qdrant-client", "torch", "numpy")


def _backend_deps() -> set[str]:
    names: set[str] = set()
    for raw in (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        if m:
            names.add(re.sub(r"[-_.]+", "-", m.group(0)).lower())
    return names


def _frontend_deps() -> set[str]:
    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8-sig"))
    return set(pkg.get("dependencies", {})) | set(pkg.get("devDependencies", {}))


def _table_first_cells(path: Path) -> set[str]:
    cells: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("|"):
            parts = line.strip().strip("|").split("|")
            cells.add(parts[0].strip().strip("`").lower())
    return cells


def _is_tooling_or_blueprint(name: str, blueprint: set[str], tooling: set[str]) -> bool:
    return name in blueprint or name in tooling or name.startswith("@types/")


def _missing_from_register(names: set[str], blueprint: set[str], tooling: set[str]) -> list[str]:
    register = _table_first_cells(REPO_ROOT / "docs" / "decisions.md")
    missing = []
    for name in sorted(names):
        if _is_tooling_or_blueprint(name, blueprint, tooling):
            continue
        entry = REGISTER_ALIASES.get(name, name).lower()
        if entry not in register:
            missing.append(name)
    return missing


def test_backend_non_blueprint_dependencies_are_justified() -> None:
    missing = _missing_from_register(_backend_deps(), BLUEPRINT_BACKEND, BACKEND_TOOLING)
    assert missing == [], f"requirements.txt dependencies without a docs/decisions.md entry: {missing}"


def test_frontend_non_blueprint_dependencies_are_justified() -> None:
    missing = _missing_from_register(_frontend_deps(), BLUEPRINT_FRONTEND, FRONTEND_TOOLING)
    assert missing == [], f"package.json dependencies without a docs/decisions.md entry: {missing}"


def test_licenses_rows_exist_for_selected_components() -> None:
    licenses = _table_first_cells(REPO_ROOT / "docs" / "licenses.md")
    present = _backend_deps()
    missing = [n for n in LICENSE_ROWS_REQUIRED if n in present and n not in licenses]
    assert missing == [], f"requirements.txt components without a docs/licenses.md row: {missing}"


def test_wrangler_is_documentation_only() -> None:
    assert "wrangler" not in _backend_deps()
    assert "wrangler" not in _frontend_deps()
    decisions = (REPO_ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    row = next(
        (l for l in decisions.splitlines() if l.startswith("| wrangler")), ""
    )
    assert "documentation-only" in row
