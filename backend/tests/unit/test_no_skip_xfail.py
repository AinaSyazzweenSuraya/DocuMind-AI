"""Guard: no skipped or xfailed tests, and no optional (asterisk) task checkboxes."""

from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = TESTS_DIR.parents[1]
TASKS_MD = REPO_ROOT / ".kiro" / "specs" / "documind-ai" / "tasks.md"

FORBIDDEN = {"skip", "skipif", "xfail", "importorskip"}


def _violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN:
            found.append(f"{path}:{node.lineno}: .{node.attr}")
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "pytest":
            for alias in node.names:
                if alias.name in FORBIDDEN:
                    found.append(f"{path}:{node.lineno}: import {alias.name}")
    return found


def test_no_skip_or_xfail_in_backend_tests() -> None:
    files = sorted(
        p for p in TESTS_DIR.rglob("*.py") if ".venv" not in p.parts and "__pycache__" not in p.parts
    )
    assert files, "no test files found"
    found = [v for f in files for v in _violations(f)]
    assert not found, "skip/xfail usage found:\n" + "\n".join(found)


def test_detector_flags_forbidden_syntax(tmp_path: Path) -> None:
    bad = tmp_path / "test_bad.py"
    bad.write_text(
        "import pytest\n"
        "@pytest.mark.skipif(True, reason='x')\n"
        "def test_a():\n    pytest.skip('x')\n"
        "from pytest import importorskip\n",
        encoding="utf-8",
    )
    assert len(_violations(bad)) == 3


def test_no_asterisk_after_task_checkbox() -> None:
    pattern = re.compile(r"^\s*- \[[ x\-~]\]\*")
    bad = [
        f"{i}: {line.strip()[:60]}"
        for i, line in enumerate(TASKS_MD.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.match(line)
    ]
    assert not bad, "optional task markers found:\n" + "\n".join(bad)
