"""Cost and license policy checks on the dependency lists (Req 17.1, 17.2, 17.4, 17.6).

**Validates: Requirements 17.1, 17.2, 17.4, 17.6**
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

# Hosted paid-API SDKs and AGPL components that must not be dependencies.
FORBIDDEN = {"openai", "anthropic", "cohere", "google-generativeai", "mistralai", "pymupdf", "fitz"}


def _backend_deps() -> set[str]:
    names: set[str] = set()
    for raw in (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        m = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line) if line and not line.startswith("-") else None
        if m:
            names.add(re.sub(r"[-_.]+", "-", m.group(0)).lower())
    return names


def _frontend_deps() -> set[str]:
    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8-sig"))
    return set(pkg.get("dependencies", {})) | set(pkg.get("devDependencies", {}))


def test_no_paid_api_or_agpl_dependency() -> None:
    present = (_backend_deps() | _frontend_deps()) & FORBIDDEN
    assert not present, f"paid-API or AGPL dependencies present: {sorted(present)}"


def test_rejected_or_deferred_components_are_not_dependencies() -> None:
    rows = [
        line for line in (REPO_ROOT / "docs" / "licenses.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and not line.startswith("|---")
    ]
    deps = _backend_deps() | _frontend_deps()
    for line in rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6 or not re.search(r"rejected", cells[5], re.IGNORECASE):
            continue
        name = re.sub(r"[-_.]+", "-", cells[0].strip("`").lower())
        assert name not in deps, f"rejected component {name} is a dependency"
