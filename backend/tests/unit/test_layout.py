"""Layout allow-list test (Req 19.4, design section 13).

Every file git would track must lie inside the Blueprint layout or the Req 19.4
allow-list. No `.env.example` may exist at the repository root.

**Validates: Requirements 19.4, 18.5**
"""

from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[3]

# Named exception: not in the Req 19.4 allow-list, recorded as D-LAYOUT-SMOKE.
SMOKE_EXCEPTION = "deployment/scripts/smoke.ps1"
# Named exception: not in the Req 19.4 allow-list, recorded as D-LAYOUT-DOCKERIGNORE.
DOCKERIGNORE_EXCEPTION = "backend/.dockerignore"
# Named exception: not in the Req 19.4 allow-list, recorded as D-LAYOUT-PROJECT-GUIDE.
PROJECT_GUIDE_EXCEPTION = "docs/PROJECT_GUIDE.md"

# Exact files of the Blueprint layout (design section 13) and repository meta files.
BLUEPRINT_FILES = {
    ".gitignore",
    ".gitattributes",
    "README.md",
    "LICENSE",
    "backend/.env.example",
    "backend/alembic.ini",
    "backend/requirements.txt",
    "backend/pyproject.toml",
    "backend/pytest.ini",
    "frontend/.env.example",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/index.html",
    "frontend/vite.config.ts",
    "deployment/docker-compose.yml",
    "deployment/Dockerfile.backend",
    "deployment/.gitkeep",
    "docs/architecture.md",
    "docs/api.md",
    "docs/database.md",
    "docs/evaluation.md",
}

# Req 19.4 allowed files.
ALLOWED_FILES = {
    "docs/licenses.md",
    "docs/decisions.md",
    "docs/traceability.md",
    "deployment/README.md",
    "backend/alembic.ini",
    "frontend/.env.example",
    SMOKE_EXCEPTION,
    DOCKERIGNORE_EXCEPTION,
    PROJECT_GUIDE_EXCEPTION,
}

# Directory prefixes (Blueprint folders and Req 19.4 allowed folders).
BLUEPRINT_DIRS = (
    "frontend/src/",
    "frontend/public/",
    "backend/app/",
    "backend/tests/",
    "backend/scripts/",
    "docs/spikes/",
    "qdrant/storage/",
    "data/",
    ".kiro/",
)


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def _is_tsconfig(path: str) -> bool:
    p = PurePosixPath(path)
    return (
        len(p.parts) == 2
        and p.parts[0] == "frontend"
        and p.name.startswith("tsconfig")
        and p.name.endswith(".json")
    )


def _in_layout(path: str) -> bool:
    if path in BLUEPRINT_FILES or path in ALLOWED_FILES:
        return True
    if _is_tsconfig(path):
        return True
    return any(path.startswith(prefix) for prefix in BLUEPRINT_DIRS)


def test_every_tracked_file_is_inside_the_layout() -> None:
    outside = [p for p in _tracked_files() if not _in_layout(p)]
    assert outside == [], f"files outside the Blueprint layout and Req 19.4 allow-list: {outside}"


def test_smoke_exception_is_named_and_recorded() -> None:
    assert SMOKE_EXCEPTION == "deployment/scripts/smoke.ps1"
    decisions = (REPO_ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    assert "D-LAYOUT-SMOKE" in decisions


def test_no_env_example_at_repository_root() -> None:
    assert not (REPO_ROOT / ".env.example").exists()
    assert ".env.example" not in _tracked_files()


def test_backend_and_frontend_env_examples_exist() -> None:
    assert (REPO_ROOT / "backend" / ".env.example").is_file(), "backend/.env.example is missing"
    assert (REPO_ROOT / "frontend" / ".env.example").is_file(), "frontend/.env.example is missing"
